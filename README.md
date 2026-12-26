# Rouvy zu Garmin

Home-Assistant-Integration, die Rouvy-Fahrten in Garmin Connect automatisch durch
eine Kopie ersetzt, in der TrainingPeaks Virtual als Aufzeichnungs-App steht.
Fahrdaten und Name bleiben gleich.

Voraussetzungen: die Integration
[Garmin Connect](https://github.com/cyberjunky/home-assistant-garmin_connect)
(ihr Login wird mitbenutzt) und der aktive Sync von Rouvy zu Garmin.

## Bedienung

- **Schalter „Automatisch umwandeln“**: nach der Einrichtung an.
- **Sensor „Status“**: was zuletzt passiert ist, Fehler stehen im Attribut `message`.

## Ablauf

1. Jede Minute in den schon geladenen Daten der Garmin-Integration nach
   Aktivitäten suchen, deren Name mit „ROUVY“ beginnt. Wie schnell eine neue Fahrt
   auftaucht, hängt vom Abfrageintervall der Garmin-Integration ab.
2. Datei herunterladen. Steht Rouvy nicht als App darin, passiert nichts.
3. Original nach `/config/garmin_activities/` sichern.
4. Umgewandelte Kopie hochladen. Lehnt Garmin sie als Duplikat ab, wird erst das
   Original gelöscht und dann hochgeladen.
5. Namen übernehmen, Original löschen, falls noch vorhanden.

Schlägt das Hochladen nach dem Löschen fehl, wird das Original wieder hochgeladen.
Nach drei Fehlversuchen wird eine Fahrt in Ruhe gelassen, bis der Schalter aus- und
wieder eingeschaltet oder Home Assistant neu gestartet wird.

Umbenennen und Löschen nutzen interne Methoden der Bibliothek `ha-garmin` und
können nach deren Update ausfallen. Das wird geprüft, bevor etwas geändert wird.

## Tests

    python -m unittest discover -s tests
