# Deebot Bridge T90S PRO Omni

Ecovacs Deebot über die Ecovacs-Cloud nach Home Assistant (MQTT Discovery).

- Login über den neuen login2-Ablauf (DeebotUniverse/client.py PR #1920), Bestätigungscode in HA
- Hardware-Zuordnung für noch unbekannte Modelle (T90S: `833gj5=k2iwaq`)
- Karte inkl. MapInfo_V2 `outlineVer 2` (zstd) und Raumnamen, Knopf „Karte aktualisieren“, Auto-Refresh beim Reinigen
- Steuerung, Räume (Einzelknöpfe + Mehrfachauswahl), Einstellungen, Station, Sensoren, Wartung
- Live-Video über Ecovacs Kinesis/WebRTC (Modul aus home-assistant-ecovacs-live, MIT)
- Rohbefehl-Kanal für Erweiterungen

Die ausführliche Anleitung steht im Reiter **Dokumentation** des Add-ons (`DOCS.md`).
