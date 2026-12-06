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
| `ignored` | Blendet die vollständige Identität aus. Der Audit-Zeitpunkt der aktuellen Aktivierung bestimmt, ab wann sie bei verkürzten Funkpfaden als ausgeschieden gilt. |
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
Ab dem im Audit protokollierten Ignore-Zeitpunkt zählt ein ausgeschiedener
Repeater bei verkürzten Funkpfaden nicht mehr als Treffer. Maßgeblich ist
der OnAir-Empfang einschließlich des Zeitpunkts der Aktivierung. Bei einem
TRACE mit mehreren korrelierten Empfängen zählt der erste OnAir-Empfang.
Ein gemeinsames Präfix kann damit ab diesem Zeitpunkt eindeutig werden.
Fehlt ein verbleibender Treffer, erscheint der Hop als unbekannt.

Frühere Flood-Empfänge mit gemeinsamem Präfix behalten den mehrdeutigen
Hop und zeigen für ihn keine Strecke. Für frühere TRACE- und direkte
Zielpfade gilt die bisherige Einschränkung. Ohne protokollierten Zeitpunkt
bleibt die Zuordnung konservativ. Ein eindeutig ignorierter Observer,
ein ADVERT dieser Identität oder ein geschützter Identitätsbeleg im
übrigen Paketinhalt bleibt ausgeblendet. Die Rohdaten bleiben im Archiv.

Die Ein-Byte-Adressen im Peer-Header der Payload-Version 0
(`REQ`, `RESPONSE`, `TEXT_MSG`, `ANON_REQ`, `PATH`) können
mit geschützten Schlüsseln kollidieren. Trifft eine solche Adresse
auf ein geschütztes Präfix, bleibt der Empfang samt Rohbytes sichtbar.
OnAir kennzeichnet das betroffene Ziel- oder Absenderfeld als
mehrdeutig und leitet daraus keine Identität ab. Der Public Key des
`ANON_REQ`-Absenders und die Regeln für Routingpfade werden separat
geprüft.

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

## Sprint 5 · Technische Abnahme und Betriebsübergabe

Die lokale Abnahme baut auf `e3abe86` auf. Der Product Owner hat
bestätigt, dass Produktionssnapshot und Netzkonfiguration ausschließlich
auf dem produktiven OVH-VPS liegen. Die lokale Archivkopie enthält rund
2,75 Mio. Pakete. Damit bleiben die Prüfungen am Produktionssnapshot mit
über vier Mio. Paketen, an der tatsächlichen VPS-Konfiguration und von
einem externen Internetanschluss offen. Für die lokale Abnahme wird kein
Produktivsystem angesprochen.

### Datenschutz und Sicherheitsbefund

| Pfade | Prüfung und erwartete Schutzwirkung |
| --- | --- |
| Archivsuche, Rohdarstellung, Live-Liste, beide WebSocket-Formate und Replay | Gesperrte Identitäten und zuordenbare Hops werden vor Ausgabe gefiltert. Signierte ADVERT-Bytes, Hex-Payload und Originalsignatur bleiben bei einem wirksamen Standortoverride im Archiv. Gepufferte WebSocket-Daten werden nach Revisionswechsel ersetzt. |
| Nodes, Karten, MeshLive-Bootstrap, Prefix Explorer, Nachbarschaft, Routen und DX | Prüfung auf Identitäten, Kollisionsmetadaten und abgeleitete Distanzen. Die interne Präfixauflösung kennt die vollständige Kandidatenmenge. Ein zulässiger längerer Präfix kann weiterhin kartierbar sein. |
| TRACE-Auflistung, Gruppen, Verlauf, Linkaggregate und Messungsdetails | Unterdrückte Messungen fehlen auch in daraus abgeleiteten Zählern. Ein Hop ohne SNR und verdeckte Observer werden berücksichtigt. Die Position richtet sich nach der Ereigniszeit. |
| Repeater-Historie, Observer-Vergleich, Discovery und RF-Reports | Prüfung der Roh-IDs, Antworten, Aliase und Nachbarzahlen. Die Korrektur in Sprint 5 erfasst Observer-IDs mit Rand-Leerzeichen in den öffentlichen Filtern, während die Archivbytes erhalten bleiben. |
| Öffentliche HTML- und statische Dateien, API-Schema, Kanalliste, Archivstatistik | Das API-Schema enthält keine Admin-Routen. Öffentlich ausgelieferte UI-Assets enthalten weder gespeicherte Notizen noch Auditdaten. Globale Archivstatistiken bleiben als Betriebsmetriken sichtbar. |
| Admin-Routen | Geschütztes HTTPS- und Client-Netz, deaktivierter Zugang, fehlende oder fremde Sitzung, Sitzungsablauf und -rotation, Loginbegrenzung, CSRF, manipulierte Proxy-Header, ungültige Bestätigung, parallele Änderungen und Audit-Rollback geprüft. |
| Zugangsdaten und Logs | Passwort im POST-Body, Sitzungskennzeichen im `Secure`/`HttpOnly`/`SameSite=Strict`-Cookie. Uvicorn unterdrückt Admin-Access-Logzeilen komplett, einschließlich URL-Parameter und kodierter Admin-Pfade. Der Loopback-Browsertest prüft, dass ein markierter Query-Wert im Admin-Pfad fehlt und öffentliche Zugriffslogs weiter funktionieren. Die tatsächliche VPS-Proxy-Protokollierung bleibt offen. |

**Verbleibende Risiken.** Freitext sowie unbekannte und verschlüsselte
Nutzdaten können Angaben enthalten, die der Protokolldecoder keiner
Identität zuordnen kann. Die Verbindung aus Zählern sichtbarer Paare,
öffentlicher Empfangszeit und unabhängigen Funkbeobachtungen kann
Rückschlüsse erlauben. Eine Kollision kann am bereits öffentlichen
Präfix einer sichtbaren Station erkennbar sein. Datiert erlaubte
Standortbelege vor Gültigkeitsbeginn bleiben öffentlich. Bereits
ausgelieferte oder von Dritten gespeicherte Daten bleiben außerhalb
der Kontrolle von OnAir. Die Beurteilung externer Proxys, Caches und
anderer MQTT-Subscriber bleibt Teil der VPS-Abnahme.

### Funkdiagnose im Archiv

Im geschützten Admin-Bereich zeigt die Funkdiagnose archivierte
Empfänge nach Observer-Präfix (mindestens sechs Hexzeichen),
Pakethash oder Archiv-ID. Eine Seite enthält bis zu 50 Empfänge.
Die Liste enthält Empfangszeit, Observer, RSSI, SNR, Pfad und
aufklappbare Originalbytes. Die Spalte „Öffentliche Ausgabe“ nennt
die aktuell entscheidende Sperrregel mit dem zugehörigen Feldwert.
Mehrdeutige Peer-Adressen und wirksame Standortüberschreibungen
sind auch bei sichtbaren Empfängen erkennbar.

Die Diagnose verwendet dieselbe Paketregel wie der öffentliche
Live- und Archivpfad. Sie prüft einzelne archivierte Empfänge.
Live-Puffer, UI-Filter und die zusätzlich korrelierte TRACE-Ansicht
haben eigene Auswahlgrenzen. Ein fehlender Archiveintrag allein
erklärt nicht, ob die Station das Paket auf Funk empfangen hat.

Das Audit ordnet Änderungen dem eingerichteten Admin-Konto
`local-admin` zu. Wenn mehrere Personen denselben Verifier
verwenden, lässt sich die einzelne Person anhand des Audits allein
nicht bestimmen. Sitzungen und Anmeldezähler werden im Prozess
gehalten. Ein Neustart beendet laufende Admin-Sitzungen und setzt
die Anmeldezähler zurück.

**SQLite-Laufzeit als eigener Freigabepunkt.** Das lokale Python verwendet
SQLite 3.46.1 aus `libsqlite3-0 3.46.1-7+deb13u2`; für dieses Paket
liegt hier kein Nachweis einer Korrektur des dokumentierten WAL-Reset-
Fehlers vor. OnAir verwendet WAL mit mehreren Verbindungen, daher ist
ein erfolgreicher Testlauf kein Nachweis gegen diesen seltenen Fehler.
Vor Freigabe muss das tatsächlich eingesetzte Image eine korrigierte
Laufzeit ausweisen. SQLite nennt 3.51.3 oder neuer sowie korrigierte
Rückportierungen. [SQLite WAL-Reset](https://sqlite.org/wal.html#the_wal_reset_bug)

### Reproduzierbare Abnahme auf einer Kopie

Die folgenden Befehle gehören auf einen freigegebenen Testhost oder in
eine separate isolierte Testumgebung. Der erste Pfad bezeichnet einen
konsistenten SQLite-Snapshot. Der Scratch-Pfad muss lokal sein und
mindestens die dreifache Archivgröße frei haben.

```bash
umask 077
.venv/bin/python tools/accept_repeater_admin.py "$SNAPSHOT_DB" --scratch "$SCRATCH_DIR" \
  --repeats 12 --load-seconds 14 > "$REPORT_JSON"
.venv/bin/python -m unittest discover -s tests -v
for f in tests/test_*_ui.js; do deno run --allow-read=static "$f" || exit 1; done
for f in tests/browser_*.py; do .venv/bin/python "$f" || exit 1; done
```

Der Probelauf öffnet die Quelle lesend, stellt getrennte Datenbanken her,
misst Schemawechsel, Backfill, Abfragen, Änderungen und lokalen Schreibstau
und erprobt anschließend die Wiederherstellung der Ausgangsversion.
Durchgespielte Änderungen bleiben in den temporären Kopien. Die Schreiblast
nutzt den regulären Archiv-Queue- und SQLite-Pfad mit lokalen Paketvorlagen
und Bursts. Broker-Verbindung, Netzlatenz und VPS-I/O werden dadurch nicht
gemessen. Der Browser-Gesamttest nutzt lokales HTTPS, eine Admin-Sitzung,
Ignore samt Freigabe, Audit, historische TRACE-Aggregate und die
automatische Aktualisierung der offenen Karte ab Gültigkeitsbeginn. Auf
derselben TRACE-Karte überprüft er die neue Geometrie und vergleicht die
ereigniszeitlichen Positionen einer älteren und einer neuen Messung.

Die Regression umfasst 291 Python-Tests, 18 Deno-Skripte und
18 Chromium-Skripte. Bei der Browser-Abnahme wurden die erwartete
Tastaturreihenfolge mit Prefix Explorer und die Liste öffentlicher
MeshLive-Assets aktualisiert. Das Layout der Kartensteuerung im
mobilen Querformat wurde für die seitlichen Safe Areas korrigiert.
Compose wurde mit der Beispielkonfiguration aufgelöst.

### Lokale Messungen auf dem vollständigen Entwicklungsarchiv

Die konsistente Schema-18-Kopie enthielt 2.747.435 Pakete, 3.637
TRACE-Messungen und 10.816 TRACE-Empfänge. Die Online-Sicherung dauerte
12,03 s, die Wiederherstellung in die separate Testdatei 13,15 s.
`PRAGMA quick_check` dauerte auf der Sicherung 132,61 s und auf der
migrierten Kopie 152,92 s. Beide Dateien bestanden die Prüfung.

Der erste Archivstart einschließlich Migration auf Schema 19 dauerte
35,03 ms, die Initialisierung des Dashboards weitere 170,54 ms. Nach
dem Unterbrechen des Backfills startete das Archiv in 4,39 ms und
setzte den gespeicherten Fortschritt fort. Vom Neustart bis zum
Abschluss vergingen 11,06 s einschließlich Pausen des Archiv-Writers.
Die 13.491 Einträge und die erfassten Index-/Verwaltungsstrukturen
belegten 1.257.472 Byte (1,20 MiB). Die Datenbankdatei wuchs nach
Backfill und Schreiblast um 2.572.288 Byte (2,45 MiB).

| Vorgang | n | Median (ms) | p95 (ms) | Maximum (ms) |
| --- | ---: | ---: | ---: | ---: |
| Backfill-Batch | 108 | 2,56 | 10,13 | 49,28 |
| TRACE-Gesamtübersicht, kalter Positionscache | 12 | 296,66 | 2.000,45 | 2.000,45 |
| TRACE-Gesamtübersicht, warmer Positionscache | 12 | 40,71 | 54,89 | 54,89 |
| Repeater-Suche per Name | 12 | 3,29 | 12,95 | 12,95 |
| Repeater-Suche per vollständigem Key | 12 | 0,09 | 0,15 | 0,15 |
| Ignore-Vorschau, ohne eingehende Pakete | 12 | 53,01 | 287,68 | 287,68 |
| Standortvorschau, ohne eingehende Pakete | 12 | 53,20 | 61,94 | 61,94 |
| Sperrwartezeit, ohne eingehende Pakete | 24 | 0,02 | 0,03 | 0,03 |
| Schreiben und Audit-Commit, ohne eingehende Pakete | 24 | 12,59 | 16,87 | 16,96 |
| Cache-Neuberechnung für Nachbarn und TRACE, ohne eingehende Pakete | 24 | 558,86 | 650,87 | 1.102,97 |
| Ignore-Vorschau, simulierte Paketlast | 12 | 86,38 | 142,56 | 142,56 |
| Standortvorschau, simulierte Paketlast | 12 | 53,94 | 127,93 | 127,93 |
| Sperrwartezeit, simulierte Paketlast | 24 | 0,02 | 0,03 | 0,03 |
| Schreiben und Audit-Commit, simulierte Paketlast | 24 | 9,15 | 17,61 | 20,25 |
| Cache-Neuberechnung für Nachbarn und TRACE, simulierte Paketlast | 24 | 553,75 | 646,14 | 661,08 |
| Simulierte Paketannahme, Archiv-Schreibbatch | 51 | 18,28 | 406,65 | 425,06 |

Kalt bezeichnet einen leeren OnAir-Positionscache bei regulärem
Betriebssystem-Dateicache. Gemessen wurde im Backend. Bei zwölf
Messwerten entspricht p95 nach aufgerundetem Rang dem Maximum.
Start, Wiederherstellung und Backfill-Wandzeit wurden je einmal
gemessen.

Für den gesamten Probelauf mehr Zeit als für die reine Kopie
einplanen. Das ursprünglich angesetzte äußere Limit von 420 s
musste für die letzte Integritätsprüfung geöffnet werden. Das
vollständige Ergebnis enthält alle drei Integritätsprüfungen.

In 14 s simulierter Paketannahme wurden alle 385 Pakete gespeichert.
WAL-Spitze 4.721.552 Byte (4,50 MiB). Die 48 administrativen
Transaktionen wurden erfolgreich einschließlich Audit abgeschlossen.
Neun Vorschauen mussten unter Last wegen geänderter Empfangsevidenz
neu berechnet werden. In den beobachteten Admin- und Writer-Batches
trat kein `SQLITE_BUSY` auf. Die langen kalten TRACE-Abfragen und
Writer-Batches im oberen Latenzbereich sind bei der VPS-Abnahme
erneut zu messen.

SQLite suchte TRACE-Kandidaten über den Primärschlüssel von
`trace_repeater_ref` nach Token und deduplizierte mit einem temporären
B-Baum. Das maximale ADVERT verwendete den abdeckenden Index
`packets_kind_id`, die Standortzeitachse `packets_advert_key_received`
mit einer virtuellen Tabelle für die übergebenen Keys und das Audit
`repeater_admin_audit_key` für Key und Cursor. Keiner dieser Pläne
scannt die Pakettabelle vollständig.

Die Rücksicherung des Vorabstands in eine dritte Datei dauerte 12,76 s.
`quick_check` war nach 120,54 s erfolgreich. Schema 18, Paketanzahl,
höchste Paket-ID und beide TRACE-Zähler entsprachen der Sicherung.
Der Test eines absichtlich fehlgeschlagenen Audit-Eintrags bestätigte
den gemeinsamen Rollback von Einstellung, öffentlicher Revision und
Audit. Die tatsächliche Wiederinbetriebnahme des bisherigen Images
und das Zeitfenster für den Rückschwenk sind auf der Zielplattform zu
prüfen.

### Vergleich mit Sprint 4 auf derselben lokalen Datengrundlage

Für den Vergleich wurden TRACE-Projektion und 246.215 ADVERTs aus
derselben Archivkopie verwendet (letzte Paket-ID 2.747.435,
3.637 TRACE-Messungen). Pro Einstellung jeweils 12 warme Wiederholungen.
Die erste Vorschau pro Aktion reagiert auf Dateisystemcache und
Hintergrundlast und lässt sich mit einer Einzelmessung nur eingeschränkt
vergleichen.

| Operation | `e3abe86` | Sprint 5 |
| --- | ---: | ---: |
| Ignore-Vorschau, warmer Median | 49,69 ms | 46,98 ms |
| Standortvorschau, warmer Median | 41,88 ms | 43,19 ms |
| Ignore, Schreibtransaktion mit Audit, Median | 1,97 ms | 1,70 ms |
| Standort, Schreibtransaktion mit Audit, Median | 1,92 ms | 1,72 ms |
| Backfill-Batch, Median von 109 Batches | 1,94 ms | 1,88 ms |

Beide Stände indexierten 13.491 Referenzen mit gleichem Speicherbedarf.
Die Ignore-Vorschau ermittelte jeweils 2.625 ausgeblendete Messungen und
1.531 entfallende Samples. Die Standortvorschau ermittelte jeweils
257 betroffene Messungen und 149 Samples mit neuer Geometrie. Die
Indexpläne für TRACE-Kandidaten und maximales ADVERT waren identisch.
Für einen vollständigen Vergleich in der Zielumgebung den Probelauf
gegen denselben unveränderten Snapshot wiederholen. Mit
`--code "$BASELINE_CHECKOUT"` lassen sich Archiv und Abfragen aus
einem separaten Checkout von `e3abe86` laden. Kalte und warme
Messreihen mit identischen Bedingungen erfassen.

### Konkrete Deployment-Vorbereitung auf dem VPS

1. Product-Owner-Freigabe für den konkreten Commit und das Image einholen.
   Den bisherigen Image-Digest, die Konfiguration, das Zeitfenster,
   freien Plattenplatz und die SQLite-Laufzeit festhalten. Für ein
   Container-Image lässt sich die eingebundene Bibliothek mit
   `docker run --rm --network none --entrypoint python "$CANDIDATE_IMAGE" -c 'import sqlite3; print(sqlite3.sqlite_version)'`
   ohne Datenbank-Mount prüfen. Einen nachgewiesenen SQLite-Fix und
   einen separat bestandenen Restore-Test als Freigabebedingung festhalten.
2. Einen konsistenten Backupstand erzeugen und auf einem getrennten
   Pfad wiederherstellen. Snapshot anhand von Integritätsprüfung,
   Schema-Version, Paketanzahl und letzter Paket-ID vergleichen. Den
   Backupstand mit Zugriffsschutz und Zeitmarke aufbewahren. [SQLite Online Backup API](https://sqlite.org/backup.html)
3. Die öffentliche Erreichbarkeit des Backend-Ports unterbinden. Mit
   nginx auf demselben Host ist `ONAIR_HTTP_BIND=127.0.0.1` vorgesehen.
   Docker-, Host- und OVH-Firewall gemeinsam prüfen, auch IPv6. Im
   ersten Starttest `ONAIR_ADMIN_ENABLED=false` setzen. Erwartet
   werden öffentliche Lesezugriffe und WebSocket, HTTP 404 für
   Admin-Pfade und ein abschließbarer TRACE-Backfill.
4. Am WireGuard-Interface nur den HTTPS-Listener für die private
   Admin-Origin freigeben. Pro berechtigtem Peer eine genaue Tunnel-IP
   mit `AllowedIPs` konfigurieren und dieselben Adressen in
   `ONAIR_ADMIN_CIDRS` freigeben. Die Firewall erlaubt TCP 443 zur
   privaten Adresse ausschließlich über `wg0`, auch wenn eine Route
   zu dieser Adresse aus anderen Netzen existiert. Der öffentliche
   UDP-Port bleibt dem WireGuard-Protokoll vorbehalten.
   Mit `wg show wg0 allowed-ips`, `ip -br addr show dev wg0`
   und der aktiven Firewall-Konfiguration prüfen. Schlüsseldateien
   und vollständige Konfigurationsdumps in der Betriebsumgebung belassen.
   [WireGuard Quick Start](https://www.wireguard.com/quickstart/)
5. nginx-Konfiguration in der Zielumgebung mit `nginx -t` prüfen.
   Der öffentliche TLS-VHost verwendet das folgende Sperrmuster.
   Der private TLS-VHost bindet ausschließlich an die WireGuard-IP,
   z. B. `listen 10.81.0.1:443 ssl;` mit gültigem Zertifikat für den
   Admin-Namen. Das Beispiel ist in die vorhandenen VHosts und
   Firewallregeln einzupassen. [nginx Proxy-Modul](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header)

```nginx
# Im http-Kontext. Öffentliche und private VHosts verwenden denselben lokalen Upstream.
map $http_upgrade $onair_connection_upgrade {
    default upgrade;
    '' close;
}
upstream onair_backend { server 127.0.0.1:8083; }

# Im öffentlichen TLS-VHost. Spezifische Regeln auch für den nackten Pfad.
location = /admin       { access_log off; return 404; }
location ^~ /admin/     { access_log off; return 404; }
location = /api/admin   { access_log off; return 404; }
location ^~ /api/admin/ { access_log off; return 404; }
location / {
    proxy_pass http://onair_backend;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header X-OnAir-Client-IP "";
    proxy_set_header X-OnAir-Proto "";
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $onair_connection_upgrade;
}

# Im privaten TLS-VHost. Zulässige Tunnel-IP(s) konkret eintragen.
location / {
    allow 10.81.0.2;
    deny all;
    access_log off;
    proxy_pass http://onair_backend;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header X-OnAir-Client-IP $remote_addr;
    proxy_set_header X-OnAir-Proto $scheme;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $onair_connection_upgrade;
    proxy_cache off;
    client_max_body_size 32k;
    client_body_buffer_size 32k;
}
```

6. `ONAIR_ADMIN_TRUSTED_PROXY` auf die tatsächliche Socket-Adresse
   des nginx-Upstreams setzen. Host und Container können hier
   unterschiedliche Adressen sehen. Für Uvicorn `--no-proxy-headers`
   beibehalten. Den Verifier außerhalb des Repositories erzeugen und
   schreibgeschützt nach `/run/onair/admin-verifier` mounten. Beim
   Standard-Image benötigt UID 10001 Lesezugriff auf die Datei im
   Modus `0600`. `ONAIR_ADMIN_VERIFIER_FILE` auf den Container-Pfad
   setzen. Die Anwendung nimmt Admin-Anfragen
   erst mit explizitem `ONAIR_ADMIN_ENABLED=true` an. In der privaten
   Origin auf Debug-Logging und das Protokollieren von Headern und
   Request-Bodies verzichten.
7. Von außerhalb WireGuard öffentlich `/admin`, `/admin/login`,
   `/api/admin/repeaters` und `/api/admin/session` prüfen. Auch
   gefälschte Forwarded- und OnAir-Header dürfen diese Pfade nicht
   erreichbar machen. Gegen die öffentliche Adresse auch den
   Admin-Hostnamen als SNI/Host prüfen. Über WireGuard müssen der
   Login und der durchgespielte Workflow erreichbar sein. Testwerte
   im Zugriffslog suchen, ohne echte Passwörter, Cookies oder
   CSRF-Token in die Probe oder Ausgabe zu übernehmen.
8. Nach Start Paketannahme, Warteschlange, Drop-Zähler, SQLite-Fehler,
   WAL-Wachstum, Backfill und Latenzen beobachten. Die Admin-Routen
   bleiben bei auffälligem Verhalten am privaten VHost gesperrt.
   Die Produktivabnahme protokolliert die tatsächlichen Ergebnisse
   getrennt vom lokalen Probelauf.

Für Compose ein privates Override zur Auswahl des geprüften Images und
zum Einbinden des Verifiers verwenden. Das Verifier-Verzeichnis und das
Override bleiben auf dem Betriebsrechner.

```yaml
services:
  onair:
    image: ${ONAIR_IMAGE:?geprüfte Image-Referenz setzen}
    volumes:
      - type: bind
        source: ${ONAIR_ADMIN_VERIFIER_HOST_FILE:?privaten Verifier-Pfad setzen}
        target: /run/onair/admin-verifier
        read_only: true
        bind:
          create_host_path: false
```

Mit dem Betriebs-`.env` und dem Override zuerst
`docker compose -f compose.yaml -f "$DEPLOY_OVERRIDE" config --quiet`
prüfen. Den freigegebenen Start bzw. Neustart mit
`docker compose -f compose.yaml -f "$DEPLOY_OVERRIDE" up -d --no-deps --no-build onair`
durchführen. Nach einem Wechsel von `ONAIR_ADMIN_ENABLED` denselben
Befehl mit den aktualisierten Einstellungen verwenden. Die Ausgabe von
`docker compose config` ohne `--quiet` kann Betriebsgeheimnisse enthalten.

### Backup und Rollback

Für ein separates, zeitgebundenes Backup die SQLite-API im lesenden
Modus verwenden. Das Beispiel überschreibt keine bestehende Datei.
Bei laufendem Dienst können die gehaltenen WAL-Seiten vorübergehend
anwachsen. Den Backup-Lauf überwachen oder den finalen
Rollback-Snapshot im gestoppten Zustand erstellen.
[SQLite Backup API](https://sqlite.org/backup.html) · [WAL und Checkpoints](https://sqlite.org/wal.html)

```bash
umask 077
python3 - "$SOURCE_DB" "$BACKUP_DB" <<'PY'
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from time import monotonic

source, dest = map(Path, sys.argv[1:])
dest.touch(mode=0o600, exist_ok=False)
deadline = monotonic() + 180
def limit(_status, _remaining, _total):
    if monotonic() > deadline:
        raise TimeoutError("Backup unterbrochen. Teildatei separat behandeln.")
with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
    src.execute("BEGIN")
    src.execute("SELECT name FROM sqlite_schema LIMIT 1").fetchone()
    with closing(sqlite3.connect(dest)) as dst:
        src.backup(dst, pages=8192, progress=limit, sleep=.05)
        assert dst.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        for query in ("PRAGMA user_version", "SELECT count(*), max(id) FROM packets"):
            print(dst.execute(query).fetchone())
PY
```

1. **Schnelle Rücknahme der Admin-Funktion.** Privaten Admin-Zugang
   im Proxy sperren und OnAir mit `ONAIR_ADMIN_ENABLED=false` und
   derselben Schema-19-Datenbank neu starten. Die bereits gespeicherten
   öffentlichen Schutzregeln bleiben wirksam. Öffentliches HTTP,
   WebSocket und Rohansicht stichprobenartig prüfen.
2. **Vollständige Rücknahme auf den Prä-Migrationsstand.** Zuerst
   öffentliche Ausgaben sperren, falls ein älterer Code aktive
   Schutzregeln nicht durchsetzt. Den OnAir-Writer stoppen. Die
   aktuelle Datenbank mitsamt möglichem `-wal` und `-shm` gemeinsam
   in einem separaten, privaten Verzeichnis sichern. So bleiben auch
   neuere Rohpakete und Auditdaten für die weitere Auswertung erhalten.
3. Den verifizierten Vorab-Snapshot mit der Backup-API in eine **neue**
   Datei zurückspielen. Schema-Version, Integritätsprüfung, Paketanzahl
   und höchste Paket-ID mit dem Vorab-Protokoll vergleichen.
   Dateieigentümer und Zugriffsrechte für den OnAir-Dienst setzen.
   Den produktiven Dateipfad bei gestopptem Dienst nur durch die
   verifizierte Kopie ersetzen. Alte WAL-/SHM-Dateien bleiben beim
   gesicherten Datenbestand und werden vom zurückgespielten Snapshot
   getrennt gehalten. Das zuvor dokumentierte Image starten.
4. Prüfung von MQTT-Annahme, öffentlicher Sichtbarkeit, WebSocket und
   Datenbestand. Die Rücknahme auf einen älteren Snapshot entfernt seit
   dessen Zeitpunkt eingegangene Daten aus der laufenden Instanz.
   Über Abgleich oder Wiederimport aus der gesicherten neueren Datenbank
   gesondert entscheiden. Öffentliche Routen erst mit den vorgesehenen
   Schutzregeln wieder freigeben.

### Empfehlung zur Produktivfreigabe

Die lokale Abnahme liefert den Entwicklungsstand zur Sprintabnahme.
Die Produktivfreigabe bleibt offen, bis das Betriebs-Team den
Produktionssnapshot mit über vier Millionen Paketen samt Neustart,
Restore und konkurrierender Paketannahme geprüft hat, die tatsächliche
nginx-/Firewall-/WireGuard-Trennung intern und extern belegt ist und
das geplante Image nachweislich eine korrigierte SQLite-Laufzeit
enthält. Der Product Owner entscheidet anschließend über die
Freigabe im dokumentierten Wartungsfenster.
