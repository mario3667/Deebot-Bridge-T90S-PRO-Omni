"""Lädt das Live-View-Modul von home-assistant-ecovacs-live (MIT, Commit gepinnt) nach /app/ecovacs_live."""

import hashlib
import pathlib
import urllib.request

COMMIT = "d25e318102c13ed027c15e4842d0c0ebc795dcbc"
BASE = f"https://raw.githubusercontent.com/imcdo17-cyber/home-assistant-ecovacs-live/{COMMIT}/custom_components/ecovacs_live/"
TARGET = pathlib.Path("/app/ecovacs_live")
# Git-Blob-Prüfsummen (SHA-1) der Dateien an diesem Commit
BLOB_SHA = {
    "live_view.py": "e9fa91c621962bdf781250230bd065f60abbc00f",
    "pin.py": "13142a0a491ad79e3aceb979b553f54313c2b128",
}

TARGET.mkdir(parents=True, exist_ok=True)
(TARGET / "__init__.py").write_text('"""Live-View-Modul aus home-assistant-ecovacs-live (MIT)."""\n')
for name in ("live_view.py", "pin.py"):
    data = urllib.request.urlopen(BASE + name, timeout=30).read()
    digest = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324
    if digest != BLOB_SHA[name]:
        raise SystemExit(f"Prüfsumme von {name} stimmt nicht – Live-View wird nicht installiert")
    (TARGET / name).write_bytes(data)
    print(f"Live-View: {name} ({len(data)} Bytes)")
