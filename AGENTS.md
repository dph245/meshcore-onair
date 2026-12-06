# OnAir

- OnAir ist ein passiver MQTT-Subscriber. Änderungen an der Analyse bleiben
  im bestehenden Datenpfad für Observer-Feeds.
- `onair_mqtt.py` nimmt Paket- und Statusmeldungen an. `onair_archive.py`
  migriert und schreibt das SQLite-Archiv. `onair_web.py` versorgt die
  statische Oberfläche über HTTP und sequenzierte WebSocket-Nachrichten.
- Neue Felder im WebSocket-Status müssen beim Snapshot vollständig vorliegen.
  Unveränderte Radioprofile fehlen in laufenden Updates. Der Browser behält
  dafür den Stand des letzten Snapshots bzw. Updates.
- Für Observer-Profile sind vollständige IDs, explizite Einheiten und die
  Unterscheidung zwischen Quellzeit und OnAir-Empfang maßgeblich.
  Der Stand `confirmed` belegt eine gemeldete Einstellung zu einem
  beobachteten Zeitpunkt. Für TRACE-Auswertungen braucht jeder Sender seine
  eigene Datengrundlage. Siehe [Observer-Radioprofile](docs/observer-radio.md).
- Für Regressionstests eine temporäre SQLite-Datei verwenden. Die große
  lokale Datenbank kann für Abfragemessungen im Lesemodus geöffnet werden.
  Der Radio-Benchmark schreibt dort nur temporäre Tabellen.
- Tests lassen sich mit `.venv/bin/python -m unittest discover -s tests -v`
  sowie den Deno- und Chromium-Skripten unter `tests/` ausführen.
  Der aktuelle Arbeitsstand steht in [PROJECT_STATUS.md](PROJECT_STATUS.md).
- Die geschützte Funkdiagnose verwendet denselben Paketentscheid wie
  Live-WebSocket und Archiv. Ein-Byte-Adressen im Peer-Header Version 0
  bleiben bei Ignore-Präfixtreffern samt Paketbytes sichtbar und werden
  als mehrdeutig gekennzeichnet. Vollständige Identitäten und Routingpfade
  werden separat geprüft. Die Admin-Diagnose arbeitet lesend und verwendet
  die vorhandenen Paketindizes.
- Die freigegebene Desktop-Designbasis steht in [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).
- Schema 18 projektiert TRACE-Empfänge inkrementell in
  `onair_trace_history.py`. Der Archivschreiber nutzt `packets_kind_id`
  für den wiederaufnehmbaren Backfill; maßgeblich sind Rohpaket-ID, Protokollfolge
  und SNR am empfangenden Hop. Die Übersicht in `static/trace-links.js` verwendet
  dieselbe Leaflet-Karte wie der Einzelvergleich. Modell, Korrelation und
  Offline-Benchmarks stehen in [Historische TRACE-Linkstrecken](docs/trace-history.md).
- Die Linkbewertung verwendet `RULES` in `onair_trace_quality.py` und
  rechnet getrennt nach Richtung und exaktem Observer-Profil. Je Richtung
  und Profil zählt jeder korrelierte TRACE höchstens einmal. Die
  historische Karte lädt kompakte SNR-Aggregate und schaltet den angezeigten
  Richtungswert lokal um. Verlauf und Einzelwerte laden bei Streckenauswahl,
  Empfangsbelege beim Aufklappen. Referenzwerte und Grenzen der ausführlichen
  API-Antwort stehen in der
  [Netzqualitätsanalyse](docs/trace-history.md#netzqualitätsanalyse).

## Deployment

- Freigegebene Commits an `raspi` pushen. Auf dem VPS im bestehenden
  OnAir-Checkout den freigegebenen Branch per `git pull --ff-only`
  aktualisieren. Compose-Projekt, `.env`, Datenpfad und Proxy-Konfiguration
  beibehalten. Der reguläre Startbefehl ist `docker compose up -d --build`.
- Beim MQTT-Broker auf demselben Docker-Host in `.env`
  `ONAIR_MQTT_HOST=host.docker.internal` verwenden. Die vorhandene
  nftables-Freigabe für den Broker an den festen Linux-Bridge-Namen
  `br-onair` (oder `ONAIR_DOCKER_BRIDGE`) binden. Nach einem vollständigen
  `docker compose down` und `docker compose up -d --build` den
  MQTT-Empfang mit einem neuen Archiveintrag prüfen. HTTP-Health
  bestätigt den Empfang allein nicht.
- Wenn das Image oder Datenbankschema vorab geprüft werden muss, die
  laufende Image-ID vor dem Build mit einem separaten Rückfall-Tag
  sichern. `docker compose build onair` bei laufendem Altdienst ausführen.
  Die neue Image-ID festhalten und SQLite in einem isolierten
  `docker run --rm --network none --entrypoint python IMAGE_ID ...`
  ohne Datenbank-Mount prüfen. Danach exakt dieses Image mit
  `docker compose up -d --no-build --pull never onair` starten und
  die Image-ID des Containers abgleichen.
- Vor einer Migration freien VPS-Speicher für die Rückfallsicherung,
  gesonderte Wiederherstellungsdatei, WAL und Backfill budgetieren.
  Sicherungen auf dem VPS belassen. Vor dem Wechsel die Rücksicherung
  auf einer separaten Datei prüfen. Den Writer sauber stoppen, eine
  aktuelle konsistente SQLite-Sicherung anlegen und ihre Integrität,
  Schema-Version und letzte Paket-ID prüfen. Bei Platzmangel,
  Prüffehlern oder ungesichertem Rückfall anhalten und Rücksprache halten.
- Schema 19 zunächst mit `ONAIR_ADMIN_ENABLED=false` starten.
  Container-Health, Schema-Version, TRACE- und Repeater-Backfill,
  WAL, MQTT-Empfang sowie öffentliches HTTP und WebSocket prüfen.
  Die Freigabe des WireGuard-Admin-Zugangs erfolgt getrennt.
- Für einen Rückfall den Writer stoppen, den migrierten Stand mitsamt
  vorhandenen WAL-/SHM-Dateien sichern und die geprüfte Rückfallsicherung
  mit dem vorherigen Compose-Stand und getaggten Image wieder in Betrieb
  nehmen. Die Rückfallsicherung nach dem Wechsel zunächst aufbewahren.
