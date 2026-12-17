# Projektstand

[Roadmap für Desktop und Mobile](ROADMAP.md)

## Sprint 17 – Datenbank und Sicherung

Stand 17.12.2026. Der [Admin-Export](README.md#datenbank-und-sicherung)
kopiert das SQLite-Archiv im Hintergrund, prüft die eigenständige Kopie,
komprimiert sie und stellt eine sitzungsgebundene Datei mit SHA-256 bereit.
Kein Schemawechsel. Sprint 18 (Restore) und der optionale Sprint 19
(Automatisierung) stehen in der Roadmap. Sprint 9 läuft parallel weiter.

330 Python-Tests bestanden. [Backup-Tests](tests/test_admin_backup.py)
prüfen den festen WAL-Stand trotz gleichzeitigem Commit, eine veränderte
Kopie, Speicherknappheit, Kompressionsfehler, konkurrierende Aufträge,
Abmeldung, Downloadabbruch und Ablauf. [Admin-HTTP](tests/test_admin.py)
prüft Sitzungsbindung, Origin und CSRF. Lokales HTTPS mit Chromium und
temporärem Archiv bestätigte Download, Prüfsumme und Integrität nach dem
Entpacken. Separater Passkey-Test mit virtuellem Authenticator bestanden.
Keine Lastmessung am Produktivarchiv, kein VPS-Test und kein MQTT-Livetest.
Bekannte SQLite-ResourceWarnings der Admin-Historie bestehen fort.

## Sprint 16 – Personalisierung

Stand 17.12.2026. [Mein OnAir](README.md#persönliche-einstellungen)
verwaltet Desktop-Favoriten für Tabs und Kanallinks sowie gespeicherte
Filter in Live, Archiv, Repeater, Observer und Channels. Mobil gibt es
Kanalsterne und Vorlagen in Live und Archiv. Die Startansichten für
`/` und `/mobile` sind unabhängig. Direkte Links haben Vorrang. Speicherung
lokal im Browser, ohne Schemawechsel oder neue Datenquelle.

324 Python-Tests und 18 Deno-Skripte bestanden. Chromium mit lokalen
Testdaten prüfte alle 19 Desktop-Links, neun Fenstergrößen, Live-Filter,
alle acht mobilen Regressionstests und [Personalisierung](tests/browser_personal.py).
Nach dem letzten Feinschliff am Favoritendialog bestanden der
Personalisierungstest, die sieben Asset-Tests und die Deno-Skripte erneut.
Bekannte SQLite-ResourceWarnings der Admin-Historie bleiben offen.
Sprint 9 läuft parallel weiter. Keine Messungen an physischen Geräten.

## Sprint 15 – Mobile Erweiterungen

Stand 17.12.2026. „Mehr“ führt zur mobilen Netzübersicht
mit Repeatern, Observern und Netzwerkstatus. Die Repeater-Karten nutzen
`/api/repeaters`. Die beiden anderen Ansichten verwenden den vorhandenen
Delta-WebSocket mit neuem Snapshot beim Wechsel. Kein Schemawechsel und
kein zusätzlicher MQTT-Subscriber.

324 Python-Tests und alle acht mobilen Chromium-Skripte bestanden.
[Der neue Touch-Test](tests/browser_mobile_network.py) verwendet lokale
ASGI-Routen und simulierte Empfangs- und WebSocket-Daten. Er prüft beide
Themes bei 320, 360, 393 und 430 px, darunter 360 × 480 px, lange IDs,
gleichnamige Observer, Profilübernahme und Snapshot-Ersatz, Fehler und
Wiederholung, Überlauf sowie Abrufabbruch bei simulierter Unsichtbarkeit
und beim Ansichtswechsel. Die SQLite-ResourceWarnings der Admin-Historie
bleiben offen. Sprint 9 läuft parallel weiter. Keine Messung am
Produktivarchiv, auf Smartphones oder über reale HF.

## Sprint 14 – Netzwerk-Dashboard

Stand 17.12.2026. Der neue Desktop-Tab `/dashboard` zeigt archivierte
Empfänge über 2, 6 oder 24 Stunden, Observer-Kontakte, Pakettypen im
Live-Puffer und Betriebszähler. Die Balken verlinken auf die Archivsuche.
Bestehende öffentliche Zeitverteilung und WebSocket-Daten werden verwendet.
Kein zusätzlicher Datenpfad, kein Schemawechsel. Sprint 9 läuft parallel.

324 Python-Tests und 18 Deno-Skripte bestanden. Chromium prüfte alle 19
Direktlinks, neun Fenstergrößen und mit lokalen Testdaten beide Themes,
Zeitfenster, Archivwechsel, Pause, leere Ergebnisse und Fehlerzustände.
Keine Messung am Produktivarchiv. Die bekannten SQLite-ResourceWarnings
in der Admin-Historie traten weiterhin auf.

## Sprint 13 – Kartenintegration

Stand 17.12.2026. Die Desktop-Karte bietet eine Auswahl mit Public Key,
kopierbarem Direktlink und Wechsel zu aktuellen oder archivierten
Repeater-Empfängen. Gültige Repeater-ADVERTs in Live und Archiv sowie
beide Endpunkte einer historischen TRACE-Strecke verlinken auf die aktuelle
Karte. Die Empfangskarte einzelner Archivpakete bleibt eigenständig.
Keine Änderungen an MQTT, Archivschema, APIs oder der mobilen Oberfläche.

18 Deno-Skripte und lokale Chromium-Prüfungen für Kartenauswahl, historische
Standorte, DX, TRACE, Archiv, Live-Filter und Repeater-Verlauf bestanden.
Kartenprüfung mit simulierten Kacheln und bis zu 1 600 synthetischen Nodes.
Direktlinks mit Neuladen, ungültigen Präfixen, simulierter Zwischenablage,
manuellem Kopieren und fehlenden Empfangsbelegen geprüft. Kein VPS-Test.

## Sprint 12 – Live View

Stand 17.12.2026. Suche nach Inhalt, Kanal, Kennungen und Hash sowie
Auswahl nach Pakettyp und Route. Alle Filter gelten je Empfang. Die
Gruppenübersicht zählt bekannte Observer und zeigt den besten SNR der
sichtbaren gespeicherten Empfänge. Über „Nur diesen Observer“ lässt sich
die Auswahl eingrenzen. Empfangsweg und Paketbytes stehen auf breiten
Bildschirmen nebeneinander. Keine Änderungen an WebSocket, MQTT oder Archiv.

18 Deno-Skripte und Chromium-Tests für Live-Filter, Live-Rendering, responsive
Darstellung und Mesh Live mit lokalen Daten bestanden. Der Payload-Test
prüft den aktuellen Archivcontainer. Nach einem Timeout wartet der
Mesh-Live-Test beim manuellen Knoten nach dem Snapshot auf die abgeschlossene
Knotenaktualisierung. Auch der unveränderte Sprint-11-Stand bestand im
separaten Gegenlauf. Kein Test am Produktivsystem.

## Sprint 11 – Observer und A/B-Vergleich

Stand 17.12.2026. Suche nach Name und ID, Kontakt- und Profilfilter,
aufklappbare Messzeiten und direkte Paarwahl im Observer-Tab.
Archivvergleich mit Gesamtzahlen für gemeinsame und einseitige Empfänge.
Vollständige HEX-IDs werden bei der Auswertung zusammengeführt. Kurze IDs,
Rohdaten, WebSocket-Format und Archivschema bleiben unverändert.

324 Python-Tests bestanden (ResourceWarning zu SQLite-Verbindungen in der
Admin-Historie). Deno für Observer und Noise sowie Chromium für Observer,
Live-Rendering und responsive Oberfläche mit Testdaten bestanden. Kein
Produktivtest. Mobile Praxistests aus Sprint 9 weiter offen.

## Sprint 10 – Repeater-Übersicht und Empfangsdetails

Stand 17.12.2026. Erster Ausbauschritt mit lokaler Suche, Empfangsfilter,
Trefferzahl, Observer-Anzahl und empfangenen Kennungen. Die Detailansicht
verbindet die RSSI-Verläufe mit Karte oder Prefix-Explorer. Bei vollständigem Schlüssel laden zwei aufklappbare Bereiche RF-Berichte
und richtungsgetrennte TRACE-Strecken über je einen lesenden Endpunkt.
[Bedienung und Grenzen](README.md) gelten auch für archivierte Repeater.
Keine Änderungen an MQTT, Archivschema oder Schreibpfad.

323 Python-Tests und der Deno-Test für die Repeater-UI bestanden.
Chromium mit Testdaten für Repeater (beide Themes), Verlauf und RF-Nachbarn
bestanden. Geprüft wurden unter anderem die Zuordnung der Gegenrichtung,
fehlende Messungen, Retained-Berichte, Nachladen erst beim Öffnen und der
Erhalt bei Aktualisierungen. Keine Messung am Produktivarchiv.
Sprint 9 läuft parallel, die Gerätetests aus Sprint 8 bleiben offen.

## Sprint 8 – Mobile Installation und Bedienung

Stand 17.12.2026. [OnAir Mobile](static/mobile/index.html) mit Manifest,
App-Symbolen, Startbildschirm-Aktionen und Installationsangebot unter Mehr.
Der Service Worker liefert eine Offline-Hinweisseite ohne eigenen Datencache.
Die Kanalliste lädt drei statt sieben Skripte. Unkomprimierte JavaScript-Größe
beim Start von `/mobile` gegenüber `c0748a8` von 113 408 auf 72 242 Byte
gesunken (−36,3 %). Das betrifft die initialen Skripte, keine Messung von
Mobilfunkverkehr oder Ladezeit. Kompaktere Navigation im Querformat.

322 Python-Tests und sieben mobile Chromium-Skripte bestanden.
Der [PWA-Test](tests/browser_mobile_pwa.py) nutzte ein temporäres reguläres
Chromium-Profil, einen lokalen Server mit deaktiviertem MQTT-Start und
temporäres SQLite. Chromium meldete keine Installationshindernisse. Geprüft
wurden Manifest, Icons, Direktzugriffe, Service-Worker-Bereich, Offline-Start,
Nachladen nach Verbindungsfehler und Rückkehr ins Archiv.
Kein Android-Gerät über ADB verbunden. Installation auf einem Smartphone,
öffentlicher HTTPS-Proxy und Verbrauchsmessungen am Gerät bleiben offen.

## Observer-Schlüssel im Archiv und Repeater-Tab

Stand 17.12.2026. Vollständige 64-stellige Hex-Schlüssel erscheinen in
Großbuchstaben. Archivsuche und Zeitverteilung erfassen die gespeicherten
Varianten über das Observer-Verzeichnis und den Index `packets_origin_id`.
Der Repeater-Tab vereint die Signalwerte, die Verdichtung und die RSSI-Kurven
je Schlüssel. Empfangsreihenfolge, Rohdaten und sonstige IDs bleiben erhalten.
322 Python-Tests, Deno für Observer und Repeater sowie Chromium für Desktop-Archiv
und Repeater-Verlauf bestanden mit Testdaten.

## Sprint 7 – Desktop-Archiv Plus

Stand 17.12.2026. [Archiv](static/app.js) mit exaktem Observer-Filter,
teilbaren Suchlinks und Zeitverteilung über alle passenden Empfänge bis
zur neuesten Treffer-ID. Die [Abfrage](onair_archive.py) verwendet dieselben
öffentlichen Filter wie die Trefferliste. Für die Verteilung prüft der
SQLite-Fortschrittshandler ein Zeitbudget von fünf Sekunden.
Die Empfangskarte einzelner Flood-Pakete teilt die historische
[Positionsauflösung](onair_mobile_archive.py) mit der Kanalansicht.
Bedienung und API stehen in der [README](README.md). Keine Änderungen
an MQTT, Datenbankschema oder WebSocket.

320 Python-Tests bestanden. Chromium prüfte Desktop-Archiv und Channels
bei 1024 × 768, 1440 × 900 und 1920 × 1080 jeweils hell und dunkel,
außerdem Archivstatistik, mobile Suche und responsive Darstellung aller
18 Tabs. Der Archivtest prüft 52 Treffer bei 50 geladenen Karten, den
Suchlink nach Neuladen und die Leaflet-Einzelkarte. Temporäre SQLite-Daten,
kein Live-Broker, keine externen Kacheln oder Messungen am Produktivarchiv.

## Sprint 6 – Mobiles Archiv

Stand 17.12.2026. [Archivrecherche](static/mobile/archive.js) über Mehr
oder `/mobile/archive`. Explizite Suche mit Zeitraum, Typ und Kanal,
30 einzelne Empfänge pro Seite und gemeinsame Kartendarstellung mit
[Mobile Live](static/mobile/live.js). Die vorhandene öffentliche Suche
`/api/archive` bleibt unverändert. Keine Änderung an MQTT, Archivschema,
Desktop oder WebSocket-Format.

319 Python-Tests, Desktop-Archiv und alle sechs mobilen Chromium-Skripte
bestanden. Der [Suchtest](tests/browser_mobile_search.py) prüfte die ASGI-App
mit temporärem SQLite-Archiv bei 320, 393 und 430 px Breite in beiden Themes.
Abgedeckt sind gleiche Hashes, Zeitgrenzen, ungültige Zeiträume, leere Treffer,
Leseposition, JSON, Nachladen nach HTTP 503 und geänderte öffentliche
Sichtbarkeit. Kein physisches Gerät und keine Produktivdatenbank.

## Sprint 5 – Mobile Mesh Live

Stand 17.12.2026. [Mesh Live](static/mobile/mesh.js) unter `/mobile/meshlive`
verwendet das unverändert ausgelagerte [Desktop-Modell](static/meshlive-model.js).
Der aktive Bereich nutzt den bestehenden Delta-Stream und die öffentliche
MeshLive-Kartenabfrage. Keine Änderung an MQTT, Archivschema oder Datenformat.
Bedienung und Grenzen stehen in der [README](README.md).

319 Python-Tests, vier Deno-Modelltests, Desktop-MeshLive und fünf mobile
Chromium-Skripte bestanden. Der [Mesh-Test](tests/browser_mobile_mesh.py)
prüfte 320, 393 und 430 px in beiden Themes mit temporärem SQLite-Archiv,
lokalen Testkacheln und simulierten WebSocket-Nachrichten. Geprüft wurden
auch Antippen der Strecke, Filter, Pause, Hintergrund, Snapshot, Wechsel
der öffentlichen Sichtbarkeit und Navigation zwischen Live und Mesh.

In den ersten 700 ms zeichnete Chromium im Test 23 Bilder, im Sparmodus 8.
Das ist keine Messung des Akkuverbrauchs. Zur Einordnung des Datenvolumens
ergaben 500 verschiedene synthetische Gruppen mit je einem Empfang aus
`browser_meshlive.packet` über `PacketStore` einen Snapshot von 699 578 Byte.
Die 500 separaten Deltas umfassten zusammen 361 952 Byte. Unkomprimiertes
UTF-8-JSON mit leerem Status und leerem Rohtext, ohne Kacheln oder
Transportaufwand. Keine Hochrechnung auf den Produktivbetrieb. Gerätetest
mit echtem Broker und Mobilfunk steht aus.

## Sprint 4 – Mobile Netzkarte

Stand 17.12.2026. [Karte](static/mobile/map.js) unter `/mobile/map` mit
Leaflet, gruppierten Markern, Suche, Typ- und Historienfilter, ausziehbaren
Details und optionaler einmaliger Standortanzeige. Die öffentliche Abfrage
`/api/map-nodes` und die gemeinsame Prüfung der Repeater-Präfixe bleiben
maßgeblich. Keine Änderung an MQTT, Archivschema, Desktop oder WebSocket.

319 Python-Tests und die bisherigen drei mobilen Chromium-Skripte bestanden.
Der [Kartentest](tests/browser_mobile_map.py) prüfte die ASGI-App mit
temporärem SQLite-Archiv, lokalen Testkacheln, simuliertem Standort und
WebSocket-Signalen bei 320, 393 und 430 px Breite in beiden Themes.
Geprüft wurden auch kollidierende Präfixe, gleiche Koordinaten, Wischgeste,
Sichtbarkeitswechsel und die Übersicht nach Drehung ins Querformat.
Kein physisches Gerät, kein Live-Broker und keine externen Kartenkacheln.

## Sprint 3 – Mobiler Live-Paketmonitor

Stand 17.12.2026. [Mobile Live](static/mobile/live.js) unter `/mobile/live`
nutzt die vorhandenen sequenzierten Paketdeltas und Snapshots. Die übrigen
mobilen Bereiche bleiben beim Signalstrom. Karten, SNR, Pause, Leseposition,
Filter und Empfangsdetails sind in der [README](README.md) beschrieben.
Keine Änderung an MQTT, Archivschema, Desktop oder WebSocket-Format.

319 Python-Tests sowie beide bisherigen mobilen Chromium-Tests bestanden.
Der [Monitortest](tests/browser_mobile_packets.py) bestand bei 320, 393 und
430 px Breite in beiden Themes. Geprüft wurden unter anderem Gruppenwechsel,
Entfernung aus dem Puffer, Pause, Scrollposition, Suche, JSON, Sequenzlücken,
Sichtbarkeitswechsel und Rückkehr zum Signalstrom. ASGI und simulierte
WebSocket-Meldungen, kein Live-Broker und kein physisches Smartphone.

## Sprint 2 – Mobile Grundlage

Stand 17.12.2026. [Mobiles Designsystem](MOBILE_DESIGN_SYSTEM.md),
untere Navigation und eigene Einstiege für Kanäle, Mehr und Einstellungen.
Der Einstieg `/mobile` bleibt erhalten. Die Theme-Auswahl folgt auf Wunsch
wieder dem Gerät. Live, Karte und Mesh sind sichtbar und noch deaktiviert.
Die neuen Routen liefern die bestehende mobile HTML-Seite aus. Keine Änderungen
an MQTT, Datenschema, WebSocket oder Desktop.

319 Python-Tests bestanden. Chromium mit temporärem SQLite-Archiv und ASGI
prüfte die mobilen Kanäle, Empfangsdetails, Topologie, Navigation und Einstellungen
bei 360 × 780, 393 × 852 und 430 × 932 jeweils hell und dunkel, zusätzlich mit
reduzierter Höhe. Der separate Live-Abgleich der Kanäle mit simulierten
WebSocket-Meldungen bestand ebenfalls. Kein Gerätetest oder Live-Broker.

## Sprint 1 – Desktop-Archiv

Stand 17.12.2026. Unter `/archive` startet „Suchen“ die Recherche, auch
ohne Filter. Typ und Kanal erlauben Vorschläge und freie Eingaben. Die
Schnellwahl bestimmt die letzten 1, 6, 24 oder 168 Stunden zum Suchstart.
Manuelle Zeitangaben verwenden lokale Zeit. Nachladen behält die ursprüngliche
Abfrage und Auswahl bei. Die Treffer bleiben einzelne Empfänge. Das Archiv
verwendet die Live-Darstellung für Pfad und SNR, die vollständigen öffentlichen
Paketdaten stehen unter „Rohdaten · JSON“. Keine Änderung an API, Archivschema,
MQTT oder `/mobile`.

319 Python-Tests bestanden. [Chromium-Archivtest](tests/browser_archive.py)
mit temporärem SQLite-Archiv und ASGI bei 1024 × 768, 1440 × 900 und
1920 × 1080 jeweils hell und dunkel bestanden. Aufruf mit
`PYTHONPATH=. .venv/bin/python tests/browser_archive.py`. Archivstatistik
und responsive Prüfung aller 18 Tabs ebenfalls bestanden. Kein Live-Broker
und keine Messung auf dem Produktivarchiv.

## Desktop-Channels – mehrdeutige Hops

Stand 16.12.2026. [Channels](static/channels.js) bündelt Hops pro
Nachricht nach Präfix, Auflösungsstatus und Position im Pfad. Der Zähler
steht für Empfänge. Klick oder Tastatur schalten durch die einzelnen
Empfänge und synchronisieren Karte und Liste. Die Zuordnung bleibt offen.

Die [Topologieabfrage](onair_mobile_archive.py) liefert bei expliziter
Anforderung öffentliche Kandidaten aus dem aktuellen Repeaterbestand.
Die Standardantwort, die mobile Oberfläche, MQTT und das Datenbankschema
bleiben unverändert. Bedienung und Abfrage stehen in der [README](README.md).

Die Host-Suite bestand mit 319 Tests. [Archivtests](tests/test_mobile_archive.py)
prüfen unter anderem die historische Mehrdeutigkeit bei einem inzwischen
ignorierten Kandidaten. Der [Chromium-Test](tests/browser_channels.py)
bestand in beiden Themes bei 1024 × 768, 1440 × 900 und 1920 × 1080.
Er prüft zwölf Empfänge je unbekanntem und mehrdeutigem Präfix,
die getrennte Darstellung eines wiederholten Präfixes an anderer Position
und die Tooltips in beiden Grafikgrößen. Temporäres Archiv, kein Live-Broker
und keine externen Kartenkacheln.

## Kanal-Direktlinks

Stand 16.12.2026. Die Desktop-Kanalliste verlinkt auf
`/channels/<Kanalname>`. Der Server prüft den dekodierten Namen gegen
die konfigurierten Kanäle. `tests/browser_channels.py` prüft mit
temporärem Archiv Direktaufrufe, Sonderzeichen, Neuladen und den Verlauf
auch bei geöffneter Grafik in drei Größen und beiden Themes.

## Direktlinks zu den Desktop-Tabs

Stand 16.12.2026. Alle 18 Tabs haben eigene URLs. Die Startseite und
`/live` öffnen Live. Der Browser übernimmt den Verlauf und stellt beim
Neuladen den Tab aus der URL wieder her. Die Pfade stehen in der README.
`tests/test_assets.py` prüft die HTTP-Routen einschließlich unbekannter
Pfade. `tests/browser_tab_links.py` prüft Direktaufrufe, Browserverlauf,
Neuladen, Tastatur und Strg-Klick. 319 Python-Tests und 18 Deno-Skripte
bestanden, ebenso die Chromium-Tests für MeshLive und alle 18 Tabs bei
neun Fenstergrößen.

## Phase 5 – Desktop-Channels

Stand 16.12.2026. Channels zeigt Kanalliste, Messenger-Verlauf und
Funkanalyse nebeneinander. Unter 960 px stehen die Bereiche untereinander.
Der sichtbare Tab fragt alle vier Sekunden nach archivierten Änderungen
des geöffneten Kanals und alle 30 Sekunden nach der letzten Kanalaktivität.
Textvorschauen stammen aus bereits geöffneten Verläufen.
Die Auswahl eines Empfangs verbindet Karte und logischen Pfad über
die Archiv-ID. Beim Nachladen der Paketdetails wird diese ID erneut geprüft.
Die bereitgestellten Daten und die mobile Oberfläche sind unverändert.

`PYTHONPATH=. .venv/bin/python tests/browser_channels.py` prüft mit
temporärem SQLite-Archiv und lokaler ASGI-API 1024 × 768, 1440 × 900 und
1920 × 1080 in Light und Dark. Abgedeckt sind unter anderem Filter,
Nachladen, Scrollposition, neue Nachrichten, Pfadauswahl, Paketdetails und
beide Vergrößerungen. Kein MQTT-Betrieb und keine externen Kartenkacheln.
318 Python-Tests und 18 Deno-Skripte bestanden.

## Funkdiagnose und mehrdeutige Peer-Adressen

Stand 06.12.2026. Ein-Byte-Adressen im Peer-Header der Payload-Version 0
werden bei einem Treffer auf ein ignoriertes Präfix als mehrdeutig
angezeigt. Der Empfang bleibt mit vollständigen Paketbytes sichtbar.
Im geschützten Admin-Bereich zeigt die Funkdiagnose archivierte
Empfänge nach Observer-Präfix, Pakethash oder Archiv-ID. Sie nennt
die aktuell entscheidende Sperrregel oder die wirksame
Standortüberschreibung.

Im lokalen Archiv kamen für Observer `77730034…` zwischen
05.12.2026 14:38:41 und 06.12.2026 14:38:41 MEZ 19.487 Empfänge an.
Vorher waren 18.971 öffentlich sichtbar. Mit der neuen Regel sind
es 19.485. Die 514 zusätzlichen Empfänge behalten ihre Rohbytes
und enthalten die Mehrdeutigkeitsmarkierung. Zwei ADVERTs mit
vollständigem ignoriertem Schlüssel bleiben gesperrt. Die erste Seite
mit 50 Empfängen für `777300` benötigte bei 15 warmen Abfragen lokal
1,60 ms im Median und 2,17 ms maximal, gemessen ohne HTTP.

Die Python-Suite bestand mit 318 Tests. Der HTTPS-Browsertest
in Chromium prüfte auch den Abruf eines öffentlich gesperrten
TRACE-Empfangs mitsamt Sperrgrund und aufgeklappten Rohbytes.

## Desktop Repeater, Redesign Phase 4

Stand 05.12.2026. Ab 951 CSS-Pixeln verwendet „Repeater“ die
freigegebenen Tokens aus [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).
Die Übersichten mit Repeater- und Observer-Daten verwenden dieselben
Flächen und Zeilentrenner wie die Desktop-Tabellen. Petrol kennzeichnet
Auswahl und Repeater-Namen, Violett die Observer und Blau die
RSSI-Balken. Zeit, Kennung und Messwerte sind in Monospace gesetzt.
Die Auswahl scrollt bei vielen Einträgen. Lange Namen erscheinen
vollständig in der Übersicht und im Tooltip der Auswahl.

Bei maximal 650 CSS-Pixeln Fensterhöhe verwendet der Tab den kompakten
Kopfbereich. Status und Titel teilen sich eine Zeile. Die Auswahl
scrollt einzeilig, der Inhalt separat. Der RSSI-Verlauf beginnt über
der Legende. Alle bestehenden Zeiträume und die Diagrammbedienung
sind verfügbar.

### Chromium-Vorschauen und Repeater-Prüfung

Sechs PNGs für 1366 × 768, 1920 × 1080 und 1366 × 400 liegen jeweils
in Light und Dark zur visuellen Abnahme vor. Erzeugung mit
`.venv/bin/python tests/browser_repeaters.py --screenshots VERZEICHNIS`.
Der Browsertest prüft Einzel- und Mehrfachauswahl, „Alle“, leere sowie
veraltete Auswahl, alle fünf Zeiträume, unbekannte und mehrdeutige
Hop-Kennungen, lange Namen, fehlende RSSI-Werte und nicht zugeordnete
Empfänge. Er deckt leere und verdichtete Verläufe, Ladefehler,
Tastaturfokus, Messpunktanzeige und Pausieren/Fortsetzen ab. Der
bestehende History-Test prüft zusätzlich die verzögerte Abfrage,
Cache, Zeitfensterablauf, aktualisierte Daten und eine verspätete
Antwort nach dem Zeitraumwechsel.

### Vorher-Nachher-Vergleich

Vergleich mit Phase 3 (`b06a631`) in Chromium. Geprüft wurden alle
übrigen Desktop-Tabs in den drei Abnahmegrößen sowie alle Tabs bei
390 × 844 und 844 × 390, jeweils in beiden Themes. Von 174
geschützten Bildpaaren waren 154 pixelgleich. In den übrigen
20 Paaren wichen 4 bis 38 Pixel ab, bei identischen geprüften Layout-
und CSS-Werten. Die eigenständige Oberfläche unter `/mobile` war in
beiden schmalen Formaten und beiden Themes pixelgleich. Bei
1366 × 400 liegen in beiden Themes 134 CSS-Pixel des ersten
RSSI-Diagramms direkt im sichtbaren Bereich. Vor Phase 4 begann das
Diagramm unterhalb des ersten Bildausschnitts.

### Regressionstests und bekannte Timeouts

314 Python-Tests und 18 Deno-Skripte bestanden. Die sechs Asset-Tests
bestanden auch mit den finalen Frontend-Dateien. Der Repeater-
Browsertest bestand in allen sechs Konfigurationen. Die 22 bestehenden
Chromium-Skripte sind vollständig abgedeckt. Die mobilen Live- und
Archivtests bestanden mit `PYTHONPATH=.`. Die Kartenauswahl bestand
in vier Fenstergrößen. Der Sammellauf erreichte beim letzten
1.600-Knoten-Szenario sein äußeres Zeitlimit von 165 Sekunden.
Das ausstehende Querformat 844 × 390 bestand im Einzellauf.
Der bekannte sporadische MeshLive-Timeout beim Warten auf die
Canvas-Zeichnung nach einem Snapshot trat in Phase 4 nicht auf.

### Produktivabnahme im Lesemodus

Lokales Chromium nutzte die finalen Frontend-Dateien am öffentlichen
Produktions-WebSocket und an den GET-Endpunkten für Übersicht und
RSSI-Verlauf. Bei 1366 × 400 zeigte es 164 Repeater und Hop-Kennungen
und 25 RSSI-Punkte im geprüften Stundenfenster. Kennung, aktueller
RSSI und Anzahl der Punkte entsprachen den Antworten. Einzel- und
Mehrfachauswahl, leere Auswahl, „Alle“ und der Messpunktfokus
funktionierten mit den Produktionsdaten. Phase 4 liegt lokal zur
visuellen Abnahme vor.

## Desktop Observer, Redesign Phase 3

Stand 05.12.2026. „Observer“ und „Observer A / B“ übernehmen ab
951 CSS-Pixeln die Tokens aus [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).
Stationsnamen, Observer-Spalten und die aktiven Observer-Tabs verwenden
den violetten Observer-Akzent. Funkprofile, Noise Floor, RSSI, SNR,
RX-Zähler und Empfangszeiten erscheinen mit tabellarischen Ziffern.
Die Vergleichstabelle scrollt mit feststehendem Kopf. Bei maximal
650 CSS-Pixeln Fensterhöhe verwendet sie den gemeinsamen kompakten
Kopfbereich und einzeilige Filter. Die Diagramme im eigenen Tab
„Noise Floor“ behalten ihre Darstellung.

### Chromium-Vorschauen und Bestandsschutz

Je Ansicht liegen sechs PNGs für 1366 × 768, 1920 × 1080 und
1366 × 400 vor, jeweils in Light und Dark. Sie lassen sich mit
`.venv/bin/python tests/browser_observers.py --screenshots VERZEICHNIS`
erzeugen. Geprüft wurden lange Stationsnamen, vollständige IDs in
Tooltips, fehlende Messwerte und Empfänge, Offline-Status sowie
unbekannte, veraltete und widersprüchliche Funkprofile. Der A/B-Test
wechselt Stationspaare und alle Sichtbarkeitsfilter, prüft die Ablehnung
identischer IDs, die gespeicherte Auswahl nach einem Reload sowie
Tastaturfokus und feststehende Tabellenköpfe.

Der Vergleich mit dem Arbeitsstand vor Phase 3 erfasste 168 geschützte
Ansichtskombinationen. Dazu gehörten alle übrigen Tabs und alle 18 Tabs
bei 390 × 844 und 844 × 390, jeweils in beiden Themes. 142 Bildpaare
waren pixelgleich. Die übrigen 26 wichen um höchstens 67 Pixel pro
Bildpaar ab, bei identischen geprüften Layout- und CSS-Werten. Bei
1366 × 400 rückt der sichtbare A/B-Tabellenbereich von unterhalb des
ersten Bildausschnitts auf 181 CSS-Pixel innerhalb des Fensters.
Die eigenständige Oberfläche unter `/mobile` war in beiden schmalen
Formaten und beiden Themes pixelgleich.

### Regressionstests

314 Python-Tests und 18 Deno-Skripte bestanden. Der neue
Observer-Browsertest bestand in allen sechs Desktop-Konfigurationen.
Die 21 bestehenden Chromium-Skripte wurden ebenfalls abgedeckt.
Die Kartenauswahl bestand für vier Fenstergrößen. Für den Test mit
1 600 Knoten bestanden Desktop und beide Mobilformate. Die zwei
Mobilformate liefen einzeln, nachdem der kombinierte Lauf sein
äußeres Zeitlimit erreicht hatte.

### Produktiver MQTT-Empfang

Über das öffentliche Produktions-WebSocket wurden ein verbundener
Snapshot mit sieben Observer-Kontakten und sechs lückenlos sequenzierte
Updates mit sechs neuen Empfängen erfasst. Der RX-Zähler stieg von
61 558 auf 61 564. Lokales Chromium zeigte aus diesen Frames fünf
Statuskarten mit Noise Floor und Funkprofilen. Der Produktionsabruf
des Vergleichs lieferte 508 Kennungen. Für das geprüfte Stationspaar
entsprachen alle vier Filter der Antwort: 199 insgesamt, 51 nur A,
61 nur B und 87 für beide. Ein zweiter Chromium-Lauf verwendete
die lokalen Frontend-Dateien direkt am Produktions-WebSocket und
am Vergleichs-Endpunkt. Er zeigte fünf Statuskarten, verarbeitete
16 lückenlos sequenzierte Updates und prüfte dieselben vier
Filterzahlen. Während der Observer-Status geöffnet war, stieg der
RX-Zähler von 61 908 auf 61 909. Der Produktionszugriff war lesend.

### Bekannter MeshLive-Timeout

Der in Phase 1 und 2 beobachtete Timeout betrifft das Warten des
MeshLive-Browsertests auf die Canvas-Zeichnung nach einem Snapshot.
Der separate Chromium-Lauf in Phase 3 bestand. Der historisch
sporadische Timeout bleibt offen. Der MeshLive-Test und die Ansicht
wurden für Phase 3 unverändert ausgeführt.

## Desktop Rohdaten, Redesign Phase 2

Stand 05.12.2026. Ab 951 CSS-Pixeln verwendet „Rohdaten“ die
freigegebenen Desktop-Tokens aus [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).
Titel und „Automatisch mitlaufen“ teilen sich eine Zeile. Der
fokussierbare Terminalbereich nutzt dieselbe Fläche, Einfassung und
Fokusmarkierung wie die gemeinsamen Desktop-Komponenten. Der
Originaltext bleibt auswählbar und wird in Monospace dargestellt.
Lange Zeilen umbrechen im Terminalbereich. Bei einer Fensterhöhe von
höchstens 650 CSS-Pixeln verwendet „Rohdaten“ denselben kompakten
Kopfbereich wie „Live“.

Die Chromium-Vorschauen decken 1366 × 768, 1920 × 1080 und
1366 × 400 jeweils in Light und Dark ab. Die Testdaten verwenden
die bestehende Terminalformatierung für ACK, TRACE, CONTROL, ADVERT
und GRP_TXT einschließlich Wiederholungen und einer Hex-Zeile mit
470 Zeichen. Der erweiterte Live-Browsertest prüft den kompakten
Rohdaten-Tab, den unveränderten Text, den Umbruch sowie Mitlaufen,
Pause und Fortsetzen.

Der Vorher-Nachher-Vergleich in Chromium bestätigte das neue
Desktop-Rohdaten-Layout in acht Ansichts- und Farbkombinationen.
Bei 1366 × 400 wuchs der Terminalbereich mit identischen
Testdaten von 79 auf 262 CSS-Pixel Höhe.
Für die übrigen Ansichten einschließlich Live und die schmalen
Rohdaten-Ansichten stimmten Geometrie und die geprüften CSS-Werte
in 128 Vergleichen überein.

Die Produktionsabnahme verwendete das lokale Frontend am
bestehenden, ausschließlich lesenden Produktions-WebSocket.
Ein Snapshot lieferte 500 Rohdateneinträge. Acht fortlaufende
Deltas lieferten vier neue Rohdateneinträge. Der angezeigte Text
entsprach dem empfangenen Puffer. Pause, Fortsetzen und manuelles
Scrollen bei ausgeschaltetem Mitlaufen funktionierten auch
während weiterer Empfänge.

Regressionen: 314 Python-Tests und 18 Deno-Skripte bestanden.
In Chromium bestanden 20 von 21 Skripten im Sammellauf, darunter die
Rohdaten- und Responsive-Prüfungen. Der MeshLive-Test erreichte
auch in separaten Wiederholungen sein Zeitlimit beim Warten auf die
Canvas-Zeichnung nach einem Snapshot. Das trat bereits in Phase 1
auf. In einem separaten Diagnoselauf bestand
dieselbe Sequenz, nachdem der Test das Ende der Knotenaktualisierung
abgewartet hatte. Die Synchronisierung des MeshLive-Tests bleibt
ein offener Punkt für diese Ansicht.

## Desktop Live View, Redesign Phase 1

Stand 05.12.2026. Ab 951 CSS-Pixeln verwendet die Live-Ansicht die
Petrolpalette der mobilen Observer-Oberfläche mit zentralen Farb- und
Typografievariablen in `static/style.css`. Kopfbereich, Statistikzeile,
Navigation und Filter sind kompakter. Die Tabelle behält ihre zehn
Spalten und den fixierten Kopf. Blaue Hop-Markierungen, violette
Observer-Angaben und bündige RSSI-/SNR-Zeilen erleichtern die Zuordnung
mehrerer Empfänge. Der gemeinsame Kopfbereich und die Navigation
erscheinen im selben Stil auch in den übrigen Desktop-Tabs.

`static/index.html` kennzeichnet den anfänglichen Pausezustand.
`static/app.js` versieht die bestehende Live-Ausgabe mit Stilklassen
und zeigt bei aktiver Pause weiterhin den MQTT-Verbindungszustand.
Die Regeln für den gemeinsamen Seitenrahmen prüfen die direkten
Ansichtselemente. Dadurch lösen neue Tabellenzeilen weniger
Stilberechnungen aus.
Die Abnahme der Darstellung in Chromium umfasst Light und Dark bei
1366 × 768 und 1920 × 1080 Pixeln, alle Pakettypen, Einzel- und
Mehrfachempfänge sowie Pfade mit 18 Hops. Die lokale WebSocket-Regression
verwendet synthetische Empfänge. Bei 500 Paketgruppen sank im lokalen
Chromium die Laufzeit je Aktualisierung inklusive Layout von 8,75 ms
auf 4,95 ms (Median der drei Laufmediane, je 80 Änderungen bei
1366 × 768). Der Browser lud dieselben Ressourcen.

Bei niedrigen Desktop-Fenstern bis 650 CSS-Pixel Höhe stehen Titel,
MQTT-Status, Zähler und Bedienelemente in einer Zeile. Darunter bleibt
die Navigation einzeilig und lässt sich bei Bedarf horizontal scrollen.
Kompaktere Filter geben der Tabelle zusätzlichen Platz.

Die Live-Ansicht ist als Designreferenz für weitere Desktop-Ansichten
freigegeben. Die gemeinsamen Tokens und die einzeln verwendbaren
Komponentenklassen sind in [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)
dokumentiert. Der Chromium-Vergleich von 136 Ansichts- und
Zustandspaaren ergab dieselbe Geometrie und dieselben geprüften
CSS-Werte für beide Themes, einschließlich des Kompaktmodus.

Die Produktionsabnahme am 05.12.2026 verwendete das lokale Frontend
mit dem laufenden öffentlichen WebSocket. Ein Snapshot und vier
fortlaufende Deltas lieferten sechs neue Empfänge. Der RX-Zähler
stieg von 59 389 auf 59 395 und der Archivzähler von 60 539 auf
60 546. Sowohl die laufende Anzeige als auch Pause und Fortsetzen
wurden mit diesem Empfang geprüft.

## OnAir Mobile, Sprint 6

Stand 30.11.2026. Technische Gesamtabnahme unter Feature-Freeze. Ein
reproduzierter Reconnect-Fehler ist korrigiert. Weitere Archiv-Commits
werden bis zum Ende des bestehenden Nachholfensters berücksichtigt.
Die SQLite-Warnungen stammen aus Test-Fixtures. Die lokale Abnahme
umfasst HTTP, beide WebSocket-Profile, temporäres Test-MQTT und Nginx
mit TLS. Empfehlung zur kontrollierten Inbetriebnahme nach bestätigtem
öffentlichem Kanalumfang, Zielproxy-Prüfung und Smartphone-Abnahme.
Die kontrollierte Funkreferenz für 30 Sekunden steht aus.
[Ergebnisse, Ressourcenmessung und Smartphone-Checkliste](docs/onair-mobile.md#sprint-6--technische-gesamtabnahme-und-deployment-vorbereitung).

## OnAir Mobile, Sprint 5b

Stand 30.11.2026. Die Empfangsdetails öffnen eine logische SVG-Topologie
mit antippbaren Pfaden und einer Zeitleiste ab dem ersten sichtbaren
OnAir-Empfang. Archivstichprobe und Chromium-Abnahme decken bis zu 18 Hops
und 37 Empfänge ab.
[Darstellung, Leseregel und Messung](docs/onair-mobile.md#sprint-5b--topologie-und-empfangszeiten).

## OnAir Mobile, Sprint 5a

Stand 30.11.2026. Die Empfangsdetails öffnen eine Leaflet-Karte mit den
belegten Teilstrecken der ausgewählten Nachricht. Empfangspfade lassen
sich antippen. Historische Standorte folgen der öffentlichen Repeater-Policy.
[Kartenverhalten, Messung und Abnahme](docs/onair-mobile.md#sprint-5a--ausbreitungskarte).

## OnAir Mobile, Sprint 4b

Stand 30.11.2026. `/mobile` nutzt `/ws?stream=signal` für gebündelte
Archivabrufe. Das 60-Sekunden-Replay ergab 3.928 B unkomprimiertes
WebSocket-JSON gegenüber 24.310.127 B aus Sprint 4 (−99,984 %).
Die fünf zusätzlichen Archivabrufe lieferten 2.845 B JSON. Mobile-
und Desktop-Live-Regressionen bestanden.
[Signalprofil, Messung und Abnahme](docs/onair-mobile.md#sprint-4b--websocket-signalprofil).

## OnAir Mobile, Sprint 4

Stand 30.11.2026. `/mobile` nutzt den sequenzierten WebSocket als Signal
für gebündelte Archivabrufe. Die Kanalliste zeigt die letzte öffentliche
Empfangszeit. Verlauf und offene Empfangsdetails ergänzen Archivbelege
gezielt und erhalten den sichtbaren Ausschnitt. Verbindungsstatus und
Wiederaufnahme sind in der mobilen Ansicht sichtbar. Im 60-Sekunden-Replay
entfielen 22,4 MB unkomprimiertes JSON auf WebSocket-Deltas und 2,8 kB auf
fünf zusätzliche Archivantworten.
[Verhalten, Messung und Abnahme](docs/onair-mobile.md#sprint-4--live-aktualisierung).

## OnAir Mobile, Sprint 3

Stand 30.11.2026. Nachrichten öffnen eine mobile Detailansicht mit
paginierten öffentlichen Empfangsbelegen, Observer- und Pfadzählern,
Empfangszeiten sowie RSSI und SNR der letzten Funkstrecke. Cursor
übernehmen den Gruppenanker, die Archiv-Obergrenze und die Policy-Revision
der Liste. Unvollständige Ergebnisse, mehrdeutige Hop-Präfixe und
fehlende Werte sind gekennzeichnet. [Schnittstelle und Abnahme](docs/onair-mobile.md#sprint-3--empfangsdetails).

## OnAir Mobile, Sprint 2b

Stand 30.11.2026. `/mobile` lädt konfigurierte Kanäle und echte
Archivnachrichten. Die kompakte Archivroute korreliert sichtbare
Empfänge in festen 30-Sekunden-Fenstern und erhält stabile Gruppen über
Seitengrenzen. Beim Nachladen bleibt der sichtbare Ausschnitt erhalten.
Pfadfolgen und Empfänge werden bei unvollständiger Evidenz als
Untergrenzen dargestellt. Empfangsdetails sind deaktiviert. Abnahme,
Laufzeiten und Antwortgrößen stehen in der
[Mobile-Spezifikation](docs/onair-mobile.md#sprint-2b--mobiles-archiv).

## OnAir Mobile, Sprint 2a

Stand 30.11.2026 vor Sprint 2b. Der lokale Prototyp zeigte Kanäle,
Nachrichtenverläufe und exemplarische Empfangsdetails mit gekennzeichneten
Testdaten. Chromium prüfte die Ansichten bei 360, 393 und 430 CSS-Pixeln
im Hochformat in beiden Farbschemata sowie Touch-Navigation und den
Erhalt der Scrollposition. Screenshots liegen für die manuelle
Designabnahme vor. [Mobile-Spezifikation und Abnahme](docs/onair-mobile.md#designabnahme-sprint-2a)

## OnAir Mobile, Sprint 1

Stand 30.11.2026. Die [Mobile-Spezifikation](docs/onair-mobile.md)
enthält verbindliche UI- und UX-Anforderungen und die Abnahme anhand
gerenderter Smartphone-Ansichten und Touch-Bedienung.

Der [Korrelationsbericht](docs/onair-mobile.md#sprint-1--korrelation)
empfiehlt 30 Sekunden ab dem ersten sichtbaren OnAir-Empfang und
Gruppierung nach Typ, Version und vollständiger Funk-Payload.
20.000 Archiv-RX aus vier Zeiträumen bestätigten die Hash-Berechnung.
Sichtbarkeit, Hash-Sonderfälle und Zeitgrenzen wurden synthetisch
geprüft. Die indizierten Kandidatenabfragen sind vermessen.
Kontrollierte Funkmessungen bleiben für die Bewertung byteidentischer
Wiederholungen und verspäteter Feeds offen.

## Administrative Repeater-Verwaltung, Sprint 5

Stand 28.11.2026. Die technische Abnahme auf dem lokalen
Entwicklungsstand schließt die Filterlücke für Observer-IDs mit
Rand-Leerzeichen und entfernt Admin-Zielpfade aus den
Uvicorn-Zugriffslogs. Der lokale HTTPS-Browsertest deckt Ignore,
Freigabe, Audit, datierte Positionen auf öffentlichen Karten und
Abmeldung ab.

Auf einer Kopie von 2.747.435 Paketen sind Migration, fortgesetzter
Backfill und Rollback geprüft. Unter simulierter Paketlast wurden
385 von 385 Paketen gespeichert. Die 24 gleichzeitig ausgeführten
Admin-Schreibtransaktionen mit Audit lagen bei 9,15 ms im Median
und 17,61 ms bei p95. Dabei wurde kein `SQLITE_BUSY` beobachtet.

Für eine Produktivfreigabe sind die Abnahme auf einem aktuellen
Produktionssnapshot mit über vier Millionen Paketen, die Prüfung der
nginx-/WireGuard-Trennung und die Bestätigung einer korrigierten
SQLite-Laufzeit im Zielimage offen. Der [Abnahmebericht mit
Betriebsanleitung](docs/repeater-admin.md#sprint-5--technische-abnahme-und-betriebsübergabe)
enthält die Befunde sowie die Schritte für Backup, Deployment und
Rollback.

## Administrative Repeater-Verwaltung, Sprint 4

Stand 28.11.2026. Die Admin-Vorschau zählt betroffene historische
TRACE-Messungen und gerichtete Samples. Ein inkrementeller Index
erfasst auch nicht mitgehörte Routen-Hops. Änderungen und Audit-Einträge
werden atomar gespeichert. Die öffentliche Revision bleibt über einen
Neustart erhalten und berücksichtigt auch geplante Gültigkeitsbeginne.
Eine reine Notizänderung erzeugt einen Audit-Eintrag ohne öffentliche
Invalidierung.

290 Python-Tests, 19 Deno-Skripte und drei Chromium-Regressionsläufe
bestanden. Die warme Vorschau dauerte auf dem lokalen Archiv im Median
49,05 ms für Ignore und 42,49 ms für eine Standortüberschreibung. Die
Schreibtransaktionen einschließlich Audit und Commit lagen im Median
unter 2 ms.
[Datenmodell, Revisionsregeln und Abnahme](docs/repeater-admin.md#sprint-4--trace-vorschau-audit-und-cache-revisionen)

## Administrative Repeater-Verwaltung, Sprint 3

Stand 28.11.2026. Unter `/admin` steht die standardmäßig deaktivierte
Repeater-Verwaltung im OnAir-Design bereit. Die Suche unterstützt Namen
und vollständige Public Keys. Die Detailansicht zeigt ursprüngliche
ADVERT-Koordinaten und den aktuell wirksamen Standort. Änderungen werden
serverseitig geprüft, mit Vorher-/Nachher-Werten bestätigt und in einer
kurzen SQLite-Transaktion mit Revisionsprüfung gespeichert.

Der Zugang erfordert HTTPS, ein explizit freigegebenes Client-Netz und
eine serverseitige Admin-Sitzung. 285 Python-Tests, 19 Deno-Skripte und der
Chromium-Test über HTTPS bestanden. Der Browsertest prüft Anmeldung,
Bearbeitung, Bestätigung, Ignore, Mobilansicht und Abmeldung.
Sprint 4 ergänzt historische Auswirkungszahlen, Audit und gezielte
Cache-Invalidierung am Schreibpfad.
[Betrieb und Sicherheitsprüfung](docs/repeater-admin.md#sprint-3--administrationszugang-und-bedienung)

## Administrative Repeater-Verwaltung, Sprint 2

Stand 28.11.2026. Die öffentlichen REST-Routen, der Live-WebSocket und
MeshLive-Replay verwenden die administrative Leseregel aus Schema 19.
Ignore schützt auch kurze, mehrdeutige Pfade. Historische TRACE-Aggregate
und Messdetails berücksichtigen vollständige Routen einschließlich Hops
ohne SNR. Der Positionsvorrang gilt ab dem gespeicherten Zeitpunkt. Im
betroffenen Zeitraum bleiben ursprüngliche ADVERT-Koordinaten und ihre
Rohdarstellungen im Archiv.

279 Python-Tests, 19 Deno-Skripte und vier Chromium-Regressionsläufe
bestanden. Auf dem lokalen Archiv mit rund 2,74 Mio. Paketen benötigte die
kompakte TRACE-Gesamtübersicht bei
aktivem Ignore 55,56 ms im Median. Sprint 3 ergänzt den geschützten
Administrationszugang und die Oberfläche.
[Öffentliche Pfade, Laufzeit und Datenschutzgrenzen](docs/repeater-admin.md#sprint-2--öffentliche-lesepfade)

## Administrative Repeater-Verwaltung, Sprint 1

Stand 28.11.2026. Schema 19 ergänzt `repeater_admin` und die zentrale
Leseregel für Ignore und datierte Standortüberschreibungen. Die Tests
prüfen eine atomare Migration von Schema 18, den Erhalt von Rohdaten
und TRACE-Projektion sowie die Standortauflösung am Gültigkeitsbeginn.
Die additive Migration benötigt im lokalen Benchmark eine zusätzliche
SQLite-Seite und bei 4,10 Mio. synthetischen Paketzeilen rund 6 ms im Median.
Sprint 2 bindet die Leseregel in die öffentlichen Datenpfade ein.
[Datenmodell, Messung und Abnahmegrenzen](docs/repeater-admin.md)

## Historische TRACE-Karte mit gemessener SNR

Stand 27.11.2026. Die Linkübersicht startet mit dem gesamten Bestand,
allen SF und dem Median. Die SNR-Farbskala verwendet je Strecke den
kleineren verfügbaren Richtungswert. Im Tooltip stehen beide
Richtungswerte. Klick oder Touch öffnet den Verlauf für den
gewählten Zeitraum. Die Kartenlabels sind standardmäßig aus.
Die Karte lädt kompakte SNR-Aggregate. Die ausführliche API-Antwort
enthält weiterhin die frühere Netzqualitätsbewertung.

Der Vergleich im Lesemodus ergab für beide API-Varianten dieselben
124 Strecken mit identischen Endpunkten, Positionen und Präfixbreiten.
Die aggregierte Antwort lag bei 25,81 ms im Median und 14.834 Bytes
mit Gzip, gegenüber 28,86 ms und 28.630 Bytes für die ausführliche
Antwort. Chromium benötigte 28,4 ms von der dekodierten Antwort bis
zur Darstellung. Die vier SNR-Statistiken wechselten ohne zusätzliche
Archivabfragen.

[Historische TRACE-Linkstrecken](docs/trace-history.md)

## Initiale TRACE-Kartenzeichnung

Stand 27.11.2026. Beim erneuten Öffnen konnte Leaflet 1.9.4
den abgebrochenen Canvas-Zeichenframe eines entfernten Renderers
weiter als ausstehend behandeln. Die Ansicht verwendet beim
Wiederanhängen einen frischen Renderer für die vorhandenen
Pfad- und Markerobjekte. Die erste Bounds-Berechnung wartet
auf einen sichtbaren Container mit nutzbarer Größe. Ein
Chromium-Pixeltest prüft beide Linien ohne Karteninteraktion,
auch nach Tabwechseln und Layoutänderungen.
[Initiale Kartenzeichnung](docs/trace-history.md#initiale-kartenzeichnung)

## Zeitbezogene TRACE-Standortvalidierung

Stand 27.11.2026. Die historischen Linkstrecken und der Einzelvergleich
verwenden dieselben Standortbelege zur Zeit des jeweils empfangenden
Hops. Die Präfixprüfung bleibt davon unabhängig. Geringe Abweichungen
bis standardmäßig 25 m zählen als derselbe Standort. Neue Phasen
brauchen wiederholte eindeutige Belege. Gesperrte Hops bleiben mit SNR
und konkretem Ausschlussgrund in den Details zugänglich.

- Der echte TRACE `C5355091` ergibt vier eindeutige Repeater und drei
  bidirektionale Strecken mit den sechs archivierten Richtungswerten.
  Der Funkfeuer-Präfixschutz und die Sperre weiter widersprüchlich
  verwendeter vollständiger Keys wurden geprüft.
- Die Positionsabfrage verwendet indexierte Abrufe für beteiligte
  Keys und neue ADVERTs. Im realen Archiv lag die wiederholte
  Gesamtaggregation bei rund 28 ms. Der erste Abruf des gesamten
  Bestands mit leerem Positionscache dauerte rund 251 ms.
- 268 Python-Tests, 19 Deno-Skripte und die beiden Chromium-TRACE-
  Kartenprüfungen bestanden. Der Gzip-Test verwendet echte
  HTTP-Anfragen auf Loopback. Der frühere Hänger beruht auf der
  Socket-Sperre der Sandbox.

Regeln, Referenzdaten und Messwerte stehen in der
[zeitbezogenen Standortvalidierung](docs/trace-history.md#zeitbezogene-standortvalidierung).

## Frühere TRACE-Netzqualitätsansicht, Sprint 3

Stand 26.11.2026. Die damalige historische TRACE-Karte bot Linkqualität,
Asymmetrie, Messabdeckung und eine theoretische SF7-Reserveprognose.
Die kompakte Legende filtert Karte und Auswahlliste. Das vorhandene
Detailpanel führt vom Befund über getrennte Richtungs- und
Profilstatistiken zu Perzentilen, Diagrammen und Empfangsbelegen.

- Die Bewertung zählt korrelierte TRACE je Richtung und Profil und
  verwendet bei ausreichender Stichprobe P10. Asymmetrie setzt
  zeitlich vergleichbare Richtungswerte desselben Profils voraus.
  In der Messabdeckung zählen zusätzlich Zeitspanne, Aktualität und
  Güte der Profilzuordnung.
- Die Modi verwenden die geladenen Aggregate und Kartenobjekte.
  Moduswechsel lösten null Archivabfragen aus. Einzelwerte und
  Empfangsbelege laden auf Anforderung. Schema 18 bleibt maßgeblich.
- Der lokale Gesamtlauf lieferte 106 kartierbare Strecken in
  91,01 ms Aggregationszeit bei 9,17 s Backfill. Chromium stellte
  die dekodierten Aggregate nach 26,6–34,3 ms dar. Die Gesamtantwort
  belegte beim Versand mit Gzip 23.766 Bytes.
- Für die archivierten Strecken fehlten vollständige zeitlich
  zugeordnete Observer-Profile. Die numerischen Ratings wurden mit
  Testdaten geprüft. Die tatsächliche SF7/SF8-Vergleichsmessung
  bleibt offen. Arbeitsstand lokal im Worktree.
- 261 Python-Tests, 18 Deno-Skripte und vier Chromium-Prüfungen
  bestanden. Die visuelle Prüfung umfasste Desktop und Touch im
  Hoch- und Querformat.
- Schwellen, Datenqualitätsregeln, Abfrageverhalten und Messprotokoll
  stehen in der [Netzqualitätsanalyse](docs/trace-history.md#netzqualitätsanalyse).

## Historische TRACE-Linkstrecken, Sprint 2

Stand 26.11.2026. Schema 18 historisiert die TRACE-Beobachtungen aus
dem vorhandenen Observer-Feed. Der Archivschreiber erfasst neue
Empfänge und arbeitet Altzeilen in begrenzten, wiederaufnehmbaren
Batches auf. Die vorhandene TRACE-Karte zeigt aggregierte gerichtete
Strecken mit Zeitraum-, Profil- und SNR-Filter. Rohbelege und
Einzelwerte werden bei Bedarf geladen.

- Die 1-, 2- und 4-Byte-Präfixe bleiben vollständig erhalten. Die
  Kartenprojektion berücksichtigt mehrdeutige Identitäten und
  widersprüchliche historische Positionen. Ein echter 4-Byte-TRACE
  wurde aus den Rohbytes bis zu allen sechs gerichteten Werten geprüft.
- Das Profil stammt aus der Schema-17-Historie der beteiligten Observer.
  In den sichtbaren historischen Archivdaten blieb der SF unbekannt.
  SF7, SF8 und weitere SF wurden in automatisierten Tests geprüft.
- Auf 2,64 Mio. Paketzeilen ergaben 8.126 TRACE-Empfänge 106 sichtbare
  Linkobjekte im Gesamtfenster. Der Backfill dauerte 8,68 s bei
  nachgebildeter Leerlauf-Taktung und benötigte zusätzlich 1,96 MiB.
- 252 Python-Tests, 18 Deno-Skripte und vier Chromium-Prüfungen liefen
  erfolgreich. Arbeitsstand lokal im Worktree. Die Bewertung einer
  SF7/SF8-Messkampagne bleibt ein eigener Sprint.
- Protokoll, Datenmodell, Einschränkungen, Test- und Messwerte stehen
  in [Historische TRACE-Linkstrecken](docs/trace-history.md).
- Die Benchmark-Nachprüfung sichert den ADVERT-Indexzugriff der
  Standortprüfung ab. Der Benchmark meldet Abschnittszeiten und
  hat ein konfigurierbares Zeitlimit von 60 s. Der Kontrolllauf
  auf dem lokalen Schema-18-Archiv dauerte 10,40 s. Die vollständige
  Python-Suite bestand mit 255 Tests.

## Observer-Radioparameter, Sprint 1

Stand 26.11.2026. Web- und Terminalbetrieb verarbeiten Funkprofile über
den bestehenden MQTT-Statusfeed. Schema 17 protokolliert je Observer die
erste Meldung, neue Felder und geänderte Werte. Die Kopfzeile zeigt das
gemeldete Funkprofil neben dem Noise Floor. Die interne Abfrage
`Archive.observer_radio_at` steht für die spätere TRACE-Auswertung bereit.

- Gessaman und openHop senden Frequenz, Bandbreite, SF und CR als gemeinsame
  Zeichenkette. Firmwarefamilie und Version werden aus vorhandenen Metadaten
  übernommen. Für TX-Leistung, Präambellänge, Sync Word und Radio-IC fehlen
  Angaben in den geprüften Statusformaten.
- Im lokalen Archiv fehlt für ältere Zeiträume ein Rohmitschnitt der
  Statusmeldungen. Eine passive Broker-Stichprobe ergab einen auswertbaren
  retained Profilbericht, der älter als 24 Stunden war. Die Historie
  beginnt je Observer mit dem ersten auswertbaren Statusbericht.
- Der lokale Benchmark lief bei 2,64 Mio. Paketzeilen im Lesemodus.
  Die indexierten Profilabfragen lagen bei 6,11 µs im Median. Die
  Profilhistorie im Benchmark war synthetisch.
- 240 Python-Tests, 17 Deno-Tests und die Chromium-Prüfung der Live-Ansicht
  waren erfolgreich.
- Feldzuordnung, Zeitsemantik, Migrationsdetails und Tests stehen in
  [Observer-Radioprofile](docs/observer-radio.md).
