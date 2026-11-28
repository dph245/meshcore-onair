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

## Weitere Sprints

Sprint 2 wendet die Regel auf öffentliche Antworten einschließlich Karten,
Repeater- und TRACE-Ansichten, Archivsuche, Replay und WebSocket an. Sprint 3
ergänzt den geschützten Administrationszugang und die Weboberfläche. Sprint 4
liefert Vorschau, Auditprotokoll und Cache-Invalidierung. Sprint 5 umfasst die
Datenschutz- und Performance-Abnahme sowie die Deployment-Vorbereitung.
