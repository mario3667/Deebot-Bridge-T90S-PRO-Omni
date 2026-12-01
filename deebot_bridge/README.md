# Deebot Bridge

Ecovacs Deebot über die Ecovacs-Cloud nach Home Assistant (MQTT Discovery).

- Login über den neuen login2-Ablauf (DeebotUniverse/client.py PR #1920), Bestätigungscode in HA
- Hardware-Zuordnung für noch unbekannte Modelle (T90S: `833gj5=k2iwaq`)
- Karte inkl. MapInfo_V2 `outlineVer 2` (zstd), Knopf „Karte aktualisieren“, Auto-Refresh beim Reinigen
- Steuerung, Räume (Einzelknöpfe + Mehrfachauswahl), Einstellungen, Station, Sensoren, Wartung
- Live-Video über Ecovacs Kinesis/WebRTC (Modul aus home-assistant-ecovacs-live, MIT)
- Rohbefehl-Kanal für Erweiterungen

## Live-Video

1. Live-View-PIN aus der Ecovacs-App in der Konfiguration eintragen.
2. „Live-Video starten“ drücken.
3. Bild: Entität „Live-Video“ (1 Bild/s) oder flüssig als MJPEG:
   `http://<add-on-hostname>:8099/stream.mjpg` (steht im Sensor „Live-Video Status“) (Integration „MJPEG IP Camera“).

## Hinweise

- Debug-Log nur kurz einschalten, dann können Tokens im Log stehen.
- Anmeldedaten und Geräte-ID liegen in `/data/state.json` des Add-ons.
