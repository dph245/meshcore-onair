# Schema 19 · Inbetriebnahmeprüfung vom 28. November 2026

Schema 19 ist seit 21:27:42 Uhr MEZ mit deaktivierter Administration
produktiv. Der freigegebene App-Stand `1031714` wurde durch
`3323e70` und `73d9abd` um den dauerhaften SQLite-Build, den
Deployment-Ablauf in `AGENTS.md` und die reproduzierbaren
Dateirechte im Container ergänzt. Der WireGuard-Admin-Zugang bleibt
ein eigener Freigabeschritt.

## Betriebsergebnis

- Aktiver Checkout `~/src/meshcore-onair` auf dem VPS,
  `codex/repeater-admin` bei `73d9abd`. `main` steht bei `4a25a20`.
  Der produktive Compose-Dienst verwendet exakt die vorab geprüfte
  Image-ID
  `sha256:92cdfee6c50738edb451c7ca0678cc385aef8856e0f69b576f2f92f6730862f9`.
  Der Start erfolgte mit `--no-build --pull never` im Standardprojekt.
- Der erste Stopp wurde zurückgenommen, weil SQLite beim Öffnen des
  gestoppten WAL-Archivs im Nur-Lese-Modus auf einen Rechtefehler
  stieß. Der alte Container startete beim ersten Versuch nach etwa
  sechs Sekunden wieder gesund. Beim ausdrücklich freigegebenen
  zweiten Versuch wurde das Archiv nach sauberem Stopp und Prüfung
  auf ausstehende WAL-/Journal-Daten als Datei gesichert. Der Zeitraum
  vom zweiten Stopp bis zum gesunden neuen Container war 12 min 4 s.
- Endgültige geprüfte Rückfallsicherung
  `/home/debian/.onair-schema19-abnahme-B2zyldFO/cutover-TByHkEUC/onair-schema18.sqlite3`.
  Sie enthält 4.162.895 Pakete und 14.327.894.016 Byte. SHA-256
  `c8008a48a246127f0e1cf53375d03d695bd6b47684d4c2e08d24ea00638ca5f1`
  entspricht der gestoppten Quelle. Die Dateikopie dauerte 92,82 s
  und `quick_check` weitere 555,77 s. Das alte Image bleibt als
  `onair-rollback:4a25a20` erhalten.
- Beide produktiven Backfills waren bei der ersten Nachprüfung fertig.
  Die Repeater-Projektion enthielt 16.473 Referenzen. Zu diesem
  Zeitpunkt lag die höchste Paket-ID bei 4.162.980 und die
  beobachtete WAL-Größe bei 4.260.112 Byte. Die öffentliche
  WebSocket-Stichprobe bestätigte MQTT verbunden, 119 archivierte
  Pakete seit Start und null verworfene. Website und Karten-API
  lieferten HTTP 200, Admin-Pfade 404, jeweils über IPv4 und IPv6.
- nginx, WireGuard und Firewall wurden nicht geändert. Es gab für
  diesen Produktivwechsel keinen Archivtransfer zum
  Entwicklungsrechner. Nach dem Start waren rund 19,2 GB frei.

### Identifizierte temporäre Artefakte

Unter `/home/debian/.onair-schema19-abnahme-B2zyldFO/` liegen der
3,3-MB-Prüfcheckout `release/` samt Prüf-Override, die leere Sicherung
des ersten Versuchs in `cutover-p4erOtzj/` und die frühere
Integritäts- und Restore-Sicherung `onair.sqlite3` aus der Abnahme.
Das importierte Prüfimage `onair-abnahme:1031714-sqlite3541-final`
und der überholte VPS-Build `sha256:100924d6460d…` werden vom
Produktivdienst nicht verwendet. Die temporären Restore-Kopien
wurden bereits entfernt. Die endgültige Rückfallsicherung und
der Rückfall-Tag sind vom übrigen Prüfbestand getrennt.

## Bestand vor dem Wechsel auf dem OVH-VPS

| Prüfpunkt | Beobachtung |
| --- | --- |
| Zugang | SSH über `debian@10.54.68.1:248` mit strikter Hostschlüsselprüfung erfolgreich. Der VPS sah die Quell-IP `192.168.88.53` am WireGuard-Ziel `10.54.68.1`. |
| Git und Deployment | VPS-Bestandscheckout `~/src/meshcore-onair` auf `main` bei `4a25a20`. `raspi/main` stimmt überein. `1031714` wurde auf `raspi/codex/repeater-admin` veröffentlicht und per `git pull --ff-only` in den getrennten VPS-Checkout geladen. Docker Compose verwendet weiter den Projektnamen `meshcore-onair` und den bisherigen Datenpfad. |
| Container | Compose 5.8.0, Dienst `onair`, Healthcheck gesund. Aktive Docker-Image-ID `sha256:a2e2b2ab2bef5165f290eb9d0fa4ec8cb38463ed14aa24415e8a51e4ab8ec84f`. |
| Archiv | Host `/home/debian/src/meshcore-onair/data/onair.sqlite3`, Container `/data/onair.sqlite3`, Schema 18, WAL. Der konsistente Snapshot erfasst 4.159.059 Pakete. |
| Dateisystem | ext4 auf `/dev/sda1`, beim ersten Prüfpunkt rund 21,2 GB frei. Nach der Bereinigung durch den Product Owner und vor der Snapshot-Erstellung rund 47,95 GB frei. Aktive DB 14,31 GB. `/tmp` ist ein tmpfs mit rund 4,1 GB. |
| Ältere Kopien | Vor der Bereinigung wurden drei ältere Archive gefunden: 13,71 GB auf Schema 17, 1,48 GB auf Schema 10 und 6,70 GB aus der Positionsmigration. Die Speicherbereinigung führte der Product Owner durch. |
| Backup-Verfahren | Eine Vorabkopie der Positionsmigration ist vorhanden. Unter den geprüften systemd-Timern, Cron-Dateien und im OnAir-Repository wurde kein regelmäßiger OnAir-Backupjob gefunden. Externe Sicherungen und OVH-Backups sind offen. |
| Konfigurationsdateien | `.env` und `channels.json` beobachtet mit Modus `0664`. Inhalte wurden für diese Prüfung nicht ausgelesen. Zugriffsschutz bei der Vorbereitung kontrollieren, falls diese Dateien Zugangsdaten oder Kanalschlüssel enthalten. |

### Produktionsnaher Probelauf

Nach der Freigabe wurde am 28.11.2026 um 20:29:36 Uhr MEZ eine
konsistente Sicherung des laufenden Schema-18-Archivs erstellt.
Sie enthält 4.159.059 Pakete, höchste Paket-ID 4.159.059, und
belegt 14.314.782.720 Byte. Die SHA-256 der VPS-Kopie ist
`0eab4ac57a6b77e686ba20443af7921167087fc81f74edfe0d991773c8e12137`.
Für die Online-Kopie wurden 57,63 s gemessen. Die freie Reserve lag
danach bei 33,63 GB, die WAL-Datei wuchs während der Kopie von
4.738.032 auf maximal 5.421.952 Byte.

Die SQLite-Online-Backup-API öffnete die Quelle mit `mode=ro` und
`query_only` in einer zeitlich begrenzten Lesetransaktion. Die Sicherung
liegt mit Dateimodus `0600` in einem privaten VPS-Verzeichnis. Nach
Änderung des Auftrags wurde die begonnene DSL-Übertragung kontrolliert
beendet. Die unvollständigen lokalen Teilstücke wurden entfernt. Die
Integritätsprüfung und der Rücksicherungstest erfolgen auf dem VPS.
[SQLite Backup API](https://sqlite.org/backup.html)

Eine einzelne Arbeitskopie genügt für den Rücksicherungs- und
Migrationstest. Die Testsuite im lokalen Image deckt die App-Regressionen
ab. Der Vollbenchmark mit drei zusätzlichen lokalen Archivkopien und
simulierter Admin-/Empfangslast ist entfallen. Aus Sprint 5 bleiben
2.747.435 Pakete, 35,03 ms für Archivstart samt Migration und 11,06 s vom
Backfill-Neustart bis zum Abschluss als Bezugspunkte.
[Sprint-5-Messwerte](repeater-admin.md#lokale-messungen-auf-dem-vollständigen-entwicklungsarchiv)

Der vollständige `integrity_check` der VPS-Sicherung war nach
708,57 s erfolgreich. Die Rücksicherung auf eine getrennte Datei
dauerte 32 s und stimmte anschließend im SHA-256-Abgleich überein.
Währenddessen blieben auf dem VPS 18,95 GB frei. Im korrigierten
VPS-Image dauerte der Archivstart auf dieser Kopie 0,040 s. Der
Backfill mit 16.409 Referenzen war nach 14,49 s abgeschlossen.
Die Datenbank wuchs um 1.589.248 Byte. Die beobachtete WAL-Spitze
betrug 4.260.112 Byte. `quick_check` war nach 594,91 s erfolgreich.
Schema 19 und unveränderter Paketbestand wurden bestätigt.
Die temporäre Arbeitskopie wurde nach dem Test entfernt.

## SQLite-Laufzeit und Ursache

Die bisherige produktive Python-Laufzeit meldete SQLite 3.46.1,
`libsqlite3-0 3.46.1-7+deb13u2` und die Source-ID
`2024-08-13 09:16:08 c9c2ab54ba1f5f46360f1b4f35d849cd3f080e6fc2b6c60e91b16c63f69aalt1`.
Dieselbe Version meldete der lokale Debian-Originalbuild von `1031714`
mit dem am 28.11. aufgelösten Basisimage `python:3.13-slim`
(`linux/amd64`-Manifest `sha256:e123d49d13f666b842ae2b925bf30703910481c67c89edc0a6b42e09d2b2168d`).
Für das identifizierte Debian-Paket liegt hier kein Nachweis eines
WAL-Reset-Backports vor. [Debian-Paket](https://packages.debian.org/trixie/libsqlite3-0)

Beim WAL-Reset-Fehler kann eine Verbindung kurz nach einem vollständigen
Checkpoint das WAL beim Commit zurücksetzen, während eine zweite
Verbindung den nächsten Checkpoint startet. Durch das Rennen kann der
WAL-Index einen zu hohen Fortschritt anzeigen. Ein späterer Checkpoint
überspringt dann bereits bestätigte Änderungen und kann die Datenbank
beschädigen. OnAir nutzt WAL und mehrere SQLite-Verbindungen. Eine
erfolgreiche Migration oder Integritätsprüfung belegt lediglich den
geprüften Datenbestand. SQLite hat die Korrektur mit 3.51.3 ausgeliefert
und nennt auch Rückportierungen für einzelne ältere Upstream-Reihen.
[SQLite WAL-Reset](https://sqlite.org/wal.html#the_wal_reset_bug) · [SQLite 3.51.3](https://sqlite.org/releaselog/3_51_3.html)

Für die lokale Abnahme wurde aus denselben App-Dateien ein
`linux/amd64`-Kandidat mit SQLite **3.54.1** gebaut. Python lädt
`/opt/onair-sqlite/libsqlite3.so.0`, über den Prozessspeicher und
`sqlite_source_id()` verifiziert. Der Container läuft als
`onair:onair` und behält den Startbefehl von `1031714`.

- Lokaler Kandidat: `onair-abnahme:1031714-sqlite3541-final`
- OCI-Digest: `sha256:a24d3ae8640a1df52746c1ad4322b4d61389e65a759dc80b366d0504fddcf658`
- SHA-256 der geladenen Bibliothek: `48736ffcf748da24103011f8130edb00a2a041d6af407bdcecad5c7de3ab1c06`
- Source-ID: `2026-10-16 14:45:20 555e07ef33f69a0957d24d8e555b702464a131d6f1607f4c3c1e4551e8e6ca76`
- Herkunft: Offizielle SQLite-Amalgamation, gegen die veröffentlichte
  SHA3-256 von Archiv und `sqlite3.c` geprüft. Die Bibliothek wurde
  unter Debian 13 gebaut. Der Image-Overlay enthält diese Bibliothek
  und setzt `LD_LIBRARY_PATH=/opt/onair-sqlite`.
  [SQLite-Downloads](https://sqlite.org/download.html) · [SQLite 3.54.1](https://sqlite.org/releaselog/3_54_1.html)

Der identische Kandidat wurde auf dem VPS als separater Tag geladen.
Der VPS-Image-Store zeigt den Config-Digest
`sha256:c5819fad00ca39a202efd88c224c726e9bb25fbfdc8ded51032419da31d9a029`
statt des OCI-Index-Digests. Config und alle elf Layer-Digests
entsprechen dem geprüften Archiv. Ein kurzlebiger VPS-Container ohne
Netz und Datenbank-Mount bestätigte SQLite 3.54.1, Source-ID und
Bibliotheks-SHA-256. Der Dockerfile aus `1031714` allein baut weiter
mit Debian-SQLite 3.46.1. Das importierte Image und der Compose-Override
waren nur Prüfarbeitsstände.

Für den regulären Workflow verifiziert und baut der Dockerfile
die SQLite-Amalgamation seit `3323e70` selbst. Der erste VPS-Build
dieses Commits übernahm restriktive Rechte aus dem Checkout.
Das zeigte sich beim Import von `onair_web` und beim Restore-Test.
Der Build aus `73d9abd` normalisiert die Rechte und prüft App-Import,
Admin-Assets und SQLite als unprivilegierter Benutzer. 258
Regressionen bestanden auch mit einer Quelldatei-Umask von `077`.

Der reguläre VPS-Checkout hat `73d9abd` per `git pull --ff-only`
von `raspi/codex/repeater-admin` übernommen. Der Compose-Build hat
`sha256:92cdfee6c50738edb451c7ca0678cc385aef8856e0f69b576f2f92f6730862f9`
erzeugt. Ein isolierter Container hat App-Import, Admin-Assets
und SQLite 3.54.1 einschließlich Source-ID und der obigen
Bibliotheksprüfsumme bestätigt. Rückfall-Tag des bisherigen Images
ist `onair-rollback:4a25a20`.

| Test | Debian-Originalbuild | Kandidat SQLite 3.54.1 |
| --- | ---: | ---: |
| Im Commit enthaltene Python-Regressionen | 258 bestanden | 258 bestanden |
| Laufzeit der Testsuite | 58,21 s | 61,23 s |

Beide Läufe verwendeten die jeweiligen unveränderten Containerimages
mit lesend eingebundenen Tests und Benchmark-Helfern aus `1031714`
und `--network none`. Die 291 Tests des Sprint-5-Arbeitsbaums sind
eine andere Menge als die 258 im Commit enthaltenen Tests.

Das lokal exportierte Docker-Archiv heißt
`onair-1031714-sqlite3541-linux-amd64.tar.zst`, hat 62.473.326 Byte
und die SHA-256
`94bcbe26203810f4e57adf6867ac34d949dccfb35e5f21dc058028b0749a5fb9`.
`zstd -t` war erfolgreich.

## Netzbefund und vorgesehene Trennung

| Prüfung aus dem normalen Internetzugang am 28.11. | IPv4 | IPv6 |
| --- | --- | --- |
| HTTPS `/` und `/api/map-nodes` | 200 | 200 |
| WebSocket `/ws` | 101 und Daten | 101 und Daten |
| `/admin`, `/admin/login`, `/api/admin/repeaters`, `/api/admin/session` | 404 | 404 |
| Login und Session mit eingesetzten Forwarded-/OnAir-Headern | 404 | 404 |
| Öffentliche VPS-Adresse direkt auf TCP 8083 | Zeitüberschreitung | Zeitüberschreitung |

Das sind die Werte des laufenden Bestands auf Schema 18. Der öffentliche
nginx-VHost `observer.wfmail.me` leitet grundsätzlich an `127.0.0.1:8083`
weiter und beschränkt andere Methoden als GET. Docker veröffentlicht
8083 auf `0.0.0.0` und hat für IPv4 eine DNAT- und Forward-Regel.
`DOCKER-USER` ist leer. Der gemessene Timeout identifiziert die
vorgelagerte Sperre nicht. Die Backend-Freigabe gehört beim Inbetriebnehmen
explizit an Loopback gebunden. Die Admin-Antworten des Zielstands müssen
nach der Trennung erneut extern geprüft werden.

Der Product Owner hat `192.168.88.0/24` als zulässiges Netz angegeben.
Beim vorhandenen WireGuard-Peer ist dieses Netz als AllowedIPs eingetragen.
Vorgeschlagen ist ein eigener nginx-Listener `10.54.68.1:8443` im
WireGuard-Netz mit der Origin `https://observer.wfmail.me:8443`. Das
vorhandene TLS-Zertifikat enthält `observer.wfmail.me` und ist bei der
Prüfung bis 29.12.2026 gültig. Für diese Variante muss der Name für
Admin-Clients auf die WireGuard-Adresse aufgelöst werden. Die Wahl zwischen
interner DNS-Auflösung für diesen Namen und einem eigenen Admin-Namen mit
separatem Zertifikat steht aus.

1. `ONAIR_HTTP_BIND=127.0.0.1` und `ONAIR_HTTP_PORT=8083` für die
   Docker-Veröffentlichung setzen. Die tatsächliche Peer-Adresse des
   nginx-Upstreams für `ONAIR_ADMIN_TRUSTED_PROXY` am Zielcontainer
   bestimmen. Docker-Bridge-Gateway-Adressen können sich ändern.
2. Öffentlichen VHost auf IPv4 und IPv6 beibehalten. `/admin` und
   `/api/admin` einschließlich Unterpfaden vor dem Proxy explizit
   mit 404 abweisen und dort Access-Logs abschalten. Im öffentlichen
   Fallback `X-OnAir-Client-IP` und `X-OnAir-Proto` entfernen.
   WebSocket-Upgrade und die bestehende GET-Beschränkung beibehalten.
3. Privaten VHost nur an `10.54.68.1:8443` binden. nginx erlaubt
   `192.168.88.0/24`, verweigert übrige Quellen, setzt
   `Host $http_host`, `X-OnAir-Client-IP $remote_addr` und
   `X-OnAir-Proto $scheme`, und deaktiviert Access-Log und Proxy-Cache.
   Die App prüft `ONAIR_ADMIN_CIDRS=192.168.88.0/24`. Uvicorn startet
   mit `--no-proxy-headers`. Den Verifier schreibgeschützt und für
   UID 10001 lesbar mounten.
4. nftables begrenzt 8443 **vor** der allgemeinen Freigabe für `wg0`
   auf Eingangsinterface `wg0`, Quelle `192.168.88.0/24` und Ziel
   `10.54.68.1`, mit anschließender Sperre für alle übrigen Pakete auf
   8443. Es ist kein privater IPv6-Listener vorgesehen. IPv6 für die
   öffentliche Sperre und externe Tests mitprüfen. Die OVH-Firewall
   separat nachsehen und protokollieren.
5. Auf der Zielkonfiguration von extern über beide IP-Familien die vier
   Admin-Pfade, 8443, 8083 und gesetzte Proxy-Header prüfen. Von einem
   autorisierten LAN-Client den tatsächlich geschützten Login über
   WireGuard prüfen. CDN/DNS-Auflösung, öffentliche Website, lesende API
   und WebSocket mit dokumentierten Soll- und Istwerten vergleichen.

Der nginx-Entwurf wurde bereits isoliert neben dem korrigierten
OnAir-Image mit TLS und IPv4-/IPv6-Loopback-Quellen geprüft.
`nginx -t` war erfolgreich. Öffentlich lieferten API und WebSocket
auf beiden Familien 200 und 101. Alle vier Admin-Pfade lieferten mit
gesetzten Proxy-Headern 404. Am privaten Listener erhielt die
unzulässige Quelle mit vorgetäuschter erlaubter IP 403, die zugelassene
Quelle 200 für den Login und ohne Sitzung 401 für die Session-API.
Die Prüfung der tatsächlich eingesetzten VPS-Regeln bleibt offen.

Die folgende Variante nutzt den vorhandenen DNS-Namen und das
vorhandene Zertifikat. Name, Gateway und Listener sind vor einem
Rollout festzulegen. Der Compose-Wert `ONAIR_ADMIN_TRUSTED_PROXY`
bleibt bis zum Nachweis der tatsächlichen Proxy-Quell-IP offen.

```nginx
# Im bestehenden öffentlichen HTTPS-VHost (IPv4 und IPv6).
location = /admin       { access_log off; return 404; }
location ^~ /admin/     { access_log off; return 404; }
location = /api/admin   { access_log off; return 404; }
location ^~ /api/admin/ { access_log off; return 404; }
# Im vorhandenen Proxy-location / beide Header ergänzen.
# proxy_set_header X-OnAir-Client-IP "";
# proxy_set_header X-OnAir-Proto "";

# Separater privater VHost.
server {
    listen 10.54.68.1:8443 ssl;
    server_name observer.wfmail.me;
    ssl_certificate /etc/letsencrypt/live/apps.wfmail.me/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/apps.wfmail.me/privkey.pem;
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;
    location / {
        allow 192.168.88.0/24;
        deny all;
        access_log off;
        proxy_cache off;
        client_max_body_size 32k;
        client_body_buffer_size 32k;
        proxy_pass http://127.0.0.1:8083;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-OnAir-Client-IP $remote_addr;
        proxy_set_header X-OnAir-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
```

Im Firewall-Regelwerk gehören diese beiden Regeln vor die pauschale
`wg0`-Erlaubnis. Das bestehende Firewall-Management und die OVH-Regeln
sind vor Umsetzung zu bestätigen.

```nft
iifname "wg0" ip saddr 192.168.88.0/24 ip daddr 10.54.68.1 tcp dport 8443 accept
tcp dport 8443 drop
```

## Freigegebener Produktivablauf

1. Den freigegebenen Commit über `raspi` veröffentlichen, im regulären
   VPS-Checkout per `git pull --ff-only` übernehmen und die laufende
   Image-ID vor `docker compose build onair` taggen. SQLite im neuen
   Image ohne Netzwerk und Archiv-Mount prüfen.
2. Den unabhängigen Snapshot-Restore vorab abschließen. Im Wartungsfenster
   den aktuellen Writer sauber stoppen und die finale Vorabkopie
   erzeugen. Freien Speicher und Rückfallkopie prüfen. Kein altes
   Compose-Volume löschen und keine Datenbankdatei bei laufendem Writer
   ersetzen.
3. Schema 19 mit der verifizierten Image-ID per Compose
   `--no-build --pull never` und `ONAIR_ADMIN_ENABLED=false` starten.
   Migration, Backfill, MQTT-Empfang, WAL, öffentliches HTTP und
   WebSocket prüfen. Die Netzkonfiguration bleibt beim Schemawechsel
   unverändert.

## Rückfallablauf

1. Für einen Fehler in der Administration den privaten Zugang sperren
   und denselben Schema-19-Stand mit `ONAIR_ADMIN_ENABLED=false`
   starten. Vorhandene öffentliche Schutzregeln bleiben wirksam.
2. Für einen vollständigen Rückfall zuerst öffentliche Ausgaben
   begrenzen, sofern der vorige Code gespeicherte Schutzregeln nicht
   durchsetzt. Writer stoppen. Den neueren Bestand einschließlich
   möglicher WAL- und SHM-Dateien getrennt sichern. Die verifizierte
   Schema-18-Vorabkopie mit korrektem Eigentümer auf den vorgesehenen
   Pfad zurückspielen. Das ältere Image `4a25a20` mit der gesicherten
   Konfiguration verwenden.
3. MQTT, HTTP, WebSocket und Archivbestand kontrollieren. Pakete,
   Einstellungen und Audit ab der Vorabkopie bleiben im getrennt
   gesicherten neueren Bestand. Eine Übernahme in den wieder gestarteten
   Dienst braucht einen eigenen Abgleich. [Sprint-5-Backup und Rollback](repeater-admin.md#backup-und-rollback)

## Getrennte Freigabe des Admin-Zugangs

- DNS/TLS-Variante für den privaten Listener bestimmen und die
  genehmigte Zielkonfiguration von innen und außen abnehmen.
