# Administrative Repeater-Verwaltung

## Sprint 1 · Schema 19 und zentrale Leseregel

`Archive` führt Schema 19 in der regulären Migrationstransaktion aus, bevor
die beiden Archivschreiber starten. Die Migration legt `repeater_admin` an
und setzt `PRAGMA user_version=19`. Bei einem Rollback werden die Tabelle und
die Schema-Version gemeinsam zurückgesetzt. Die Migration liest und schreibt
keine Paket-, ADVERT- oder TRACE-Zeilen. Bestehende manuelle Knoten bleiben
in `manual_nodes` und behalten ihre bisherige Bedeutung.

| Feld | Bedeutung |
| --- | --- |
| `public_key` | Vollständiger Public Key mit 64 kleingeschriebenen Hexzeichen, Primärschlüssel. |
| `ignored` | Ignore für die Identität über alle Zeiträume. Gibt Ignore nach einer Änderung auf `0` frei. |
| `latitude`, `longitude` | Optionales Koordinatenpaar in Dezimalgrad. `(0, 0)` ist entsprechend der bestehenden Positionsauswertung ungültig. |
| `valid_from` | Optionaler inklusiver Beginn in Unix-Sekunden (UTC). Ohne Beginn gilt die Position für alle bekannten Ereigniszeiten. |
| `approximate` | Kennzeichnet die überschreibende Position als ungefähr. |
| `note` | Interne Freitextnotiz. |
| `revision` | Versionsnummer pro Key für die spätere Prüfung konkurrierender Änderungen. |

`RepeaterPolicy` lädt die leserelevanten Felder aus dem SQLite-Snapshot des
Aufrufers. Die Notiz und die Schreibrevision werden dabei nicht gelesen.
`is_ignored()` entscheidet am vollständigen Key. `has_ignored_prefix()`
erkennt bei öffentlichen Ausgaben ein Präfix, das auf einen oder mehrere
ignorierte Keys passt. Alle Kandidaten bleiben für die Identitätsprüfung
verfügbar. Präfixkollisionen werden weiterhin vom jeweiligen Resolver erkannt.

`position_at()` erhält einen bereits aufgelösten Key, die Ereigniszeit und
den bisherigen Standortabruf. Ignore hat Vorrang. Bei gültiger manueller
Position liefert die Regel deren Koordinaten, Herkunft und Genauigkeitsmerkmal.
Außerhalb der Gültigkeit oder bei unbekannter Ereigniszeit wird der bestehende
Standortabruf aufgerufen. Damit kann die TRACE-Karte die Zeitachse und die
Konfliktbehandlung für ADVERT-Belege weiterverwenden.

## Prüfung und Laufzeit

Die Regressionstests verwenden temporäre SQLite-Dateien. Sie vergleichen
die Paket- und TRACE-Zeilen vor und nach einer Migration von Schema 18 und
prüfen Neustart, Rollback, Datenbank-Constraints, Notizen, kollidierende
Präfixe sowie den Vorrang der manuellen Position bei einem Standortkonflikt.
Ein SQLite-Authorizer verweigert während einer Testmigration sämtliche
Datenzugriffe auf `packets`. Die vollständige Python-Suite bestand mit
275 Tests, einschließlich der HTTP- und WebSocket-Regressionen.

Der lokale Benchmark misst ausschließlich die additive Schema-19-Transaktion
einschließlich Commit. Auf demselben Dateisystem wie der Worktree wurden mit
SQLite 3.46.1, WAL und `synchronous=FULL` je elf Läufe auf temporären Datenbanken
mit synthetischen Paketzeilen und Pakettypindex gemessen.

| Paketzeilen | Median | Maximum | Initialer Zuwachs |
| ---: | ---: | ---: | ---: |
| 0 | 6,396 ms | 6,587 ms | 4.096 Byte |
| 2.740.000 | 6,035 ms | 6,854 ms | 4.096 Byte |
| 4.100.000 | 6,070 ms | 6,329 ms | 4.096 Byte |

Die Messung umfasst die Migration ohne konkurrierende Schreiber. Die Abnahme
mit aktuellem Produktionssnapshot, Backup, Wiederherstellung und Bewertung
des laufenden MQTT-Empfangs gehört zur Deployment-Vorbereitung.

## Sprint 2 · Öffentliche Lesepfade

Die Filterung läuft beim Lesen und bei der Veröffentlichung. MQTT speichert
weiterhin die empfangenen Bytes und nutzt beim Schreiben alle Funkbelege.
Die öffentlichen Resolver prüfen Präfixe gegen die vollständige Identitätsmenge.
Paket- und TRACE-Routen mit einem Token, das auf einen ignorierten Key passt,
werden vorsorglich ausgeblendet. Bei einem sichtbaren Repeater mit einer
geografischen Präfixkollision kann die API dessen bereits sichtbares
Drei-Byte-Präfix als gesperrt melden. Der ignorierte vollständige Key bleibt
intern. Bei längeren eindeutigen TRACE-Präfixen gelten die bisherigen
Regeln zur Kartierbarkeit.

| Öffentlicher Datenpfad | Auswirkung |
| --- | --- |
| Knoten, Karten und Prefix Explorer | Ignore entfernt Einträge vor der Ausgabe. Kartensuche, ADVERT-Empfangspfade, MeshLive-Bootstrap und Prefix-Zähler verwenden die reduzierten Daten. |
| Repeater-Historie, Observer-Vergleich, Nachbarschaft, Routing und Distanzanalyse | Geschützte Identitäten und unsichere Tokens bleiben aus den Ansichten. Die Distanzanalyse löst die effektive Position zur Empfangszeit auf. |
| Discovery und RF-Nachbarschaftsreports | Antworten bzw. RF-Einträge mit geschützter Identität entfallen. Bei RF-Reports mit unterdrückten Einträgen fehlen die ursprünglichen Nachbarzahlen. |
| TRACE-Auflistung, historischer Vergleich, Aggregation und Messdetails | Die Regel berücksichtigt die gesamte Funkroute, einschließlich Hops ohne SNR. Betroffene korrelierte Messungen fehlen auch in Verlauf, Profilübersicht und Zusammenfassungszählern. Enthält eine korrelierte Messung einen ignorierten Observer, bleibt die gesamte korrelierte Messung privat. Ein einzelner Empfang aus einer sichtbaren Quelle kann weiterhin über die Einzelansichten erscheinen, sofern die Route selbst freigegeben ist. |
| Archiv, Live-WebSocket, Rohansicht und Replay | Unterdrückte Pakete werden vor Ausgabe und Gruppenbildung gefiltert. Bei einem wirksamen Standortoverride entfallen `raw_hex`, `payload_hex` und die vormalige ADVERT-Signatur aus den veröffentlichten Paketdaten. Die dekodierte Darstellung enthält die effektive Position und deren Genauigkeitsmerkmal. |

Aktuelle Karten verwenden die zum Abrufzeitpunkt gültige Position. TRACE
verwendet die Zeit des jeweils empfangenden Hops. Bei ADVERT-Paketdaten
entscheidet der OnAir-Empfang, auch bei abweichender Geräteuhr. Replay
wechselt die Geometrie am Gültigkeitsbeginn auf seiner Wiedergabezeitachse,
auch wenn in diesem Moment kein Paket eintrifft. Frühere Positionen bleiben
in vor dem Gültigkeitsbeginn liegenden Ereignissen sichtbar.

Server-Caches prüfen die wirksamen Verwaltungsregeln im SQLite-Lesesnapshot.
Die öffentlich ausgelieferten Nachbarschaftsantworten behalten ihre ETag-
Revalidierung. Andere API-Antworten verwenden `Cache-Control: no-store`.
Der WebSocket prüft die Regeln bei Verbindungsaufbau und im 250-ms-Zyklus.
Eine geänderte oder neu wirksame Regel verwirft den Live-Puffer und ersetzt
wartende Frames durch einen neuen Snapshot. Der Browser lädt die Seite
einmal neu, damit auch bereits dargestellte öffentliche Rohdaten, Karten
und Replay-Puffer verschwinden. Bereits ausgelieferte, laufend übertragene
oder extern gespeicherte Daten lassen sich damit nicht zurückholen.

### Datenschutzgrenzen

- Die Filterung erfasst die strukturiert erkennbaren Identitäts- und
  Standortfelder des unterstützten Protokolls. Freitext, unbekannte
  Protokollvarianten und verschlüsselte Nutzdaten können zusätzliche,
  für OnAir nicht auflösbare Verweise enthalten.
- Globale Archivstatistiken und betriebliche Statuszähler berichten
  weiter über den gesamten Empfang. Voraggregierte Zähler zu sichtbaren
  Repeatern oder sichtbaren Paaren können aus längeren Empfangspfaden
  stammen. Diese Zähler enthalten weder den geschützten Key noch dessen
  Standort. Externe Beobachtungen können eine zeitliche Zuordnung erlauben.
- Die konfigurierte Gültigkeit ist entscheidend für die öffentliche
  Standortgeschichte. Wenn auch frühere Koordinaten geschützt werden sollen,
  deckt ein Override ohne Beginndatum die gesamte Historie ab. Ignore
  unterdrückt die vollständige Identität über alle Zeiträume.
- Schutz vor Fremdcaches außerhalb der OnAir-Anwendung und vor Daten aus
  anderen MQTT-Subscribern gehört zur Deployment-Prüfung. Der geschützte
  Schreibzugang folgt in Sprint 3.

### Abnahme und Laufzeit

Die Regression nutzt signierte Test-ADVERTs, echte Wire-Payloads, temporäre
Archive und beide WebSocket-Formate. Sie prüft auch geheime Koordinaten in
Hexdarstellungen, Notizen, kollidierende Präfixe, direkte Detailaufrufe,
veraltete Caches, Freigabe und den unveränderten Archivinhalt.
279 Python-Tests und 19 Deno-Skripte bestanden. Vier Offline-Läufe mit
Chromium prüften Live-Rohansicht, offene Karten, TRACE-Historie und Replay.
Der Live-Test weist nach, dass der Browser nach dem Sichtbarkeitswechsel
seinen alten Rohdatenpuffer verwirft.

Für die kompakte TRACE-Gesamtübersicht wurden auf dem lokalen Archiv mit
Paket-ID bis 2.742.990 und 3.594 korrelierten Messungen je 15 warme Aufrufe
gemessen. Die Quelle war im Lesemodus eingebunden. Die Verwaltungsregeln lagen
in einer temporären SQLite-Datei. Als Testfall diente der in der Baseline
an den meisten sichtbaren Strecken beteiligte Repeater.

| Regel | Median | Sichtbare Strecken | Öffentliche Messungen |
| --- | ---: | ---: | ---: |
| Ohne aktive Regel | 38,81 ms | 154 | 3.594 |
| Rückwirkender Standortoverride | 38,65 ms | 154 | 3.594 |
| Ignore | 55,56 ms | 100 | 2.847 |

Die Filterung der historischen Übersicht arbeitet auf der bestehenden
TRACE-Projektion. Der Roharchivzugriff bleibt auf indexierte ADVERT-Belege
und die Paket-IDs nicht dekodierbarer TRACE-Empfänge begrenzt. Die Messung
bewertet die lokale Latenz. Der aktuelle Produktionssnapshot und die
Deployment-Prüfung folgen in Sprint 5.

## Weitere Sprints

Sprint 3 ergänzt den geschützten Administrationszugang und die Weboberfläche.
Sprint 4 liefert Vorschau, Auditprotokoll und die gezielte Cache-Invalidierung
über die administrativen Schreibpfade. Sprint 5 umfasst die Datenschutz-
und Performance-Abnahme sowie die Deployment-Vorbereitung.
