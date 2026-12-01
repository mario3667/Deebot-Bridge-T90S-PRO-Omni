# Changelog

## 0.4.2
- MJPEG-Server schreibt kein Zugriffsprotokoll mehr (die Adresse enthält das geheime Token)

## 0.4.1 (Sicherheit)
- MJPEG-Stream nur noch mit Zufallstoken in der Adresse (steht im Add-on-Log)
- Kamerabilder per MQTT nur noch mit Option „Kamera auch per MQTT“ (Standard aus)
- Rohbefehl-Kanal nur noch mit Option „Rohbefehle erlauben“ (Standard aus)
- Keine Stream-Adressen mehr in MQTT-Attributen
- Debug-Log und Karten-Diagnose enden nach 30 Minuten automatisch
- Build: Prüfsummen für die nachgeladenen Fremddateien, feste Paketversionen
  (pillow 12.0.0, zstandard 0.25.0, cryptography 46.0.3), Rust nur noch aus Debian-Paketen statt curl | sh
- README: Abschnitt Sicherheit mit Mosquitto-Zugriffsliste

## 0.4.0
- Neue Karte im Stil der Ecovacs-App, komplett aus den Roboterdaten gezeichnet:
  Raumfarben wie in der App, Holz-/Fliesenboden je Raum, Wände, Türen/Übergänge,
  schraffierte nicht befahrene Bereiche (z. B. unter Möbeln), Teppiche, Sperrbereiche,
  Fahrspur, Station, Roboter und Raumnamen
- Teppiche (getMapSet_V2 Typ ct) werden erfasst und beim Kartenaktualisieren abgefragt
- Option „Kartenstil“: app (Standard) oder klassisch

## 0.3.3
- Steuerung über clean_V2: Start/Pause/Fortsetzen/Stopp (T90S lehnt clean mit 20003 ab)
- Raumreinigung über clean_V2 freeClean ("1,<id>;")
- Zur Station: erst Stopp, dann charge
- Raumnamen: Mittelpunkte werden jetzt auch über GetMapSetV2 erfasst

## 0.3.2
- Raumnamen werden wie in der App in die Karte eingezeichnet
- MJPEG-Adresse nutzt den tatsächlichen Hostnamen des Add-ons

## 0.3.1
- Veröffentlichung als Add-on-Repository auf GitHub, Name „Deebot Bridge T90S PRO Omni“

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
