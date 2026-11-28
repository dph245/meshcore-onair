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

## Sprint 3 · Administrationszugang und Bedienung

Die geschützte Seite `/admin` verwendet OnAirs Theme, Suchformular,
Tabelle und Detailansicht. Sie führt signiert bekannte Repeater,
manuelle Repeater und bereits verwaltete Schlüssel. Ein bloßes
Funkpräfix reicht für einen Eingriff nicht aus. Der letzte gültige
RX-ADVERT zeigt die OnAir-Empfangszeit. Der ursprüngliche Standort
zeigt die zuletzt gespeicherten ADVERT-Koordinaten samt Gerätezeit.
Eine vorhandene manuelle Referenz erscheint separat. Bei Ignore oder
einer geografischen Präfixkollision zeigt das Feld für den aktuell
wirksamen Standort den Grund der Ausblendung.

Vor dem Speichern zeigt die Bestätigung die geänderten Werte und den
aktuell wirksamen Standort vorher und nachher. Zeiten im Formular und
in der Bestätigung sind UTC. Die Bestätigung bindet den geprüften
Inhalt, den Public Key und die erwartete Revision für fünf Minuten
an die aktuelle Sitzung. Die kurze Schreibtransaktion ändert die
Verwaltungszeile und erhöht deren Revision. Bei einer konkurrierenden
Änderung folgt HTTP 409 mit einem Hinweis zum Neuladen. Für öffentliche
Ausgaben gelten bis Sprint 4 die bereits in Sprint 2 beschriebenen
Lesesnapshot-Prüfungen und die WebSocket-Aktualisierung.

### Konfiguration für WireGuard

Ohne explizite Aktivierung antworten die administrativen Pfade mit HTTP 404.
Eine unvollständige oder fehlerhafte Konfiguration deaktiviert den Zugang.
Die öffentliche OnAir-Instanz bleibt erreichbar.

| Einstellung | Wert |
| --- | --- |
| `ONAIR_ADMIN_ENABLED` | `true` aktiviert den Zugang. |
| `ONAIR_ADMIN_ORIGIN` | Kanonische HTTPS-Origin mit optionalem Port, etwa `https://admin.example.test`. |
| `ONAIR_ADMIN_CIDRS` | Explizit erlaubte WireGuard-Clientnetze, kommagetrennt. Einzelne IPv4-/IPv6-Peers sind als `/32` bzw. `/128` möglich. |
| `ONAIR_ADMIN_VERIFIER_FILE` | Lesbare, private Verifier-Datei außerhalb des Repositories bzw. Container-Anwendungsverzeichnisses. |
| `ONAIR_ADMIN_TRUSTED_PROXY` | Optional genau eine IP-Adresse des Proxys, wie sie die OnAir-Verbindung sieht. |
| `ONAIR_HTTP_BIND` | Optionale Docker-Hostadresse für das veröffentlichte Backend, bei einem Proxy auf demselben Host beispielsweise `127.0.0.1`. |

Den Verifier über ein interaktives Terminal erzeugen, z. B. mit
`.venv/bin/python -m onair_admin_auth /geschuetzter/pfad/admin-verifier`.
Das Passwort muss mindestens 16 Zeichen haben. Die Datei wird mit Modus
`0600` neu angelegt und enthält Salt und scrypt-Verifier. Bei Docker die
Datei separat und schreibgeschützt einbinden, etwa unter
`/run/onair/admin-verifier`. Sie muss dem Anwendungsbenutzer lesbar sein.
Passwort, Verifier und Sitzungsdaten gehören in die private Betriebsumgebung.
Das Passwort wird ausschließlich im HTTPS-Request-Body übermittelt.
Proxy und Fehlerdiagnose dürfen Request-Bodies, Cookies und Sicherheitsheader
der Admin-Routen nicht protokollieren. [Python-Dokumentation zu scrypt](https://docs.python.org/3.13/library/hashlib.html#hashlib.scrypt)

Für WireGuard-Betrieb den Admin-HTTPS-Listener an die WireGuard-Adresse
binden und den Zugriff über die Firewall auf das WireGuard-Interface
begrenzen. Der öffentliche Proxy sperrt `/admin` und `/api/admin` samt
Unterpfaden. Falls derselbe Proxy auch öffentlich zum Backend weiterleitet,
muss er eingehende `X-OnAir-Client-IP`- und `X-OnAir-Proto`-Header dort
entfernen. Das Backend prüft anschließend das eingehende Client-Netz und
den Host der konfigurierten HTTPS-Origin.

Direktes TLS verwendet die tatsächliche Client-Adresse. Bei einem
konfigurierten TLS-Proxy muss der Proxy beide Header am Admin-Listener aus
der tatsächlichen Verbindung neu setzen. Beispiel für das Weiterleiten
vom WireGuard-gebundenen nginx-HTTPS-Listener an ein privates Backend.

```nginx
location / {
    proxy_pass http://127.0.0.1:8083;
    proxy_set_header Host $http_host;
    proxy_set_header X-OnAir-Client-IP $remote_addr;
    proxy_set_header X-OnAir-Proto $scheme;
    client_max_body_size 32k;
    client_body_buffer_size 32k;
    access_log off;
}
```

OnAir akzeptiert diese Header ausschließlich von der explizit
konfigurierten Proxy-IP und verlangt je Header genau einen Wert.
Docker und `start` starten Uvicorn mit `--no-proxy-headers`, damit
der Socket-Peer am Backend prüfbar bleibt. Bei anderen Startwegen
dieselbe Uvicorn-Option verwenden. Ist am WireGuard-Listener zusätzlich
die öffentliche Live-Ansicht erwünscht, gelten deren dokumentierte
WebSocket-Proxy-Einstellungen weiter. Die produktive WireGuard- und
nginx-Konfiguration wird in Sprint 5 abgenommen.
[nginx-Dokumentation zur Headerweitergabe](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header)

### Sitzungen und Tests

Der Zugang hat ein lokales Administratorkonto. Sitzungen liegen im
Arbeitsspeicher des einzelnen Web-Workers, sind an die geprüfte
Client-Adresse gebunden und enden nach 30 Minuten Inaktivität,
spätestens nach acht Stunden. Anmeldung ersetzt die vorhandene
Sitzung. Abmeldung und Neustart machen Sitzungen ungültig. Der Browser
erhält ein hostgebundenes Cookie mit `Secure`, `HttpOnly` und
`SameSite=Strict`. Schreibanforderungen prüfen die exakte Origin,
den JSON-Content-Type und den sitzungsgebundenen CSRF-Token. Die
Anmeldung prüft Origin und JSON-Content-Type und begrenzt
Anmeldeversuche pro Client. Die Antworten des Admin-Bereichs sind
mit `Cache-Control: no-store` und einer restriktiven Content Security
Policy versehen. [Cookie-Attribute](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie#cookie_prefixes)

Die API-Regressionen prüfen insbesondere den deaktivierten Zustand,
Zugriffe außerhalb der erlaubten Netze, manipulierte Proxy-Header,
CSRF, Sitzungswechsel und -ablauf, Überlastgrenzen, manipulierte
Bestätigungen und gleichzeitige Schreibversuche. Der Browser-Test
verwendet echtes HTTPS auf Loopback und ein temporäres Archiv.
285 Python-Tests, 19 Deno-Skripte und der Chromium-Test bestanden.

Auf dem lokalen Archiv mit Paket-ID bis 2.745.144 wurden je 15 warme
SQLite-Abrufe gemessen. Der Median lag bei 2,77 ms für die erste Seite
mit 50 Einträgen, 2,82 ms für eine Namenssuche, 0,09 ms für die Suche
nach vollständigem Key und 0,01 ms für einen Detailabruf.
Die Quelle war im Lesemodus geöffnet. Bei fehlendem ADVERT-Empfangspfad
nutzt der Admin-Abruf den vorhandenen Index für den vollständigen
ADVERT-Key.

## Sprint 4 · TRACE-Vorschau, Audit und Cache-Revisionen

Die Migration vervollständigt Schema 19 additiv. Sie legt
`trace_repeater_ref`, den dauerhaft gespeicherten Backfill-Stand,
`repeater_admin_audit` und den Zustand für öffentliche Revisionen an.
Beim Start werden nur die oberen IDs der bestehenden TRACE-Projektion
ermittelt. Der normale Archivschreiber arbeitet Altzeilen bei leerer
Empfangsqueue auf. Eine Transaktion verarbeitet jeweils bis zu 100
korrelierte Messungen und bis zu 100 Empfangsbeobachtungen.
Die beiden Cursor werden zusammen mit den neuen Indexeinträgen
gespeichert. Neue TRACE-Empfänge ergänzen den Index in der
Ingestion-Transaktion. Der Schlüssel aus Token und Messungs-ID
verhindert Mehrfachzählungen, auch bei mehrfachen Vorkommen eines
Hops oder mehreren Beobachtungen derselben Messung.

### Vorschau und Speicherung

- Die Vorschau sucht Kandidaten über die vier TRACE-Präfixbreiten
  und den vollständigen Observer-Key. Grundlage sind die gesamte
  projizierte Route und die Beobachtungen. Dadurch zählen auch
  Routen-Hops, für die der Empfang keinen SNR-Wert enthält.
- Vorher und nachher gelten dieselbe Sichtbarkeitsregel, dieselben
  Präfixkollisionen und dieselbe Positionsauflösung wie in den öffentlichen
  TRACE-Ansichten. Die Zahl betroffener Messungen umfasst Änderungen
  an Sichtbarkeit, Standortangaben in den Details oder Link-Geometrie.
  Gerichtete Samples werden separat gezählt. Eine geänderte Kennzeichnung
  als ungefähr kann sich auf die Messungsdetails auswirken, während
  die numerische Geometrie gleich bleibt.
- Die Bestätigung bindet die Änderung an den geprüften Zustand der
  betroffenen Messungen und an die Zeilenrevision. Beim Speichern
  berechnet OnAir die Vorschau in einer separaten Lesetransaktion
  erneut. Eine kurze Schreibtransaktion prüft die Datengrundlage
  ein letztes Mal und speichert dann. Ändert sich der Datenstand im
  Übergang zur Schreibtransaktion, wird der Vergleich begrenzt
  wiederholt. Eine geänderte Auswirkung oder Repeater-Revision
  verlangt eine neue Vorschau. Die Repeater- und TRACE-Leseregeln nutzen
  für die betroffenen Positionen die vorhandenen ADVERT-Indizes.
- Während des initialen TRACE- oder Referenz-Backfills ist eine
  vollständige Vorschau für Ignore und Standortänderungen vorübergehend
  gesperrt. Öffentliche TRACE-Aggregate bleiben über die bisherige
  Auswertung der Projektion verfügbar. Notizen können schon während
  des Backfills geprüft und gespeichert werden.

Das Änderungsprotokoll pro Repeater zeigt den vollständigen Public Key,
den serverseitig ermittelten Administrator, die Aktionen, die UTC-Zeit
und beide Zustände einschließlich Revision. Das lokale Administratorkonto
erscheint als `local-admin`. Änderung und Audit-Eintrag gehören zur selben
SQLite-Transaktion. Die geschützte Detailansicht lädt die Einträge
seitenweise. Der Auditbestand beginnt mit den Änderungen dieses Sprints.

### Öffentliche Cache-Revisionen

Die Datenbank hält eine stabile Archivkennung und eine öffentliche
Revisionsnummer. Ignore und Standortänderungen erhöhen die Revision
in derselben Transaktion. Notizänderungen erhöhen ausschließlich die
Repeater-Revision für konkurrierende Bearbeitung und erzeugen einen
Audit-Eintrag.

Gruppierte historische TRACE-Abfragen und die Distanzanalyse verwenden
die öffentliche Revision zusätzlich zu ihren Abfrageparametern.
Nachbarschafts- und Prefix-Explorer-Caches prüfen für zeitaktuelle
Ausgaben außerdem, welche geplanten Overrides bereits wirksam sind.
Der Positionscache hält die zugrundeliegenden ADVERT-Belege. Der
administrative Standort wird darauf bei jeder Auflösung zur passenden
Ereigniszeit angewendet. Die Admin-Vorschau verwendet dafür einen
eigenen begrenzten Cache, damit sie öffentliche TRACE-Abrufe nicht sperrt.

Nach dem Commit veröffentlicht der WebSocket die neue Revision. Im
Leerlauf prüft der bestehende 250-ms-Zyklus auch wartende Gültigkeitsbeginne.
Eine geöffnete Ansicht verwirft alte Daten durch ein einmaliges Neuladen und
öffnet danach denselben Tab. Frühere Treffer, Auswahlen und laufendes
Replay werden dabei verworfen. Die Datenschutz-Restgrenzen aus Sprint 2
gelten weiter.

### Abnahme und Laufzeit

290 Python-Tests, 19 Deno-Skripte und drei Chromium-Regressionsläufe
bestanden. Sie prüfen unter anderem den wiederaufnehmbaren Backfill,
Dubletten und Hops ohne SNR, Änderungen zwischen Vorschau und Commit,
atomaren Audit-Rollback, Notizen ohne öffentliche Invalidierung und
den automatischen Kartenwechsel bei einem späteren Gültigkeitsbeginn.

Für die Messung wurde das lokale Archiv bis Paket-ID 2.746.660 im
Lesemodus geöffnet. Eine temporäre SQLite-Datei auf dem Arbeitsdateisystem
enthielt die echte TRACE-Projektion mit 3.624 Messungen, die zugehörigen
Knotentabellen und 246.182 ADVERT-Zeilen. Je Vorgang wurden eine kalte und
zwölf warme Vorschauen gemessen. Der Beispiel-Repeater hatte die meisten
potenziellen TRACE-Treffer nach Präfix. SQLite nutzte den Primärschlüssel
des Referenzindex für die Kandidaten und `packets_kind_id` für die jüngste
ADVERT-ID. Der Benchmark lief ohne konkurrierende Schreiber.

| Änderung | Kalte Vorschau | Warme Vorschau, Median | Erneute Prüfung beim Speichern, Median | Schreibtransaktion mit Commit, Median |
| --- | ---: | ---: | ---: | ---: |
| Ignore | 265,46 ms | 49,05 ms | 46,60 ms | 1,85 ms |
| Standortüberschreibung | 113,92 ms | 42,49 ms | 42,24 ms | 1,57 ms |
| Notiz | 0,04 ms | 0,02 ms | 0,02 ms | 1,62 ms |

Die Ignore-Vorschau zählte im Beispiel 2.612 betroffene Messungen, die
Standortüberschreibung 257 Messungen und 149 gerichtete Samples mit
geänderter Geometrie. Die 108 Backfill-Transaktionen erzeugten 13.422
Referenzen bei 1,87 ms im Median und 8,91 ms im Maximum pro Transaktion.
Zusammen beanspruchten sie 223,58 ms SQLite-Laufzeit und rund 1,17 MiB
zusätzlichen Speicher. Die Verteilung auf Leerlaufzyklen verlängert die
Wandzeit. Bei wartenden MQTT-Paketen hat deren Verarbeitung Vorrang.

## Weitere Sprints

Sprint 5 umfasst die abschließende Datenschutz- und Performance-Abnahme
einschließlich der in Sprint 2 dokumentierten Restgrenzen sowie die
Deployment-Vorbereitung.
