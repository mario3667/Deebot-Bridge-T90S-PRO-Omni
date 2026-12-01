"""Lädt das Live-View-Modul von home-assistant-ecovacs-live (MIT, Commit gepinnt) nach /app/ecovacs_live."""

import pathlib
import urllib.request

COMMIT = "d25e318102c13ed027c15e4842d0c0ebc795dcbc"
BASE = f"https://raw.githubusercontent.com/imcdo17-cyber/home-assistant-ecovacs-live/{COMMIT}/custom_components/ecovacs_live/"
TARGET = pathlib.Path("/app/ecovacs_live")

TARGET.mkdir(parents=True, exist_ok=True)
(TARGET / "__init__.py").write_text('"""Live-View-Modul aus home-assistant-ecovacs-live (MIT)."""\n')
for name in ("live_view.py", "pin.py"):
    data = urllib.request.urlopen(BASE + name, timeout=30).read()
    (TARGET / name).write_bytes(data)
    print(f"Live-View: {name} ({len(data)} Bytes)")
