# Deebot Bridge T90S PRO Omni

Home-Assistant-Add-on, das einen **Ecovacs DEEBOT T90S PRO OMNI** über die Ecovacs-Cloud
per MQTT Discovery in Home Assistant einbindet – inklusive Karte mit Raumnamen und Live-Video.

[![Add-on-Repository zu Home Assistant hinzufügen](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmario3667%2FDeebot-Bridge-T90S-PRO-Omni)

## Funktionen

- **Login** über den neuen Ecovacs-login2-Ablauf (Fehler 1013/0003 seit Nov. 2026), Bestätigungscode direkt in HA
- **T90S PRO OMNI** (`833gj5`) über die Gerätedefinition des T90 PRO OMNI (`k2iwaq`), weitere Zuordnungen konfigurierbar
- **Karte** inklusive neuem Format MapInfo_V2 `outlineVer 2` (zstd), Raumnamen wie in der App, Knopf „Karte aktualisieren“, automatisches Nachladen beim Reinigen
- **Steuerung**: Start/Pause/Stopp, zur Station, Orten, Saugstärke, Reinigungsmodus, Wassermenge, Durchgänge
- **Räume**: Knopf pro Raum, Mehrfachauswahl + „Ausgewählte Räume reinigen“
- **Station**: Absaugen, Mopp waschen, Mopp trocknen, Auto-Absaugen
- **Sensoren**: Akku, Zustand, Station, Fehler, Statistik, WLAN, Firmware
- **Wartung**: alle Verschleißteile mit Restlaufzeit und Reset
- **Live-Video** über Ecovacs Kinesis/WebRTC (Kamera-Entität + MJPEG-Stream)
- **Rohbefehl**-Kanal für eigene Erweiterungen

## Kurzinstallation

1. Den Knopf oben nutzen oder in HA: *Einstellungen → Add-ons → Add-on Store → ⋮ → Repositories* →
   `https://github.com/mario3667/Deebot-Bridge-T90S-PRO-Omni` hinzufügen.
2. **Deebot Bridge T90S PRO Omni** installieren (wird lokal gebaut, dauert einige Minuten).
3. Konfiguration: Ecovacs-E-Mail, Passwort, Land, optional Live-View-PIN → Starten.
4. Ecovacs schickt einen Bestätigungscode per E-Mail → in HA im Feld **„Bestätigungscode“** (Gerät „Deebot Bridge“) eintragen.

Voraussetzung: Mosquitto-Broker-Add-on.

**Ausführliche Anleitung mit Ablaufbeschreibung, Entitäten, Live-Video und Fehlersuche:
[deebot_bridge/DOCS.md](deebot_bridge/DOCS.md)**

## Aufbau

```
Ecovacs-Cloud  ⇄  Deebot Bridge (HA-Add-on)  ⇄  Mosquitto  ⇄  Home Assistant
```

| Datei | Zweck |
|---|---|
| `repository.yaml` | macht das Repository zum Add-on-Repository für Home Assistant |
| `deebot_bridge/config.yaml` | Add-on-Definition: Name, Version, Optionen, MQTT, Port 8099 |
| `deebot_bridge/Dockerfile` | Bauanleitung: deebot-client, login2-Fix, zstd, Live-Video |
| `deebot_bridge/apply_login2.py` | spielt den login2-Fix (PR #1920, gepinnt) ein und testet ihn |
| `deebot_bridge/fetch_live_view.py` | lädt das Live-View-Modul (ecovacs_live, gepinnt) |
| `deebot_bridge/bridge.py` | das eigentliche Programm |
| `deebot_bridge/translations/de.yaml` | deutsche Beschriftung der Optionen |
| `deebot_bridge/DOCS.md` | ausführliche Anleitung (erscheint im Add-on unter „Dokumentation“) |
| `deebot_bridge/CHANGELOG.md` | Versionshistorie |

## Hinweise

- Inoffiziell, nutzt nicht dokumentierte Ecovacs-Schnittstellen und kann bei Änderungen durch Ecovacs ausfallen.
- Verwendete Projekte (werden beim Build geladen, nicht im Repository enthalten):
  [deebot-client](https://github.com/DeebotUniverse/client.py) inkl. login2-Fix aus PR #1920,
  [home-assistant-ecovacs-live](https://github.com/imcdo17-cyber/home-assistant-ecovacs-live) (MIT) für das Live-Video.
