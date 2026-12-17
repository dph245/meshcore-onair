# OnAir Mobile

Die Smartphone-Oberfläche lebt in [static/mobile](static/mobile/).
Sie nutzt die öffentlichen OnAir-Daten und hat eigene Navigation, Darstellung
und Theme-Auswahl. Der [Desktop](DESIGN_SYSTEM.md) bleibt unabhängig.

## Aufbau und Navigation

- Die App nutzt die dynamische Bildschirmhöhe und maximal 38 rem Breite.
  Kopfzeile und untere Navigation bleiben sichtbar. Nur die Mitte scrollt.
  Die Abstände berücksichtigen die sicheren Bildschirmränder des Geräts.
- Die Kopfzeile zeigt die Marke oder Zurück und den Titel sowie den
  Verbindungsstatus. Ein Status hat immer einen Text.
- Die fünf gleich breiten Plätze sind Kanäle, Live, Karte, Mesh und Mehr.
  Jeder Eintrag kombiniert Symbol und Text und ist mindestens 48 px hoch.
  Der aktive Bereich erhält eine mintfarbene Fläche und `aria-current`.
- `/mobile/meshlive` zeigt beobachtete Strecken durchgezogen in Petrol und
  rekonstruierte gestrichelt in Orange. Die Karte reagiert auf Antippen von
  Nodes und Strecken. Der Sparmodus startet bei reduzierter Bewegung im
  Betriebssystem automatisch. Ohne aktive Animation läuft keine Zeichenschleife.
- `/mobile` öffnet die gewählte Startansicht, standardmäßig die Kanalliste.
  `/mobile/channels` öffnet immer die Kanalliste. Der Stern je Kanal ist
  ein separater Schalter mit Auswahlzustand. Favoriten stehen oben.
  Benannte Filter in Live und Archiv liegen im jeweiligen Filterdialog.
  Kanal, Nachricht
  und Ausbreitung bleiben im Browserverlauf der Kanalansicht.
  `/mobile/more` öffnet Mehr, `/mobile/settings` die Einstellungen.
  Zurück folgt dem Verlauf innerhalb der App. Beim direkten Einstieg in die
  Einstellungen führt Zurück zu Mehr und von dort zur Kanalliste.
- `/mobile/live` verwendet kompakte Karten für Paketgruppen. Die Typen sind
  beschriftet und farblich unterschieden. SNR bleibt in dB sichtbar, ergänzt
  durch einen, zwei oder drei Balken für unter −2, −2 bis 0 und über 0 dB.
  Fehlende Messwerte erhalten einen Gedankenstrich. Filter und Details öffnen
  sich als modale Bereiche am unteren Rand mit eigenem Scrollbereich.
- `/mobile/map` nutzt die gesamte Fläche zwischen Kopf und Navigation.
  Die Karte gruppiert Nodes in 44-Pixel-Zellen. R, C, RS und S
  stehen für Repeater, Companion, RoomServer und Sensor. Historische Repeater
  haben eine gestrichelte Umrandung. Die Detailkarte lässt sich durch
  Wischen oder Tippen auf den Griff vergrößern. Die Übersicht passt sich bei
  Drehung an, ein individuell gewählter Ausschnitt behält seine Zoomstufe.
- „Mehr → Archiv“ öffnet `/mobile/archive`. Suche und Filter bleiben ab
  560 px Höhe beim Scrollen sichtbar. Die Karten verwenden die Darstellung
  von Live mit lokalem Empfangsdatum und Uhrzeit. Jede Karte steht für einen
  einzelnen Empfang. Die Details öffnen über der Liste und erhalten die
  Leseposition.
- „Mehr“ öffnet auch Repeater, Observer und Netzwerkstatus. Repeater und
  Observer nutzen durchsuchbare, aufklappbare Karten mit umbrechenden IDs.
  Die Statusansicht stellt Zahlen rechts neben die Beschriftung.
  Das gemeinsame Skript lädt erst beim ersten Aufruf einer dieser Ansichten.
- Neue Ansichten erhalten eine explizite Serverroute und müssen bei direktem
  Aufruf und Neuladen funktionieren. Ausstehende Abrufe beim Ansichtswechsel
  abbrechen. Verdeckte Ansichten dürfen den sichtbaren Inhalt nicht ersetzen.

## Darstellung

[mobile.css](static/mobile/mobile.css) definiert die Farben für beide Themes.
Systemschrift, tabellarische Zeitangaben und sichtbarer Tastaturfokus bleiben
erhalten. `--surface` und `--bg` trennen Bereiche, `--ink` und `--muted`
unterscheiden Haupttext und Zusatzinformationen. `--rule` trennt Zeilen.
Für Auswahl gelten `--accent` auf `--mint`, beim Drücken `--press`.
Die Theme-Auswahl kennzeichnet den aktiven Wert zusätzlich mit Haken und
`aria-pressed`. Systemänderungen gelten nur bei „Wie auf dem Gerät“.
Ohne verfügbaren Browserspeicher gilt die Wahl bis zum Neuladen.

## Startbildschirm und Verbindungsabbrüche

Das [Manifest](static/mobile/manifest.webmanifest) verwendet den Kanalstart
`/mobile`. Das App-Symbol greift die Signalbalken aus der Kopfzeile auf.
Die Browserfarbe folgt der aktiven Darstellung. Im schmalen Querformat
stehen Symbol und Text nebeneinander, mit mindestens 44 px Bedienhöhe.
Unter „Mehr“ stehen das Installationsangebot oder Hinweise zum Browsermenü.

Die Kanalliste lädt Karte, Mesh-Modell, Mesh-Animation und Archivrecherche
erst beim Öffnen der jeweiligen Ansicht. Bei einem Ladefehler ist ein neuer
Versuch möglich. Der [Service Worker](static/mobile/worker.js) behandelt nur
mobile Navigation. Er hält keine Kopien öffentlicher Empfangsdaten vor.

## Abnahme

Mit temporärem Archiv die Touch-Abläufe in beiden Themes bei 360, 393 und
430 px Breite prüfen, auch mit verkürzter Höhe. Zurück, Neuladen, Fokus,
Leseposition und horizontales Überlaufen kontrollieren. Für die Kanäle
zusätzlich den Live-Abgleich testen.

```sh
PYTHONPATH=. .venv/bin/python tests/browser_mobile_archive.py
PYTHONPATH=. .venv/bin/python tests/browser_mobile_live.py
PYTHONPATH=. .venv/bin/python tests/browser_mobile_packets.py
PYTHONPATH=. .venv/bin/python tests/browser_mobile_map.py
PYTHONPATH=. .venv/bin/python tests/browser_mobile_mesh.py
PYTHONPATH=. .venv/bin/python tests/browser_mobile_search.py
PYTHONPATH=. .venv/bin/python tests/browser_mobile_pwa.py
PYTHONPATH=. .venv/bin/python tests/browser_mobile_network.py
PYTHONPATH=. .venv/bin/python tests/browser_personal.py
```


Auf einem Smartphone zusätzlich Installation über HTTPS, Start vom Symbol,
App-Wechsel und Wiederaufnahme prüfen. Bei Netzverlust offline neu starten
und nach Wiederverbindung erneut laden. Karten und Suchdialoge im Hoch- und
Querformat mit Bildschirmtastatur testen. Für Messungen von Datenvolumen und
Akkuverbrauch identische Zeiträume mit vergleichbarer Netzaktivität wählen.
