# Deebot Bridge T90S PRO Omni – Anleitung

Dieses Add-on bindet einen **Ecovacs DEEBOT T90S PRO OMNI** über die Ecovacs-Cloud in
Home Assistant ein: Steuerung, Räume, Karte mit Raumnamen, Station, Sensoren, Wartung
und Live-Video. Alle Entitäten entstehen automatisch per **MQTT Discovery**, YAML ist
in Home Assistant nicht nötig.

> Inoffizielles Projekt. Es nutzt nicht dokumentierte Ecovacs-Schnittstellen und kann
> ausfallen, wenn Ecovacs etwas ändert.

---

## 1. Warum dieses Add-on?

| Weg | Problem |
|---|---|
| **Matter** | Der Matter-Standard für Saugroboter überträgt keine Karte, nur Status, Modus, Akku und bestenfalls eine Raumliste. |
| **Offizielle Ecovacs-Integration** | Ecovacs hat im November 2026 den Login geändert. Die Integration meldet seitdem nur „Unerwarteter Fehler“ (Ecovacs-Code 1013, danach `0003 Parameter error`), siehe [home-assistant/core#194725](https://github.com/home-assistant/core/issues/194725). |
| **Community-Fix (purrbrews)** | Läuft nur auf HA 2026.11.2 und nur bei Docker-Installationen, nicht auf HA OS. |

Die Bridge löst das so:

- **Neuer Login:** Sie nutzt den `login2`-Ablauf aus dem offenen Pull Request
  [DeebotUniverse/client.py #1920](https://github.com/DeebotUniverse/client.py/pull/1920),
  unabhängig von deiner HA-Version.
- **T90S-Unterstützung:** Der T90S meldet die Hardware-ID `833gj5`, die `deebot-client`
  noch nicht kennt. Die Bridge ordnet sie der Gerätedefinition des T90 PRO OMNI (`k2iwaq`) zu.
- **Neues Kartenformat:** Der T90S schickt die Karte als `MapInfo_V2` mit `outlineVer 2`
  (zstd-komprimiert). Die Bridge entpackt das und setzt es in das Format um, das
  `deebot-client` zeichnen kann.

---

## 2. Aufbau

```
Ecovacs-Cloud  ⇄  Deebot Bridge (HA-Add-on, Python, deebot-client)  ⇄  Mosquitto  ⇄  Home Assistant
   (REST + MQTT)                │                                       (MQTT Discovery)
                                └── MJPEG-Server Port 8099 (Live-Video)
```

- Die Bridge meldet sich wie die Ecovacs-App bei der Cloud an und hält eine MQTT-Verbindung
  zu Ecovacs offen. Darüber kommen Statusmeldungen, Karte und Ereignisse in Echtzeit.
- Alles, was sie empfängt, schreibt sie in den **Mosquitto-Broker** von Home Assistant.
  Home Assistant legt daraus über MQTT Discovery die Entitäten an.
- Befehle aus Home Assistant (Knöpfe, Auswahlfelder, Schalter) gehen den umgekehrten Weg.
- Die Verbindung läuft über die **Ecovacs-Cloud**, nicht lokal. Ohne Internet keine Funktion.

---

## 3. Voraussetzungen

- **Home Assistant OS** oder **Supervised** (Installationen mit Add-on-Store)
- Prozessor **amd64** oder **aarch64** (z. B. Proxmox-VM, Intel-NUC, Raspberry Pi 4/5)
- **Mosquitto broker** als Add-on, gestartet. Einen eigenen MQTT-Benutzer brauchst du nicht,
  die Bridge holt sich die Zugangsdaten selbst vom Supervisor.
- Die **MQTT-Integration** in Home Assistant ist eingerichtet (passiert meist automatisch mit Mosquitto).
- Ein **Ecovacs-Konto** mit E-Mail und Passwort, in dem der Roboter eingerichtet ist
- Für Live-Video: in der **Ecovacs-App eine Video-PIN** festgelegt

---

## 4. Installation Schritt für Schritt

### 4.1 Repository hinzufügen

**Variante A, mit einem Klick:**

[![Add-on-Repository zu Home Assistant hinzufügen](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fmario3667%2FDeebot-Bridge-T90S-PRO-Omni)

**Variante B, von Hand:**

1. **Einstellungen → Add-ons → Add-on Store**
2. Oben rechts **⋮ → Repositories**
3. `https://github.com/mario3667/Deebot-Bridge-T90S-PRO-Omni` eintragen → **Hinzufügen** → **Schließen**
4. Seite neu laden (oder **⋮ → Nach Updates suchen**)

### 4.2 Add-on installieren

1. Im Add-on Store erscheint der Abschnitt **„Deebot Bridge T90S PRO Omni“**.
2. Add-on anklicken → **Installieren**.
3. **Geduld:** Das Add-on wird auf deinem System gebaut, nicht fertig heruntergeladen.
   Das dauert einige Minuten, beim ersten Mal unter Umständen über 10 Minuten
   (siehe Abschnitt 6, was dabei passiert).

### 4.3 Konfigurieren

Reiter **Konfiguration**:

| Option | Bedeutung | Standard |
|---|---|---|
| `email` | E-Mail deines Ecovacs-Kontos | – |
| `password` | Passwort deines Ecovacs-Kontos | – |
| `country` | Ländercode des Kontos, zweistellig | `DE` |
| `robot_name` | Name des Roboters in HA, bestimmt auch die Entitäts-IDs (`vacuum.deebot`, `sensor.deebot_akku` …) | `Deebot` |
| `live_view_pin` | Video-PIN aus der Ecovacs-App | leer |
| `live_view_auto_stop` | Live-Video nach x Minuten automatisch beenden, `0` = nie | `10` |
| `hardware_alias` | Unbekannte Hardware-ID einer bekannten zuordnen, Format `neu=vorlage` | `833gj5=k2iwaq` |
| `map_style` | Kartenstil: `app` = wie in der Ecovacs-App (Raumfarben, Bodenart, Wände, Türen, Teppiche), `klassisch` = einfache Karte von `deebot-client` | `app` |
| `map_debug` | Kartenbefehle und Antworten ausführlich loggen (ohne Anmeldedaten) | `false` |
| `debug` | Ausführliches Log von `deebot-client`. **Achtung:** Dann können Tokens im Log stehen. Nur kurz einschalten. | `false` |

**Speichern.**

### 4.4 Starten und Gerät bestätigen

1. Reiter **Info** → **Starten**. Optional „Beim Booten starten“ und „Watchdog“ aktivieren.
2. Reiter **Log** öffnen.
3. Beim ersten Start verlangt Ecovacs eine Gerätebestätigung. Ecovacs schickt dir eine
   **E-Mail mit einem Bestätigungscode**.
4. In Home Assistant: **Einstellungen → Geräte & Dienste → MQTT → Gerät „Deebot Bridge“**.
   Dort den Code in das Feld **„Bestätigungscode“** eintragen und mit Enter bestätigen.
5. Der Sensor **„Status“** am selben Gerät zeigt den Fortschritt:
   `Anmeldung bei Ecovacs …` → `Bestätigung nötig …` → `Gerät bestätigt` →
   `Angemeldet, lese Geräte …` → `Verbunden: <Name>`.

Wichtig: Das Add-on muss laufen, während du den Code einträgst. Wird es zwischendurch
neu gestartet, verfällt die Anfrage und Ecovacs schickt einen neuen Code.

Die Bestätigung ist **einmalig**. Danach speichert die Bridge die Anmeldung und meldet
sich bei jedem Neustart ohne Code an.

### 4.5 Fertig

Unter **Einstellungen → Geräte & Dienste → MQTT** gibt es jetzt zwei Geräte:

- **Deebot Bridge**: Status und Bestätigungscode
- **\<Roboter-Name\> (Bridge)**: alle Entitäten des Roboters (Abschnitt 8)

---

## 5. Umstieg vom lokalen Add-on auf die GitHub-Version

Falls du die Bridge vorher als **lokales Add-on** (`/addons/deebot_bridge`) betrieben hast:

1. Lokales Add-on **stoppen** und **deinstallieren**. Zwei Bridges mit demselben Konto
   gleichzeitig führen zu doppelten Befehlen und Konflikten.
2. GitHub-Version wie in Abschnitt 4 installieren und konfigurieren.
3. Die neue Version hat einen eigenen Datenbereich. Ecovacs sieht sie als **neues Gerät**,
   der **Bestätigungscode wird einmal neu abgefragt**.
4. Die Entitäten behalten ihre IDs, weil die eindeutigen IDs gleich bleiben. Dashboards
   und Automationen funktionieren weiter. Falls doch eine Entität mit `_2` am Ende
   auftaucht: alte, verwaiste Entität löschen und die neue umbenennen.
5. Den Ordner `/addons/deebot_bridge` löschen (z. B. über Samba oder Studio Code Server).

Die **Matter-Anbindung** des Roboters kannst du danach entfernen oder als Rückfallebene behalten.
Die Bridge ist davon unabhängig.

---

## 6. Was beim Installieren (Build) passiert

Das `Dockerfile` baut ein eigenes Image auf Basis von `python:3.14-slim`:

1. **deebot-client 18.8.0** wird von PyPI installiert. Gibt es für Python 3.14 kein
   fertiges Paket, installiert der Build Rust und übersetzt die Bibliothek selbst.
   Das ist der langsame Teil.
2. **login2-Fix** (`apply_login2.py`):
   - lädt `authentication.py` und `logging_filter.py` aus PR #1920,
     **fest gepinnt auf Commit `7b24e64`** (kein ungeprüfter, sich ändernder Code)
   - ersetzt die Rust-RSA-Funktion, die es in 18.8.0 noch nicht gibt, durch eine
     Python-Variante mit `cryptography`
   - **Selbsttest:** prüft, ob der neue Login zur Bibliotheksversion passt, und testet die
     RSA-Verschlüsselung. Passt etwas nicht, **bricht der Build ab**, statt später
     zur Laufzeit zu scheitern.
3. **zstd**: nutzt das in Python 3.14 eingebaute Modul, sonst wird `zstandard` nachinstalliert.
4. **Live-Video**: installiert `aiortc` (WebRTC), `websockets` und `pillow` und lädt das
   Live-View-Modul aus [home-assistant-ecovacs-live](https://github.com/imcdo17-cyber/home-assistant-ecovacs-live)
   (MIT-Lizenz, **gepinnt auf Commit `d25e318`**). Schlägt das fehl, läuft die Bridge ohne Live-Video weiter.
5. `bridge.py` (Hauptprogramm) und `app_map.py` (Karte im App-Stil) werden eingesetzt.

Fremder Code wird nur beim Build geladen und liegt nicht im Repository.

---

## 7. Was beim Start passiert

1. **Optionen lesen** aus `/data/options.json`.
2. **Feste Geräte-ID**: Beim allerersten Start erzeugt die Bridge eine Zufalls-ID und
   speichert sie in `/data/state.json`. So sieht Ecovacs die Bridge immer als dasselbe
   Gerät und verlangt nicht bei jedem Neustart einen neuen Code.
3. **MQTT-Broker ermitteln** über die Supervisor-API (`/services/mqtt`): Adresse,
   Port, Benutzer und Passwort von Mosquitto.
4. **Verfügbarkeit**: Die Bridge setzt `deebot_bridge/availability` auf `online` und
   hinterlegt `offline` als „letzten Willen“. Stürzt sie ab, werden alle Entitäten in HA
   automatisch „nicht verfügbar“.
5. **Bridge-Entitäten** per Discovery anlegen: Status und Bestätigungscode.
6. **Login bei Ecovacs:**
   - zuerst mit gespeicherten Anmeldedaten, falls vorhanden
   - sonst `login2` mit E-Mail und Passwort (verschlüsselt übertragen)
   - verlangt Ecovacs eine Gerätebestätigung, fordert die Bridge den E-Mail-Code an
     und wartet auf das Feld „Bestätigungscode“
   - die erhaltenen Anmeldedaten speichert sie in `/data/state.json` und erneuert sie selbständig
7. **Geräteliste** von Ecovacs holen. Mit `hardware_alias` wird `833gj5` als `k2iwaq`
   behandelt. Nicht unterstützte Geräte stehen als Warnung im Log.
8. **Verbindung zum Ecovacs-MQTT** aufbauen und jeden Roboter initialisieren.
9. **Fähigkeiten auswerten**: `deebot-client` liefert, welche Funktionen das Modell hat.
   Daraus legt die Bridge die passenden Entitäten in HA an und abonniert alle Ereignisse.
10. **Karte**: Die Bridge hängt sich an mehreren Stellen in `deebot-client` ein:
    - **zstd-Entpackung** für Kartendaten im neuen Format, mit Selbsttest beim Start
      (`Selbsttest LZMA-Verpackung: OK` im Log)
    - **MapInfo_V2 `outlineVer 2`** wird in das bekannte Format umgesetzt
    - **Raum-Mittelpunkte** aus der Raumliste (`GetMapSet` / `GetMapSetV2`) werden gemerkt, die `deebot-client` sonst verwirft
    - **Teppiche** (`getMapSet_V2` Typ `ct`) werden erfasst und etwa 30 Sekunden nach dem
      Start sowie bei „Karte aktualisieren“ beim Roboter abgefragt

    Im Kartenstil `app` (ab 0.4.0) zeichnet die Bridge die Karte selbst wie in der
    Ecovacs-App: Raumfarben, Holz- oder Fliesenboden je Raum, Wände, Türen und Übergänge,
    schraffierte nicht befahrbare Bereiche (z. B. unter Möbeln), Teppiche, Sperrbereiche,
    Fahrspur, Station, Roboter und Raumnamen. Im Stil `klassisch` nutzt sie die Karte von
    `deebot-client` und blendet nur die Raumnamen ein. Das Bild geht als SVG an die
    Entität „Karte“. Bei Änderungen und während der Reinigung lädt die Bridge die Karte
    automatisch neu, gebündelt nach kurzer Pause, damit MQTT nicht überläuft.
11. **MJPEG-Server** auf Port 8099 starten (für Live-Video).
12. **Laufbetrieb**: Ereignisse vom Roboter → MQTT-Zustände in HA; Befehle aus HA → Ecovacs.
13. **Beenden**: Verbindungen sauber trennen, `availability` auf `offline`.

---

## 8. Entitäten in Home Assistant

Die Entitäts-IDs beginnen mit dem Gerätenamen (`robot_name`, Standard `deebot`).
Welche Entitäten genau erscheinen, hängt von den Fähigkeiten ab, die `deebot-client`
für das Modell kennt.

| Bereich | Entitäten |
|---|---|
| **Saugroboter** | `vacuum.deebot`: Start, Pause, Fortsetzen, Stopp, zur Station, Orten, Saugstärke |
| **Einstellungen** | Saugstärke, Reinigungsmodus, Wassermenge, Reinigungsdurchgänge |
| **Räume** | je Raum ein Knopf „\<Raum\> reinigen“ und ein Schalter „\<Raum\> auswählen“; dazu „Ausgewählte Räume reinigen“, „Raumauswahl leeren“ und der Sensor „Ausgewählte Räume“ |
| **Station** | Staubbehälter absaugen, Mopp waschen, Mopp trocknen, Schalter „Automatisches Absaugen“, Absaug-Häufigkeit, Mopp-Waschintervall |
| **Karte** | Bild-Entität „Karte“ mit Räumen, Bodenart, Teppichen, Raumnamen, Position und Fahrspur; Knöpfe „Karte aktualisieren“, „Neu lokalisieren“ |
| **Sensoren** | Akku, Zustand, Station, Fehler, Mopp montiert, letzte Reinigung (Zeitpunkt, Fläche, Dauer), Gesamtfläche, Gesamtdauer, Reinigungen gesamt |
| **Geräteeinstellungen** | je nach Fähigkeiten: Unterbrochene Reinigung fortsetzen, Kindersicherung, TrueDetect, Sprachassistent YIKO, Sweep-Modus, Lautstärke, automatische Firmware-Updates |
| **Wartung** | Hauptbürste, Seitenbürste, Filter, Mopp-Walze, Staubbeutel u. a. mit Restlaufzeit in % und je ein Reset-Knopf |
| **Live-Video** | Kamera „Live-Video“, Knöpfe „Live-Video starten/stoppen“, Sensor „Live-Video Status“ |
| **Diagnose** | WLAN-Signal, WLAN, IP-Adresse, Firmware, „Letztes Ereignis“ mit allen Daten als Attribute, „Alle Daten aktualisieren“, „Rohbefehl“ und „Rohbefehl Antwort“ |

**Hinweis zur Steuerung (ab 0.3.3):** Der T90S lehnt den klassischen Befehl `clean` mit
Fehler `20003` ab. Die Bridge steuert deshalb über `clean_V2`: Start, Pause, Fortsetzen
und Stopp. Raumreinigung läuft als `freeClean` mit dem Wert `1,<Raum-ID>;` je Raum.
„Zur Station“ schickt erst Stopp und dann `charge`.

---

## 9. Live-Video

1. In der Konfiguration `live_view_pin` eintragen (die Video-PIN aus der Ecovacs-App) → Add-on neu starten.
2. Knopf **„Live-Video starten“** drücken. Der Sensor **„Live-Video Status“** zeigt
   `Verbinde …` → `Läuft`.
3. Das Bild gibt es auf zwei Wegen:
   - **Kamera-Entität „Live-Video“**: etwa 1 Bild pro Sekunde, für Dashboards ausreichend
   - **flüssiger MJPEG-Stream**: die Adresse steht als Attribut `mjpeg_stream` im Sensor
     „Live-Video Status“ (Form `http://<add-on-hostname>:8099/<did>/stream.mjpg`, Einzelbild
     unter `…/snapshot.jpg`). Diese Adresse kannst du in der Integration **„MJPEG IP Camera“** eintragen.
4. Nach `live_view_auto_stop` Minuten stoppt das Video automatisch (`Automatisch gestoppt`).

**Technik:** Ecovacs überträgt das Bild per WebRTC über AWS Kinesis. Die Bridge baut die
Sitzung mit dem Modul aus `ecovacs_live` auf, empfängt die Videobilder mit `aiortc`,
wandelt sie in JPEG und verteilt sie an MQTT-Kamera und MJPEG-Server.

Port 8099 musst du nur freigeben, wenn du den Stream außerhalb von Home Assistant nutzen
willst (Reiter **Netzwerk** des Add-ons).

---

## 10. Rohbefehl-Kanal (für Erweiterungen)

Über die Text-Entität **„Rohbefehl“** (`text.deebot_rohbefehl`) kannst du beliebige
Ecovacs-JSON-Befehle schicken. Die Antwort steht in den Attributen von
**„Rohbefehl Antwort“** (`sensor.deebot_rohbefehl_antwort`).

Beispiel (Aktion `text.set_value`):

```yaml
action: text.set_value
target:
  entity_id: text.deebot_rohbefehl
data:
  value: '{"cmd":"getMapInfo_V2","args":{"mid":"<Karten-ID>","type":"1"}}'
```

Damit lassen sich neue Funktionen testen, bevor sie fest eingebaut werden.
Bekannt beim T90S: `getMajorMap` wird nicht unterstützt (`rcp not support`), unbekannte
Kartentypen meldet der Roboter mit `unknown type …`. Im Schlafmodus lehnt er
Kartenabfragen mit `get fail` ab.

---

## 11. Dateien und gespeicherte Daten

| Ort | Inhalt |
|---|---|
| `/data/state.json` (im Add-on, nicht sichtbar) | Geräte-ID und Ecovacs-Anmeldedaten (Tokens). Wird mit dem Add-on-Backup gesichert. |
| `/share/deebot/<did>_capabilities.txt` | Fähigkeiten des Roboters laut `deebot-client` |
| `/share/deebot/<did>_events.txt` | alle abonnierten Ereignistypen |
| `/share/deebot/<did>_map.svg` | zuletzt gezeichnete Karte |
| `/share/deebot/mapinfo_*.bin` | entpackte Rohdaten der Karte (für Fehlersuche) |

MQTT-Themen (alle unter `deebot_bridge/`):

- `deebot_bridge/availability` – `online`/`offline`
- `deebot_bridge/status` – Status der Bridge
- `deebot_bridge/verification_code/set` – Eingang Bestätigungscode
- `deebot_bridge/<did>/map` – Kartenbild (SVG)
- `deebot_bridge/<did>/event/<Ereignis>` – Rohdaten jedes Ereignisses (JSON, retained)
- `homeassistant/…/config` – Discovery-Konfiguration der Entitäten

---

## 12. Fehlersuche

| Symptom | Ursache / Lösung |
|---|---|
| Build bricht mit `Overlay passt nicht` ab | Der login2-Fix passt nicht zur `deebot-client`-Version. Issue im Repository öffnen. |
| Build dauert sehr lange | Normal beim ersten Mal, wenn `deebot-client` mit Rust gebaut wird. |
| Status `E-Mail oder Passwort falsch` | Zugangsdaten prüfen, Land prüfen. |
| Status `Code falsch oder abgelaufen` | Neuen Code aus der neuesten E-Mail eintragen, Add-on dabei nicht neu starten. |
| Status `Kein unterstütztes Gerät gefunden` | Im Log steht die Hardware-ID. Mit `hardware_alias` einem ähnlichen Modell zuordnen. |
| Karte bleibt leer | Roboter schläft oder hat noch keine Karte. Knopf „Karte aktualisieren“, sonst `map_debug` einschalten und Log prüfen. |
| Karte sieht falsch aus | Option `map_style` auf `klassisch` stellen und neu starten, dann `map_debug` einschalten und Log prüfen. |
| Raumnamen fehlen | Die Raum-Mittelpunkte kommen mit der Raumliste. Nach dem Start einen Moment warten oder „Karte aktualisieren“. |
| Live-Video `Nicht verfügbar` | Grund steht im Attribut `grund`. Meist fehlt die PIN oder die Live-Video-Pakete konnten beim Build nicht installiert werden. |
| Live-Video `Fehler` | PIN prüfen; die Ecovacs-App darf nicht gleichzeitig Live-Video zeigen. |
| Alle Entitäten „nicht verfügbar“ | Add-on läuft nicht oder Mosquitto ist gestoppt. Log prüfen. |

Für Fehlerberichte bitte das Add-on-Log anhängen, **mit ausgeschaltetem `debug`**.

---

## 13. Sicherheit und Datenschutz

- Die Bridge spricht nur mit Ecovacs-Servern (`*.ecovacs.com`, `*.ecouser.net`), für das
  Live-Video zusätzlich mit AWS Kinesis (WebRTC), und mit deinem lokalen MQTT-Broker. Beim Build
  lädt sie Code von PyPI und `raw.githubusercontent.com` (fest gepinnte Commits).
- Das Passwort wird verschlüsselt an Ecovacs übertragen und nicht geloggt.
- Mit `debug: true` können Zugangstokens im Log stehen. Nur zur Fehlersuche kurz einschalten.
- Der MJPEG-Server auf Port 8099 hat keine Anmeldung. Port nicht ins Internet freigeben.

---

## 14. Verwendete Projekte

- [deebot-client](https://github.com/DeebotUniverse/client.py) inkl. login2-Fix aus PR #1920
- [home-assistant-ecovacs-live](https://github.com/imcdo17-cyber/home-assistant-ecovacs-live) (MIT) für das Live-Video

Sobald die offizielle Ecovacs-Integration den Login-Fix enthält und den T90S kennt,
kann man entscheiden, ob die Bridge bleibt oder man auf die Core-Integration wechselt.
