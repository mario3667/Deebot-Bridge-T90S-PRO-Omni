"""App-ähnliche Karte für Ecovacs Deebot (T-Serie mit MapInfo_V2).

Datenquellen (alle direkt vom Roboter, nichts aus der App):
- MapInfo_V2 (entpackt): Abschnitt "1" Raumkanten mit Kantentyp (1 Wand, 2 offen, 3-… Tür),
  Abschnitt "2" Raumgrenzen, Abschnitt "6" tatsächlich befahrene Fläche je Raum
- getMapSet_V2 "ar": Raumliste (Name, Raumtyp, Mittelpunkt, Bodenart)
- getMapSet_V2 "ct": Teppiche (Polygone)
- deebot-client-SVG: Sperrbereiche (vw/mw), Fahrspur, Roboter und Station

Koordinaten: Roboter-mm -> SVG mit x/50, -y/50 (+ Versatz, an der Station geeicht).
"""

from __future__ import annotations

import base64
import json
import logging
import lzma
import re
import struct
from typing import Any, Callable
from xml.sax.saxutils import escape

log = logging.getLogger("deebot_bridge.map")

SCALE = 50.0

# Raumfarben wie in der Ecovacs-App: Blau, Gelb, Türkis, Rosa reihum nach Raum-ID
PALETTE = ["#a2bce7", "#ecd099", "#9bd4da", "#ecc6c9"]
BACKGROUND = "#e2e7f0"
WALL = "#5b6068"
LABEL = "#56627a"

# Gesammelte Rohdaten: mid -> ...
MAP_INFO: dict[str, dict[str, list[tuple[str, list[list[str]]]]]] = {}
MAP_SETS: dict[str, dict[str, list[list[Any]]]] = {}
LAST_MID: dict[str, str | None] = {"mid": None}
LISTENERS: list[Callable[[], None]] = []


def _notify() -> None:
    for cb in list(LISTENERS):
        try:
            cb()
        except Exception:  # noqa: BLE001
            log.debug("Karten-Listener fehlgeschlagen", exc_info=True)


# --------------------------------------------------------------------------- Entpacken


def _zstd(data: bytes) -> bytes:
    try:
        from compression import zstd  # Python 3.14+

        return zstd.decompress(data)
    except ImportError:
        import zstandard

        return zstandard.ZstdDecompressor().decompressobj().decompress(data)


def decode_blob(value: str) -> Any:
    """Ecovacs-Datenblock (zstd oder LZMA, base64) -> JSON."""
    raw = base64.b64decode(value)
    if raw[:4] == b"\x28\xb5\x2f\xfd":
        out = _zstd(raw)
    else:
        # Ecovacs-LZMA: 5 Byte Props + 4 Byte Größe + Stream -> LZMA-alone mit 8-Byte-Größe
        size = struct.unpack("<I", raw[5:9])[0]
        out = lzma.decompress(raw[:5] + struct.pack("<Q", size) + raw[9:], format=lzma.FORMAT_ALONE)
    return json.loads(out.decode())


# --------------------------------------------------------------------------- Speichern


def store_map_info(mid: Any, raw: bytes | str | list[Any]) -> bool:
    """Merkt sich die Abschnitte aus MapInfo_V2 (entpacktes JSON)."""
    try:
        data = json.loads(raw) if isinstance(raw, (bytes, str)) else raw
    except (ValueError, TypeError):
        return False
    if not isinstance(data, list):
        return False
    sections: dict[str, list[tuple[str, list[list[str]]]]] = {}
    for section in data:
        if not isinstance(section, list) or not section or not isinstance(section[0], str):
            continue
        rooms = []
        for entry in section[1:]:
            if not isinstance(entry, str) or ";" not in entry:
                continue
            parts = entry.split(";")
            points = [p.split(",") for p in parts[1:] if p]
            rooms.append((parts[0], points))
        if rooms:
            sections[section[0]] = rooms
    if not sections:
        return False
    key = str(mid or LAST_MID["mid"] or "?")
    MAP_INFO.setdefault(key, {}).update(sections)
    LAST_MID["mid"] = key
    _notify()
    return True


def store_map_set(mid: Any, set_type: str, subsets: Any) -> bool:
    """Merkt sich einen getMapSet_V2-Block (ar, ct, vw, mw …)."""
    try:
        rows = decode_blob(subsets) if isinstance(subsets, str) else subsets
    except Exception:  # noqa: BLE001
        log.debug("MapSet %s nicht lesbar", set_type, exc_info=True)
        return False
    if not isinstance(rows, list):
        return False
    key = str(mid or LAST_MID["mid"] or "?")
    MAP_SETS.setdefault(key, {})[set_type] = rows
    if set_type in ("ar", "ct"):
        LAST_MID["mid"] = key
    log.info("Kartendaten %s für Karte %s: %d Einträge", set_type, key, len(rows))
    _notify()
    return True


def handle_mapset_message(data: dict[str, Any]) -> None:
    """Rohdaten aus onMapSet_V2 / getMapSet_V2-Antwort."""
    if isinstance(data, dict) and data.get("type") and "subsets" in data:
        store_map_set(data.get("mid"), str(data["type"]), data["subsets"])


# --------------------------------------------------------------------------- Hilfen


def _num(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


class Transform:
    def __init__(self, dx: float = 0.0, dy: float = 0.0) -> None:
        self.dx, self.dy = dx, dy

    def pt(self, x: float, y: float) -> tuple[float, float]:
        return x / SCALE + self.dx, -y / SCALE + self.dy

    def points(self, coords: list[tuple[float, float]]) -> str:
        return " ".join(f"{_fmt(a)},{_fmt(b)}" for a, b in (self.pt(x, y) for x, y in coords))


def _polygon(points: list[list[str]]) -> list[tuple[float, float]]:
    out = []
    for p in points:
        if len(p) >= 2 and (x := _num(p[0])) is not None and (y := _num(p[1])) is not None:
            out.append((x, y))
    return out


def _flat_polygon(values: list[Any]) -> list[tuple[float, float]]:
    nums = [_num(v) for v in values]
    nums = [v for v in nums if v is not None]
    return list(zip(nums[0::2], nums[1::2]))


def calibrate(base_svg: str, positions: Any) -> Transform:
    """Versatz zwischen Roboter-Koordinaten und deebot-client-SVG über die Station bestimmen."""
    charger = next((p for p in positions or [] if "CHARGER" in str(p.get("type", ""))), None)
    match = re.search(r'<use[^>]*href="#c"[^>]*>', base_svg or "")
    if charger and match:
        tag = match.group(0)
        sx, sy = re.search(r'\bx="([-\d.]+)"', tag), re.search(r'\by="([-\d.]+)"', tag)
        if sx and sy:
            dx = float(sx.group(1)) - charger["x"] / SCALE
            dy = float(sy.group(1)) + charger["y"] / SCALE
            if abs(dx) <= 5 and abs(dy) <= 5:
                return Transform(dx, dy)
    return Transform()


def _room_colors(ids: list[int]) -> dict[int, str]:
    return {rid: PALETTE[rid % len(PALETTE)] for rid in ids}


def _floor(row: list[Any] | None) -> tuple[str | None, int]:
    """Bodenart aus der Raumliste: "2-0" Holz (Richtung 0), "1" Fliese, sonst unbekannt."""
    if not row or len(row) <= 9:
        return None, 0
    value = str(row[9]).strip()
    kind, _, direction = value.partition("-")
    rot = 90 if direction.strip() == "1" else 0
    if kind == "2":
        return "wood", rot
    if kind == "1":
        return "tile", rot
    return None, 0


DEFS = (
    # Holzdielen (versetzt), Fliesen, Schraffur (nicht befahren), Teppich
    '<pattern id="am-wood" patternUnits="userSpaceOnUse" width="16" height="48">'
    '<line x1="0" y1="0" x2="0" y2="48"/><line x1="8" y1="0" x2="8" y2="48"/>'
    '<line x1="0" y1="0" x2="8" y2="0"/><line x1="8" y1="24" x2="16" y2="24"/></pattern>'
    '<pattern id="am-wood90" href="#am-wood" patternTransform="rotate(90)"/>'
    '<pattern id="am-tile" patternUnits="userSpaceOnUse" width="12" height="12">'
    '<line x1="0" y1="0" x2="12" y2="0"/><line x1="0" y1="0" x2="0" y2="12"/></pattern>'
    '<pattern id="am-hatch" patternUnits="userSpaceOnUse" width="2.4" height="2.4" patternTransform="rotate(45)">'
    '<line x1="0" y1="0" x2="0" y2="2.4"/></pattern>'
    '<pattern id="am-carpet" patternUnits="userSpaceOnUse" width="3" height="3">'
    '<line x1="0.6" y1="1.5" x2="2.4" y2="1.5"/><line x1="1.5" y1="0.6" x2="1.5" y2="2.4"/></pattern>'
)

STYLE = (
    "#am-wood line,#am-tile line{stroke:#34405a;stroke-opacity:.16;stroke-width:.35}"
    "#am-hatch line{stroke:#34405a;stroke-opacity:.28;stroke-width:.6}"
    "#am-carpet line{stroke:#4a5578;stroke-opacity:.55;stroke-width:.45}"
    ".am-wall{fill:none;stroke:" + WALL + ";stroke-width:2;stroke-linecap:round;stroke-linejoin:round}"
    ".am-door{fill:none;stroke:#ffffff;stroke-width:.8;stroke-linecap:round;stroke-opacity:.75}"
    ".am-carpet{fill:#7d88b0;fill-opacity:.18;stroke:#6b769c;stroke-opacity:.35;stroke-width:.4}"
    ".am-label{font-family:Arial,Helvetica,sans-serif;font-weight:bold;fill:" + LABEL + ";"
    "text-anchor:middle;dominant-baseline:middle;stroke:#ffffff;stroke-opacity:.55;paint-order:stroke}"
)


def _extract(base_svg: str) -> dict[str, Any]:
    """Übernimmt aus dem deebot-client-SVG: viewBox, defs, Sperrbereiche, Fahrspur, Symbole, Stil."""
    out: dict[str, Any] = {}
    if m := re.search(r'viewBox="([^"]+)"', base_svg):
        out["viewbox"] = [float(v) for v in re.split(r"[ ,]+", m.group(1).strip())]
    out["defs"] = "".join(re.findall(r"<defs>(.*?)</defs>", base_svg, re.S))
    out["zones"] = "".join(re.findall(r'<g class="w[^"]*">.*?</g>', base_svg, re.S))
    out["trace"] = "".join(re.findall(r'<path[^>]*transform="scale\([^"]*\)"[^>]*/>', base_svg))
    out["uses"] = "".join(re.findall(r"<use [^>]*/>", base_svg))
    out["style"] = "".join(re.findall(r"<style>(.*?)</style>", base_svg, re.S))
    return out


# --------------------------------------------------------------------------- Zeichnen


def render(
    base_svg: str, positions: Any, room_names: dict[int, str] | None = None, mid: str | None = None
) -> str | None:
    """Erzeugt die App-ähnliche Karte. None, wenn die nötigen Daten fehlen."""
    if not mid or str(mid) not in MAP_INFO:
        mid = LAST_MID["mid"]
    info = MAP_INFO.get(str(mid)) if mid else None
    if not info and MAP_INFO:
        mid, info = next(reversed(MAP_INFO.items()))
    if not info or not (info.get("2") or info.get("6")):
        return None
    sets = MAP_SETS.get(str(mid), {})
    room_rows: dict[int, list[Any]] = {}
    for row in sets.get("ar", []):
        if isinstance(row, list) and row and str(row[0]).isdigit():
            room_rows[int(row[0])] = row

    base = _extract(base_svg or "")
    tf = calibrate(base_svg or "", positions)

    bounds = _polys(info.get("2", [])) + _polys(info.get("6", [])) + _polys(info.get("1", []))
    room_ids = sorted({int(r) for r, _ in info.get("2", []) + info.get("6", []) if str(r).isdigit()})
    colors = _room_colors(room_ids)

    xs, ys = [], []
    for poly in bounds:
        for x, y in poly:
            sx, sy = tf.pt(x, y)
            xs.append(sx)
            ys.append(sy)
    if not xs:
        return None
    margin = 8.0
    vx, vy = min(xs) - margin, min(ys) - margin
    vw, vh = max(xs) - min(xs) + 2 * margin, max(ys) - min(ys) + 2 * margin
    # Station und Roboter dürfen nicht abgeschnitten werden
    for ux, uy in re.findall(r'<use [^>]*?x="([-\d.]+)"[^>]*?y="([-\d.]+)"', base.get("uses", "")):
        ux_f, uy_f = float(ux), float(uy)
        x2, y2 = max(vx + vw, ux_f + margin), max(vy + vh, uy_f + margin)
        vx, vy = min(vx, ux_f - margin), min(vy, uy_f - margin)
        vw, vh = x2 - vx, y2 - vy

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{_fmt(vx)} {_fmt(vy)} {_fmt(vw)} {_fmt(vh)}">',
        f"<defs>{DEFS}{base.get('defs', '')}</defs>",
        f'<rect x="{_fmt(vx)}" y="{_fmt(vy)}" width="{_fmt(vw)}" height="{_fmt(vh)}" fill="{BACKGROUND}"/>',
    ]

    # 1) Raumgrenzen in Raumfarbe + Schraffur (wird von der befahrenen Fläche überdeckt)
    for rid, pts in info.get("2", []):
        poly = _polygon(pts)
        if len(poly) < 3:
            continue
        color = colors.get(int(rid) if str(rid).isdigit() else -1, PALETTE[0])
        p = tf.points(poly)
        parts.append(f'<polygon points="{p}" fill="{color}"/><polygon points="{p}" fill="url(#am-hatch)"/>')

    # 2) Befahrene Fläche mit Bodenstruktur
    for rid, pts in info.get("6", []) or info.get("2", []):
        poly = _polygon(pts)
        if len(poly) < 3:
            continue
        rid_i = int(rid) if str(rid).isdigit() else -1
        color = colors.get(rid_i, PALETTE[0])
        p = tf.points(poly)
        parts.append(f'<polygon points="{p}" fill="{color}"/>')
        kind, rot = _floor(room_rows.get(rid_i))
        if kind == "wood":
            parts.append(f'<polygon points="{p}" fill="url(#am-wood{"90" if rot else ""})"/>')
        elif kind == "tile":
            parts.append(f'<polygon points="{p}" fill="url(#am-tile)"/>')

    # 3) Teppiche
    for row in sets.get("ct", []):
        if isinstance(row, list) and len(row) > 8:
            poly = _flat_polygon(row[3:])
            if len(poly) >= 3:
                p = tf.points(poly)
                parts.append(f'<polygon class="am-carpet" points="{p}"/><polygon points="{p}" fill="url(#am-carpet)"/>')

    # 4) Wände und Türen (Kantentyp gilt für die Strecke, die am Punkt endet)
    walls: list[str] = []
    doors: list[str] = []
    for _rid, pts in info.get("1", []):
        verts = []
        for p in pts:
            if len(p) >= 3 and (x := _num(p[0])) is not None and (y := _num(p[1])) is not None:
                verts.append((x, y, p[2]))
        for i, (x, y, kind) in enumerate(verts):
            px, py, _ = verts[i - 1]
            (ax, ay), (bx2, by2) = tf.pt(px, py), tf.pt(x, y)
            seg = f"M{_fmt(ax)} {_fmt(ay)}L{_fmt(bx2)} {_fmt(by2)}"
            if kind == "1":
                walls.append(seg)
            elif kind.startswith("3"):
                doors.append(seg)
    if walls:
        parts.append(_lines("am-wall", walls))
    if doors:
        parts.append(_lines("am-door", doors))

    # 5) Sperrbereiche, Fahrspur, Station, Roboter (von deebot-client)
    parts.append(base.get("zones", ""))
    parts.append(base.get("trace", ""))
    parts.append(base.get("uses", ""))

    # 6) Raumnamen
    font = max(min(vw / 42, 9.0), 2.5)
    labels = []
    for rid, row in room_rows.items():
        if len(row) > 6 and (cx := _num(row[5])) is not None and (cy := _num(row[6])) is not None:
            name = (room_names or {}).get(rid) or str(row[1] or f"Raum {rid}")
            x, y = tf.pt(cx, cy)
            labels.append(f'<text x="{_fmt(x)}" y="{_fmt(y)}">{escape(name)}</text>')
    if labels:
        parts.append(
            f'<g class="am-label" font-size="{_fmt(font)}" stroke-width="{_fmt(font / 6)}">{"".join(labels)}</g>'
        )

    parts.append(f"<style>{base.get('style', '')}{STYLE}</style></svg>")
    return "".join(parts)


def _lines(cls: str, segments: list[str]) -> str:
    # Als <polyline>-Folge statt <path>, damit die Pfad-Regeln von deebot-client nicht greifen
    out = []
    for seg in segments:
        a, b = seg[1:].split("L")
        out.append(f'<polyline class="{cls}" points="{a.replace(" ", ",")} {b.replace(" ", ",")}"/>')
    return "".join(out)


def _polys(rooms: list[tuple[str, list[list[str]]]]) -> list[list[tuple[float, float]]]:
    return [_polygon(pts) for _rid, pts in rooms]


def summary(mid: str | None = None) -> dict[str, Any]:
    if not mid or str(mid) not in MAP_INFO:
        mid = LAST_MID["mid"]
    sets = MAP_SETS.get(str(mid), {}) if mid else {}
    info = MAP_INFO.get(str(mid), {}) if mid else {}
    return {
        "karten_id": mid,
        "abschnitte": sorted(info),
        "teppiche": len(sets.get("ct", [])),
        "sperrbereiche": len(sets.get("vw", [])) + len(sets.get("mw", [])),
        "datensaetze": sorted(sets),
    }
