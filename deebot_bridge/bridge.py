"""Deebot Bridge – Stufe 2.

Ecovacs Deebot über die Ecovacs-Cloud nach Home Assistant (MQTT Discovery):
Login über login2, Hardware-Zuordnung, Karte (inkl. MapInfo_V2 outlineVer 2 / zstd),
Steuerung, Räume, Sensoren, Einstellungen, Wartung und Rohbefehle.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import enum
import inspect
import json
import logging
import os
import signal
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp
import aiomqtt
from deebot_client.api_client import ApiClient
from deebot_client.authentication import Authenticator, create_rest_config
from deebot_client.device import Device
from deebot_client.exceptions import (
    DeviceVerificationRequiredError,
    InvalidAuthenticationError,
    InvalidVerificationCodeError,
)
from deebot_client.mqtt_client import MqttClient, create_mqtt_config
from deebot_client.util import md5

import sys as _sys

_sys.path.insert(0, str(Path(__file__).parent))
import app_map  # noqa: E402

try:
    from deebot_client.models import AccountCredentials
except ImportError:  # pragma: no cover
    AccountCredentials = None  # type: ignore[assignment,misc]

OPTIONS_FILE = Path("/data/options.json")
STATE_FILE = Path("/data/state.json")
SHARE_DIR = Path("/share/deebot")
PREFIX = "deebot_bridge"
DISCOVERY = "homeassistant"
MAX_PAYLOAD = 20_000
# Hostname des Add-on-Containers (lokal: local-deebot-bridge, aus GitHub: <hash>-deebot-bridge)
DEBUG_MINUTES = 30
MAP_STYLE = {"style": "app"}
# Sicherheitsrelevante Schalter (aus den Add-on-Optionen)
SECURITY = {"raw_commands": False, "mqtt_camera": False}
HOSTNAME = os.environ.get("HOSTNAME") or __import__("socket").gethostname()

log = logging.getLogger("deebot_bridge")


# --------------------------------------------------------------------------- Hilfen


def load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2, default=str))


def to_jsonable(obj: Any, depth: int = 0) -> Any:
    if depth > 8:
        return repr(obj)
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_jsonable(getattr(obj, f.name, None), depth + 1) for f in dataclasses.fields(obj)}
    if isinstance(obj, enum.Enum):
        return obj.name
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [to_jsonable(v, depth + 1) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    if isinstance(obj, bytes):
        return f"<{len(obj)} Bytes>"
    return repr(obj)


def collect_capability_events(caps: Any) -> dict[type, str]:
    """Sucht im Fähigkeiten-Baum alle Ereignistypen (Attribut ``event``)."""
    found: dict[type, str] = {}
    seen: set[int] = set()

    def walk(obj: Any, path: str, depth: int) -> None:
        if obj is None or depth > 8 or id(obj) in seen:
            return
        seen.add(id(obj))
        event = getattr(obj, "event", None)
        if inspect.isclass(event):
            found.setdefault(event, path)
        if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
            for field in dataclasses.fields(obj):
                walk(getattr(obj, field.name, None), f"{path}.{field.name}", depth + 1)

    walk(caps, "capabilities", 0)
    return found


def device_field(info: Any, *keys: str) -> str | None:
    for source in (info, getattr(info, "api", None)):
        if source is None:
            continue
        for key in keys:
            value = None
            if isinstance(source, dict):
                value = source.get(key)
            else:
                with contextlib.suppress(Exception):
                    value = source[key]  # type: ignore[index]
                if value is None:
                    value = getattr(source, key, None)
            if value:
                return str(value)
    return None


def apply_hardware_aliases(aliases: list[str]) -> None:
    """Kopiert bekannte Hardware-Definitionen auf unbekannte Hardware-IDs."""
    import shutil

    import deebot_client.hardware as hw_pkg

    base = Path(hw_pkg.__file__).parent
    # Aktuelle Versionen: Module direkt in hardware/, ältere: hardware/deebot/
    hw_dir = base
    for candidate in (base, base / "deebot"):
        if any(p.stem != "__init__" for p in candidate.glob("*.py")):
            hw_dir = candidate
            break
    known = sorted(p.stem for p in hw_dir.glob("*.py") if not p.stem.startswith("_"))
    log.info("Hardware-Ordner: %s", hw_dir)
    log.info("Bekannte Hardware-IDs (%d): %s", len(known), " ".join(known))

    for alias in aliases:
        new, _, template = alias.partition("=")
        new, template = new.strip(), template.strip()
        if not new or not template:
            continue
        src, dst = hw_dir / f"{template}.py", hw_dir / f"{new}.py"
        marker = hw_dir / f".alias_{new}"
        if dst.exists() and not marker.exists():
            log.info("Hardware-ID %s kennt deebot-client selbst, Zuordnung übersprungen.", new)
            continue
        if not src.exists():
            log.error("Vorlage %s für %s nicht gefunden.", template, new)
            continue
        shutil.copyfile(src, dst)
        marker.write_text(template)
        log.info("Hardware-Zuordnung: %s nutzt die Definition von %s.", new, template)


def _find_attr(name: str, modules: tuple[str, ...]) -> Any:
    import importlib

    for mod_name in modules:
        with contextlib.suppress(Exception):
            mod = importlib.import_module(mod_name)
            if hasattr(mod, name):
                return getattr(mod, name)
    return None


def _zstd_decompress(data: bytes) -> bytes:
    try:
        from compression import zstd  # Python 3.14+

        return zstd.decompress(data)
    except ImportError:
        import zstandard

        return zstandard.ZstdDecompressor().decompressobj().decompress(data)


_ZSTD_DUMPS = 0


def install_zstd_support() -> None:
    """Hängt zstd-Unterstützung vor alle Entpack-Funktionen von deebot-client.

    Neue Modelle (z. B. T90S) schicken MapInfo_V2 zstd-komprimiert ("KLUv/" in base64),
    deebot-client erwartet bisher nur LZMA.
    """
    import base64
    import importlib
    import sys

    module_names = [
        "deebot_client.util",
        "deebot_client.rs.util",
        "deebot_client.rs",
        "deebot_client.map",
        "deebot_client.commands.json.map",
        "deebot_client.messages.json.map",
    ]
    for name in module_names:
        with contextlib.suppress(Exception):
            importlib.import_module(name)

    originals: dict[int, Any] = {}

    def make_wrapper(orig: Any, label: str) -> Any:
        def wrapper(value: Any, *args: Any, **kwargs: Any) -> Any:
            global _ZSTD_DUMPS
            raw = value.encode() if isinstance(value, str) else value
            if isinstance(raw, (bytes, bytearray)) and raw[:5] == b"KLUv/":
                out = _zstd_decompress(base64.b64decode(raw))
                if _ZSTD_DUMPS < 3:
                    _ZSTD_DUMPS += 1
                    with contextlib.suppress(Exception):
                        SHARE_DIR.mkdir(parents=True, exist_ok=True)
                        (SHARE_DIR / f"mapinfo_{_ZSTD_DUMPS}.bin").write_bytes(out)
                    log.info(
                        "zstd entpackt über %s: %d Bytes, Anfang: %r",
                        label, len(out), out[:300],
                    )
                return out
            return orig(value, *args, **kwargs)

        wrapper.__wrapped__ = orig  # type: ignore[attr-defined]
        return wrapper

    patched = []
    for mod_name, mod in list(sys.modules.items()):
        if not mod_name.startswith("deebot_client") or mod is None:
            continue
        for attr in dir(mod):
            if "decompress" not in attr.lower():
                continue
            func = getattr(mod, attr, None)
            if not callable(func) or inspect.isclass(func) or getattr(func, "__wrapped__", None):
                continue
            key = id(func)
            if key not in originals:
                originals[key] = make_wrapper(func, f"{mod_name}.{attr}")
            with contextlib.suppress(Exception):
                setattr(mod, attr, originals[key])
                patched.append(f"{mod_name}.{attr}")
    log.info("zstd-Unterstützung eingehängt in: %s", ", ".join(patched) or "nichts gefunden")


# Raum-Mittelpunkte in mm (Roboter-Koordinaten), id -> (x, y)
ROOM_CENTERS: dict[int, tuple[float, float]] = {}


def install_room_center_capture() -> None:
    """Merkt sich die Raum-Mittelpunkte aus getMapSet(_V2) (deebot-client verwirft sie)."""
    patched = []
    for name in ("GetMapSetV2", "GetMapSet"):
        start = _find_attr(name, ("deebot_client.commands.json.map",))
        if not inspect.isclass(start):
            continue
        for cls in start.__mro__:
            descriptor = cls.__dict__.get("_handle_rooms_subsets")
            if not isinstance(descriptor, classmethod) or getattr(cls, "_bridge_rooms_patched", False):
                continue
            orig = descriptor.__func__

            def patched_fn(klass: Any, event_bus: Any, data: Any, subsets: Any, map_id: Any, _orig: Any = orig) -> Any:
                with contextlib.suppress(Exception):
                    app_map.store_map_set(map_id, "ar", list(subsets or []))
                with contextlib.suppress(Exception):
                    ROOM_CENTERS.clear()
                    for subset in subsets or []:
                        if len(subset) >= 10:  # V2-Format: 6./7. Feld = Mittelpunkt
                            ROOM_CENTERS[int(subset[0])] = (float(subset[5]), float(subset[6]))
                        elif len(subset) >= 6:  # altes Format: 5./6. Feld
                            ROOM_CENTERS[int(subset[0])] = (float(subset[4]), float(subset[5]))
                return _orig(klass, event_bus, data, subsets, map_id)

            cls._handle_rooms_subsets = classmethod(patched_fn)
            cls._bridge_rooms_patched = True
            patched.append(f"{cls.__module__}.{cls.__name__}")
    if patched:
        log.info("Raum-Mittelpunkte werden erfasst über: %s", ", ".join(patched))
    else:
        log.info("Raum-Mittelpunkte: Handler nicht gefunden, Raumnamen auf der Karte nicht möglich.")


def add_room_labels(svg: str, rooms: dict[int, str], positions: Any) -> str:
    """Schreibt die Raumnamen an die Raum-Mittelpunkte ins Karten-SVG."""
    import re
    from xml.sax.saxutils import escape

    labels = [(rooms.get(rid, str(rid)), x, y) for rid, (x, y) in ROOM_CENTERS.items() if rid in rooms]
    if not labels or "</svg>" not in svg:
        return svg

    # Umrechnung mm -> SVG: x/50, -y/50; Versatz an der Station geeicht
    dx = dy = 0.0
    charger = next((p for p in positions or [] if "CHARGER" in str(p.get("type", ""))), None)
    match = re.search(r'<use[^>]*href="#c"[^>]*>', svg)
    if charger and match:
        tag = match.group(0)
        sx, sy = re.search(r'\bx="([-\d.]+)"', tag), re.search(r'\by="([-\d.]+)"', tag)
        if sx and sy:
            dx = float(sx.group(1)) - charger["x"] / 50
            dy = float(sy.group(1)) + charger["y"] / 50
            if abs(dx) > 5 or abs(dy) > 5:  # passt nicht zur Annahme -> nicht verschieben
                dx = dy = 0.0

    view = re.search(r'viewBox="([-\d.]+)[ ,]+([-\d.]+)[ ,]+([-\d.]+)[ ,]+([-\d.]+)"', svg)
    width = float(view.group(3)) if view else 200.0
    font = max(min(width / 40, 12.0), 2.5)
    texts = "".join(
        f'<text x="{x / 50 + dx:.2f}" y="{-y / 50 + dy:.2f}">{escape(name)}</text>' for name, x, y in labels
    )
    group = (
        f'<g font-family="Arial, Helvetica, sans-serif" font-size="{font:.2f}" font-weight="bold" '
        f'text-anchor="middle" dominant-baseline="middle" fill="#ffffff" stroke="#000000" '
        f'stroke-opacity="0.65" stroke-width="{font / 5:.2f}" paint-order="stroke" '
        f'style="vector-effect:none">{texts}</g>'
    )
    return svg.replace("</svg>", group + "</svg>", 1)


def to_ecovacs_lzma_b64(raw: bytes) -> str:
    """Verpackt Daten im Ecovacs-LZMA-Format (5 Byte Props + 4 Byte Größe + Stream)."""
    import base64
    import lzma
    import struct

    comp = lzma.compress(raw, format=lzma.FORMAT_ALONE)
    return base64.b64encode(comp[:5] + struct.pack("<I", len(raw)) + comp[13:]).decode()


def install_mapinfo_v2_support() -> None:
    """MapInfo_V2 mit outlineVer "2" (zstd) in das bekannte Format "1" (LZMA) umsetzen."""
    import base64
    import sys

    # Selbsttest: akzeptiert der Decoder von deebot-client unsere LZMA-Verpackung?
    rs_util = sys.modules.get("deebot_client.rs.util")
    decoder = getattr(rs_util, "decompress_base64_data", None) if rs_util else None
    decoder = getattr(decoder, "__wrapped__", decoder)
    if decoder is not None:
        sample = b'[["0","Test"]]' * 200
        try:
            ok = bytes(decoder(to_ecovacs_lzma_b64(sample))) == sample
        except Exception as err:  # noqa: BLE001
            ok = False
            log.warning("Selbsttest LZMA-Verpackung: Fehler %s", err)
        log.info("Selbsttest LZMA-Verpackung: %s", "OK" if ok else "FEHLGESCHLAGEN")

    dumped = {"n": 0}
    patched = []
    for mod_name, mod in list(sys.modules.items()):
        if not mod_name.startswith("deebot_client") or mod is None:
            continue
        cls = getattr(mod, "OnMapInfoV2", None)
        if not inspect.isclass(cls) or getattr(cls, "_bridge_v2_patched", False):
            continue
        descriptor = cls.__dict__.get("_handle_body_data_dict")
        if not isinstance(descriptor, classmethod):
            continue
        orig = descriptor.__func__

        def patched_handler(klass: Any, event_bus: Any, data: dict[str, Any], _orig: Any = orig) -> Any:
            info = data.get("info")
            if isinstance(info, str) and info:
                try:
                    app_map.store_map_info(data.get("mid"), app_map.decode_blob(info))
                except Exception:  # noqa: BLE001
                    log.debug("MapInfo_V2 für App-Karte nicht lesbar", exc_info=True)
            if data.get("outlineVer") == "2" and isinstance(info, str) and info.startswith("KLUv/"):
                raw = _zstd_decompress(base64.b64decode(info))
                if dumped["n"] < 2:
                    dumped["n"] += 1
                    with contextlib.suppress(Exception):
                        SHARE_DIR.mkdir(parents=True, exist_ok=True)
                        (SHARE_DIR / f"mapinfo_v2_{dumped['n']}.bin").write_bytes(raw)
                    log.info("MapInfo_V2 (v2) entpackt: %d Bytes, Anfang: %r", len(raw), raw[:400])
                data = {**data, "outlineVer": "1", "info": to_ecovacs_lzma_b64(raw)}
            return _orig(klass, event_bus, data)

        cls._handle_body_data_dict = classmethod(patched_handler)
        cls._bridge_v2_patched = True
        patched.append(f"{mod_name}.OnMapInfoV2")
    log.info("MapInfo_V2-Unterstützung (outlineVer 2) eingehängt in: %s", ", ".join(patched) or "nichts gefunden")


def install_mapset_capture() -> None:
    """Fängt onMapSet_V2 ab (Teppiche ct, Sperrbereiche vw/mw, …), auch Typen, die deebot-client verwirft."""
    import sys

    patched = []
    for mod_name, mod in list(sys.modules.items()):
        if not mod_name.startswith("deebot_client") or mod is None:
            continue
        cls = getattr(mod, "OnMapSetV2", None)
        if not inspect.isclass(cls) or getattr(cls, "_bridge_set_patched", False):
            continue
        descriptor = cls.__dict__.get("_handle_body_data_dict")
        if not isinstance(descriptor, classmethod):
            continue
        orig = descriptor.__func__

        def patched_set(klass: Any, event_bus: Any, data: dict[str, Any], _orig: Any = orig) -> Any:
            with contextlib.suppress(Exception):
                app_map.handle_mapset_message(data)
            return _orig(klass, event_bus, data)

        cls._handle_body_data_dict = classmethod(patched_set)
        cls._bridge_set_patched = True
        patched.append(f"{mod_name}.OnMapSetV2")
    log.info("Kartendaten (Teppiche/Sperrbereiche) werden erfasst über: %s", ", ".join(patched) or "nichts gefunden")


# --------------------------------------------------------------------------- Übersetzungen

VACUUM_STATES = {
    "IDLE": "idle",
    "CLEANING": "cleaning",
    "RETURNING": "returning",
    "DOCKED": "docked",
    "ERROR": "error",
    "PAUSED": "paused",
}
FAN_LABELS = {"QUIET": "Leise", "NORMAL": "Normal", "MAX": "Max", "MAX_PLUS": "Max+"}
WORK_LABELS = {
    "VACUUM_AND_MOP": "Saugen + Wischen",
    "VACUUM": "Nur Saugen",
    "MOP": "Nur Wischen",
    "MOP_AFTER_VACUUM": "Erst saugen, dann wischen",
}
FREQ_LABELS = {"AUTO": "Auto", "SMART": "Smart"}
STATION_LABELS = {
    "IDLE": "Bereit",
    "EMPTYING_DUSTBIN": "Absaugen",
    "WASHING_MOP": "Mopp waschen",
    "DRYING_MOP": "Mopp trocknen",
}
STATION_ACTIONS = {
    "EMPTY_DUSTBIN": ("Staubbehälter absaugen", "mdi:delete-empty"),
    "WASH_MOP": ("Mopp waschen", "mdi:water-sync"),
    "DRY_MOP": ("Mopp trocknen", "mdi:fan"),
}
LIFESPANS = {
    "BRUSH": ("Hauptbürste", "mdi:broom"),
    "SIDE_BRUSH": ("Seitenbürste", "mdi:broom"),
    "FILTER": ("Filter", "mdi:air-filter"),
    "ROUND_MOP": ("Mopp-Walze", "mdi:water"),
    "DUST_BAG": ("Staubbeutel", "mdi:delete"),
    "CLEANING_SOLUTION": ("Reinigungsmittel", "mdi:bottle-tonic-outline"),
    "HEAVY_DUTY_CLEANING_SOLUTION": ("Reinigungsmittel Intensiv", "mdi:bottle-tonic-plus-outline"),
    "UNIT_CARE": ("Pflege-Einheit", "mdi:wrench-cog"),
    "DUST_BUCKET": ("Staubbehälter", "mdi:delete-variant"),
    "DUST_CONTAINER_FILTER": ("Behälterfilter", "mdi:air-filter"),
    "STRAINER": ("Sieb", "mdi:filter-outline"),
    "MOP_WASHING_TRAY": ("Mopp-Waschschale", "mdi:tray"),
}
SWITCHES = {
    # key: (Fähigkeitspfad, Name, Icon, Ereignis)
    "continuous": ("clean.continuous", "Unterbrochene Reinigung fortsetzen", "mdi:refresh-auto", "ContinuousCleaningEvent"),
    "child_lock": ("settings.child_lock", "Kindersicherung", "mdi:lock", "ChildLockEvent"),
    "true_detect": ("settings.true_detect", "TrueDetect Hinderniserkennung", "mdi:radar", "TrueDetectEvent"),
    "voice_assistant": ("settings.voice_assistant", "Sprachassistent YIKO", "mdi:microphone", "VoiceAssistantStateEvent"),
    "sweep_mode": ("settings.sweep_mode", "Sweep-Modus", "mdi:broom", "SweepModeEvent"),
}


def enum_name(value: Any) -> str:
    return value.name if isinstance(value, enum.Enum) else str(value)


def cap_path(caps: Any, path: str) -> Any:
    obj = caps
    for part in path.split("."):
        obj = getattr(obj, part, None)
        if obj is None:
            return None
    return obj


def call_by_hints(fn: Any, hints: dict[str, Any]) -> Any:
    """Ruft fn auf und ordnet Werte über Teilstrings der Parameternamen zu."""
    try:
        params = [
            p for p in inspect.signature(fn).parameters.values()
            if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) and p.name != "self"
        ]
    except (TypeError, ValueError):
        params = []
    kwargs: dict[str, Any] = {}
    used: set[str] = set()
    for param in params:
        for hint, value in hints.items():
            if hint not in used and hint in param.name.lower():
                kwargs[param.name] = value
                used.add(hint)
                break
    if kwargs:
        return fn(**kwargs)
    return fn(*hints.values())


def payload_str(value: Any) -> str:
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "ON" if value else "OFF"
    if isinstance(value, float):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return str(value)


# --------------------------------------------------------------------------- MQTT nach HA


class HaMqtt:
    def __init__(self, client: aiomqtt.Client) -> None:
        self.client = client
        self.bridge_device = {
            "identifiers": [PREFIX],
            "name": "Deebot Bridge",
            "manufacturer": "Eigenbau",
            "model": "deebot-client + login2",
        }

    async def publish(self, topic: str, payload: Any, retain: bool = False) -> None:
        if not isinstance(payload, (str, bytes)):
            payload = json.dumps(payload, default=str, ensure_ascii=False)
        await self.client.publish(topic, payload, qos=1, retain=retain)

    async def status(self, text: str) -> None:
        log.info("Status: %s", text)
        await self.publish(f"{PREFIX}/status", text[:250], retain=True)

    async def announce_bridge(self) -> None:
        avail = [{"topic": f"{PREFIX}/availability"}]
        await self.publish(
            f"{DISCOVERY}/sensor/{PREFIX}/status/config",
            {
                "name": "Status",
                "unique_id": f"{PREFIX}_status",
                "state_topic": f"{PREFIX}/status",
                "icon": "mdi:robot-vacuum",
                "availability": avail,
                "device": self.bridge_device,
            },
            retain=True,
        )
        await self.publish(
            f"{DISCOVERY}/text/{PREFIX}/verification_code/config",
            {
                "name": "Bestätigungscode",
                "unique_id": f"{PREFIX}_verification_code",
                "command_topic": f"{PREFIX}/verification_code/set",
                "mode": "text",
                "min": 0,
                "max": 12,
                "icon": "mdi:email-lock",
                "availability": avail,
                "device": self.bridge_device,
            },
            retain=True,
        )


# --------------------------------------------------------------------------- Roboter


class Robot:
    def __init__(self, device: Device, ha: HaMqtt, display_name: str) -> None:
        self.device = device
        self.ha = ha
        self.caps = getattr(device, "capabilities", None)
        info = device.device_info
        self.did = device_field(info, "did") or uuid.uuid4().hex[:8]
        self.name = display_name or device_field(info, "nick", "deviceName", "name") or "Deebot"
        self.model = device_field(info, "deviceName", "model")
        self.hw_class = device_field(info, "class")
        self.base = f"{PREFIX}/{self.did}"
        self.dev = {
            "identifiers": [f"{PREFIX}_{self.did}"],
            "name": self.name,
            "manufacturer": "Ecovacs",
            "model": self.model or "Deebot",
            "via_device": PREFIX,
        }
        self.avail = [{"topic": f"{PREFIX}/availability"}, {"topic": f"{self.base}/available"}]
        self.handlers: dict[str, Any] = {}
        self.vac_state = "idle"
        self.fan_label: str | None = None
        self.auto_empty: dict[str, Any] = {"enabled": None, "frequency": None}
        self.clean_count = 1
        self.rooms: dict[int, str] = {}
        self.selected: set[int] = set()
        self.map_attrs: dict[str, Any] = {}
        self._map_lock = asyncio.Lock()
        self._map_timer: asyncio.TimerHandle | None = None
        self._tasks: list[asyncio.Task[Any]] = []
        self.raw = raw_device_dict(info)
        self.live: LiveController | None = None
        self._live_task: asyncio.Task[Any] | None = None

    # ---------------------------------------------------------------- Grundlagen

    def topic(self, key: str) -> str:
        return f"{self.base}/{key}"

    async def announce(self, component: str, key: str, name: str | None, **extra: Any) -> None:
        cfg: dict[str, Any] = {
            "name": name,
            "unique_id": f"{PREFIX}_{self.did}_{key}",
            "device": self.dev,
            "availability": self.avail,
            "availability_mode": "all",
        }
        cfg.update({k: v for k, v in extra.items() if v is not None})
        await self.ha.publish(f"{DISCOVERY}/{component}/{PREFIX}_{self.did}/{key}/config", cfg, retain=True)

    async def remove(self, component: str, key: str) -> None:
        await self.ha.publish(f"{DISCOVERY}/{component}/{PREFIX}_{self.did}/{key}/config", "", retain=True)

    async def value(self, key: str, value: Any, attrs: dict[str, Any] | None = None) -> None:
        await self.ha.publish(self.topic(f"state/{key}"), payload_str(value), retain=True)
        if attrs is not None:
            await self.ha.publish(self.topic(f"attr/{key}"), attrs, retain=True)

    def st(self, key: str) -> str:
        return self.topic(f"state/{key}")

    def cmd(self, key: str, handler: Any) -> str:
        self.handlers[key] = handler
        return self.topic(f"cmd/{key}")

    async def execute(self, command: Any, label: str) -> None:
        try:
            await self.device.execute_command(command)
            log.info("Befehl %s ausgeführt: %r", label, command)
        except Exception as err:  # noqa: BLE001
            log.warning("Befehl %s fehlgeschlagen: %s", label, err)

    async def handle(self, key: str, payload: str) -> None:
        handler = self.handlers.get(key)
        if handler is None:
            log.warning("Unbekannter Befehl %s", key)
            return
        try:
            await handler(payload)
        except Exception:  # noqa: BLE001
            log.exception("Fehler bei Befehl %s (%s)", key, payload)

    def request_refresh(self, event_cls: Any) -> None:
        if event_cls is None:
            return
        with contextlib.suppress(Exception):
            self.device.events.request_refresh(event_cls)

    # ---------------------------------------------------------------- Start

    async def start(self) -> None:
        log.info("Gerät: %s | Modell: %s | Hardware-ID: %s | did: %s", self.name, self.model, self.hw_class, self.did)
        SHARE_DIR.mkdir(parents=True, exist_ok=True)
        (SHARE_DIR / f"{self.did}_capabilities.txt").write_text(repr(self.caps))

        await self.ha.publish(self.topic("available"), "online", retain=True)
        await self.announce_all()

        events = collect_capability_events(self.caps)
        for cls in events:
            try:
                self.device.events.subscribe(cls, self._on_event)
            except Exception as err:  # noqa: BLE001
                log.warning("Abo für %s fehlgeschlagen: %s", cls.__name__, err)
        log.info("%d Ereignistypen abonniert.", len(events))

        self._tasks.append(asyncio.create_task(self._map_loop()))
        app_map.LISTENERS.append(lambda: self._schedule_map(2))
        asyncio.get_running_loop().call_later(20, lambda: asyncio.ensure_future(self.publish_map()))
        asyncio.get_running_loop().call_later(30, lambda: asyncio.ensure_future(self.request_map_extras()))

    async def announce_all(self) -> None:  # noqa: C901, PLR0915
        caps = self.caps

        # ---- Saugroboter
        fan_types = list(getattr(getattr(caps, "fan_speed", None), "types", []) or [])
        fan_labels = [FAN_LABELS.get(t.name, t.name) for t in fan_types]
        await self.announce(
            "vacuum", "vacuum", None,
            state_topic=self.st("vacuum"),
            command_topic=self.cmd("vacuum", self._cmd_vacuum),
            set_fan_speed_topic=self.cmd("fan_speed", self._cmd_fan_speed) if fan_types else None,
            fan_speed_list=fan_labels or None,
            send_command_topic=self.cmd("send_command", self._cmd_send_command),
            supported_features=["start", "stop", "pause", "return_home", "locate", "send_command"]
            + (["fan_speed"] if fan_types else []),
        )
        if fan_types:
            await self.announce(
                "select", "fan_speed_select", "Saugstärke", icon="mdi:fan",
                state_topic=self.st("fan_speed"), command_topic=self.cmd("fan_speed_select", self._cmd_fan_speed),
                options=fan_labels,
            )

        # ---- Karte
        await self.announce(
            "image", "map", "Karte",
            image_topic=self.topic("map"), content_type="image/svg+xml",
            json_attributes_topic=self.topic("attr/map"),
        )
        await self.announce("button", "map_refresh", "Karte aktualisieren", icon="mdi:map-search",
                            command_topic=self.cmd("map_refresh", self._cmd_map_refresh))
        if cap_path(caps, "map.relocation"):
            await self.announce("button", "relocate", "Neu lokalisieren", icon="mdi:map-marker-question",
                                entity_category="config", command_topic=self.cmd("relocate", self._cmd_relocate))
        await self.announce("button", "refresh_all", "Alle Daten aktualisieren", icon="mdi:refresh",
                            entity_category="diagnostic", command_topic=self.cmd("refresh_all", self._cmd_refresh_all))

        # ---- Räume (Sammelfunktionen, Einzelräume folgen mit RoomsEvent)
        await self.announce("button", "rooms_clean_selected", "Ausgewählte Räume reinigen", icon="mdi:floor-plan",
                            command_topic=self.cmd("rooms_clean_selected", self._cmd_clean_selected))
        await self.announce("button", "rooms_clear", "Raumauswahl leeren", icon="mdi:selection-off",
                            command_topic=self.cmd("rooms_clear", self._cmd_rooms_clear))
        await self.announce("sensor", "rooms_selected", "Ausgewählte Räume", icon="mdi:format-list-checks",
                            state_topic=self.st("rooms_selected"))
        await self._publish_selection()

        # ---- Sensoren
        await self.announce("sensor", "battery", "Akku", device_class="battery", unit_of_measurement="%",
                            state_class="measurement", state_topic=self.st("battery"))
        await self.announce("sensor", "state", "Zustand", icon="mdi:robot-vacuum", state_topic=self.st("state"))
        await self.announce("sensor", "error", "Fehler", icon="mdi:alert-circle-outline",
                            state_topic=self.st("error"), json_attributes_topic=self.topic("attr/error"))
        if cap_path(caps, "station.state"):
            await self.announce("sensor", "station", "Station", icon="mdi:home-import-outline",
                                state_topic=self.st("station"))
        if cap_path(caps, "water.mop_attached"):
            await self.announce("binary_sensor", "mop_attached", "Mopp montiert", icon="mdi:water",
                                state_topic=self.st("mop_attached"))
        if cap_path(caps, "stats.clean"):
            await self.announce("sensor", "last_area", "Letzte Reinigung Fläche", device_class="area",
                                unit_of_measurement="m²", icon="mdi:texture-box", state_topic=self.st("last_area"))
            await self.announce("sensor", "last_time", "Letzte Reinigung Dauer", device_class="duration",
                                unit_of_measurement="min", state_topic=self.st("last_time"))
        if cap_path(caps, "stats.total"):
            await self.announce("sensor", "total_area", "Gesamtfläche", device_class="area", unit_of_measurement="m²",
                                state_class="total_increasing", icon="mdi:texture-box", state_topic=self.st("total_area"))
            await self.announce("sensor", "total_time", "Gesamtdauer", device_class="duration", unit_of_measurement="h",
                                state_class="total_increasing", state_topic=self.st("total_time"))
            await self.announce("sensor", "total_count", "Reinigungen gesamt", icon="mdi:counter",
                                state_class="total_increasing", state_topic=self.st("total_count"))
        if cap_path(caps, "clean.log"):
            await self.announce("sensor", "last_clean", "Letzte Reinigung", device_class="timestamp",
                                state_topic=self.st("last_clean"), json_attributes_topic=self.topic("attr/last_clean"))
        if cap_path(caps, "network"):
            await self.announce("sensor", "wifi_rssi", "WLAN-Signal", device_class="signal_strength",
                                unit_of_measurement="dBm", state_class="measurement", entity_category="diagnostic",
                                state_topic=self.st("wifi_rssi"))
            await self.announce("sensor", "wifi_ip", "IP-Adresse", icon="mdi:ip-network", entity_category="diagnostic",
                                state_topic=self.st("wifi_ip"))
            await self.announce("sensor", "wifi_ssid", "WLAN", icon="mdi:wifi", entity_category="diagnostic",
                                state_topic=self.st("wifi_ssid"))
        if cap_path(caps, "settings.ota"):
            await self.announce("sensor", "firmware", "Firmware", icon="mdi:chip", entity_category="diagnostic",
                                state_topic=self.st("firmware"), json_attributes_topic=self.topic("attr/firmware"))
        await self.announce("sensor", "last_event", "Letztes Ereignis", icon="mdi:message-text-clock",
                            entity_category="diagnostic", state_topic=self.st("last_event"),
                            json_attributes_topic=self.topic("attr/last_event"))

        # ---- Reinigungseinstellungen
        if work := cap_path(caps, "clean.work_mode"):
            await self.announce("select", "work_mode", "Reinigungsmodus", icon="mdi:broom",
                                state_topic=self.st("work_mode"), command_topic=self.cmd("work_mode", self._cmd_work_mode),
                                options=[WORK_LABELS.get(t.name, t.name) for t in work.types])
        if cap_path(caps, "water.amount"):
            amount = cap_path(caps, "water.amount")
            await self.announce("number", "water_amount", "Wassermenge", icon="mdi:water-percent", mode="slider",
                                min=getattr(amount, "min", 0), max=getattr(amount, "max", 50), step=1,
                                state_topic=self.st("water_amount"),
                                command_topic=self.cmd("water_amount", self._cmd_water_amount))
        if cap_path(caps, "clean.count"):
            await self.announce("number", "clean_count", "Reinigungsdurchgänge", icon="mdi:repeat", mode="box",
                                min=1, max=4, step=1, state_topic=self.st("clean_count"),
                                command_topic=self.cmd("clean_count", self._cmd_clean_count))

        # ---- Station
        if auto := cap_path(caps, "station.auto_empty"):
            await self.announce("switch", "auto_empty", "Automatisches Absaugen", icon="mdi:delete-restore",
                                entity_category="config", state_topic=self.st("auto_empty"),
                                command_topic=self.cmd("auto_empty", self._cmd_auto_empty))
            await self.announce("select", "auto_empty_freq", "Absaug-Häufigkeit", icon="mdi:delete-clock",
                                entity_category="config", state_topic=self.st("auto_empty_freq"),
                                command_topic=self.cmd("auto_empty_freq", self._cmd_auto_empty_freq),
                                options=[FREQ_LABELS.get(t.name, t.name) for t in auto.types])
        if action := cap_path(caps, "station.action"):
            for member in action.types:
                label, icon = STATION_ACTIONS.get(member.name, (member.name, "mdi:home"))
                key = f"station_{member.name.lower()}"
                await self.announce("button", key, label, icon=icon,
                                    command_topic=self.cmd(key, self._make_station_action(member)))
        if cap_path(caps, "settings.mop_auto_wash_frequency"):
            freq = cap_path(caps, "settings.mop_auto_wash_frequency")
            await self.announce("number", "mop_wash_freq", "Mopp-Waschintervall", icon="mdi:timer-sync",
                                unit_of_measurement="min", mode="box", entity_category="config",
                                min=getattr(freq, "min", 0), max=getattr(freq, "max", 60), step=1,
                                state_topic=self.st("mop_wash_freq"),
                                command_topic=self.cmd("mop_wash_freq", self._cmd_mop_wash_freq))

        # ---- Geräteeinstellungen
        for key, (path, label, icon, _event) in SWITCHES.items():
            if cap_path(caps, path):
                await self.announce("switch", key, label, icon=icon, entity_category="config",
                                    state_topic=self.st(key), command_topic=self.cmd(key, self._make_switch(path)))
        if cap_path(caps, "settings.volume"):
            await self.announce("number", "volume", "Lautstärke", icon="mdi:volume-high", mode="slider",
                                entity_category="config", min=0, max=10, step=1, state_topic=self.st("volume"),
                                command_topic=self.cmd("volume", self._cmd_volume))
        if cap_path(caps, "settings.ota"):
            await self.announce("switch", "ota_auto", "Automatische Firmware-Updates", icon="mdi:update",
                                entity_category="config", state_topic=self.st("ota_auto"),
                                command_topic=self.cmd("ota_auto", self._make_switch("settings.ota")))

        # ---- Wartung
        if life := cap_path(caps, "life_span"):
            for member in life.types:
                label, icon = LIFESPANS.get(member.name, (member.name.title(), "mdi:wrench"))
                key = f"life_{member.name.lower()}"
                await self.announce("sensor", key, label, icon=icon, unit_of_measurement="%",
                                    state_class="measurement", state_topic=self.st(key),
                                    json_attributes_topic=self.topic(f"attr/{key}"))
                if getattr(life, "reset", None):
                    await self.announce("button", f"reset_{key}", f"{label} zurücksetzen", icon="mdi:restore",
                                        entity_category="config",
                                        command_topic=self.cmd(f"reset_{key}", self._make_reset(member)))

        # ---- Live-Video
        if self.live is not None:
            await self.announce("sensor", "live_status", "Live-Video Status", icon="mdi:video-wireless",
                                state_topic=self.st("live_status"), json_attributes_topic=self.topic("attr/live_status"))
            if self.live.available:
                if SECURITY["mqtt_camera"]:
                    await self.announce("camera", "live", "Live-Video", topic=self.topic("camera"))
                else:
                    await self.remove("camera", "live")
                    await self.ha.publish(self.topic("camera"), "", retain=True)
                await self.announce("button", "live_start", "Live-Video starten", icon="mdi:video",
                                    command_topic=self.cmd("live_start", self._cmd_live_start))
                await self.announce("button", "live_stop", "Live-Video stoppen", icon="mdi:video-off",
                                    command_topic=self.cmd("live_stop", self._cmd_live_stop))
                await self.value("live_status", "Aus", {"mqtt_kamera": SECURITY["mqtt_camera"]})
            else:
                await self.value("live_status", "Nicht verfügbar", {"grund": self.live.error})

        # ---- Rohbefehle (Diagnose): nur wenn in den Optionen eingeschaltet
        if not SECURITY["raw_commands"]:
            await self.remove("text", "custom_command")
            await self.remove("sensor", "custom_response")
        elif cap_path(caps, "custom"):
            await self.announce("text", "custom_command", "Rohbefehl", icon="mdi:console", mode="text", max=255,
                                entity_category="diagnostic",
                                command_topic=self.cmd("custom_command", self._cmd_custom))
            await self.announce("sensor", "custom_response", "Rohbefehl Antwort", icon="mdi:console-line",
                                entity_category="diagnostic", state_topic=self.st("custom_response"),
                                json_attributes_topic=self.topic("attr/custom_response"))

    # ---------------------------------------------------------------- Ereignisse

    async def _publish_vacuum(self) -> None:
        payload: dict[str, Any] = {"state": self.vac_state}
        if self.fan_label:
            payload["fan_speed"] = self.fan_label
        await self.ha.publish(self.st("vacuum"), payload, retain=True)

    async def _on_event(self, event: Any) -> None:  # noqa: C901, PLR0912, PLR0915
        name = type(event).__name__
        g = lambda attr, default=None: getattr(event, attr, default)  # noqa: E731

        if name == "MapTraceEvent":
            self._schedule_map()
            return
        if name == "MapChangedEvent":
            self._schedule_map()
            return

        data = to_jsonable(event)
        text = json.dumps(data, ensure_ascii=False, default=str)
        log.info("Ereignis %s: %s", name, text[:300] + ("…" if len(text) > 300 else ""))
        await self.value("last_event", name, data if len(text) <= MAX_PAYLOAD and isinstance(data, dict) else {})

        if name == "BatteryEvent":
            await self.value("battery", g("value"))
        elif name == "StateEvent":
            state = enum_name(g("state"))
            self.vac_state = VACUUM_STATES.get(state, "idle")
            await self._publish_vacuum()
            labels = {"idle": "Bereit", "cleaning": "Reinigt", "returning": "Fährt zur Station",
                      "docked": "In der Station", "error": "Fehler", "paused": "Pausiert"}
            await self.value("state", labels.get(self.vac_state, state))
        elif name == "FanSpeedEvent":
            speed = enum_name(g("speed"))
            self.fan_label = FAN_LABELS.get(speed, speed)
            await self._publish_vacuum()
            await self.value("fan_speed", self.fan_label)
        elif name == "StationEvent":
            state = enum_name(g("state"))
            await self.value("station", STATION_LABELS.get(state, state.replace("_", " ").title()))
        elif name == "ErrorEvent":
            await self.value("error", g("code"), {"beschreibung": g("description")})
        elif name == "NetworkInfoEvent":
            await self.value("wifi_rssi", g("rssi"))
            await self.value("wifi_ip", g("ip"))
            await self.value("wifi_ssid", g("ssid"))
        elif name == "MopAttachedEvent":
            await self.value("mop_attached", bool(g("value")))
        elif name == "WorkModeEvent":
            mode = enum_name(g("mode"))
            await self.value("work_mode", WORK_LABELS.get(mode, mode))
        elif name == "WaterCustomAmountEvent":
            await self.value("water_amount", g("value"))
        elif name == "CleanCountEvent":
            self.clean_count = int(g("count") or 1)
            await self.value("clean_count", self.clean_count)
        elif name == "MopAutoWashFrequencyEvent":
            await self.value("mop_wash_freq", g("value"))
        elif name == "VolumeEvent":
            await self.value("volume", g("volume"))
        elif name == "AutoEmptyEvent":
            self.auto_empty = {"enabled": g("enabled"), "frequency": g("frequency")}
            await self.value("auto_empty", bool(g("enabled")))
            freq = enum_name(g("frequency")) if g("frequency") is not None else None
            await self.value("auto_empty_freq", FREQ_LABELS.get(freq, freq) if freq else None)
        elif name == "OtaEvent":
            await self.value("ota_auto", bool(g("auto_enabled")))
            await self.value("firmware", g("version"),
                             {"status": g("status"), "fortschritt": g("progress"), "auto_update": g("auto_enabled")})
        elif name == "StatsEvent":
            await self.value("last_area", g("area"))
            seconds = g("time")
            await self.value("last_time", round(seconds / 60) if isinstance(seconds, (int, float)) else None)
        elif name == "TotalStatsEvent":
            await self.value("total_area", g("area"))
            seconds = g("time")
            await self.value("total_time", round(seconds / 3600, 1) if isinstance(seconds, (int, float)) else None)
            await self.value("total_count", g("cleanings"))
        elif name == "LifeSpanEvent":
            key = f"life_{enum_name(g('type')).lower()}"
            await self.value(key, g("percent"), {"restlaufzeit": g("remaining")})
        elif name == "CleanLogEvent":
            logs = list(g("logs") or [])
            if logs:
                entry = to_jsonable(logs[0])
                ts = entry.get("timestamp") if isinstance(entry, dict) else None
                stamp = None
                if isinstance(ts, (int, float)):
                    stamp = datetime.fromtimestamp(ts, tz=datetime.now().astimezone().tzinfo).isoformat()
                await self.value("last_clean", stamp, entry if isinstance(entry, dict) else {})
        elif name == "RoomsEvent":
            await self._update_rooms(g("rooms") or [])
        elif name == "PositionsEvent":
            self.map_attrs["positionen"] = to_jsonable(g("positions"))
            await self.ha.publish(self.topic("attr/map"), self.map_attrs, retain=True)
        elif name == "CachedMapInfoEvent":
            active = next((m for m in g("maps") or [] if getattr(m, "using", False)), None)
            if active is not None:
                self.map_attrs["karten_id"] = getattr(active, "id", None)
        elif name == "CustomCommandEvent":
            if SECURITY["raw_commands"]:
                await self.value("custom_response", g("name"), data if isinstance(data, dict) else {})
            self._handle_map_response(g("name"), g("response"))
        elif name == "AvailabilityEvent":
            await self.ha.publish(self.topic("available"), "online" if g("available") else "offline", retain=True)
        else:
            for key, (_path, _label, _icon, event_name) in SWITCHES.items():
                if name == event_name:
                    await self.value(key, bool(g("enabled")))
                    break

    # ---------------------------------------------------------------- Räume

    async def _update_rooms(self, rooms: list[Any]) -> None:
        new = {int(getattr(r, "id")): str(getattr(r, "name", "") or f"Raum {getattr(r, 'id')}") for r in rooms}
        for room_id in set(self.rooms) - set(new):
            await self.remove("button", f"room_{room_id}_clean")
            await self.remove("switch", f"room_{room_id}_select")
            self.selected.discard(room_id)
        for room_id, room_name in new.items():
            await self.announce("button", f"room_{room_id}_clean", f"{room_name} reinigen", icon="mdi:broom",
                                command_topic=self.cmd(f"room_{room_id}_clean", self._make_room_clean(room_id)))
            await self.announce("switch", f"room_{room_id}_select", f"{room_name} auswählen",
                                icon="mdi:checkbox-marked-circle-outline", state_topic=self.st(f"room_{room_id}_select"),
                                command_topic=self.cmd(f"room_{room_id}_select", self._make_room_select(room_id)))
        self.rooms = new
        self._schedule_map(2)
        self.map_attrs["raeume"] = {str(k): v for k, v in new.items()}
        await self.ha.publish(self.topic("attr/map"), self.map_attrs, retain=True)
        await self._publish_selection()

    async def _publish_selection(self) -> None:
        for room_id in self.rooms:
            await self.value(f"room_{room_id}_select", room_id in self.selected)
        names = [self.rooms.get(r, str(r)) for r in sorted(self.selected)]
        await self.value("rooms_selected", ", ".join(names) if names else "keine")

    def _make_room_select(self, room_id: int) -> Any:
        async def handler(payload: str) -> None:
            if payload.upper() == "ON":
                self.selected.add(room_id)
            else:
                self.selected.discard(room_id)
            await self._publish_selection()
        return handler

    def _make_room_clean(self, room_id: int) -> Any:
        async def handler(_payload: str) -> None:
            await self.clean_rooms([room_id])
        return handler

    async def _cmd_clean_selected(self, _payload: str) -> None:
        if not self.selected:
            await self.ha.status("Keine Räume ausgewählt")
            return
        await self.clean_rooms(sorted(self.selected))

    async def _cmd_rooms_clear(self, _payload: str) -> None:
        self.selected.clear()
        await self._publish_selection()

    async def clean_v2(self, args: dict[str, Any], label: str) -> None:
        """Sendet clean_V2 roh (neuere Modelle lehnen clean/V1 mit 20003 ab)."""
        custom = cap_path(self.caps, "custom")
        if custom is None:
            log.warning("clean_V2 nicht möglich: kein Rohbefehl-Kanal.")
            return
        await self.execute(call_by_hints(custom.set, {"name": "clean_V2", "arg": args}), label)
        asyncio.get_running_loop().call_later(
            3, lambda: self.request_refresh(getattr(cap_path(self.caps, "state"), "event", None))
        )

    async def clean_rooms(self, room_ids: list[int]) -> None:
        # T90-Generation: Typ freeClean, Wert "1,<Raum-ID>;" je Raum (spotArea -> 20011).
        # Die Durchgänge gelten über die Einstellung "Reinigungsdurchgänge" (setCleanCount).
        value = "".join(f"1,{rid};" for rid in room_ids)
        await self.clean_v2(
            {"act": "start", "content": {"type": "freeClean", "value": value}},
            f"Räume {','.join(str(r) for r in room_ids)}",
        )

    def resolve_rooms(self, items: Any) -> list[int]:
        if isinstance(items, (str, int)):
            items = [items]
        result = []
        lookup = {v.lower(): k for k, v in self.rooms.items()}
        for item in items or []:
            if isinstance(item, int) or (isinstance(item, str) and item.isdigit()):
                result.append(int(item))
            elif isinstance(item, str) and item.lower() in lookup:
                result.append(lookup[item.lower()])
        return result

    # ---------------------------------------------------------------- Befehle

    async def _cmd_vacuum(self, payload: str) -> None:
        match payload:
            case "start":
                if self.vac_state == "paused":
                    await self.clean_v2({"act": "resume", "content": {"type": ""}}, "Fortsetzen")
                else:
                    await self.clean_v2({"act": "start", "content": {"type": "auto"}}, "Start")
            case "pause":
                await self.clean_v2({"act": "pause", "content": {"type": ""}}, "Pause")
            case "stop":
                await self.clean_v2({"act": "stop", "content": {"type": ""}}, "Stopp")
            case "return_to_base":
                # Erst Reinigung beenden, sonst parkt charge nur (paused) und blockiert den nächsten Start
                if self.vac_state in ("cleaning", "paused"):
                    await self.clean_v2({"act": "stop", "content": {"type": ""}}, "Stopp vor Station")
                    await asyncio.sleep(1.5)
                if charge := cap_path(self.caps, "charge.execute"):
                    await self.execute(charge(), "Zur Station")
            case "locate":
                if sound := cap_path(self.caps, "play_sound.execute"):
                    await self.execute(sound(), "Orten")
            case _:
                log.warning("Unbekannter Saugroboter-Befehl: %s", payload)

    async def _cmd_fan_speed(self, payload: str) -> None:
        fan = cap_path(self.caps, "fan_speed")
        for member in getattr(fan, "types", []) or []:
            if payload in (FAN_LABELS.get(member.name, member.name), member.name, member.name.lower()):
                await self.execute(fan.set(member), f"Saugstärke {payload}")
                return

    async def _cmd_work_mode(self, payload: str) -> None:
        work = cap_path(self.caps, "clean.work_mode")
        for member in getattr(work, "types", []) or []:
            if payload in (WORK_LABELS.get(member.name, member.name), member.name):
                await self.execute(work.set(member), f"Modus {payload}")
                return

    async def _cmd_water_amount(self, payload: str) -> None:
        amount = cap_path(self.caps, "water.amount")
        await self.execute(amount.set(int(float(payload))), f"Wassermenge {payload}")

    async def _cmd_clean_count(self, payload: str) -> None:
        count = cap_path(self.caps, "clean.count")
        self.clean_count = int(float(payload))
        await self.execute(count.set(self.clean_count), f"Durchgänge {payload}")

    async def _cmd_mop_wash_freq(self, payload: str) -> None:
        freq = cap_path(self.caps, "settings.mop_auto_wash_frequency")
        await self.execute(freq.set(int(float(payload))), f"Mopp-Waschintervall {payload}")

    async def _cmd_volume(self, payload: str) -> None:
        volume = cap_path(self.caps, "settings.volume")
        await self.execute(call_by_hints(volume.set, {"vol": int(float(payload))}), f"Lautstärke {payload}")

    async def _cmd_auto_empty(self, payload: str) -> None:
        auto = cap_path(self.caps, "station.auto_empty")
        enabled = payload.upper() == "ON"
        hints: dict[str, Any] = {"enab": enabled}
        if self.auto_empty.get("frequency") is not None:
            hints["freq"] = self.auto_empty["frequency"]
        await self.execute(call_by_hints(auto.set, hints), f"Auto-Absaugen {payload}")

    async def _cmd_auto_empty_freq(self, payload: str) -> None:
        auto = cap_path(self.caps, "station.auto_empty")
        for member in getattr(auto, "types", []) or []:
            if payload in (FREQ_LABELS.get(member.name, member.name), member.name):
                enabled = self.auto_empty.get("enabled")
                hints = {"enab": True if enabled is None else bool(enabled), "freq": member}
                await self.execute(call_by_hints(auto.set, hints), f"Absaug-Häufigkeit {payload}")
                return

    def _make_switch(self, path: str) -> Any:
        async def handler(payload: str) -> None:
            cap = cap_path(self.caps, path)
            await self.execute(cap.set(payload.upper() == "ON"), f"{path} {payload}")
        return handler

    def _make_station_action(self, member: Any) -> Any:
        async def handler(_payload: str) -> None:
            action = cap_path(self.caps, "station.action")
            await self.execute(action.execute(member), f"Station {member.name}")
        return handler

    def _make_reset(self, member: Any) -> Any:
        async def handler(_payload: str) -> None:
            life = cap_path(self.caps, "life_span")
            await self.execute(life.reset(member), f"Reset {member.name}")
            self.request_refresh(getattr(life, "event", None))
        return handler

    async def _cmd_relocate(self, _payload: str) -> None:
        reloc = cap_path(self.caps, "map.relocation")
        await self.execute(reloc.execute(), "Neu lokalisieren")

    async def _cmd_refresh_all(self, _payload: str) -> None:
        for cls in collect_capability_events(self.caps):
            self.request_refresh(cls)
        await self._cmd_map_refresh("")

    def current_mid(self) -> str | None:
        mid = self.map_attrs.get("karten_id") or app_map.LAST_MID["mid"]
        return str(mid) if mid else None

    async def request_map_extras(self) -> None:
        """Teppiche (und fehlende Raum-Umrisse) direkt beim Roboter anfragen."""
        custom = cap_path(self.caps, "custom")
        mid = self.current_mid()
        if custom is None or not mid:
            return
        await self.execute(call_by_hints(custom.set, {"name": "getMapSet_V2", "arg": {"mid": mid, "type": "ct"}}),
                           "Teppiche abfragen")
        if mid not in app_map.MAP_INFO:
            await self.execute(call_by_hints(custom.set, {"name": "getMapInfo_V2", "arg": {"mid": mid, "type": "0"}}),
                               "Raum-Umrisse abfragen")

    def _handle_map_response(self, name: Any, response: Any) -> None:
        if name not in ("getMapSet_V2", "getMapInfo_V2") or not isinstance(response, dict):
            return
        data = (response.get("body") or {}).get("data") or response.get("data") or {}
        if not isinstance(data, dict):
            return
        with contextlib.suppress(Exception):
            if name == "getMapSet_V2":
                app_map.handle_mapset_message(data)
            elif isinstance(data.get("info"), str) and data["info"]:
                app_map.store_map_info(data.get("mid"), app_map.decode_blob(data["info"]))

    async def _cmd_map_refresh(self, _payload: str) -> None:
        log.info("Karte wird aktualisiert …")
        map_obj = getattr(self.device, "map", None)
        try:
            if map_obj is not None:
                map_obj.refresh()
        except Exception as err:  # noqa: BLE001
            log.info("Map.refresh nicht möglich (%s), fordere Daten einzeln an.", err)
        for path in ("map.cached_info", "map.position", "map.trace", "map.rooms"):
            self.request_refresh(getattr(cap_path(self.caps, path), "event", None))
        self._schedule_map(5)
        asyncio.get_running_loop().call_later(6, lambda: asyncio.ensure_future(self.request_map_extras()))
        asyncio.get_running_loop().call_later(15, lambda: asyncio.ensure_future(self.publish_map(force=True)))

    async def _cmd_custom(self, payload: str) -> None:
        """Rohbefehl: JSON {"cmd": "getXyz", "args": {...}} oder 'getXyz {json}'."""
        custom = cap_path(self.caps, "custom")
        payload = payload.strip()
        try:
            if payload.startswith("{"):
                data = json.loads(payload)
                name, args = data.get("cmd") or data.get("command"), data.get("args", {})
            else:
                name, _, rest = payload.partition(" ")
                args = json.loads(rest) if rest.strip() else {}
        except json.JSONDecodeError as err:
            await self.value("custom_response", "JSON-Fehler", {"fehler": str(err)})
            return
        await self.execute(call_by_hints(custom.set, {"name": name, "arg": args}), f"Rohbefehl {name}")

    async def _cmd_send_command(self, payload: str) -> None:
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            data = {"command": payload}
        if isinstance(data, str):
            data = {"command": data}
        command = data.get("command")
        params = data.get("params") or {}
        match command:
            case "clean_rooms":
                rooms = self.resolve_rooms(params.get("rooms"))
                if params.get("cleanings"):
                    self.clean_count = int(params["cleanings"])
                if rooms:
                    await self.clean_rooms(rooms)
            case "clean_selected":
                await self._cmd_clean_selected("")
            case "refresh_map":
                await self._cmd_map_refresh("")
            case "station":
                action = cap_path(self.caps, "station.action")
                wanted = str(params.get("action", "")).upper()
                for member in getattr(action, "types", []) or []:
                    if member.name == wanted:
                        await self.execute(action.execute(member), f"Station {wanted}")
            case "custom" if SECURITY["raw_commands"]:
                await self._cmd_custom(json.dumps({"cmd": params.get("cmd"), "args": params.get("args", {})}))
            case "live_start":
                await self._cmd_live_start("")
            case "live_stop":
                await self._cmd_live_stop("")
            case _:
                log.warning("Unbekannter send_command: %s", data)

    # ---------------------------------------------------------------- Live-Video

    LIVE_LABELS = {
        "requesting_session": "Verbinde …",
        "connecting": "Verbinde …",
        "video_received": "Läuft",
        "streaming": "Läuft",
        "stopped": "Aus",
        "idle": "Aus",
        "auto_stopped": "Automatisch gestoppt",
        "failed": "Fehler",
        "timeout": "Zeitüberschreitung",
    }

    async def _cmd_live_start(self, _payload: str) -> None:
        if self.live is None or not self.live.available:
            return
        if not self.raw:
            await self.value("live_status", "Fehler", {"grund": "Gerätedatensatz fehlt"})
            return
        await self.value("live_status", "Verbinde …")
        try:
            ok = await self.live.start(self.raw)
        except Exception as err:  # noqa: BLE001
            log.exception("Live-Video-Start fehlgeschlagen")
            await self.value("live_status", "Fehler", {"grund": f"{type(err).__name__}: {err}"})
            return
        if not ok:
            reason = self.live.status(self.did)
            await self.value("live_status", "Fehler", {"grund": reason})
            log.warning("Live-Video nicht gestartet: %s", reason)
            return
        if self._live_task is None or self._live_task.done():
            self._live_task = asyncio.create_task(self._live_loop())

    async def _cmd_live_stop(self, _payload: str) -> None:
        if self.live is not None:
            with contextlib.suppress(Exception):
                await self.live.stop(self.raw)
        await self.value("live_status", "Aus")

    async def _live_loop(self) -> None:
        """Leitet neue Bilder an MQTT-Kamera und MJPEG-Server weiter."""
        manager = self.live.manager if self.live else None
        if manager is None:
            return
        last_seq, last_mqtt, last_attr = -1, 0.0, 0.0
        loop = asyncio.get_running_loop()
        while manager.is_streaming(self.did):
            seq = manager.get_image_sequence(self.did)
            now = loop.time()
            if seq != last_seq:
                jpeg = manager.get_latest_image(self.did)
                if jpeg:
                    last_seq = seq
                    await self.live.mjpeg.push(self.did, seq, jpeg)
                    if SECURITY["mqtt_camera"] and now - last_mqtt >= 1.0:  # MQTT-Kamera: 1 Bild/s
                        last_mqtt = now
                        await self.ha.publish(self.topic("camera"), jpeg)
            if now - last_attr >= 5.0:
                last_attr = now
                status = self.live.status(self.did)
                attrs: dict[str, Any] = {"rohstatus": status}
                with contextlib.suppress(Exception):
                    attrs["laufzeit_s"] = manager.get_session_elapsed(self.did)
                with contextlib.suppress(Exception):
                    attrs["auto_stop_in_s"] = manager.get_auto_stop_remaining(self.did)
                await self.value("live_status", self.LIVE_LABELS.get(status, status), attrs)
            await asyncio.sleep(0.1)
        status = self.live.status(self.did)
        await self.value("live_status", self.LIVE_LABELS.get(status, "Aus"), {"rohstatus": status})

    # ---------------------------------------------------------------- Karte

    def _schedule_map(self, delay: float = 3.0) -> None:
        if self._map_timer is not None:
            self._map_timer.cancel()
        self._map_timer = asyncio.get_running_loop().call_later(
            delay, lambda: asyncio.ensure_future(self.publish_map())
        )

    async def _map_loop(self) -> None:
        """Während der Reinigung Position und Fahrspur regelmäßig nachladen."""
        tick = 0
        while True:
            await asyncio.sleep(15)
            if self.vac_state not in ("cleaning", "returning"):
                tick = 0
                continue
            tick += 1
            self.request_refresh(getattr(cap_path(self.caps, "map.position"), "event", None))
            self.request_refresh(getattr(cap_path(self.caps, "map.trace"), "event", None))
            if tick % 4 == 0:
                self.request_refresh(getattr(cap_path(self.caps, "map.cached_info"), "event", None))
            self._schedule_map(4)

    async def publish_map(self, force: bool = False) -> None:
        map_obj = getattr(self.device, "map", None)
        if map_obj is None:
            return
        async with self._map_lock:
            try:
                svg = map_obj.get_svg_map()
                if inspect.isawaitable(svg):
                    svg = await svg
            except Exception:  # noqa: BLE001
                log.exception("Karte konnte nicht erzeugt werden")
                return
            if not svg:
                return
            if isinstance(svg, bytes):
                svg = svg.decode()
            rendered = None
            if MAP_STYLE["style"] == "app":
                try:
                    rendered = app_map.render(svg, self.map_attrs.get("positionen"), self.rooms, self.current_mid())
                except Exception:  # noqa: BLE001
                    log.exception("App-Karte konnte nicht gezeichnet werden, nutze Standardkarte")
            if rendered:
                svg = rendered
            else:
                try:
                    svg = add_room_labels(svg, self.rooms, self.map_attrs.get("positionen"))
                except Exception:  # noqa: BLE001
                    log.exception("Raumnamen konnten nicht eingezeichnet werden")
            data = svg.encode()
            if not force and data == getattr(self, "_last_map", None):
                return
            self._last_map = data
            (SHARE_DIR / f"{self.did}_map.svg").write_bytes(data)
            summary = {**app_map.summary(self.current_mid()), "stil": "App" if rendered else "Standard"}
            if summary != self.map_attrs.get("kartendaten"):
                self.map_attrs["kartendaten"] = summary
                await self.ha.publish(self.topic("attr/map"), self.map_attrs, retain=True)
            await self.ha.publish(self.topic("map"), data, retain=True)
            log.info("Karte veröffentlicht (%d Bytes).", len(data))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        if self._live_task is not None:
            self._live_task.cancel()
        with contextlib.suppress(Exception):
            await self.ha.publish(self.topic("available"), "offline", retain=True)
        with contextlib.suppress(Exception):
            await self.device.teardown()


# --------------------------------------------------------------------------- Ablauf


# --------------------------------------------------------------------------- Live-Video


class HassShim:
    """Minimaler Ersatz für homeassistant.core.HomeAssistant (für live_view.py)."""

    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.loop = asyncio.get_running_loop()

    async def async_add_executor_job(self, target: Any, *args: Any) -> Any:
        return await self.loop.run_in_executor(None, target, *args)

    def async_create_task(self, coro: Any, *_args: Any, **_kwargs: Any) -> asyncio.Task[Any]:
        return asyncio.create_task(coro)

    def async_create_background_task(self, coro: Any, *_args: Any, **_kwargs: Any) -> asyncio.Task[Any]:
        return asyncio.create_task(coro)


def load_live_module() -> tuple[Any, str | None]:
    """Importiert ecovacs_live.live_view mit HA-Platzhalter. Gibt (Modul, Fehler) zurück."""
    import sys
    import types

    if "homeassistant.core" not in sys.modules:
        ha_pkg = types.ModuleType("homeassistant")
        ha_core = types.ModuleType("homeassistant.core")
        ha_core.HomeAssistant = HassShim  # type: ignore[attr-defined]
        ha_pkg.core = ha_core  # type: ignore[attr-defined]
        sys.modules["homeassistant"] = ha_pkg
        sys.modules["homeassistant.core"] = ha_core
    sys.path.insert(0, "/app")
    try:
        import importlib

        return importlib.import_module("ecovacs_live.live_view"), None
    except Exception as err:  # noqa: BLE001
        return None, f"{type(err).__name__}: {err}"


class MjpegServer:
    """Stellt die Live-Bilder als MJPEG-Stream und Einzelbild bereit (Port 8099)."""

    def __init__(self, token: str, port: int = 8099) -> None:
        self.port = port
        self.token = token
        self.frames: dict[str, tuple[int, bytes]] = {}
        self.cond = asyncio.Condition()
        self.default_did: str | None = None
        self._runner: Any = None

    async def push(self, did: str, seq: int, jpeg: bytes) -> None:
        async with self.cond:
            self.frames[did] = (seq, jpeg)
            self.cond.notify_all()

    async def start(self) -> None:
        from aiohttp import web

        app = web.Application()
        # Nur mit Zufallstoken in der Adresse erreichbar
        app.router.add_get("/{token}/stream.mjpg", self._stream)
        app.router.add_get("/{token}/snapshot.jpg", self._snapshot)
        app.router.add_get("/{token}/{did}/stream.mjpg", self._stream)
        app.router.add_get("/{token}/{did}/snapshot.jpg", self._snapshot)
        # Kein Zugriffsprotokoll: die Adresse enthält das geheime Token
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, "0.0.0.0", self.port).start()  # noqa: S104
        log.info("MJPEG-Server läuft auf Port %d. Adressen (nur intern, geheim halten):", self.port)
        log.info("  Stream:    http://%s:%d/%s/stream.mjpg", HOSTNAME, self.port, self.token)
        log.info("  Einzelbild: http://%s:%d/%s/snapshot.jpg", HOSTNAME, self.port, self.token)

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()

    def _did(self, request: Any) -> str | None:
        return request.match_info.get("did") or self.default_did

    def _allowed(self, request: Any) -> bool:
        import hmac

        return hmac.compare_digest(str(request.match_info.get("token", "")), self.token)

    async def _snapshot(self, request: Any) -> Any:
        from aiohttp import web

        if not self._allowed(request):
            return web.Response(status=404)
        frame = self.frames.get(self._did(request) or "")
        if frame is None:
            return web.Response(status=404, text="Noch kein Bild – Live-Video starten")
        return web.Response(body=frame[1], content_type="image/jpeg")

    async def _stream(self, request: Any) -> Any:
        from aiohttp import web

        if not self._allowed(request):
            return web.Response(status=404)
        did = self._did(request) or ""
        response = web.StreamResponse(headers={"Content-Type": "multipart/x-mixed-replace; boundary=frame",
                                               "Cache-Control": "no-cache"})
        await response.prepare(request)
        last = -1
        try:
            while True:
                async with self.cond:
                    await self.cond.wait_for(lambda: self.frames.get(did, (last, b""))[0] != last)
                    last, jpeg = self.frames[did]
                await response.write(
                    b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n"
                )
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        return response


class LiveController:
    """Verwaltet Live-Video-Sitzungen über das ecovacs_live-Modul."""

    def __init__(self, *, session: Any, rest_config: Any, auth: Any, client_id: str, country: str,
                 pin: str, auto_stop: int, mjpeg: MjpegServer) -> None:
        self.session = session
        self.rest_config = rest_config
        self.auth = auth
        self.client_id = client_id
        self.country = country
        self.pin = pin
        self.auto_stop = auto_stop
        self.mjpeg = mjpeg
        self.module, self.error = load_live_module()
        self.hass = HassShim()
        self.manager: Any = None
        self.devices: list[dict[str, Any]] = []
        if not pin:
            self.error = "Keine Live-View-PIN in der Add-on-Konfiguration"
        if self.error:
            log.warning("Live-Video nicht verfügbar: %s", self.error)
        else:
            log.info("Live-Video-Modul geladen.")

    @property
    def available(self) -> bool:
        return self.module is not None and not self.error

    async def start(self, robot: dict[str, Any]) -> bool:
        credentials = await self.auth.authenticate()
        if self.manager is None:
            self.manager = self.module.LiveViewManager(
                self.hass,
                aiohttp_session=self.session,
                rest_config=self.rest_config,
                credentials=credentials,
                login_client_id=self.client_id,
                country=self.country,
                pin=self.pin,
                auto_stop_minutes=self.auto_stop,
            )
        else:
            with contextlib.suppress(Exception):
                self.manager.credentials = credentials
        if robot not in self.devices:
            self.devices.append(robot)
        self.hass.data["ecovacs_live"] = {"bridge": {"devices": self.devices, "manager": self.manager}}
        return bool(await self.manager.start(robot))

    async def stop(self, robot: dict[str, Any]) -> None:
        if self.manager is not None:
            await self.manager.stop(robot, reason="stopped")

    async def stop_all(self) -> None:
        if self.manager is not None:
            with contextlib.suppress(Exception):
                await self.manager.stop_all()

    def status(self, did: str) -> str:
        if self.manager is None:
            return "idle"
        status = getattr(self.manager, "status", {})
        value = status.get(did) if isinstance(status, dict) else None
        streaming = self.manager.is_streaming(did)
        if not streaming and value in (None, "video_received", "streaming", "requesting_session", "connecting"):
            return "stopped"
        return str(value or ("streaming" if streaming else "idle"))


def raw_device_dict(info: Any) -> dict[str, Any]:
    """Unveränderter Ecovacs-Gerätedatensatz (did, class, resource, service, …)."""
    for source in (info, getattr(info, "api", None)):
        if source is None:
            continue
        with contextlib.suppress(Exception):
            data = dict(source)
            if data.get("did") and data.get("class"):
                return data
    return {}


async def get_broker(session: aiohttp.ClientSession) -> dict[str, Any]:
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    async with session.get(
        "http://supervisor/services/mqtt", headers={"Authorization": f"Bearer {token}"}
    ) as resp:
        resp.raise_for_status()
        return (await resp.json())["data"]


async def login(auth: Authenticator, ha: HaMqtt, codes: asyncio.Queue[str]) -> None:
    try:
        await auth.authenticate()
        return
    except DeviceVerificationRequiredError:
        pass
    await auth.request_device_verification_code()
    await ha.status("Bestätigung nötig: Code aus der Ecovacs-E-Mail im Feld „Bestätigungscode“ eintragen")
    while True:
        code = (await codes.get()).strip()
        if not code:
            continue
        try:
            await auth.verify_device(code)
        except InvalidVerificationCodeError:
            await ha.status("Code falsch oder abgelaufen, bitte erneut eintragen")
            continue
        await ha.status("Gerät bestätigt")
        return


async def main() -> None:
    options = load_json(OPTIONS_FILE)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    logging.getLogger("deebot_client").setLevel(logging.DEBUG if options.get("debug") else logging.WARNING)
    if options.get("debug"):
        log.warning("Debug-Log aktiv: Im Log können Zugangstoken stehen.")
    if options.get("map_debug", False):
        # Nur Befehle/Nachrichten, keine Anmeldung -> keine Tokens im Log
        for name in (
            "deebot_client.command",
            "deebot_client.commands",
            "deebot_client.message",
            "deebot_client.messages",
            "deebot_client.device",
            "deebot_client.map",
        ):
            logging.getLogger(name).setLevel(logging.DEBUG)
        log.info("Karten-Diagnose aktiv: Befehle und Antworten werden ausführlich geloggt.")
    if options.get("debug") or options.get("map_debug"):
        def _logs_off() -> None:
            for name in list(logging.root.manager.loggerDict):
                if name.startswith("deebot_client"):
                    logging.getLogger(name).setLevel(logging.WARNING)
            log.warning("Debug-Log und Karten-Diagnose nach %d Minuten automatisch beendet. "
                        "Schalter in der Konfiguration wieder ausschalten.", DEBUG_MINUTES)

        asyncio.get_running_loop().call_later(DEBUG_MINUTES * 60, _logs_off)
        log.info("Ausführliches Log endet automatisch nach %d Minuten.", DEBUG_MINUTES)

    email, password = options.get("email", ""), options.get("password", "")
    country = options.get("country", "DE").upper()
    if not email or not password:
        log.error("E-Mail und Passwort in der Add-on-Konfiguration eintragen.")
        return

    apply_hardware_aliases(options.get("hardware_alias") or [])
    try:
        install_zstd_support()
    except Exception:  # noqa: BLE001
        log.exception("zstd-Unterstützung konnte nicht eingehängt werden")
    try:
        install_mapinfo_v2_support()
    except Exception:  # noqa: BLE001
        log.exception("MapInfo_V2-Unterstützung konnte nicht eingehängt werden")
    MAP_STYLE["style"] = str(options.get("map_style") or "app")
    SECURITY["raw_commands"] = bool(options.get("raw_commands", False))
    SECURITY["mqtt_camera"] = bool(options.get("mqtt_camera", False))
    try:
        install_mapset_capture()
    except Exception:  # noqa: BLE001
        log.exception("Erfassung der Kartendaten fehlgeschlagen")
    try:
        install_room_center_capture()
    except Exception:  # noqa: BLE001
        log.exception("Erfassung der Raum-Mittelpunkte fehlgeschlagen")

    state = load_json(STATE_FILE)
    if "device_id" not in state:
        state["device_id"] = md5(uuid.uuid4().hex)
        save_state(state)
    device_id = state["device_id"]
    if len(str(state.get("mjpeg_token", ""))) < 32:
        import secrets

        state["mjpeg_token"] = secrets.token_urlsafe(32)
        save_state(state)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    async with aiohttp.ClientSession() as session:
        broker = await get_broker(session)
        will = aiomqtt.Will(f"{PREFIX}/availability", "offline", qos=1, retain=True)
        async with aiomqtt.Client(
            hostname=broker["host"],
            port=int(broker["port"]),
            username=broker.get("username"),
            password=broker.get("password"),
            identifier=f"{PREFIX}-{device_id[:8]}",
            will=will,
        ) as client:
            ha = HaMqtt(client)
            await ha.announce_bridge()
            await ha.publish(f"{PREFIX}/availability", "online", retain=True)

            codes: asyncio.Queue[str] = asyncio.Queue()
            robots_by_did: dict[str, Robot] = {}
            await client.subscribe(f"{PREFIX}/verification_code/set", qos=1)
            await client.subscribe(f"{PREFIX}/+/cmd/#", qos=1)

            async def mqtt_reader() -> None:
                async for message in client.messages:
                    topic = str(message.topic)
                    payload = bytes(message.payload).decode(errors="ignore")
                    if topic == f"{PREFIX}/verification_code/set":
                        await codes.put(payload)
                        continue
                    parts = topic.split("/", 3)  # deebot_bridge/<did>/cmd/<key>
                    if len(parts) == 4 and parts[2] == "cmd" and (robot := robots_by_did.get(parts[1])):
                        asyncio.create_task(robot.handle(parts[3], payload))

            reader = asyncio.create_task(mqtt_reader())

            saved = None
            if AccountCredentials is not None and state.get("account_credentials"):
                try:
                    saved = AccountCredentials(**state["account_credentials"])
                except Exception as err:  # noqa: BLE001
                    log.warning("Gespeicherte Anmeldung unbrauchbar (%s), melde neu an.", err)

            rest_config = create_rest_config(session, device_id=device_id, alpha_2_country=country)
            auth = Authenticator(
                rest_config,
                email,
                md5(password),
                password=password,
                account_credentials=saved,
            )

            async def store_credentials(creds: Any) -> None:
                state["account_credentials"] = to_jsonable(creds)
                save_state(state)
                log.info("Anmeldedaten gespeichert.")

            auth.subscribe_account_credentials(store_credentials)

            robots: list[Robot] = []
            mqtt_ecovacs: MqttClient | None = None
            mjpeg = MjpegServer(state["mjpeg_token"])
            live: LiveController | None = None
            try:
                await ha.status("Anmeldung bei Ecovacs …")
                await login(auth, ha, codes)
                await ha.status("Angemeldet, lese Geräte …")

                devices = await ApiClient(auth).get_devices()
                supported = list(getattr(devices, "mqtt", devices if isinstance(devices, list) else []))
                for info in getattr(devices, "not_supported", []) or []:
                    log.warning("Nicht unterstütztes Gerät: %s", to_jsonable(info))
                for info in getattr(devices, "xmpp", []) or []:
                    log.warning("Altes XMPP-Gerät (hier nicht genutzt): %s", to_jsonable(info))
                if not supported:
                    await ha.status("Kein unterstütztes Gerät gefunden, siehe Add-on-Log")
                    await stop.wait()
                    return

                live = LiveController(
                    session=session, rest_config=rest_config, auth=auth, client_id=device_id, country=country,
                    pin=str(options.get("live_view_pin") or ""), auto_stop=int(options.get("live_view_auto_stop", 10)),
                    mjpeg=mjpeg,
                )
                if live.available:
                    try:
                        await mjpeg.start()
                    except Exception:  # noqa: BLE001
                        log.exception("MJPEG-Server konnte nicht gestartet werden")

                mqtt_ecovacs = MqttClient(create_mqtt_config(device_id=device_id, country=country), auth)
                for info in supported:
                    device = Device(info, auth)
                    await device.initialize(mqtt_ecovacs)
                    robot = Robot(device, ha, options.get("robot_name", "Deebot"))
                    robot.live = live
                    mjpeg.default_did = mjpeg.default_did or robot.did
                    robots_by_did[robot.did] = robot
                    await robot.start()
                    robots.append(robot)

                await ha.status(f"Verbunden: {', '.join(r.name for r in robots)}")
                await stop.wait()
            except InvalidAuthenticationError:
                await ha.status("E-Mail oder Passwort falsch")
                log.error("Anmeldung abgelehnt: E-Mail oder Passwort falsch.")
                await stop.wait()
            except Exception as err:
                await ha.status(f"Fehler: {err}")
                log.exception("Unerwarteter Fehler")
                raise
            finally:
                if live is not None:
                    await live.stop_all()
                with contextlib.suppress(Exception):
                    await mjpeg.stop()
                for robot in robots:
                    await robot.stop()
                if mqtt_ecovacs is not None:
                    with contextlib.suppress(Exception):
                        await mqtt_ecovacs.disconnect()
                with contextlib.suppress(Exception):
                    await auth.teardown()
                reader.cancel()
                with contextlib.suppress(Exception):
                    await ha.publish(f"{PREFIX}/availability", "offline", retain=True)


if __name__ == "__main__":
    asyncio.run(main())
