# Deebot Bridge

Ecovacs Deebot über die Ecovacs-Cloud nach Home Assistant (MQTT Discovery).

- Login über den neuen login2-Ablauf (DeebotUniverse/client.py PR #1920), Bestätigungscode in HA
- Hardware-Zuordnung für noch unbekannte Modelle (T90S: `833gj5=k2iwaq`)
- Karte im Stil der Ecovacs-App: Räume, Bodenart, Wände, Türen, Teppiche, Sperrbereiche, Fahrspur
- Steuerung, Räume (Einzelknöpfe + Mehrfachauswahl), Einstellungen, Station, Sensoren, Wartung
- Live-Video über Ecovacs Kinesis/WebRTC (Modul aus home-assistant-ecovacs-live, MIT)

## Live-Video

1. Live-View-PIN aus der Ecovacs-App in der Konfiguration eintragen.
2. Add-on starten. Im Add-on-Log stehen die MJPEG-Adressen mit Zufallstoken:
   `http://<add-on-hostname>:8099/<token>/stream.mjpg` und `…/snapshot.jpg`.
3. In HA die Integration „MJPEG IP Camera“ mit diesen Adressen einrichten.
4. „Live-Video starten“ drücken.

Die Adresse ist ein Geheimnis: Wer sie kennt, sieht die Kamera, solange das Live-Video läuft.
Port 8099 im Reiter „Netzwerk“ nicht freigeben, HA erreicht ihn intern.
Optional „Kamera auch per MQTT“ einschalten (1 Bild/s über MQTT).

## Sicherheit

- **MQTT absichern.** Die Bridge spricht über MQTT mit HA (Karte, Befehle, optional Kamerabilder).
  Jeder mit MQTT-Zugang kann mitlesen und Befehle senden. Beim Mosquitto-Add-on dürfen sich
  standardmäßig alle HA-Benutzer anmelden. Empfehlung: Zugriffsliste anlegen
  (Mosquitto → Dokumentation → „Access Control Lists“), z. B. `/share/mosquitto/accesscontrollist`:

  ```text
  user addons
  topic readwrite #

  user homeassistant
  topic readwrite #

  # weitere eigene MQTT-Benutzer: alles außer der Bridge
  user MEIN_MQTT_BENUTZER
  topic deny deebot_bridge/#
  topic readwrite #
  ```

  Ungenutzte Ports (1883/1884) im Mosquitto-Reiter „Netzwerk“ leeren.
- **Rohbefehle** (beliebige Ecovacs-Befehle) sind standardmäßig aus. Nur zur Diagnose einschalten.
- **Debug-Log / Karten-Diagnose** enden nach 30 Minuten automatisch. Das Debug-Log enthält Tokens.
- Fremdcode wird beim Build von festen Commits geladen und per Prüfsumme geprüft,
  Python-Pakete haben feste Versionen.
- Anmeldedaten, Geräte-ID und MJPEG-Token liegen in `/data/state.json` des Add-ons.
