# OnAir Mobile

Stand 30.11.2026. Ein mobiles Lese-Frontend ist mit dem vorhandenen
Observer-Archiv machbar. Der Pakethash eignet sich als schneller Suchschlüssel
für die geprüften Feeds. Für die Gruppierung sind zusätzlich die Nutzdaten
und ein begrenzter Empfangszeitraum maßgeblich.

## Architektur und Wiederverwendung

Eine eigene Seite unter `/mobile` mit HTML, CSS und JavaScript in
`static/mobile/` nutzt denselben Origin, FastAPI-Prozess und SQLite-Bestand.
`onair_web.py` kann dafür `onair_assets.render_page()` und den vorhandenen
`/static`-Mount nutzen. Das Dockerfile kopiert bereits den gesamten
Static-Baum. Die Desktop-Seite unter `/` behält ihre eigenen Assets und
Schnittstellen. Die mobile Navigation führt von der Kanalliste zum
Nachrichtenverlauf und von dort zu den Empfangsdetails. Der bestehende
MQTT-Subscriber bleibt der einzige Eingang.

| Vorhanden | Nutzung und Grenze |
| --- | --- |
| [`GET /api/channels`](../onair_web.py#L449) | Liefert alle konfigurierten Kanalnamen. Die Übersicht kann damit starten. Letzte Nachricht und Aktivitätszahlen würden eine eigene kompakte Abfrage erfordern. |
| [`GET /api/archive`](../onair_web.py#L434) und [`Archive.search()`](../onair_archive.py#L945) | `kind=GRP_TXT&channel=…` liefert Empfangszeilen mit Archiv-ID. Detailkandidaten lassen sich zusätzlich nach `observer_hash`, `since` und `until` eingrenzen. `before`/`next_before` blättern nach Empfangs-ID, maximal 100 Zeilen je Antwort. Eine Seite kann mitten in einer Nachrichtengruppe enden. |
| [`/ws?stream=delta`](../onair_web.py) | Liefert einen Snapshot und sequenzierte Empfangsdeltas. Der Puffer fasst 500 Gruppen mit je bis zu 50 Empfangsdetails. Mobile verwendet bestehende Deltas als Aktualisierungssignal. Die Detailhistorie kommt aus dem Archiv. |
| [`onair_mqtt.py`](../onair_mqtt.py#L373), [`onair_channels.py`](../onair_channels.py#L47) und [`static/app.js`](../static/app.js#L753) | Der Server dekodiert `GRP_TXT` v0 mit lokal konfigurierten Schlüsseln. Die vorhandene Kanalliste demonstriert Archivpaging und Textausgabe. Ihre Gruppierung nach Observer-Hash zählt die bisher geladenen Empfänge. |
| [`/api/map-nodes`](../onair_web.py#L625), [`onair_repeater_policy.py`](../onair_repeater_policy.py), [`onair_trace_positions.py`](../onair_trace_positions.py) | Wiederverwendbare öffentliche Karten- und Standortregeln. Ereignisbezogene Positionen brauchen eine Auflösung zur Zeit des einzelnen Empfangs. |

## Verbindliche UI- und UX-Anforderungen

OnAir Mobile ist ein eigenständiges Mobile-first-Frontend mit der
Bedienqualität einer nativen Smartphone-App und eigener visueller Sprache.
Eine responsive Ableitung der Desktop-Oberfläche ist ausgeschlossen.
Gemeinsame Backend-Funktionen werden wiederverwendet. Desktop-Komponenten
kommen nur zum Einsatz, wenn sie für die mobile Bedienung geeignet sind.

- Primäre Zielbreite sind 360–430 CSS-Pixel. Safe Areas und die dynamische
  Viewport-Höhe berücksichtigen, auch bei eingeblendeter Tastatur.
- Bottom Navigation und konsistentes Zurück-Verhalten. Die Scrollposition
  bei Navigation und Live-Aktualisierungen erhalten.
- Kanäle und Nachrichten wie in einem Messenger darstellen. Technische
  Empfangsdetails in eigenen Ansichten oder Bottom Sheets öffnen.
- Touch-Ziele möglichst 44–48 CSS-Pixel groß gestalten. Keine horizontal
  scrollenden Tabellen, Desktop-Menüs oder Hover-abhängigen Funktionen.
- Kompakt, ruhig und funktional gestalten, ohne dekorative Überladung.
  Light und Dark Mode unterstützen.
- JavaScript-, Rendering- und Netzwerkbelastung möglichst gering halten.
  Die Architektur für eine spätere installierbare PWA vorbereiten.
  PWA-Funktionen gehören in einen späteren Sprint.

Die UI-Abnahme braucht gerenderte Smartphone-Ansichten und geprüfte
Touch-Bedienung im Zielbreitenbereich. Automatisierte Funktionstests
ergänzen diese Abnahme.

## Korrelation und Datenmodell

- Im lokalen Gessaman-Quellstand `2cd32412` berechnet
  `Packet::calculatePacketHash()` (`src/Packet.cpp`) für Group-Text die
  ersten acht Bytes von SHA-256 über Payload-Typ und vollständige Funk-Payload.
  `MQTTMessageBuilder.cpp` verwendet diesen Hash für Paketmeldungen.
  Pfad, Transportcodes und restliche Header-Bits gehen dabei nicht ein.
  OnAir übernimmt den gemeldeten Hash und prüft seine Herkunft oder Semantik
  beim Gruppieren bisher nicht.
- Read-only-Stichprobe der letzten 5.000 archivierten `GRP_TXT`-Zeilen
  nach Paket-ID: 5.000 RX, davon 2.240 einem dekodierten Kanal zugeordnet.
  Alle gemeldeten Hashes entsprachen der Gessaman-Berechnung. Von 274 Gruppen
  mit identischer Version und Payload hatten 273 mehrere Observer und
  unterschiedliche Pfade. Bei 122 Gruppen lagen mehr als zehn Sekunden
  zwischen erstem und letztem Empfang, bei keiner mehr als 60 Sekunden.
  Die Stichprobe liefert Hinweise für ein Zeitfenster. Sie enthält keine
  Referenzsendungen, mit denen sich Fehlzuordnungen beziffern ließen.
- Die Gruppierung folgt der [Korrelationsstrategie aus Sprint 1](#empfohlene-korrelationsstrategie).
  Gleiche Texte, Sendernamen, Channel-Hash-Bytes und Pfade sind für sich
  keine Identitätsmerkmale.
- **Nachricht** enthält eine serverseitige ID pro zeitlich abgegrenzter
  Gruppe, Kanal, Text, ersten und letzten sichtbaren Empfang sowie ggf. einen
  sichtbaren Empfangszähler. **Empfang** enthält die Archiv-ID, `origin_id`
  als vollständige Observer-ID, soweit vorhanden, und `origin` als Label,
  RSSI in dBm, SNR in dB, `received_at` und die geordneten Hop-Präfixe mit
  übertragener Breite. `time` ist eine optionale Feed-Uhrzeit bzw. ein
  lokaler Ersatzwert. Für Group-Text persistiert der aktuelle Decoder kein
  normalisiertes `source_at`. Fehlende Werte bleiben offen. Die Archiv-ID
  hält auch mehrere Meldungen desselben Observers als eigene Belege fest.

## Schnittstellen und Betrieb

- Für einen ersten Archivprototyp genügen die vorhandenen Routen. Für die
  Zielansicht sind eine paginierte Nachrichtenliste je Kanal und ein
  paginiertes Empfangsdetail je Nachrichten-ID sinnvoll. Der Listen-Cursor
  braucht eine stabile Ordnung pro Gruppe mit eindeutigem Tie-Breaker und
  einer Archiv-Obergrenze pro Abrufserie. Detailseiten sollen alle im
  Korrelationsfenster auffindbaren und öffentlich sichtbaren Empfänge
  erreichbar machen. Ein Zähler darf sich nur auf diese Sicht beziehen.
- Die Stichprobe nutzte `packets_kind_id`. `EXPLAIN QUERY PLAN` für
  zeitlich und per Cursor begrenzte Kanal- und Hash-Abfragen nutzte
  `packets_channel_id` bzw. `packets_hash_id`. Das genügt für den ersten
  Versuch. Kompakte Listen und Details auf Abruf sparen Bandbreite, breite
  Archiveingrenzungen und JSON-/Policy-Prüfungen kosten CPU und Lese-I/O.
  Erst bei gemessenen Grenzen oder nachgewiesenen Hash-Lücken einen
  indizierten Payload-Fingerabdruck mit Archiv-ID und Zeitbezug oder eine
  inkrementelle Nachrichtenprojektion prüfen. Migration erst nach Freigabe.
- Der Live-Stream und der Archivschreiber erhalten Pakete unabhängig.
  Mobil kann das Delta deshalb zunächst als Signal für einen gebündelten
  Archiv-Abruf dienen. Nach Sequenzlücke oder Wiederverbindung vom
  Snapshot neu starten und den Archivstand nachziehen. Bei Nutzung der
  Statusfelder gelten Snapshots als Vollstand und Deltas als Teilupdates.
  Öffentliche Policy-Revisionen invalidieren auch geöffnete Details und
  ausstehende Abrufe. Bei häufigen Live-Aufrufen die tatsächliche Bandbreite prüfen,
  bevor ein gefiltertes Live-Profil ergänzt wird.
- Kanalnamen und entschlüsselter Text sind über die vorhandenen
  öffentlichen Schnittstellen abrufbar. Ein mobiler Chatverlauf macht diese
  Daten leichter auffindbar. Vor der Freigabe Kanalumfang und Zielgruppe
  klären. Eine mobile Kanalauswahl allein bietet keinen Zugriffsschutz.
  Schlüssel bleiben serverseitig. Text als Text rendern, Datenantworten
  ohne persistenten Browser-Cache ausliefern und keine Rohframes oder
  internen Identitäten in mobile Antworten übernehmen. Standorte, Empfänger
  und Pfade lassen sich auch aus mehreren sichtbaren Belegen ableiten.

## Empfangspfade und öffentliche Kartenregeln

Die [zentrale öffentliche Leseregel](repeater-admin.md#sprint-2--öffentliche-lesepfade)
gilt vor Auswahl, Gruppierung und Zählung. Ignore erfasst auch Observer sowie
Pfade mit einem Präfix, das auf einen ignorierten Key passen kann. Für
sichtbare Empfangsbelege nur unter bekannten Repeater-Identitäten auflösen,
mit der übertragenen Präfixbreite und der vollständigen Kandidatenmenge.
Mehrdeutige und unbekannte Hops bleiben als solche markiert. Die
[gemeinsame Kartenregel](map-visibility.md) und `RepeaterPolicy.position_at()`
gelten auch für die geografische Darstellung, einschließlich datierter
Standortüberschreibungen und historischer ADVERT-Belege. Bei fehlender oder
mehrdeutiger Position bleiben Kartenabschnitte offen. RSSI und SNR gehören
zum jeweiligen Observer-Empfang und liefern keine Messwerte für die
vorherigen Zwischenstrecken.

## Offene Fragen und Sprintplan

Offen sind die Funkreferenz für das empfohlene 30-Sekunden-Fenster,
die Abdeckung weiterer Firmware-/Observer-Quellen, Kanalidentität bei Alias oder
Schlüsselwechsel, der freizugebende Kanalumfang sowie der Bedarf an
Kanalvorschau, Live-Aktualität und historischen Positionen.

| Sprint | Abnahmeziel |
| --- | --- |
| 1 · Korrelation | Abgeschlossen. Archivstichproben und synthetische Fälle ausgewertet, Fenster empfohlen und Kandidatenabfragen gemessen. Kontrollierte Funkreferenz ausstehend. |
| 2a · Visueller Mobile-first-Prototyp | Historischer Stand der Designabnahme mit lokalen Testdaten. Die Gestaltung ist die Grundlage für Sprint 2b. |
| 2b · Mobiles Archiv | Abgeschlossen. `/mobile` liest echte Archivnachrichten mit gruppenstabilem Paging. |
| 3 · Empfangsdetails | Abgeschlossen. Antippbare Nachrichten öffnen die paginierten öffentlichen Empfangsbelege. |
| 4 · Live | Abgeschlossen. Kanalliste, Verlauf und Empfangsdetails aktualisieren sich aus dem Archiv. Reconnect, verspätete Commits, Policy-Wechsel, Wiederholungen und Scrollposition sind geprüft. |
| 5a · Ausbreitungskarte | Abgeschlossen. Empfangspfade einer Nachricht geografisch darstellen, einzeln hervorheben und fehlende Abschnitte kennzeichnen. |
| 5b · Topologie und Empfangszeiten | Abgeschlossen. Beobachtete Hop-Folgen logisch darstellen und Empfangspfade in der chronologischen Liste auswählen. |
| 6 · Technische Gesamtabnahme | Lokale Abnahme und Deployment-Vorbereitung abgeschlossen. Die Freigabeschritte für Smartphone, öffentliche Kanäle und Zielproxy stehen unten. |

### Designabnahme Sprint 2a

`/mobile` öffnet die Kanalliste. Im Kanal beginnt die Ansicht bei den
neuesten Nachrichten. Ein Tipp auf eine Nachricht öffnet die
Empfangsbelege. Die Zurück-Taste und die Browser-Historie stellen den
vorherigen Ausschnitt wieder her. Die untere Navigation führt direkt zur
Kanalliste und wechselt zwischen heller und dunkler Darstellung. Die
Systemeinstellung gilt bis zur ersten manuellen Auswahl.

Chromium mit Touch-Emulation bei 360 × 780, 393 × 852 und 430 × 932
CSS-Pixeln prüfte alle drei Ansichten in beiden Farbschemata, Wischen,
Zurück und Vorwärts, Scrollpositionen und eine verringerte Viewport-Höhe.
Die Browseranfragen beschränkten sich dabei auf das HTML und die drei
lokalen Assets. Alle 297 Python-Tests bestanden, einschließlich der
Prüfung der versionierten Assets für `/` und `/mobile`. Die manuelle
Designabnahme steht aus.

## Sprint 2b · Mobiles Archiv

`/mobile` lädt die konfigurierten Kanäle aus `GET /api/channels` und
Nachrichten auf Abruf aus `GET /api/archive/messages?channel=…`. Die
kompakte Archivroute liefert bis zu 30 Gruppen, den nächsten opaken Cursor
und das Merkmal `search_limited`. Je Gruppe enthält sie die öffentliche
Anker-ID, den entschlüsselten Text, erste und letzte sichtbare
OnAir-Empfangszeit (Unix-Sekunden) und je einen Zähler samt
Vollständigkeitsmerkmal für Archivempfänge und Pfadfolgen. Die
Browseransicht zeigt OnAir-Empfangszeiten in lokaler Zeit und erhält beim
Nachladen den sichtbaren Ausschnitt. Empfangsdetails sind deaktiviert.
Kanalvorschauen erfordern zusätzliche Abfragen und sind zurückgestellt.

Die Timeline blättert absteigend nach Archiv-ID des Gruppenankers.
Innerhalb einer Payload-Identität entscheidet die chronologische Ordnung
aus Empfangszeit und ID. Von einer zu prüfenden Zeile aus sucht die
Korrelation rückwärts bis zum ersten Abstand über 30 Sekunden. Ab dort
bildet sie die inklusiven, am ersten sichtbaren Empfang fixierten Fenster.
Die Implementierung liest die zeitlich begrenzte Kandidatenmenge direkt
über `packets_received`. Da sie für abweichende oder fehlende
Observer-Hashes ohnehin benötigt wird, spart sie eine zweite Abfrage über
den Hash-Index. Übereinstimmung verlangt Typ, Version und Bytegleichheit
der vollständigen Payload. Die zentrale öffentliche Leseregel gilt vor
Ankerbildung und Zählung in derselben Lesetransaktion.

Der authentifiziert verschlüsselte Cursor bindet Kanal, Archiv-Obergrenze
und öffentliche Policy-Revision. Bei erschöpftem Suchbudget setzt er
auch eine laufende Ankersuche fort. Bei Policy-Wechsel oder Serverneustart
beginnt die Ansicht nach HTTP 409 auf Abruf neu. Die API-Antworten werden
mit `Cache-Control: no-store` ausgeliefert. Bereits geladene Seiten
bleiben für Zurück/Vorwärts im Arbeitsspeicher bis zum Neuladen oder bis
eine Cursor-Invalidierung erkannt wird.

Die Suche nutzt ein Arbeitsbudget von 2.000 verarbeiteten bzw. gelesenen
Kandidaten pro Antwort, mit begrenztem Überhang für den laufenden Batch und
eine bereits begonnene Zählung. Eine SQLite-Abfrage kann bei zwei Sekunden
Gesamtbudget mit HTTP 503 abbrechen. Jeder sichtbare Archiv-RX ist ein
Beleg. Die Pfadzahl zählt unterschiedliche archivierte Folgen von
Hop-Präfixen in ihrer übertragenen Breite. Die leere Folge zählt als eine
beobachtete Folge ohne Hops. Liegen mehr als 512 zusätzliche Kandidaten
im Fenster, kennzeichnet die API beide Zähler als Untergrenzen. Fehlende
Pfadangaben begrenzen nur die Pfadzahl. Identische Aussendungen innerhalb
des Fensters bleiben mehrdeutig. Die Zähler beziehen sich auf öffentliche
Archivbelege.

### Messung und Abnahme

Schema 19, SQLite im Lesemodus, bis Paket-ID 2.766.524. Sechs konfigurierte
Kanäle einschließlich `Public`, jeweils höchstens drei Seiten, drei
Durchläufe. Kein vollständiger Archivscan. `EXPLAIN QUERY PLAN` ergab
Index-Seeks über `packets_channel_id` für die Timeline und
`packets_received` in beiden Zeitrichtungen ohne zusätzliche Sortierung.
Die Laufzeit enthält SQLite, öffentliche Leseregel, Korrelation und lokale
UTF-8-JSON-Serialisierung. Die Größen gelten ohne HTTP-Header und
Kompression.

| Messgröße | Median | p95 | Maximum |
| --- | ---: | ---: | ---: |
| Laufzeit pro Seite | 11,8 ms | 20,1 ms | 23,3 ms |
| JSON pro Seite | 5.374 B | 7.822 B | 7.822 B |
| Nachrichten pro Seite | 25 | 30 | 30 |

39 Seiten lieferten insgesamt 864 Gruppen über alle Wiederholungen.
Bei 18 Seiten begrenzte das Arbeitsbudget die Seitensuche. Die Suche war
jeweils fortsetzbar. Alle gezeigten Zähler waren in der Stichprobe
vollständig. Begrenzte Zähler und fortsetzbare Ankersuche wurden zusätzlich
synthetisch geprüft.

Die gezielten Python-Tests nutzen temporäre SQLite-Dateien. Chromium
prüfte bei 360, 393 und 430 CSS-Pixeln beide Farbschemata, Touch, leere
Kanäle, Lade- und Fehlerzustände mit Wiederholung, Scrollposition beim
Nachladen und Navigieren sowie eine verringerte Viewport-Höhe. Die
Browserprüfung speist ausschließlich das temporäre Testarchiv ein.
Der ASGI-Lauf erreichte innerhalb der Sandbox erneut sein Zeitlimit.
Außerhalb der Sandbox bestanden alle 302 Python-Tests, einschließlich
der betroffenen Archiv-HTTP- und WebSocket-Policy-Bestandstests. Der
Gesamtlauf meldete `ResourceWarning` zu nicht geschlossenen
SQLite-Verbindungen. Die kontrollierte Funkreferenz und die manuelle
Abnahme auf einem physischen Mobilgerät stehen aus.

## Sprint 3 · Empfangsdetails

Ein Tipp auf die Nachricht öffnet ihren Text, Kanal, Absender und die
Zähler für Empfänge, unterschiedliche Observer und geordnete Pfadfolgen.
Die Darstellung übernimmt den Absender aus dem vorhandenen
MeshCore-Textpräfix. Ohne Präfix erscheint „Absender unbekannt“.
Die mobile Zurück-Navigation erhält den Nachrichtenausschnitt. Vorwärts
stellt bereits nachgeladene Empfangsseiten nach erneuter Policy-Prüfung
wieder her.

`GET /api/archive/messages/{id}/receptions?channel=…&cursor=…` nutzt beim
ersten Abruf den `detail_cursor` der Nachrichtenliste und danach
`next_cursor`. Der verschlüsselte Cursor bindet den Kanal, den bereits
geprüften Gruppenanker, die Archiv-Obergrenze und die öffentliche
Policy-Revision. Bei ungültigem Cursor meldet die API HTTP 409. Die
Antwort verwendet `Cache-Control: no-store`.

Die erste Seite enthält die Zusammenfassung. Jede Seite enthält bis zu
30 sichtbare Archiv-RX in der Reihenfolge aus OnAir-Empfangszeit und
Archiv-ID. Das inklusive 30-Sekunden-Fenster und der Vergleich der
vollständigen Payload samt Version stammen aus der Nachrichtenliste.
Der Zeitindex findet auch Empfänge mit fehlendem oder abweichendem
Observer-Hash. Dieselbe Observer-ID kann mehrere eigene Empfangsbelege
haben. Für die Zählung unterschiedlicher Observer gilt die volle,
normalisierte ID. Fehlende IDs und unvollständige Pfade lassen die
betroffenen Zähler als Untergrenzen erscheinen. Nach der letzten Seite
berechnet die Oberfläche die Zähler aus sämtlichen geladenen Belegen.
Die Suche kann nach 2.000 Kandidaten mit `search_limited` und Cursor
weitergehen, auch wenn eine Seite noch keinen weiteren Empfang enthält.
Die erste Zusammenfassung zählt wie die Liste bis zu 512 zusätzliche
Kandidaten. Auch das SQLite-Zeitbudget entspricht der Liste.

Je Empfang erscheinen Observer, OnAir-Zeit in lokaler Anzeige, Abstand
zum Gruppenanker, RSSI in dBm, SNR in dB und die vollständige geordnete
Hop-Folge. RSSI und SNR beschreiben ausschließlich die letzte empfangene
Funkstrecke. Fehlende Messwerte sind als „fehlt“ markiert. Ein leerer
Flood-Pfad steht für Direktempfang, ein Flood-Pfad mit Hops für
Weiterleitung. Die API liefert die Auflösung pro Hop-Präfix einmal je
Seite. Die zentrale Präfixsuche arbeitet mit der übertragenen Breite und
allen bekannten Repeater-Identitäten in der Lesetransaktion. Unbekannte
und mehrdeutige Präfixe bleiben sichtbar gekennzeichnet.

### Messung und Abnahme

Schema 19 im Lesemodus bei Archiv-ID 2.768.059. Aus je höchstens drei
Listenseiten der 25 konfigurierten Kanäle wurden 60 Gruppen gewählt,
verteilt nach Empfangszahl und mit zusätzlicher Gewichtung der größten
Gruppen. Die Detailstichprobe umfasste drei Durchläufe mit je höchstens
drei Seiten pro Gruppe. Laufzeiten enthalten Archivabfrage, Policy,
Korrelation, Hop-Auflösung und UTF-8-JSON-Serialisierung. Größen gelten
ohne HTTP-Header und Kompression.

| Abruf | Seiten | Zeit Median / p95 / Maximum | JSON Median / p95 / Maximum |
| --- | ---: | ---: | ---: |
| Erste Detailseite | 180 | 3,14 / 4,08 / 5,10 ms | 6.073 / 10.089 / 10.389 B |
| Weitere Detailseiten | 36 | 2,45 / 3,16 / 3,22 ms | 1.650 / 2.683 / 2.683 B |
| Nachrichtenliste mit Detail-Cursorn | 64 | 21,93 / 48,93 / 100,19 ms | 11.305 / 14.922 / 15.735 B |

Die 216 Detailseiten lieferten 3.381 Empfangsbelege über alle
Durchläufe. Jede Gruppe war innerhalb der Stichprobengrenze vollständig
abrufbar, und das Suchbudget griff bei den Detailseiten nicht.
`EXPLAIN QUERY PLAN` bestätigte den Seek über `packets_received`.
Für den vermessenen Abruf ist keine eigene Nachrichtenprojektion
erforderlich.

Alle 305 Python-Tests bestanden. Die gezielten Tests decken Hash-Kollisionen,
abweichende und fehlende Hashes, gleiche Zeitstempel über Seitengrenzen,
Ignore für Observer und Hops, mehrdeutige Präfixe, mehrere Belege
desselben Observers, unveränderte Archivgrenzen und Cursor-Invalidierung ab.
Ein künstlich verkleinertes Suchbudget prüft auch leere Zwischenseiten.
Chromium mit Touch-Emulation prüfte 360 × 780, 393 × 852 und 430 × 932
CSS-Pixel in beiden Farbschemata einschließlich Nachladen, Wiederholen
nach Fehlern, Fokus und Scrollposition bei Zurück und Vorwärts. Die
gerenderten Detailansichten wurden visuell geprüft. Der Python-Gesamtlauf
meldete die bereits dokumentierten SQLite-`ResourceWarning`-Meldungen.

## Sprint 4 · Live-Aktualisierung

Mobile nutzt den bestehenden `/ws?stream=delta`. Nur dekodierte
Group-Text-Empfänge markieren einen Kanal für den nächsten Archivabruf.
Wiederholte Sequenzen und bereits verarbeitete Paketsignale lösen keinen
Abruf aus. Ein Batch startet frühestens nach 1,25 Sekunden. Wenn der
Writer noch nicht committed hat, kann `status.archive.saved` den
ausstehenden Kanal erneut wecken. Pro Signalstand gibt es zusätzlich einen
verzögerten Versuch. Nach 35 Sekunden endet die automatische Nachprüfung
dieses Signals. Erneutes Öffnen der Ansicht, ein neuer Empfang, ein
frischer Snapshot oder ein gemeldeter Archivfehler mit anschließender
Erholung kann später gespeicherte Belege nachziehen.

- Die sichtbare **Kanalliste** aktualisiert die letzte öffentliche
  OnAir-Empfangszeit der betroffenen Kanäle über `/api/mobile/activity`.
  Die Abfrage prüft höchstens 64 jüngste Kanalzeilen pro Kanal.
- Der geöffnete **Nachrichtenverlauf** liest mit
  `/api/archive/messages?live=true&channel=…&cursor=…` die seit seinem
  letzten Archivstand neu gespeicherten Kanalzeilen. Er aktualisiert
  vorhandene Zähler am Gruppenanker und hängt neue Gruppen an. Die
  bestehende Korrelation bleibt inklusiv bis 30 Sekunden ab dem ersten
  sichtbaren Empfang. Bei mehr als 64 neuen Kanalzeilen, erschöpftem
  Suchbudget oder rückwärts laufender Empfangszeit lädt die Ansicht den
  aktuellen Archivkopf erneut. Danach lassen sich ältere Nachrichten
  über dessen Cursor laden.
- **Empfangsdetails** lesen bei Änderungen ihres Ankers zusätzliche
  Belege per `live=true` ab dem letzten Detailstand. Archiv-IDs
  verhindern doppelte Zeilen. Manuell nachgeladene Seiten behalten ihre
  ursprüngliche Archiv-Obergrenze. Wenn bei einem Policy-Wechsel ein
  älterer geöffneter Anker außerhalb der frischen Listenseite liegt,
  kann die API seinen signierten Cursor nach erneuter Prüfung erneuern.

Am Ende des Verlaufs folgt der Ausschnitt neuen Nachrichten. Weiter oben
bleibt der sichtbare Ausschnitt stehen. „Neue Nachrichten ↓“ springt auf
Tipp ans Ende. Bei einem neu geladenen Archivkopf ist die Position auf
die darin enthaltenen Zeilen begrenzt.

Im Hintergrund pausieren WebSocket und Live-Abrufe. Bei Rückkehr,
Reconnect oder Sequenzlücke beginnt der Stream mit einem Snapshot und
Mobile zieht den Archivstand nach. Die Statusanzeige unterscheidet
Verbindungsaufbau, getrennten Stream, pausierten Tab und getrennten
MQTT-Empfang. Bei neuer öffentlicher Policy-Revision werden gespeicherte
Ansichten verworfen und laufende Abrufe abgebrochen. Archivantworten
verwenden weiterhin die öffentliche Leseregel und `Cache-Control: no-store`.

### Messung und Abnahme

60 Sekunden aus dem lokalen Archiv im Lesemodus, bis Paket-ID 2.770.708.
76 archivierte Pakete, davon 23 dekodierte Empfänge in `Public`. Der
Replay nutzte den bestehenden Dashboard-Encoder mit 46 Live-Gruppen im
Snapshot und 2.035 Noise-Samples im Status. Der Browser bekam die
reproduzierten Frames im 250-ms-Takt. Eine temporäre SQLite-Datei erhielt
die Archivzeilen in Fünf-Sekunden-Batches. Chromium lief mit
Touch-Emulation bei 393 × 852 CSS-Pixeln und geöffnetem `Public`-Verlauf.

| Messgröße | Ergebnis |
| --- | ---: |
| WebSocket-Snapshot, UTF-8 | 1.908.123 B |
| 48 WebSocket-Deltas, UTF-8 | 22.412.980 B |
| Zusätzliche Archivabrufe nach dem Einstieg | 5 / 2.845 B JSON |
| Nachrichtenzeilen | 1 eingefügt, 0 entfernt, 4 Zählertextänderungen |
| Chromium Layout / Stilberechnung / JavaScript | 1,04 / 0,50 / 21,86 ms |

Die Bytezahlen enthalten weder HTTP- und WebSocket-Header noch TLS.
Je Frame separat mit gzip komprimiert ergaben sich 118.894 B für den
Snapshot und 1.747.738 B für die Deltas. Das ist ein Offline-Vergleich.
Die ausgehandelte WebSocket-Kompression am Proxy wurde hier nicht
gemessen. Mobile und Desktop abonnieren dieselben Frames. Der Stream
ist für ein mobiles Änderungssignal unverhältnismäßig groß, vor allem
wegen der wiederholten Noise-Historie und der mitgelieferten Paketdaten.
Vorschlag für einen eigenen Folgeschritt ist ein optionales schlankes
WebSocket-Profil mit Sequenz, Verbindungsstatus, Policy-Revision und
betroffenen Kanälen bzw. Archivfortschritt. Dafür reichen Metadaten ohne
Rohpakete und vollständige Statushistorie.

Die 307 Python-Tests, der Chromium-Live-Test für Mobile und die
Desktop-Live-Regression bestanden. Chromium prüfte auch das bestehende
Archiv- und Detail-Layout bei 360, 393 und 430 CSS-Pixeln in beiden
Farbschemata. Der Live-Test deckt doppelte Ereignisse, verspätete
Commits, geöffnete Details, eine überholte HTTP-Antwort beim
Policy-Wechsel, Verbindungsabbruch, Sequenzlücke, Wiederaktivierung,
Kanallisten-Aktualisierung sowie Scrollposition und Sprunghinweis ab.
Die Tests liefen lokal mit Touch-Emulation.

## Sprint 4b · WebSocket-Signalprofil

Mobile verbindet sich über `/ws?stream=signal`. Dieses Profil hat eine
eigene Sequenz. Snapshots liefern MQTT-Verbindungsstatus, Archivfehler
als Wahrheitswert, öffentliche Policy-Revisionen und jüngste Kanalmarker.
Jeder Kanalmarker enthält seine Sequenz, den OnAir-Empfangszeitpunkt in
Unix-Sekunden und ein Kennzeichen für rückwärts laufende Empfangszeit.
Pro Batch wird höchstens ein Marker je Kanal gesendet. Dafür zählen
dekodierte Group-Text-RX nach der öffentlichen Observer- und
Pfadprüfung. Desktop verwendet weiterhin `/ws?stream=delta` oder `/ws`.

Kanalmarker bleiben für 35 Sekunden im Serverpuffer und sind dadurch
auch nach einem Reconnect verfügbar. Ein Archiv-Commit kann in dieser
Zeit einen ausstehenden Abruf wecken. Nach einem Snapshot oder Verlust
in der Live-Queue gilt zusätzlich ein Nachholfenster von 6,5 Sekunden.
Der Commit-Hinweis meldet einen Fortschritt des Writers und enthält
keine Paketanzahl oder Kanalzuordnung. Das Nachholfenster bleibt für
weitere Commit-Hinweise bis zum Ablauf offen. Die betroffenen Inhalte stammen
aus den öffentlichen Archiv-APIs. Bei einem Policy-Wechsel ersetzt ein
Snapshot die wartenden Frames und verwirft bisherige Kanalmarker.
Bei Rückstau ersetzt ein kompakter Snapshot die wartenden Frames.

### 60-Sekunden-Replay und Abnahme

Direktvergleich mit dem Mobile-Client aus Sprint 4 bis Archiv-ID
2.770.708. Beide Läufe verwendeten dieselben 76 Pakete mit 23 dekodierten
`Public`-Empfängen, 46 Live-Gruppen im Ausgangspuffer und 2.034
Noise-Samples aus einem gemeinsamen Abzug. Frames liefen im
250-ms-Raster und Archiv-Commits alle fünf Sekunden in eine temporäre
SQLite-Datei. In Chromium mit Touch-Emulation bei 393 × 852 CSS-Pixeln
war der `Public`-Verlauf geöffnet.

| Messgröße | Sprint 4 · Paketdeltas | Sprint 4b · Signale |
| --- | ---: | ---: |
| WebSocket-Snapshot, UTF-8 | 1.907.899 B | 146 B |
| WebSocket-Deltas, UTF-8 | 48 / 22.402.228 B | 19 / 3.782 B |
| WebSocket gesamt, UTF-8 | 24.310.127 B | 3.928 B |
| Zusätzliche Archivabrufe / JSON | 6 / 3.129 B | 5 / 2.845 B |
| Neue / entfernte Zeilen / Zählertextänderungen | 1 / 0 / 4 | 1 / 0 / 4 |
| Chromium Layout / Stilberechnung / JavaScript | 0,89 / 0,47 / 23,06 ms | 1,46 / 0,59 / 6,13 ms |

Das unkomprimierte WebSocket-Volumen sank um **99,984 %**. Die Werte
messen JSON im lokalen Replay ohne Transport-Header. Chromium-Zeiten
und die Anzahl der zeitgesteuerten Abrufe stammen aus je einem Lauf.
Der ursprünglich dokumentierte Sprint-4-Lauf hatte bei 2.035 Noise-Samples
ebenfalls fünf zusätzliche Archivabrufe.

308 Python-Tests bestanden. Der WebSocket-Integrationstest prüft die
öffentliche Observer- und Pfadsichtbarkeit, die Bündelung pro Kanal,
verspätete Archiv-Commits, Reconnect und Policy-Invalidierung. Die
Chromium-Prüfungen für Mobile Live, mobile Archivansichten und Desktop
Live bestanden.

## Sprint 5a · Ausbreitungskarte

„Ausbreitungskarte“ öffnet aus den Empfangsdetails eine eigene Ansicht.
Leaflet lädt beim ersten Aufruf mit kartierbaren Standorten und richtet
die Karte auf diese Standorte aus. Kreise stehen für Repeater, Quadrate
für Observer. Die Karte bleibt beim Scrollen der Pfadliste sichtbar.
Ein Tipp hebt den Empfangspfad hervor. „Alle Pfade“ setzt die Auswahl
zurück. Zurück führt zu den Empfangsdetails mit ihrem bisherigen
Scrollstand. Beide Farbschemata unterstützen Kartenverschiebung und
Zwei-Finger-Zoom.

`GET /api/archive/messages/{id}/propagation?channel=…&cursor=…` verwendet
den Gruppenanker, Archivstand und die öffentliche Policy der Empfangsdetails.
Ein Policy-Wechsel verwirft die geöffnete Geometrie und lädt die Ansicht neu.
Die Antwort enthält deduplizierte Standortreferenzen und geordnete Referenzen
je Empfang. Die Suche ist auf 128 öffentliche Empfänge und 2.000 Kandidaten
begrenzt. Eine erreichte Grenze erscheint als „Karte unvollständig“.

Die Standorte gelten zur OnAir-Empfangszeit. Datierte Overrides gelten ab
ihrem Beginn einschließlich. Ohne Override gelten die belegten historischen
ADVERT-Positionen. Für Observer muss die vollständige ID vorliegen.
Gemeinsame geografische Teilstrecken erscheinen einmal. Gezeichnet werden
nur benachbarte, kartierbare Stationen. Unbekannte, mehrdeutige und
positionslose Hops bleiben als Lücken sichtbar. Bei Direktempfang kann der
Observer erscheinen, der Senderstandort fehlt. RSSI und SNR stehen nur beim
kartierbaren letzten Hop zum Observer, soweit der Empfang diese Werte enthält.

### Messung und Abnahme

Lesestichprobe bis Archiv-ID 2.773.486. Aus bis zu drei Listenseiten je
konfiguriertem Kanal wurden 48 Gruppen mit mehreren Pfadfolgen gewählt,
davon 24 mit besonders vielen Empfängen. Die Zeiten enthalten die
Archivabfrage, historische Standortauflösung und JSON-Serialisierung.

| Messgröße | Anzahl | Median / p95 / Maximum |
| --- | ---: | ---: |
| Leerer Standortcache | 48 | 70,03 / 96,74 / 128,54 ms |
| Gemeinsamer Standortcache | 96 | 6,79 / 29,43 / 126,02 ms |
| UTF-8-JSON ohne Header und Kompression | 144 | 5.174 / 6.844 / 7.953 B |

Am Archivbeleg 2.017.162 mit 12 Empfängen wurde ein datierter Override
vor und ab Gültigkeitsbeginn geprüft. Eine temporäre Ignore-Regel
entfernte acht betroffene Empfänge. Die Regeln lagen in SQLite-TEMP-Tabellen
über dem schreibgeschützt geöffneten Archiv. Unbekannte und mehrdeutige
Hops kamen in den archivierten Pfaden selbst vor.

Chromium prüfte drei archivierte Nachrichten mit 12–37 Empfängen,
11–42 Markern und 13–52 eindeutigen Teilstrecken. Die sechs
Smartphone-Screenshots decken 360 × 780, 393 × 852 und 430 × 932
CSS-Pixel in beiden Farbschemata ab. Zwischen Antippen und den ersten zwei
Frames nach dem Kartenaufbau meldete Chromium 3,33–20,40 ms Layout,
1,91–3,80 ms Stilberechnung und 11,16–16,19 ms JavaScript. Die Werte
messen Main-Thread-Zeit. Kachelübertragung und physische Mobilgeräte
sind darin nicht enthalten.

309 Python-Tests, die Chromium-Prüfungen für Mobile-Archiv und Mobile
Live sowie Kartenprüfung mit Hervorheben, Zoom und Zurück/Vorwärts
bestanden.

## Sprint 5b · Topologie und Empfangszeiten

Die mobile Ansicht öffnet aus den Empfangsdetails. Das scrollbare SVG
verwendet Raute, Kreis und Quadrat für Absender, Repeater und Observer.
Pfeile verbinden benachbarte Stationen der beobachteten Folge. Eine dickere
Linie kennzeichnet mehrere Empfänge mit derselben Teilstrecke. Unbekannte und
mehrdeutige Präfixe bleiben je Vorkommen eigene gestrichelte Knoten.
Ein Tipp auf einen Empfang hebt seinen Pfad hervor und zeigt die vollständige
Hop-Folge einschließlich Wiederholungen. „Alle Pfade“ setzt die Auswahl
zurück. Die Liste sortiert nach OnAir-Empfangszeit und bei Gleichstand nach
Archiv-ID. Der erste sichtbare Empfang liegt bei `+0 s`. Bei fehlender
oder nicht als Empfangspfad interpretierbarer Folge erscheint nur das
Empfangsereignis ohne verbundene Teilstrecke.

`GET /api/archive/messages/{id}/propagation?channel=…&cursor=…&topology=true`
verwendet Anker, Archivstand und zentrale öffentliche Leseregel aus Sprint 5a.
Die Projektion enthält lokale Referenzen, Rollen, Anzeigenamen, Hop-Folgen
und OnAir-Empfangszeiten. Eine Policy-Revision verwirft die offene Auswahl
und lädt die öffentliche Ansicht erneut. Die Suche umfasst höchstens 128
öffentliche Empfänge und 2.000 Kandidaten. Die Oberfläche kennzeichnet
begrenzte Ergebnisse und zeigt die Empfangszahl als Untergrenze.

### Messung und Abnahme

Schreibgeschützte Archivstichprobe bis ID 2.774.431. Aus höchstens drei
Listenseiten je konfiguriertem Kanal wurden 48 Gruppen mit mehreren
Pfadfolgen gewählt, davon 24 mit besonders vielen Empfängen. Je Gruppe
wurden drei Abfragen einschließlich kompakter UTF-8-JSON-Serialisierung
gemessen.

| Messgröße | Median / p95 / Maximum |
| --- | ---: |
| Projektion mit Serialisierung | 6,83 / 7,64 / 11,22 ms |
| JSON ohne Header und Kompression | 3.972 / 5.125 / 5.489 B |

Sechs Smartphone-Aufnahmen in Chromium bei 360 × 780, 393 × 852 und
430 × 932 CSS-Pixeln in beiden Farbschemata. Die drei Archivgruppen
(621.178, 2.749.120 und 2.767.526) enthielten 8–37 Empfänge, bis zu
18 Hops je Pfad, 14–126 SVG-Knoten und 16–184 gerichtete Teilstrecken.
Vom Antippen bis zu zwei Frames nach Aufbau meldete Chromium
3,84–25,52 ms Layout, 1,28–5,02 ms Stilberechnung und 1,27–4,51 ms
JavaScript. Beim Hervorheben lag keine dieser drei Messgrößen über 3,27 ms.
Die Werte stammen aus Smartphone-Emulation am lokalen Rechner.

310 Python-Tests sowie die Chromium-Prüfungen für Mobile-Archiv und Mobile
Live bestanden. Geprüft wurden gemeinsame Teilstrecken, Schleifen und
Selbstschleifen, getrennte mehrdeutige Präfixe, fehlende Pfade, unvollständige
Ergebnisse, Antippen, Wischen, Browser-Historie und Policy-Wechsel bei
ausgewähltem Pfad.

## Sprint 6 · Technische Gesamtabnahme und Deployment-Vorbereitung

Stand 30.11.2026. Die Abnahme verbindet die Mobile-Regressionsfälle aus
Sprints 2b bis 5b mit isoliertem HTTPS-, MQTT- und WebSocket-Betrieb.
Die neue Messung nutzt ein temporäres Schema-19-Archiv mit synthetischen
Empfängen. Die früheren Messungen am realen Archiv bleiben die Grundlage
für Laufzeiten und Antwortgrößen bei historischen Abfragen.

| Prüfpfad | Ergebnis |
| --- | --- |
| Kanalliste → Verlauf → Empfangsdetails → Karte/Topologie → zurück | Chromium prüfte dieselbe Nachricht bei 360, 393 und 430 CSS-Pixeln, in beiden Farbschemata, mit Paging, Pfadauswahl, Leaflet-Zoom und Browser-Historie. Die Kachelanfragen erhielten lokale Testantworten. Karte und Topologie verwenden den Archivstand der Empfangsdetails beim Öffnen. |
| Korrelation und Zähler | Die Archivtests prüfen vollständige Payload und Version, die inklusive 30-Sekunden-Grenze, stabile Anker über Seitengrenzen, abweichende Hashes, eindeutige Pfadfolgen, chronologische Belege und Untergrenzen bei begrenzter Evidenz. Der Live-Test bestätigt einen zusätzlichen Empfang am selben Anker und eine einzelne Nachrichtenzeile. Historische Seiten behalten ihre Archiv-Obergrenze. |
| Live, Reconnect und verspätete Commits | Chromium prüfte Sequenzlücke, Reconnect, Hintergrundpause und verspätete Commits. Ein neuer Fall reproduzierte den Verlust des zweiten Commit-Hinweises innerhalb des Nachholfensters bei bereits abgelaufenen Kanalmarkern. Der Browser berücksichtigt jetzt alle Hinweise im bestehenden Fenster von 6,5 Sekunden. Der Test prüft nach dem zweiten Commit den zusätzlichen Empfang und den aktualisierten Zähler. |
| Öffentliche Kanäle und Repeater-Regeln | Die Kanalliste liefert die konfigurierten Namen. Ein unbekannter Kanal wird bei Aktivität, Verlauf, Detail und beiden Projektionen abgewiesen. Die öffentliche Leseregel filtert ignorierte Observer und betroffene Pfadpräfixe vor Ankerbildung und Zählung sowie beim Live-Signal. Kartenpositionen prüfen zusätzlich datierte Overrides und die gemeinsame Sichtbarkeitsregel. |
| Policy-Revision und Datenschutz | Die Archiv-Cursor binden Kanal, Gruppe bzw. Seitengrenze, Archivstand und historische Policy. Ein Wechsel invalidiert alte Cursor, einschließlich Live-Cursor. Die Erneuerung eines Detail-Cursors prüft den Anker erneut. Der Browser verwirft bei geänderter historischer oder aktueller Ansichtsrevision den Anzeigenzustand und laufende Abrufe. Archivantworten verwenden `no-store`. Das Signalprofil enthält Kanalmarker und Status, die archivierten Inhalte kommen über HTTP. |

310 Python-Tests, 18 Deno-Skripte und alle 21 Chromium-Skripte
bestanden. Python und Chromium liefen außerhalb der Sandbox. Der
dichte Desktop-Kartentest bestand mit verlängertem Zeitlimit. Die
Desktop-MeshLive-Fixture prüft beim Laden des Desktop-Einstiegs nur
dessen Ressourcen. Das unabhängige Laden der Mobile-Ressourcen prüft
der mobile Archivtest.

### SQLite-Verbindungen

Python 3.13 meldete im ursprünglichen Gesamtlauf 14 ungeschlossene
SQLite-Verbindungen. Die Allokationsspuren führten zu 13 Aufrufstellen in
Test-Fixtures. Der SQLite-Kontextmanager beendet die Transaktion, die
Verbindung blieb bis zur Freigabe durch Python offen. Die neun betroffenen
Stellen in versionierten Neighbor-, Noise- und Observer-Tests schließen
die Verbindung jetzt explizit. Vier Warnungen stammen aus den lokal
vorhandenen, von Git ignorierten Dateien `tests/test_archive.py` und
`tests/test_repeaters.py`. Eine separate Zählung im mobilen Lesepfad
ergab 240 Öffnungen und 240 explizite Schließungen. Sie deckte jeweils
parallele Anfragen für Aktivität, Verlauf, Details, Karte und Topologie
sowie Live-Abfragen und einen ungültigen Cursor ab.

### Ressourcen bei gleichzeitiger Nutzung

Ein lokaler Durchlauf mit vier Desktop-WebSockets (`delta`) und drei
nachfolgende Mischlastläufe mit zusätzlich vier Mobile-WebSockets
(`signal`). Je Lauf gingen 120 synthetische RX über MQTT ein. Pro
Mischlastlauf kamen 15 Gruppen von jeweils vier parallelen Abrufen
des Nachrichtenverlaufs über HTTPS hinzu. Die Werte erfassen den
OnAir-Prozess sowie unkomprimiertes WebSocket-JSON je Client ab
Snapshot.

| Messgröße | 4 Desktop | 4 Desktop + 4 Mobile |
| --- | ---: | ---: |
| Messdauer | 11,17 s | 13,12–13,20 s |
| Prozess-CPU-Zeit | 0,17 s | 3,60–3,71 s |
| Prozess-RSS am Laufende | 77.952 KiB | 82.124–84.716 KiB |
| WebSocket-JSON je Desktop | 151.540 B | 408.431–687.812 B |
| WebSocket-JSON je Mobile | — | 11.435–11.617 B |
| p95 je Vierergruppe von HTTPS-Archivabrufen | — | 139–152 ms |

Nach dem Desktoplauf waren 21 Deskriptoren offen. Nach jeder
Mischlastphase waren es bei geschlossenen Clients 25, jeweils dieselben
vier zusätzlichen Deskriptoren für die SQLite-Hauptdatei. Das Plateau
und die ausgeglichenen Öffnungs- und Schließzählungen passen zur
Wiederverwendung von Datenbank-Deskriptoren im Unix-VFS von SQLite.
Die Datenmenge im Live-Puffer wuchs zwischen den Läufen und vergrößerte
die Desktop-Snapshots. Die Messung deckt kurze Lastphasen mit kleinem
Testarchiv ab. Für den Aufwand historischer Abfragen und die Wirkung
großer Statusframes gelten die separaten Messungen der früheren Sprints.
[SQLite-Quellcode zum Unix-VFS](https://sqlite.org/src/doc/trunk/src/os_unix.c).

### Deployment-Abnahme

`docker compose config --quiet` und der Build des aktuellen Dockerfiles
bestanden. Die lokale Prüfung verwendet Container mit gemeinsamem
isoliertem Loopback, ein temporäres Datenverzeichnis, Test-MQTT und die
öffentliche Nginx-Konfiguration aus der Betriebsdokumentation mit einem
lokalen TLS-Zertifikat. Das Image läuft als UID 10001 mit SQLite 3.54.1.
`nginx -t` bestand mit Nginx 1.26.3. Der Test prüfte beide
WebSocket-Profile über WSS, 66 Sekunden Leerlauf am Proxy, Reconnect
mit abgelaufenem Kanalmarker und Archivnachlauf. Ein MQTT-Testempfang
war zuerst im Signal und nach dem Commit im Archiv sichtbar. Der
Container meldete `healthy`.
[Vorlage für den Reverse Proxy](repeater-admin.md#sprint-5--technische-abnahme-und-betriebsübergabe).

Für die getrennt freizugebende Inbetriebnahme gelten drei Abnahmepunkte.

1. Den Kanalumfang der tatsächlich eingebundenen `channels.json`
   freigeben. Alle so konfigurierten Kanäle werden öffentlich angeboten,
   einschließlich ihrer entschlüsselten Archivtexte. Die Kanalliste
   ist eine öffentliche Datenansicht. Empfangsdetails enthalten die
   archivierten öffentlichen Observer-Bezeichnungen und -IDs. Die Karte
   lädt Hintergrundkacheln über OpenStreetMap. Dabei erhält der
   Kacheldienst die angeforderten Kachelkoordinaten und die Client-IP.
2. Die Konfiguration des öffentlichen Ziel-VHosts mit `nginx -t` prüfen.
   Nach dem freigegebenen Wechsel über den vorgesehenen Hostnamen
   `/mobile`, den HTTP-Archivabruf und beide WebSocket-Profile kontrollieren.
   Die Proxy-Konfiguration muss den Querystring und das Upgrade
   weitergeben. Ein neuer Testempfang muss im Archiv ankommen.
   [Nginx WebSocket Proxying](https://nginx.org/en/docs/http/websocket.html).
3. Die folgende Kurzanleitung auf einem physischen Smartphone ausführen.

### Kurze Smartphone-Abnahme

1. `/mobile` im vorgesehenen Browser öffnen. Freigegebene Kanäle,
   Aktivitätszeit und Status prüfen. Einen aktiven Kanal öffnen,
   nach oben scrollen und ältere Nachrichten nachladen. Der sichtbare
   Ausschnitt bleibt erhalten.
2. Eine Nachricht mit mehreren Empfängen öffnen. Zähler und Zeitfolge mit
   dem Verlauf abgleichen. In Karte und Topologie denselben Empfang
   auswählen. Die Hervorhebung muss dem gewählten Empfang folgen. Karte
   verschieben und mit zwei Fingern zoomen. Zurück muss zum bisherigen
   Ausschnitt der Empfangsdetails führen.
3. Einen erwarteten Testempfang bei offenem Verlauf oder offenen Details
   beobachten. Danach das Smartphone länger als 60 Sekunden offline
   lassen, während eine weitere Testnachricht archiviert wird.
   Nach Wiederverbindung müssen Status und Archiv wieder aktuell sein.
4. Die öffentliche Ansicht mit einer freigegebenen Testregel für einen
   Observer oder Hop prüfen. Betroffene Empfänge dürfen in Verlauf,
   Details, Karte und Topologie nicht erscheinen. Browser, OS und die
   beobachteten Anker bzw. Empfangszeiten für die Freigabe notieren.

### Verbleibende Risiken und Freigabe

Die kontrollierte Funkreferenz für 30 Sekunden steht aus. Identische
Aussendungen im selben Fenster können zu einer Gruppe verschmelzen,
verspätete Feeds können dieselbe Aussendung auf mehrere Gruppen verteilen.
Die Zähler beschreiben öffentliche Archivempfänge und Pfadfolgen.
Begrenzte Abfragen können Untergrenzen liefern. Die Kanalaktivität
prüft die jüngsten 64 Kanalzeilen. Die öffentliche Freigabe eines
Kanalnamens umfasst auch Archivtexte, die früher unter diesem Namen
dekodiert wurden.
Nach Ende des Nachholfensters bleiben ein neues öffentliches Signal,
eine Wiederverbindung oder erneutes Öffnen mögliche Anlässe für den
erneuten Abruf. Offene Karte und Topologie zeigen ihren Abrufstand.
Ein offline angezeigter Stand kann eine Policy-Änderung erst nach
Wiederverbindung übernehmen.
[Versuchsplan für die Funkreferenz](#kontrollierte-funkreferenz).

Empfehlung ist die technische Freigabe zur kontrollierten Inbetriebnahme,
sobald öffentlicher Kanalumfang, Zielproxy und Smartphone-Abnahme
bestätigt sind. Das Korrelationsfenster bleibt als Annahme dokumentiert.

## Prüfung in Sprint 0

18 gezielte Bestandstests zu Kanaldekodierung, Live-Puffer und öffentlichen
Repeater-Regeln bestanden. Der separate Archiv-HTTP-Lauf erreichte sein
Zeitlimit. Der WebSocket-Test zum Policy-Wechsel meldete einen Fehler beim
Warten auf die Verbindung und erreichte im Wiederholungslauf das Zeitlimit.
Die Archivstichprobe und die Query-Pläne stammen aus einem Read-only-Zugriff.

Der kurze Wiederholungslauf in Sprint 1 endete im Archiv-HTTP-Einzeltest
nach acht Sekunden und im WebSocket-Policy-Test nach neun Sekunden,
dort nach einem Fehler beim Verbindungsaufbau. Loopback-Bind/Listen ist
in der Sandbox gesperrt. Beide Tests arbeiten intern über ASGI bzw.
Queues und öffnen keinen Server-Socket. Ein einfacher
`asyncio.to_thread()`-Aufruf lief durch. Die Ursache der Timeouts
bleibt offen.

## Sprint 1 · Korrelation

### Archivstichproben und Fenstervergleich

Lokales SQLite-Archiv, Schema 19, nur lesend, Snapshot bis Paket-ID
2.765.737. Pro Stichtag die letzten 5.000 `GRP_TXT`-Zeilen nach ID über
`packets_kind_id` gelesen. Die historischen ID-Obergrenzen stammen aus
einem Seek über `packets_received` bis 12:00 UTC. Der jüngste Block
übernimmt die Stichprobe aus Sprint 0. Alle Zeitangaben in der Tabelle
sind UTC.

| Empfangszeitraum 2026 | Archiv-ID-Spanne | Vollständige Observer-IDs | RX ohne Observer-ID | RX mit dekodiertem Kanal |
| --- | ---: | ---: | ---: | ---: |
| 19.09. 05:40 bis 20.09. 11:54 | 124.993–142.223 | 2 | 4.303 | 3.994 |
| 14.10. 14:39 bis 15.10. 11:59 | 854.760–878.226 | 2 | 0 | 3.430 |
| 07.11. 19:44 bis 08.11. 09:59 | 2.001.310–2.015.954 | 3 | 0 | 3.276 |
| 29.11. 18:44 bis 30.11. 03:52 | 2.752.995–2.765.646 | 5 | 0 | 2.240 |

Insgesamt sechs verschiedene vollständige Observer-IDs. Alle 20.000
Zeilen waren RX der Protokollversion 0. Die erneut aus `raw_hex`
dekodierten Typen, Versionen, Pfade und vollständigen Payloads stimmten
mit der Archivdekodierung überein. Alle gemeldeten Hashes entsprachen
der Gessaman-Berechnung aus Sprint 0. Es gab keine fehlenden oder
abweichenden Hashes und keinen Hash mit mehreren Payloads. Das Archiv hatte
keine aktive Ignore-Regel. Zeilen ohne Observer-ID erlauben nur die
Sichtbarkeitsprüfung anhand der vorhandenen Paketmerkmale und keine
Zuordnung zu einem vollständigen Observer.

Die Tabelle zählt Nutzdatenidentitäten je Stichprobe, deren Dauer vom
ersten bis zum letzten Empfang das Fenster überschreitet, sowie die
daraus erzeugten Gruppen. Als Basis dienen 3.366 Identitäten insgesamt,
davon 2.360 in den 12.940 RX mit dekodiertem Kanal.

| Fenster | Spanne darüber, alle / dekodiert | Gruppen nach Anwendung, alle / dekodiert |
| --- | ---: | ---: |
| 10 s | 388 / 297 | 3.772 / 2.671 |
| 30 s | 9 / 7 | 3.375 / 2.367 |
| 60 s | 4 / 3 | 3.370 / 2.363 |
| 120 s | 2 / 1 | 3.368 / 2.361 |

Bei Identitäten mit mehreren RX lag die Spanne im Median bei 4,75 s
und bei p95 bei 13,46 s. Von den sieben dekodierten Identitäten mit
Spanne über 30 s hatten drei ausschließlich kürzere Einzelabstände.
Eine hatte rund 58 Minuten Abstand zwischen zwei aufeinanderfolgenden
Empfängen. Payload-Gleichheit allein würde diese zusammenführen.
Unter RX mit vollständiger Observer-ID wiederholte sich die Kombination
aus ID, Rohframe, Feed-Uhrzeit, RSSI und SNR in den Stichproben nicht.
Die Kombination liefert keinen verlässlichen Nachweis einer doppelten
MQTT-Zustellung. Stichprobenränder können Empfänge abschneiden. Die
Gruppenzahlen erlauben keine Messung von Fehlzuordnungen.

### Empfohlene Korrelationsstrategie

1. Die [zentrale öffentliche Leseregel](#empfangspfade-und-spätere-karte)
   mit derselben Policy-Revision auf jeden Kandidaten anwenden.
   Unsichtbare RX dürfen weder Anker noch Zähler oder Seitenbegrenzung
   beeinflussen.
2. Sichtbare `GRP_TXT`-RX je Typ, Protokollversion und vollständiger,
   binär gleicher Funk-Payload chronologisch nach
   `(received, Archiv-ID)` verarbeiten. Der erste freie Empfang öffnet
   ein **inklusives 30-Sekunden-Fenster**. Der erste passende Empfang
   jenseits dieser Grenze öffnet eine neue Gruppe. Spätere RX verschieben
   die Grenze nicht. Bei identischen Payloads nach 0, 30 und 60 s
   gehören die ersten zwei RX zur ersten Gruppe.
3. Den Observer-Hash für die Kandidatensuche verwenden. Jeder Treffer
   braucht den vollständigen Bytevergleich. Der Zeitindex ermöglicht
   eine vollständige Kandidatensuche im begrenzten Intervall auch bei
   fehlenden oder abweichenden Hashes. Für die Korrelation gilt der
   OnAir-Empfangszeitpunkt. Eine ältere Feed-Uhrzeit lässt das Fenster
   nicht wieder aufgehen. Ein nach Ablauf eingetroffener Feed kann
   dadurch eine weitere Gruppe erzeugen.
4. Archiv-IDs als Belege beibehalten. Mehrere Zustellungen nur bei
   belastbarer Zustellidentität zusammenzählen. Für Group-Text fehlen
   im bestehenden Archiv MQTT-DUP, Message-ID und normalisierte
   Quellzeit. Daher sichtbare Archivempfänge zählen und Wiederholungen
   desselben Observers beibehalten.
5. Den Anker aus einer festgelegten Archiv-Obergrenze und Policy-Revision
   reproduzieren. Beim Paging den offenen Anker je Payload
   weiterreichen oder von einer bekannten Gruppengrenze aus
   rekonstruieren. Ein Abstand über 30 s trennt sicher. Ein Ausschnitt
   mit unbekanntem Vorlauf kann trotz Fensterbegrenzung einen falschen
   Anker erzeugen. Bei erreichtem Suchbudget die Vollständigkeit offen
   lassen und die Suche fortsetzbar halten.

30 s umfasst deutlich mehr der beobachteten Payload-Gruppen als 10 s.
60 s und 120 s führen nur vier bzw. sechs weitere dekodierte Gruppen
zusammen und vergrößern die Zeitspanne, in der zwei byteidentische
Funkaussendungen verschmelzen können. Identische Wiederholungen im
selben Fenster bleiben mehrdeutig. Für eine spätere Kalibrierung braucht
es kontrollierte Funkreferenzen.

### Kandidatenabfragen und Referenzfälle

Je sechs gleichmäßig über die zeitlich sortierten dekodierten
Payload-Identitäten ausgewählte Fälle pro Zeitraum. Hash- und
Zeitabfragen beginnen beim ersten Empfang der Identität. Die
Kanalabfrage blickt von dort 15 Minuten zurück. Median und p95 aus
24 Fällen mit je drei warmen Wiederholungen, inklusive SQLite,
JSON-Dekodierung, öffentlicher
Leseregel und ggf. Bytevergleich. Die JSON-Größe ist die Summe der
Bytegrößen der zurückgegebenen `packet_json`-Felder.

| Index und Abfrage | ms Median / p95 | Zeilen Median / p95 | KiB Median / p95 |
| --- | ---: | ---: | ---: |
| `packets_hash_id`, 30 s, ID-Obergrenze | 0,056 / 0,218 | 6 / 26 | 10,3 / 34,1 |
| `packets_received`, 10 s | 0,059 / 0,217 | 6 / 25 | 10,3 / 32,7 |
| `packets_received`, 30 s | 0,097 / 0,377 | 11,5 / 43 | 16,3 / 69,2 |
| `packets_received`, 60 s | 0,160 / 0,814 | 18 / 86 | 25,4 / 125,4 |
| `packets_received`, 120 s | 0,189 / 1,319 | 20,5 / 139 | 31,5 / 212,5 |
| `packets_channel_id`, 15 min, ID-Spanne und Limit 100 | 0,763 / 1,226 | 34 / 100 | 49,6 / 149,3 |

`EXPLAIN QUERY PLAN` zeigte jeweils einen Index-Seek. Die Hash- und
Zeitabfragen lieferten nach Bytevergleich für alle 24 Fälle und vier
Fenster dieselben IDs. Beim Hash-Index ist die Zeit ein Restfilter.
Eine historische Kanalabfrage mit der globalen ID-Obergrenze lief im
ersten Versuch in das 15-Sekunden-Budget des Messlaufs. Die gemessene
Kanalabfrage hatte deshalb zusätzlich eine untere und eine obere ID
aus dem jeweiligen Stichprobenblock. Für ungebundene historische
Zeitspannen den Zeitindex und ein Abfragebudget vorsehen.
Ein kompaktes Detail-JSON aus denselben 24 Gruppen mit 30 s kam
exemplarisch auf 1,25 KiB im Median und 4,41 KiB bei p95.
Das Maß umfasst Archiv-ID, Observer-Label, Empfangszeit, RSSI, SNR,
Hop-Präfixe und Präfixbreite. Es ist eine lokale Serialisierung.

Sechs vorhandene Tests zur Kanal- und Frame-Dekodierung sowie sieben
synthetische Fälle mit diesen Fixtures, echter öffentlicher Leseregel
und temporärer SQLite-Datei bestanden. Die synthetischen Erwartungen
prüften unterschiedliche Pfade bei gleichen Bytes, inklusive
Fenstergrenzen und ausgeschlossene Verkettung, identische Wiederholung
bzw. verspäteten Feed, fehlenden/falschen Hash und erzwungene
Hash-Kollision samt Versionswechsel, verborgenen Observer und Hop vor
der Ankerbildung, mehrdeutige und nachweisliche MQTT-Dopplung sowie
die Sortierung bei abweichender Zeit- und ID-Reihenfolge. Eine
nachweisliche MQTT-Dopplung nutzte eine synthetische Zustell-ID.

### Kontrollierte Funkreferenz

Im Testkanal mit einem Sender und mindestens zwei Observern senden.
Senderzeit, vollständige Payload und Empfang je Observer mit
synchronisierten Uhren mitschneiden. Eine einzelne Sendung ohne und
mit Weiterleitung erfassen. Danach je drei Paare desselben Rohframes
mit 5, 15, 30, 45 und 90 s Abstand aussenden. Bei einem getrennten Lauf
einen Observer-Feed um 15, 35 und 70 s verzögern und eine MQTT-Meldung
in einer isolierten Testzuführung doppelt zustellen. Mit Senderprotokoll
und Mitschnitten getrennte Funkaussendungen, Weiterleitungen und
Broker-Zustellungen zuordnen und für alle vier Fenster die getrennten
und verschmolzenen Gruppen zählen.
