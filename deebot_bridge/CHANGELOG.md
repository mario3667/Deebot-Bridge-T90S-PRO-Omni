# Changelog

## 0.3.2
- Raumnamen werden wie in der App in die Karte eingezeichnet
- MJPEG-Adresse nutzt den tatsächlichen Hostnamen des Add-ons
- Name in HA: „Deebot Bridge T90S PRO Omni“

## 0.3.1
- Vorbereitung als Add-on-Repository auf GitHub

## 0.3.0
- Live-Video über Ecovacs Kinesis/WebRTC: Kamera-Entität, Start/Stopp, Status, MJPEG-Stream (Port 8099)
- Optionen Live-View-PIN und Auto-Stopp

## 0.2.0
- Alle Entitäten per MQTT Discovery: Saugroboter, Räume, Station, Einstellungen, Sensoren, Wartung
- Knopf „Karte aktualisieren“, automatisches Nachladen der Karte beim Reinigen
- Rohbefehl-Kanal, Option Gerätename

## 0.1.x
- login2-Anmeldung mit Bestätigungscode in HA
- Hardware-Zuordnung 833gj5 → k2iwaq
- Karte: MapInfo_V2 outlineVer 2 (zstd) wird in das bekannte Format umgesetzt
- Karten-Diagnose (Option `map_debug`)
