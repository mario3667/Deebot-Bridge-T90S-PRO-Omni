# Deebot Bridge T90S PRO Omni

Home-Assistant-Add-on, das einen **Ecovacs DEEBOT T90S PRO OMNI** über die Ecovacs-Cloud
per MQTT Discovery in Home Assistant einbindet – inklusive Karte mit Raumnamen und Live-Video.

[![Add-on-Repository zu Home Assistant hinzufügen](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmario3667%2FDeebot-Bridge-T90S-PRO-Omni)

![Deebot-Dashboard in Home Assistant: Status, Karte mit Raumnamen, Räume, Live-Video und Station](screenshots/dashboard_uebersicht.png)

## Funktionen

- **Login** über den neuen Ecovacs-login2-Ablauf (Fehler 1013/0003 seit Nov. 2026), Bestätigungscode direkt in HA
- **T90S PRO OMNI** (`833gj5`) über die Gerätedefinition des T90 PRO OMNI (`k2iwaq`), weitere Zuordnungen konfigurierbar
- **Karte im Stil der Ecovacs-App**: Raumfarben, Holz-/Fliesenboden, Wände, Türen, Teppiche, Sperrbereiche, Fahrspur und Raumnamen (inkl. neuem Format MapInfo_V2 `outlineVer 2`, zstd), Knopf „Karte aktualisieren“, automatisches Nachladen beim Reinigen
- **Steuerung** über `clean_V2`: Start/Pause/Stopp, zur Station, Orten, Saugstärke, Reinigungsmodus, Wassermenge, Durchgänge
- **Räume**: Knopf pro Raum, Auswahlschalter pro Raum + „Ausgewählte Räume reinigen“
- **Station**: Absaugen, Mopp waschen, Mopp trocknen, Auto-Absaugen
- **Sensoren**: Akku, Zustand, Station, Fehler, Statistik, WLAN, Firmware
- **Wartung**: alle Verschleißteile mit Restlaufzeit und Reset
- **Live-Video** über Ecovacs Kinesis/WebRTC (Kamera-Entität + MJPEG-Stream)
- **Rohbefehl**-Kanal für eigene Erweiterungen

## Entitäten nach der Installation

Nach dem ersten erfolgreichen Start legt die Bridge per MQTT Discovery zwei Geräte an:
**„Deebot Bridge“** und den Roboter **„Deebot“**. Beim T90S PRO OMNI sind das rund
**85 Entitäten**. Die IDs beginnen mit dem Gerätenamen aus der Option `robot_name`
(Standard `Deebot` → `deebot_…`). Welche Entitäten genau erscheinen, hängt von den
Fähigkeiten ab, die `deebot-client` für das Modell meldet.

### Gerät „Deebot Bridge“

| Entität | Typ | Funktion |
|---|---|---|
| `sensor.deebot_bridge_status` | Sensor | Zustand der Bridge (Anmeldung, Bestätigung nötig, Verbunden …) |
| `text.deebot_bridge_bestatigungscode` | Text | Eingabe des Ecovacs-Bestätigungscodes aus der E-Mail |

### Gerät „Deebot“ – Steuerung und Status

| Entität | Typ | Funktion |
|---|---|---|
| `vacuum.deebot` | Saugroboter | Start/Pause, Stopp, zur Station, Orten, Saugstärke |
| `select.deebot_saugstarke` | Auswahl | Saugstärke |
| `select.deebot_reinigungsmodus` | Auswahl | Reinigungsmodus (z. B. „Nur Saugen“) |
| `number.deebot_wassermenge` | Zahl | Wassermenge beim Wischen |
| `number.deebot_reinigungsdurchgange` | Zahl | Anzahl Durchgänge |
| `sensor.deebot_akku` | Sensor | Akkustand in % |
| `sensor.deebot_zustand` | Sensor | Zustand des Roboters |
| `sensor.deebot_station` | Sensor | Zustand der Station |
| `sensor.deebot_fehler` | Sensor | Fehlercode, Beschreibung als Attribut |
| `binary_sensor.deebot_mopp_montiert` | Binärsensor | Mopp montiert ja/nein |

### Karte

| Entität | Typ | Funktion |
|---|---|---|
| `image.<geräte-id>_bridge_karte` | Bild | Karte mit Räumen, Bodenart, Teppichen, Raumnamen, Position und Fahrspur |
| `button.deebot_karte_aktualisieren` | Knopf | Karte neu laden |
| `button.deebot_neu_lokalisieren` | Knopf | Roboter neu lokalisieren lassen |

### Räume

Für jeden Raum der Ecovacs-Karte entstehen zwei Entitäten. Der Teil `<raum>` kommt aus
dem Raumnamen beim ersten Anlegen.

| Entität | Typ | Funktion |
|---|---|---|
| `button.deebot_<raum>_reinigen` | Knopf | nur diesen Raum sofort reinigen |
| `switch.deebot_<raum>_auswahlen` | Schalter | Raum für die Mehrfachreinigung auswählen |
| `sensor.deebot_ausgewahlte_raume` | Sensor | aktuell ausgewählte Räume |
| `button.deebot_ausgewahlte_raume_reinigen` | Knopf | alle ausgewählten Räume reinigen |
| `button.deebot_raumauswahl_leeren` | Knopf | Auswahl zurücksetzen |

### Station

| Entität | Typ | Funktion |
|---|---|---|
| `button.deebot_staubbehalter_absaugen` | Knopf | Staubbehälter absaugen |
| `button.deebot_mopp_waschen` | Knopf | Mopp waschen |
| `button.deebot_mopp_trocknen` | Knopf | Mopp trocknen |
| `switch.deebot_automatisches_absaugen` | Schalter | automatisches Absaugen nach der Reinigung |
| `select.deebot_absaug_haufigkeit` | Auswahl | Absaug-Häufigkeit |
| `number.deebot_mopp_waschintervall` | Zahl | Mopp-Waschintervall in Minuten |

### Geräteeinstellungen

| Entität | Typ | Funktion |
|---|---|---|
| `switch.deebot_unterbrochene_reinigung_fortsetzen` | Schalter | Reinigung nach dem Laden fortsetzen |
| `switch.deebot_truedetect_hinderniserkennung` | Schalter | TrueDetect-Hinderniserkennung |
| `switch.deebot_sweep_modus` | Schalter | Sweep-Modus |
| `switch.deebot_kindersicherung` | Schalter | Kindersicherung |
| `switch.deebot_sprachassistent_yiko` | Schalter | Sprachassistent YIKO |
| `switch.deebot_automatische_firmware_updates` | Schalter | automatische Firmware-Updates |
| `number.deebot_lautstarke` | Zahl | Lautstärke |

### Wartung

Jedes Verschleißteil hat einen Sensor mit Restlaufzeit in % und einen Knopf zum
Zurücksetzen nach dem Tausch (`button.deebot_<teil>_zurucksetzen`).

| Sensor | Teil |
|---|---|
| `sensor.deebot_hauptburste` | Hauptbürste |
| `sensor.deebot_seitenburste` | Seitenbürste |
| `sensor.deebot_filter` | Filter |
| `sensor.deebot_behalterfilter` | Behälterfilter |
| `sensor.deebot_mopp_walze` | Mopp-Walze |
| `sensor.deebot_mopp_waschschale` | Mopp-Waschschale |
| `sensor.deebot_pflege_einheit` | Pflege-Einheit |
| `sensor.deebot_sieb` | Sieb |
| `sensor.deebot_staubbehalter` | Staubbehälter |
| `sensor.deebot_staubbeutel` | Staubbeutel |
| `sensor.deebot_reinigungsmittel` | Reinigungsmittel |
| `sensor.deebot_reinigungsmittel_intensiv` | Reinigungsmittel intensiv |

### Statistik

| Entität | Funktion |
|---|---|
| `sensor.deebot_letzte_reinigung` | Zeitpunkt der letzten Reinigung |
| `sensor.deebot_letzte_reinigung_dauer` | Dauer der letzten Reinigung |
| `sensor.deebot_letzte_reinigung_flache` | Fläche der letzten Reinigung |
| `sensor.deebot_reinigungen_gesamt` | Anzahl Reinigungen gesamt |
| `sensor.deebot_gesamtflache` | gereinigte Fläche gesamt |
| `sensor.deebot_gesamtdauer` | Reinigungsdauer gesamt |

### Live-Video

| Entität | Typ | Funktion |
|---|---|---|
| `camera.deebot_live_video` | Kamera | Live-Bild der Roboterkamera |
| `button.deebot_live_video_starten` | Knopf | Live-Video starten |
| `button.deebot_live_video_stoppen` | Knopf | Live-Video stoppen |
| `sensor.deebot_live_video_status` | Sensor | Status, MJPEG-Adresse als Attribut |

### Diagnose

| Entität | Funktion |
|---|---|
| `sensor.deebot_firmware` | Firmware-Version |
| `sensor.deebot_wlan` | WLAN-Name |
| `sensor.deebot_wlan_signal` | WLAN-Signalstärke |
| `sensor.deebot_ip_adresse` | IP-Adresse des Roboters |
| `sensor.<geräte-id>_bridge_letztes_ereignis` | letztes Ereignis vom Roboter mit allen Daten als Attribute |
| `button.deebot_alle_daten_aktualisieren` | alle Werte neu abfragen |
| `text.deebot_rohbefehl` | eigenen Ecovacs-Befehl senden (JSON) |
| `sensor.deebot_rohbefehl_antwort` | Antwort auf den Rohbefehl |

## Screenshots

Beispiel-Dashboard mit den Entitäten der Bridge.

**Überblick:** Status, Steuerung, Karte mit Raumnamen, Raumauswahl, Live-Video und Station
(das Live-Bild ist hier unkenntlich gemacht)

![Überblick](screenshots/dashboard_uebersicht.png)

**Einstellungen:** Reinigung, Station und Geräteeinstellungen

![Einstellungen](screenshots/dashboard_einstellungen.png)

**Wartung:** Verschleißteile, Verbrauchsmittel und Statistik

![Wartung](screenshots/dashboard_wartung.png)

## Dashboard zum Übernehmen

Das Dashboard aus den Screenshots liegt als Vorlage im Repository:
[`dashboard/deebot-dashboard.yaml`](dashboard/deebot-dashboard.yaml). Es braucht nur
eingebaute Karten, kein HACS.

Kurz: neues Dashboard anlegen → Bearbeiten → ⋮ → **Raw-Konfigurationseditor** → Inhalt
einfügen → `GERAETE_ID` und die Raum-Kacheln anpassen. Die Anleitung dazu steht in
[`dashboard/README.md`](dashboard/README.md).

## Einrichtung Schritt für Schritt

### Voraussetzungen

- Home Assistant **OS** oder **Supervised** (mit Add-on-Store), Prozessor amd64 oder aarch64
- Add-on **Mosquitto broker** installiert und gestartet, MQTT-Integration eingerichtet
- **Ecovacs-Konto** (E-Mail und Passwort), in dem der Roboter eingerichtet ist
- Für Live-Video: in der Ecovacs-App eine **Video-PIN** festgelegt

### 1. Repository hinzufügen

Den Knopf **„Add-on-Repository zu Home Assistant hinzufügen“** oben anklicken. Oder von Hand:
**Einstellungen → Add-ons → Add-on Store → ⋮ → Repositories** →
`https://github.com/mario3667/Deebot-Bridge-T90S-PRO-Omni` eintragen → **Hinzufügen**.

### 2. Add-on installieren

Im Add-on Store **„Deebot Bridge T90S PRO Omni“** öffnen → **Installieren**.
Das Add-on wird auf deinem System gebaut. Das dauert einige Minuten, beim ersten Mal
auch über 10 Minuten.

### 3. Konfigurieren

Reiter **Konfiguration**:

| Option | Eintrag |
|---|---|
| `email` | E-Mail des Ecovacs-Kontos |
| `password` | Passwort des Ecovacs-Kontos |
| `country` | Ländercode, z. B. `DE` |
| `robot_name` | Name in HA, Standard `Deebot` (bestimmt die Entitäts-IDs) |
| `live_view_pin` | Video-PIN aus der Ecovacs-App (optional) |
| `live_view_auto_stop` | Live-Video nach x Minuten stoppen, Standard `10` |
| `hardware_alias` | Standard `833gj5=k2iwaq` so lassen |
| `map_style` | `app` = Karte wie in der Ecovacs-App (Standard), `klassisch` = einfache Karte |

**Speichern.**

### 4. Starten

Reiter **Info** → **Starten**, „Beim Booten starten“ und „Watchdog“ einschalten.
Im Reiter **Log** sieht man den Ablauf.

### 5. Gerät bei Ecovacs bestätigen (einmalig)

1. Ecovacs schickt eine **E-Mail mit Bestätigungscode**.
2. **Einstellungen → Geräte & Dienste → MQTT → Gerät „Deebot Bridge“** öffnen.
3. Den Code in **„Bestätigungscode“** eintragen und mit Enter bestätigen.
4. Der Sensor **„Status“** wechselt auf `Gerät bestätigt` und danach auf `Verbunden: Deebot`.

Das Add-on muss dabei laufen, sonst verfällt der Code. Danach meldet sich die Bridge bei
jedem Neustart ohne Code an.

### 6. Prüfen

Unter **Einstellungen → Geräte & Dienste → MQTT → Gerät „Deebot“** stehen jetzt alle
Entitäten aus der Liste oben. Die Karte erscheint nach etwa 20 Sekunden. Falls nicht,
**„Karte aktualisieren“** drücken.

### 7. Dashboard einrichten

Am schnellsten mit der fertigen Vorlage, siehe [Dashboard zum Übernehmen](#dashboard-zum-übernehmen).
Wer selbst baut, legt die Entitäten zum Beispiel so an:

- Kachel `vacuum.deebot` mit den Funktionen „Saugroboter-Befehle“ und „Saugstärke“
- Bildkarte („Picture Entity“) mit der Karten-Entität `image.<geräte-id>_bridge_karte`
- je Raum eine Kachel mit `switch.deebot_<raum>_auswahlen` (Tippen = auswählen) und
  `button.deebot_<raum>_reinigen` als Aktion bei langem Drücken
- Kacheln mit Balken für die Wartungssensoren

### 8. Optional: Matter-Anbindung entfernen

Ist der Roboter zusätzlich über Matter eingebunden, kann diese Anbindung entfernt oder
als Rückfallebene behalten werden. Die Bridge ist davon unabhängig.

**Ausführliche Anleitung** mit Ablaufbeschreibung, Umstieg vom lokalen Add-on, Live-Video,
Rohbefehlen und Fehlersuche: [deebot_bridge/DOCS.md](deebot_bridge/DOCS.md)
(in Home Assistant im Add-on unter „Dokumentation“).

## Hinweise

- Inoffiziell, nutzt nicht dokumentierte Ecovacs-Schnittstellen und kann bei Änderungen durch Ecovacs ausfallen.
- Verwendete Projekte (werden beim Build geladen, nicht im Repository enthalten):
  [deebot-client](https://github.com/DeebotUniverse/client.py) inkl. login2-Fix aus PR #1920,
  [home-assistant-ecovacs-live](https://github.com/imcdo17-cyber/home-assistant-ecovacs-live) (MIT) für das Live-Video.
