# MeshCore OnAir Desktop-Design

Die freigegebene Desktop-Live-Ansicht ist die Referenz für alle weiteren Desktop-Redesigns. Ihre Farbwerte, Schriftgrößen, Abstände und Zustände sind in [`static/style.css`](static/style.css) im Abschnitt „Desktop design tokens and opt-in components“ definiert. Das Markup in [`static/index.html`](static/index.html) zeigt die Verwendung im Live View und im gemeinsamen Kopfbereich.

## Farben und Themes

Die `--ui-*`-Variablen sind die gemeinsame Quelle für beide Desktop-Farbschemata. Dunkel ist der CSS-Grundwert. `html[data-theme="light"]` setzt die hellen Farbwerte. Der vorhandene [Theme-Schalter](static/theme.js) verwaltet die Auswahl für die gesamte Seite. Verwende die semantischen Namen in Komponenten und ändere Farbwerte zentral.

| Rolle | Tokens | Einsatz |
| --- | --- | --- |
| Fläche und Text | `--ui-canvas`, `--ui-surface`, `--ui-ink`, `--ui-muted` | Seitenfläche, Inhaltsfläche, Text, Hinweise |
| Begrenzungen und Interaktion | `--ui-rule`, `--ui-control-border`, `--ui-press` | Trennlinien, sichtbare Steuerelementgrenzen, Hover und hervorgehobene Flächen |
| Primäraktion und Auswahl | `--ui-accent`, `--ui-mint` | Petrol/Türkis für Fokus, aktive Tabs, Primäraktionen und verbundenen Status |
| Funkrollen | `--ui-repeater`, `--ui-observer` | Petrol/Türkis für Repeater, Violett für Observer |
| Empfangspfad | `--ui-path`, `--ui-path-surface` | Blaue Hop-Markierungen und Richtungspfeile mit eigener Hinterlegung für die Hops |
| Signalqualität | `--ui-signal-weak`, `--ui-signal-medium`, `--ui-signal-good` | Rot, warmes Ocker und Petrol/Türkis für die vorhandenen SNR-Stufen |
| Warnung | `--ui-warning` | Getrennte Verbindung oder pausierte Ansicht zusammen mit Statuswortlaut |

Die SNR-Farbe ergänzt den Zahlenwert in dB und die Balken. Die bestehenden Stufen liegen unter −2 dB, von −2 bis einschließlich 0 dB und über 0 dB. Bei fehlendem Messwert steht ein Gedankenstrich. Farben für Funkrollen ergänzen die belegte Identität und Beschriftung. Die Zuordnung von Observer, RSSI und SNR bleibt auch bei mehreren Empfängen pro Paketgruppe zeilengleich.

## Typografie und Abstände

- Oberfläche und Bedienelemente verwenden die Systemschrift `--ui-sans`, regulär 13 px bei Zeilenhöhe 1,45. `--ui-type-small` definiert 12 px für kompakte Tabellenüberschriften, Tabs und technische Textteile.
- Zeit, Hashes, Routenwerte und Messwerte verwenden `--ui-mono`. Zahlen in Messwerten und Zählern verwenden tabellarische Ziffern.
- `--ui-gutter` gibt den seitlichen Abstand vor. Er beträgt regulär 22 px und im vertikalen Kompaktmodus 12 px. `--ui-space-xs`, `--ui-space-sm` und `--ui-space-md` stehen für 6, 8 und 10 px. `--ui-radius` rundet Bedienelemente und Tabellenrahmen mit 6 px ab.
- Die reguläre Mindesthöhe eines Desktop-Steuerelements beträgt 32 px, im vertikalen Kompaktmodus 25 px. Die vorhandenen Touch-Regeln definieren die Maße für kleinere Breiten.

## Komponenten

Die Desktop-Klassen werden am jeweiligen Element ergänzt. Bestehende IDs, Beschriftungen, Rollen und Zustände bleiben die Schnittstelle für das Verhalten.

| Klasse | Verwendung |
| --- | --- |
| `ui-panel` | Grundschrift, Textfarbe und Hintergrund für ein modernisiertes Panel |
| `tabs ui-tabs` | Gemeinsame Navigation mit `role="tablist"`. Die Auswahl wird durch `aria-selected` dargestellt. Die bestehende Tastatursteuerung sorgt für den sichtbaren aktiven Tab. |
| `ui-control` | Buttons, Eingabefelder und Dropdowns mit einheitlichem Rahmen und sichtbarem Tastaturfokus |
| `ui-control ui-control-primary` | Petrolfarbener primärer Button. Der Pausenbutton ergänzt seinen eigenen gedrückten Zustand. |
| `ui-filters` | Umbruchfähige Filterzeile für Labels und Steuerelemente. Verwende bestehende Zuordnungen über `for` und `aria-describedby` weiter. |
| `ui-table-scroll` und `ui-table` | Scrollrahmen und semantische Tabelle mit fixiertem Kopf und feinen Zeilentrennern. Der Live View ergänzt seine eigenen Spaltenbreiten, Empfangszeilen und Detailsektionen. |
| `ui-status` | Statusanzeige mit lesbarem Wortlaut. Die vorhandenen Zustandsklassen `online` und `offline` bestimmen die Farben. Der MQTT-Status nutzt das vorhandene Element `#connection` mit denselben Regeln. |

Statusmeldungen behalten ihre bestehende Live-Region, sofern vorhanden. Tabellen verwenden `thead`, `th` und `tbody`. Spalten mit technischen Daten bleiben erreichbar, auch wenn horizontales Scrollen nötig ist. Größen, Inhaltsumbrüche und Detailzustände gehören zur jeweiligen Ansicht.

## Breakpoints

Die Desktop-Komponenten greifen ab **951 CSS-Pixeln Breite**. Live wechselt bei maximal **650 CSS-Pixeln Höhe** in den vertikalen Kompaktmodus. Titel, Verbindung und Steuerelemente teilen sich eine Zeile. Darunter scrollt die einzeilige Navigation bei Bedarf horizontal. Die Tabelle behält ihren Scrollbereich und den fixierten Kopf.

Die vorhandenen Regeln für Breiten bis 950 und 700 CSS-Pixel, kurze Querformate bis 950 × 500 CSS-Pixel und Safe Areas gelten weiterhin. [Responsive Design](docs/responsive-design.md) dokumentiert deren Geometrie und Touch-Verhalten.

## Einsatz in Folgephasen

- Übernimm die Klassen pro freigegebener Ansicht. Die gemeinsamen Desktop-Bedienelemente und der Live View nutzen sie bereits. Bestehende Panels behalten bis zu ihrer jeweiligen Freigabe ihre bisherigen Selektoren und Farbtokens.
- Halte fachliche Zustände, Signalgrenzen und WebSocket-Verhalten in der jeweiligen bestehenden Implementierung. CSS bestimmt die Darstellung dieser Zustände.
- Vergleiche beide Themes vor und nach einer Änderung. Prüfe normale Desktop-Größen, mindestens ein niedriges Desktop-Fenster und die bestehenden schmalen beziehungsweise kurzen Querformate. Teste Fokus, Tab-Navigation und Scrollen mit gefüllten Ansichten.

## Mein OnAir

Der Stern in der Werkzeugleiste öffnet den Dialog für Startansicht,
Favoriten und die Filter der aktuellen Ansicht. Ein gefüllter Stern
markiert den aktuellen Favoriten. Der Dialog verwendet die gemeinsamen
Oberflächenfarben und Steuerelemente. Filter lassen sich mit der Eingabetaste
benennen und speichern. Escape schließt den Dialog.
