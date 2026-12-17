# Repeater-Verwaltung mit Passkey

Der Passkey-Modus verwendet die bestehende HTTPS-Adresse
`https://observer.wfmail.me`. Der Browser bindet den Passkey an den
WebAuthn-Hostnamen `observer.wfmail.me`. Im Alltag öffnet der Betreiber
[/admin](https://observer.wfmail.me/admin), wählt **Mit Passkey anmelden** und
bestätigt die Anmeldung auf seinem Gerät. Die Verwaltung verwendet weiterhin
ein Administratorkonto. [WebAuthn-Spezifikation](https://www.w3.org/TR/webauthn-3/#relying-party-identifier)

## Festes Gateway auf dem VPS

Auf `observer.wfmail.me` sieht OnAir den nginx-Prozess auf dem Host unter
der Gateway-Adresse der Docker-Bridge `br-onair`. Der feste Bridge-Name
stabilisiert die nftables-Regel für MQTT. Die Gateway-Adresse legt Compose
separat fest. Weicht der nginx-Socket-Peer von `ONAIR_ADMIN_TRUSTED_PROXY`
ab, antwortet OnAir auf `/admin` zum Schutz der Verwaltung mit HTTP 404.

Im VPS-Checkout liegt neben `compose.yaml` die lokale, nicht versionierte
`compose.override.yaml`. Bei einem neuen Checkout diese Datei wiederherstellen.
Compose lädt sie beim regulären Aufruf ohne `-f` automatisch.

```yaml
networks:
  default:
    ipam:
      config:
        - subnet: 172.18.0.0/16
          gateway: 172.18.0.1
```

In der VPS-`.env` gilt dazu `ONAIR_ADMIN_TRUSTED_PROXY=172.18.0.1`.
Diese Adressen gelten für diesen Host. Auf anderen Hosts zuerst freie
Subnetze und den tatsächlichen nginx-Socket-Peer prüfen.

Vor dem Start mit `docker compose config -q` die Konfiguration prüfen.
Nach einer Neuerstellung des Netzes das aktive Gateway kontrollieren:

```sh
docker network inspect meshcore-onair_default --format '{{json .IPAM.Config}}'
```

Beim Test am 17.12.2026 blieb das Gateway trotz neuer Netzwerk-ID bei
`172.18.0.1`. Für die Betriebskontrolle muss `/admin` per HTTP 303 auf
`/admin/login` weiterleiten und dort die Passkey-Anmeldung mit HTTP 200
anzeigen. Den MQTT-Empfang separat durch neue Einträge in der Archivtabelle
`packets` nach dem Start bestätigen.

## Einmalige Aktivierung am VPS

1. Vor der Aktivierung den üblichen Git- und Compose-Ablauf verwenden.
   Die bestehende nginx-Weiterleitung prüfen. OnAir wird am Host auf
   Loopback veröffentlicht. Die Adresse des nginx-Socket-Peers am Container
   ermitteln. Bei nginx auf dem Docker-Host ist dies typischerweise das
   Gateway des Compose-Netzes. Der folgende Befehl zeigt die Kandidaten.

   ```sh
   docker inspect --format '{{range .NetworkSettings.Networks}}{{.Gateway}} {{.IPv6Gateway}}{{println}}{{end}}' \
     "$(docker compose ps -q onair)"
   ```

2. In der bestehenden VPS-`.env` die folgenden Werte setzen. Die
   Beispiel-IP durch den tatsächlich geprüften Socket-Peer ersetzen.
   Leere CIDRs schalten die öffentliche Passkey-Anmeldung ein. Der
   Dateipfad bezeichnet eine private, separate SQLite-Datei im vorhandenen
   Daten-Mount. Der OnAir-Benutzer erstellt die Datei beim Start mit Modus 0600.

   ```dotenv
   ONAIR_HTTP_BIND=127.0.0.1
   ONAIR_ADMIN_ENABLED=true
   ONAIR_ADMIN_AUTH=passkey
   ONAIR_ADMIN_ORIGIN=https://observer.wfmail.me
   ONAIR_ADMIN_CIDRS=
   ONAIR_ADMIN_TRUSTED_PROXY=172.18.0.1
   ONAIR_ADMIN_PASSKEY_DB=/data/onair-passkeys.sqlite3
   ```

3. Im bestehenden HTTPS-VHost die Admin-Routen an OnAir weiterleiten.
   Die öffentliche GET-Beschränkung bleibt in deren bisherigem
   `location /`-Block. Falls es bereits passende `location`-Blöcke für
   Admin-Routen gibt, diese anpassen. Bei regulären Ausdrücken zählt die
   Reihenfolge. nginx muss beide `X-OnAir-*`-Header selbst setzen und
   `$remote_addr` muss unabhängig von frei gesetzten Client-Headern sein.

   ```nginx
   location ~ ^/(?:api/)?admin(?:/|$) {
       access_log off;
       proxy_cache off;
       client_max_body_size 32k;
       proxy_pass http://127.0.0.1:8083;
       proxy_http_version 1.1;
       proxy_set_header Host $http_host;
       proxy_set_header X-OnAir-Client-IP $remote_addr;
       proxy_set_header X-OnAir-Proto $scheme;
   }
   ```

4. Compose-Konfiguration und nginx-Syntax prüfen. Den etablierten
   Deployment-Befehl auf dem VPS verwenden und den geprüften VHost neu laden.

   ```sh
   docker compose config -q
   sudo nginx -t
   docker compose up -d --build
   sudo systemctl reload nginx
   ```

5. Vor der ersten Anmeldung von außen im privaten Browserfenster prüfen.
   `/admin` leitet zur Anmeldung weiter. `/api/admin/repeaters` liefert
   ohne Sitzung HTTP 401. Ein POST an die Login-Optionen ohne passenden
   `Origin`-Header liefert HTTP 403. Das Backend auf TCP 8083 ist von
   außen über IPv4 und IPv6 unerreichbar. Öffentliche Ansicht und
   WebSocket funktionieren wie beim vorherigen Stand. Wenn die Anmeldung
   einen HTTP 404 liefert, die HTTPS-Origin und die am Container
   ankommende Peer-Adresse prüfen.

## Passkey einrichten, ergänzen oder ersetzen

Im interaktiven Terminal auf dem VPS einen Einmalcode erzeugen.

```sh
docker compose exec onair python -m onair_admin_passkeys
```

Den Code auf [der Einrichtungsseite](https://observer.wfmail.me/admin/setup)
eingeben und die Registrierung am Gerät bestätigen. Ein Code gilt
15 Minuten und wird bei erfolgreicher Registrierung verbraucht. Ein neu
ausgestellter Code ersetzt den vorherigen. Anschließend über
[/admin](https://observer.wfmail.me/admin) anmelden. Für einen Reserve-Passkey
den Befehl erneut ausführen und die Einrichtung mit dem zweiten Gerät
oder Schlüssel durchführen.

Bei Verlust eines Schlüssels lässt sich der Bestand im interaktiven
Terminal ersetzen.

```sh
docker compose exec onair python -m onair_admin_passkeys --replace
```

Sobald der neue Passkey erfolgreich eingerichtet ist, widerruft OnAir die
bisherigen Passkeys und ihre aktiven Sitzungen. Reserve-Passkeys anschließend
neu einrichten. Einmalcodes in das Formular eingeben und vertraulich
behandeln. Die Datenbank speichert nur den Hash des Codes und die
öffentlichen Passkey-Daten. Die privaten Schlüssel bleiben im
Authentifikator. Der Passkey-Modus verwendet für die reguläre Anmeldung
ausschließlich WebAuthn und benötigt einen aktuellen Browser.

## Sicherung und Abschaltung

Die kleine Datei `data/onair-passkeys.sqlite3` bei gestopptem Dienst
oder per SQLite-Backup mitsichern. Beim Wiederherstellen Eigentümer und
Modus 0600 setzen. Eine ältere Sicherung kann bereits widerrufene Keys
enthalten. In diesem Fall die Passkeys nach der Wiederherstellung ersetzen.
Die Repeater-Verwaltung und ihre Auditdaten verwenden weiterhin das
OnAir-Archiv mit Schema 19.

Zum Abschalten `ONAIR_ADMIN_ENABLED=false` setzen und den Dienst über
`docker compose up -d` neu erstellen. Die Datei bleibt für eine mögliche
spätere Reaktivierung erhalten. OnAir beantwortet die Admin-Routen mit 404.

## Lokal prüfen

```sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -p test_admin.py -v
.venv/bin/python tests/browser_admin_passkey.py
```

Der Browsertest nutzt Chromium, einen temporären HTTPS-Server auf
`localhost`, eine Testdatenbank und einen virtuellen FIDO2-Authentifikator.
