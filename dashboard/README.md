# Deebot-Dashboard

Fertiges Dashboard für die Deebot Bridge mit vier Ansichten: **Überblick** (Status,
Steuerung, Karte, Räume, Live-Video, Station), **Einstellungen**, **Wartung** und
**Diagnose**. Wie es aussieht, zeigen die [Screenshots](../README.md#screenshots).

Es nutzt nur Karten, die in Home Assistant eingebaut sind. HACS oder Zusatzkarten sind
nicht nötig.

## Installation

1. **Einstellungen → Dashboards → Dashboard hinzufügen → „Neues Dashboard von Grund auf“**.
   Titel z. B. `Deebot`, Symbol `mdi:robot-vacuum` → **Erstellen**.
2. Das neue Dashboard öffnen → oben rechts **Stift** (Bearbeiten) → **⋮ → Raw-Konfigurationseditor**.
3. Den gesamten Inhalt löschen und [`deebot-dashboard.yaml`](deebot-dashboard.yaml) einfügen.
4. Die Platzhalter anpassen (siehe unten) → **Speichern** → Editor schließen.

## Platzhalter anpassen

### 1. Geräte-ID (2 Stellen)

Die Karte und der Sensor „Letztes Ereignis“ haben eine Entitäts-ID mit der Ecovacs-Geräte-ID.

1. **Einstellungen → Geräte & Dienste → MQTT → Gerät „Deebot“** öffnen.
2. Die Entität **„Karte“** anklicken → Zahnrad → Entitäts-ID ablesen, z. B.
   `image.abc123xyz_bridge_karte`.
3. Im Raw-Editor `GERAETE_ID` an beiden Stellen durch den Teil vor `_bridge_karte`
   ersetzen (im Beispiel `abc123xyz`).

### 2. Räume

Im Abschnitt **„Räume reinigen“** stehen Beispielkacheln für Wohnzimmer, Küche, Flur und
Badezimmer. Die Entitäts-IDs entstehen aus den Raumnamen in der Ecovacs-App:

- `switch.deebot_<raum>_auswahlen`: Raum auswählen
- `button.deebot_<raum>_reinigen`: Raum sofort reinigen

Umlaute fallen dabei weg (`Küche` → `kuche`, `Büro` → `buro`). Die echten IDs stehen unter
**Einstellungen → Geräte & Dienste → MQTT → Gerät „Deebot“**. Nicht passende Kacheln
löschen oder anpassen, weitere Räume nach demselben Muster ergänzen.

Bedienung im Dashboard: **Tippen** wählt einen Raum aus, **lange drücken** reinigt nur
diesen Raum sofort. „Ausgewählte reinigen“ startet alle ausgewählten Räume.

### 3. Anderer Gerätename

Das Dashboard geht vom Standard-Gerätenamen `Deebot` aus (Option `robot_name`). Wer einen
anderen Namen eingestellt hat, ersetzt im Raw-Editor `deebot_` durch den eigenen Namen in
Kleinbuchstaben (z. B. `saugi_`). Den Bridge-Status-Text `Verbunden: Deebot` im Überblick
entsprechend anpassen.

## Hinweise

- Die Diagnose-Ansicht zeigt IP-Adresse und WLAN-Namen des Roboters. Wer Screenshots
  teilt, sollte diese Ansicht weglassen.
- Entitäten, die das eigene Modell nicht hat, erscheinen als „nicht verfügbar“. Die
  Kachel kann man einfach löschen.
