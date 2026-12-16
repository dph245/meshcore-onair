# OnAir – Übergabe vom 16.12.2026

## Stand vor der Übergabe

Git-Aufnahme um 10:00:38 MEZ auf `main`, Upstream `github/main`,
HEAD `e7044c596dcf4125851b1ada38cacb4ce0b242df`. Index unverändert,
keine unversionierten Dateien. Im Arbeitsbaum waren folgende Dateien geändert.

- [README](README.md) und [Projektstand](PROJECT_STATUS.md)
- [Web](onair_web.py), [Archiv](onair_archive.py) und [Nachrichtenprojektion](onair_mobile_archive.py)
- [Channels](static/channels.js) und [Styles](static/channels.css)
- [Chromium-Test](tests/browser_channels.py) und [Archivtests](tests/test_mobile_archive.py)

Eigene Änderung im Übergabeschritt ist die neu angelegte `HANDOFF.md`.
Der Nutzer hat Dokumentation, Übergabe, Commit und Push beauftragt.
Diese Aufnahme liegt vor Commit und Push. Die spätere Commit-ID lässt
sich mit `git log -1 -- HANDOFF.md` feststellen.

## Ergebnis und Entscheidungen

Der Nutzer wünscht den Desktop-Verlauf wie im Messenger, neue Nachrichten
unten und Karte und Pfadverlauf untereinander, beide vergrößerbar.
Die vergrößerte Ansicht zeigt vollständige Namen. Direktlinks für die
18 Tabs und einzelne Kanäle sind im Ausgangscommit bereits enthalten.
Siehe [Navigation](static/app.js) und [Bedienung](README.md).

Im aktuellen Arbeitsstand bleibt pro Präfix, Auflösungsstatus und
Hop-Position ein gemeinsamer grafischer Knoten. Ein eigener Knoten pro
Empfang machte häufige Pfade unübersichtlich. Eine globale Zusammenfassung
nach Präfix würde wiederholte Hops im selben Pfad verschlucken.
Der Nutzer hat das Bündeln auch für mehrdeutige Hops ausdrücklich gewünscht,
solange die Mehrdeutigkeit sichtbar bleibt. Ein Klick schaltet durch die
Empfänge. Die Archiv-ID verbindet Liste, Karte und Diagramm.

Die Desktop-Topologie fordert zusätzlich `candidates=true` an. Die
Serverprojektion verwendet die bereits gefilterten Repeater-Schlüssel und
prüft die Sichtbarkeit. Der Tooltip nennt aktuelle öffentliche Kandidaten.
Selbst ein einziger sichtbarer Treffer beweist keine historische Identität.
Die mobile Standardantwort und das Schema bleiben unverändert.

## Prüfstand und Grenzen

- Host am 16.12.2026, vor dem Dokumentationsabschluss. 319 Python-Tests
  bestanden. Die oben verlinkten Archivtests prüfen die unveränderte
  Standardantwort und den Schutz ignorierter Kandidaten.
- Chromium mit temporärem SQLite-Archiv und lokaler ASGI-API. Alle sechs
  Kombinationen aus drei Desktopgrößen und zwei Themes bestanden.
  Der erste Tooltip verdeckte ein benachbartes Klickziel. Seitliche
  Platzierung und durchlässige kurze Listen behoben den Fehler im Nachtest.
  Die Deno- und Tab-Tests aus dem [Projektstand](PROJECT_STATUS.md)
  stammen von früheren Zwischenständen. Im Übergabeschritt keine neuen Tests.
- Simulation mit Testempfängen, ohne externe Kartenkacheln und Live-MQTT.
  Keine Emulator-, Hardware- oder realen HF-Prüfungen für diese UI-Änderung.
  Kein Nachweis für das Verhalten auf dem produktiven VPS.
- Kein bestätigter offener Fehler aus den letzten Läufen. Das Verhalten
  besonders langer, scrollbarer Kandidatenlisten ist nicht separat belegt.

## Nächste Schritte

1. Nach Commit und Push die lokale und entfernte `main`-ID abgleichen.
   [AGENTS.md](AGENTS.md) nennt `raspi` als Push-Ziel. Ein Deployment
   ist nicht Teil dieses Auftrags.
2. Empfehlung für die nächste UI-Prüfung mit vielen Kandidaten:
   Die Liste muss in beiden Grafikgrößen scrollbar bleiben. Nach Verlassen
   des Tooltips müssen Nachbarknoten anklickbar sein.
3. Bei einem später beauftragten Deployment die Vorgaben in
   [AGENTS.md](AGENTS.md) beachten. OnAir bleibt passiver MQTT-Subscriber.
   Den Empfang anhand eines neuen Archiveintrags nachweisen.
