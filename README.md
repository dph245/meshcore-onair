# MeshCore OnAir

Lokaler, kompakter MQTT-Netzmonitor für den MeshCore Observer.

Für DX ist die historische Positionsquelle über
`ONAIR_POSITION_MODE=legacy|compare|normalized` wählbar (Vorgabe `legacy`).
TRACE prüft Standorte zum Messzeitpunkt. Die Entfernungstoleranz ist mit
`ONAIR_TRACE_POSITION_TOLERANCE_M` konfigurierbar und beträgt standardmäßig
25 Meter. [Zeitbezogene Standortvalidierung](docs/trace-history.md#zeitbezogene-standortvalidierung)

Schema 16 erstellt vor der Migration vorhandener Archive eine SQLite-Sicherung.
[Datenmodell, Vergleichsbetrieb, Wiederaufbau und lokaler Benchmark](docs/positions-history.md).

Schema 19 ergänzt die zentrale Leseregel für die administrative Repeater-Verwaltung.
Öffentliche Karten, APIs, Replay und Live-Stream berücksichtigen Ignore und
zeitgebundene Standortüberschreibungen. [Datenmodell und öffentliche Lesepfade](docs/repeater-admin.md)

## Start

Python 3.10 oder neuer, im Projektverzeichnis:

```bash
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn onair_web:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Im Browser **http://127.0.0.1:8000** öffnen. Der Webserver startet den MQTT-Monitor
mit der bisherigen Terminal-Ausgabe. Ctrl+C beendet beide sauber. Einen einzelnen
Uvicorn-Worker verwenden, damit alle Browser denselben Paketspeicher sehen.

Der bisherige reine Terminal-Modus bleibt verfügbar:

```bash
.venv/bin/python onair_mqtt.py
```

Broker und Topic lassen sich über `ONAIR_MQTT_HOST`, `ONAIR_MQTT_PORT` und
`ONAIR_MQTT_TOPIC` einstellen; Vorgaben sind `192.168.88.40:1883` und
`meshcore/#`. Der Monitor subscribiert ausschließlich; er publiziert nichts und
ändert weder Observer noch BSMesh. Jede Instanz hat eine eigene MQTT-Client-ID.
Der Webmodus versucht bei Ausfällen automatisch die Verbindung wiederherzustellen.
Die Kopfzeile unterscheidet MQTT-Ausfall und WebSocket-Ausfall.

### MQTT über TCP/TLS mit Benutzername und Passwort

Für einen TLS-fähigen MQTT-Broker diese Werte in `.env` eintragen (Docker):

```dotenv
ONAIR_MQTT_HOST=mqtt.example.org
ONAIR_MQTT_PORT=8883
ONAIR_MQTT_TOPIC=meshcore/#
ONAIR_MQTT_TLS=true
ONAIR_MQTT_USERNAME=mein-benutzer
ONAIR_MQTT_PASSWORD='mein-passwort'
```

Host, Port, Topic und Zugangsdaten durch die Brokerwerte ersetzen. Als Host nur
den DNS-Namen angeben, ohne `mqtts://` oder `tcp://`. Der Port bleibt explizit
konfiguriert: TLS verwendet häufig 8883, ohne TLS bleibt die Vorgabe 1883.
Passwörter mit `$`, `#` oder Leerzeichen in der Compose-`.env` in einfache
Anführungszeichen setzen; die Zeichen innerhalb der Anführungszeichen bleiben erhalten.
Danach `docker compose up -d --build` ausführen.

TLS verwendet mindestens TLS 1.2 und prüft Zertifikatskette sowie Hostname anhand
der System-CAs. Bei einer privaten CA zusätzlich `ONAIR_MQTT_CA_CERTS` auf eine
lesbare PEM-CA-Datei setzen. Für Docker beispielsweise die Datei unter
`./data/mqtt-ca.crt` ablegen und `ONAIR_MQTT_CA_CERTS=/data/mqtt-ca.crt` eintragen.
Ohne eigene CA bleibt diese Variable leer. Fehlerhafte Zertifikate führen zum
Verbindungsfehler; es gibt keinen Rückfall auf unverschlüsseltes TCP.
Die zugrunde liegenden Methoden beschreibt die
[Paho-Client-Dokumentation](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html).

Beim direkten Python-Start dieselben Variablen vor dem Start exportieren;
`.env` wird dort nicht automatisch geladen. TLS und Benutzeranmeldung lassen sich
unabhängig aktivieren. Ohne neue Einstellungen bleibt der bisherige anonyme
TCP-Betrieb erhalten. Der Monitor bleibt ausschließlich Subscriber.

## Docker

Voraussetzung: Docker mit Compose. Im Projektverzeichnis:

```bash
cp -n .env.example .env
# .env öffnen und bei Bedarf Broker, Topic und Webport anpassen.
# Nur falls channels.json noch nicht existiert: leere Kanalliste anlegen.
test -e channels.json || printf '{}\n' > channels.json
docker compose up -d --build
```

Im Browser **http://localhost:8083** öffnen (auf anderen Geräten die IP des
Docker-Hosts verwenden). `ONAIR_HTTP_PORT` ändert den veröffentlichten Port.
Der MQTT-Broker muss aus dem Container erreichbar sein; `localhost` bezeichnet
dort den Container selbst. Für den Broker auf demselben Docker-Host
`ONAIR_MQTT_HOST=host.docker.internal` in `.env` setzen. Compose ordnet
diesen Namen dem Docker-Host zu. Für andere Broker deren bestehenden
DNS-Namen oder deren IP verwenden.
Compose liest `.env`; beim direkten Python-Start die Variablen im Shell-Environment setzen.

### Lokaler MQTT-Broker hinter nftables

Das Compose-Standardnetz verwendet auf Linux die Bridge `br-onair`
(einstellbar über `ONAIR_DOCKER_BRIDGE`). Der Name bleibt bei
`docker compose down` und `docker compose up -d --build` stabil.
Parallele OnAir-Projekte auf demselben Host verwenden unterschiedliche
Bridge-Namen.

Auf dem VPS legt die lokale `compose.override.yaml` zusätzlich das
[Gateway für den Admin-Zugriff](docs/admin-passkeys.md#festes-gateway-auf-dem-vps)
auf `172.18.0.1` fest. Bei einem neuen Checkout die Datei vor dem ersten
Compose-Start wiederherstellen.

Wenn der Broker auf dem Docker-Host IPv4-MQTT auf Port 1883 annimmt,
gehört die passende Freigabe vor die abschließende Sperre seiner
Input-Kette. Eine bestehende Regel für einen automatisch erzeugten
Namen `br-<Netzwerk-ID>` durch diese Regel ersetzen, mit demselben
Bridge-Namen wie in Compose.

```nft
iifname "br-onair" meta nfproto ipv4 tcp dport 1883 accept
```

Die Regel sowohl in der persistenten Host-Konfiguration als auch in der
laufenden nftables-Kette ersetzen. Auf dem VPS steht die persistente Regel
in `/etc/nftables.conf`. In diesen Befehlen `HANDLE` durch die Nummer
der alten MQTT-Regel aus dem ersten Befehl ersetzen.

```bash
sudo nft -a list chain inet filter input
sudo nft 'replace rule inet filter input handle HANDLE iifname "br-onair" meta nfproto ipv4 tcp dport 1883 accept'
```

Dann das alte Compose-Netz mit `docker compose down` entfernen und
mit `docker compose up -d --build` neu erstellen. In der Weboberfläche
MQTT-Verbindung und einen neuen Archiveintrag prüfen.

Mit `ONAIR_SHOW_TX=true` in `.env` erscheinen auch über MQTT gemeldete
`direction: "tx"`-Pakete in Terminal bzw. Docker-Logs. Aktivierende Werte sind
`1`, `true`, `yes` und `on` (Groß-/Kleinschreibung egal); standardmäßig ist die
Anzeige aus. Webansicht und Archiv nehmen weiterhin nur RX-Pakete auf.
Nach der ersten Installation dieser Änderung `docker compose up -d --build`
ausführen; spätere Änderungen der Einstellung mit `docker compose up -d` übernehmen.
Die Ausgabe lässt sich mit `docker compose logs -f onair` verfolgen.

Das Image läuft als Benutzer ohne Root-Rechte mit genau einem Uvicorn-Worker.
`channels.json` wird schreibgeschützt eingebunden. Nach Änderungen daran
`docker compose restart onair` ausführen; bei Änderungen an `.env`
`docker compose up -d` verwenden. Ohne zusätzliche Kanaleinträge ist Public verfügbar.
Die lokale Datenbank, Kanalschlüssel und `.env` werden nicht ins Image kopiert.
Zeitstempel im Container verwenden standardmäßig UTC.

SQLite liegt auf dem Host unter `./data/onair.sqlite3`. Compose bindet
`./data` im Container unter `/data` ein. Beim ersten Start mit leerem
Datenverzeichnis entsteht ein neues Archiv. Ein vollständiger
Compose-Neustart behält die Archivdatei im Host-Verzeichnis.

```bash
docker compose logs -f onair       # Webserver- und MQTT-Ausgabe
docker compose ps                 # Containerzustand und HTTP-Healthcheck
docker compose down               # sauber stoppen, Archiv behalten
docker compose up -d --build       # nach Codeänderungen neu bauen und starten
```

Der Healthcheck prüft die HTTP-Erreichbarkeit. Den MQTT-Verbindungsstatus zeigt
die Weboberfläche; ein Broker-Ausfall verhindert den Webstart nicht.

## Liveansicht

Der Schalter **Lightmode / Darkmode** in der Kopfzeile wechselt die Darstellung.
Die Auswahl wird im Browser gespeichert; ohne gespeicherte Auswahl gilt die
Systemeinstellung.

Die Tabs **Live**, **Channels**, **Archiv**, **Nodes** und **Noise Floor** zeigen jeweils einen
Bereich; standardmäßig ist **Live** ausgewählt. Suchfelder und Ergebnisse bleiben
beim Wechsel erhalten, der Empfang läuft weiter. Die Tabs sind auch per
Pfeiltasten sowie Pos1/Ende bedienbar.

Jeder Desktop-Tab hat einen Direktlink. Per Rechtsklick auf den Tab lässt
sich die Adresse kopieren oder in einem neuen Browser-Tab öffnen. Zurück und
Vorwärts wechseln die Ansicht. Die URL enthält den Tab und gegebenenfalls den
Kanalnamen. Ohne persönliche Startansicht öffnet `/` den Live-Tab.

| Ansicht | Direktlink | Ansicht | Direktlink |
| --- | --- | --- | --- |
| Live | `/live` | Rohdaten | `/raw` |
| Observer | `/observer-status` | Observer A / B | `/observers` |
| Repeater | `/repeaters` | Channels | `/channels` |
| Archiv | `/archive` | Nodes | `/nodes` |
| Map | `/map` | Nachbarn | `/neighbors` |
| RF-Nachbarn | `/rf-neighbors` | Prefix-Explorer | `/prefix-explorer` |
| DX | `/dx` | Routen | `/routes` |
| Discovery | `/discovery` | TRACE | `/trace` |
| Noise Floor | `/noise` | MeshLive | `/meshlive` |
| Dashboard | `/dashboard` | | |

Direktlinks wie `/channels/Public` öffnen den jeweiligen Kanal. Der Name
muss der Konfiguration einschließlich Groß- und Kleinschreibung entsprechen.
Für `#Süd` lautet der Pfad `/channels/%23S%C3%BCd`. Am einfachsten lässt
sich der Link per Rechtsklick in der Kanalliste kopieren. Der Kanalname
steht damit auch im Browserverlauf und gegebenenfalls in den Serverlogs.
Unbekannte Kanäle liefern HTTP 404.

### Persönliche Einstellungen

**Desktop** – Der Stern neben „Ansicht pausieren“ öffnet „Mein OnAir“.
Dort lässt sich jeder der 19 Tabs als Startansicht für `/` auswählen.
„Hinzufügen“ merkt den aktuellen Tab oder den per Direktlink gewählten Kanal.
Ein gefüllter Stern kennzeichnet einen Favoriten. Die Liste im Dialog öffnet
Favoriten und bietet für jeden Eintrag „Entfernen“.

**Filter speichern** – Die gewünschten Werte zuerst in Live, Archiv,
Repeater, Observer oder Channels einstellen. Im Sterndialog einen Namen
eingeben und „Filter speichern“ wählen. Gespeicherte Filter erscheinen in
der jeweiligen Ansicht. Ein Klick auf den Namen wendet die Werte an.
Im Archiv startet damit eine neue Suche. Relative Zeiträume wie „6 h“
beziehen sich auf den Zeitpunkt des Ladens. Die Auswahl einzelner
Repeater und das Observer-Vergleichspaar gehören nicht zum Suchfilter.

**Mobile** – In der Kanalliste markiert der Stern neben einem Kanal
einen Favoriten. Favoriten stehen in der bisherigen Reihenfolge oben.
Unter „Mehr → Einstellungen“ gilt die Startansicht für `/mobile`.
In Live und Archiv liegen die Vorlagen unter „Filter → Gespeicherte Filter“.

Die Wahl bleibt getrennt für Desktop und Mobile im lokalen Browserspeicher.
Direkte Links haben Vorrang. Filter enthalten den eingegebenen Suchtext und
gegebenenfalls Kanalnamen und IDs. Löschen ist bei jeder Vorlage möglich.
Bei gesperrtem Speicher gelten Änderungen nur bis zum Neuladen.
Es gibt keine Kontosynchronisation. Für Archivabfragen werden die angewendeten
Suchwerte wie bisher an OnAir übermittelt.

### OnAir Mobile

**OnAir Mobile** öffnet unter `/mobile` standardmäßig die Kanalliste.
`/mobile/channels` führt immer dorthin.
Unter **Mehr → Einstellungen** (`/mobile/settings`) lässt sich die
mobile Darstellung unabhängig vom Desktop auf Hell, Dunkel oder die
Geräteeinstellung setzen. Details stehen im [mobilen Designsystem](MOBILE_DESIGN_SYSTEM.md).

**Zum Startbildschirm hinzufügen**. OnAir über HTTPS unter `/mobile` öffnen.
Unter „Mehr“ erscheint „OnAir installieren“, sobald der Browser die Installation
anbietet. Alternativ das Browsermenü verwenden. Auf dem iPhone in Safari
„Teilen“ und „Zum Home-Bildschirm“ wählen. OnAir startet mit der Kanalliste.
Das Manifest bietet zusätzlich Direktzugriffe auf Live, Karte, Mesh Live und
Archiv für unterstützende Systeme.

Der Service Worker unter `/mobile/worker.js` liefert nach erfolgreicher
Registrierung bei Netzwerkausfall eine Hinweisseite mit „Erneut versuchen“.
Er legt keine Daten im Cache Storage ab. Für Archiv, Karte und Live-Daten
ist eine Verbindung erforderlich. Beim Deployment müssen der Proxy und die
HTTPS-Konfiguration auch `/mobile/manifest.webmanifest`, `/mobile/worker.js`
und den Antwortheader `Service-Worker-Allowed: /mobile` durchlassen.

**Netzübersicht auf dem Smartphone** unter „Mehr“

- **Repeater** (`/mobile/repeaters`) zeigt Stationen mit Empfang in den letzten
  acht Stunden. Nach Name, Schlüssel oder Präfix suchen und eine Zeile antippen,
  um Gesamtzähler, RSSI-Spanne und die letzten Werte je Observer zu sehen.
  Der Gesamtzähler umfasst auch ältere Empfänge. Kurze Präfixe bleiben als
  solche erkennbar. Beim Öffnen und bei Rückkehr in den Vordergrund lädt die
  Ansicht den aktuellen Stand.
- **Observer** (`/mobile/observers`) zeigt Kontakte der letzten 24 Stunden.
  Unter 15 Minuten gilt ein Kontakt als aktiv. Antippen zeigt die vollständige
  ID, Kontaktzeit und, soweit gemeldet, Profilzeit und Noise Floor mit
  getrennter Quell- und Empfangszeit. Die Suche berücksichtigt die ganze ID.
  Die [Profilregeln](docs/observer-radio.md) gelten auch hier.
- **Netzwerkstatus** (`/mobile/network`) zeigt MQTT-Verbindung, Observer-Zahlen,
  Empfangs- und Archivzähler sowie Verluste im Dienst. Diese Zähler erlauben
  keine Aussage über Paketverluste auf der Funkstrecke.

Observer und Netzwerkstatus verwenden den Live-WebSocket mit Paketdaten.
Die Anzeige aktualisiert sich alle zwei Sekunden ohne weitere HTTP-Abfragen.
Beim Ausblenden trennt die App den WebSocket.

**Mobiles Archiv** unter „Mehr → Archiv“ oder `/mobile/archive` durchsucht
einzelne Empfänge. „Suchen“ ohne Eingabe zeigt die neuesten Empfänge.
Mit einem Suchbegriff lassen sich Text, Node, Hop oder Hash finden. Unter
„Filter“ stehen Pakettyp, Kanal und Zeitraum zur Wahl. Die Schnellwahl umfasst
1, 6, 24 oder 168 Stunden vor Suchbeginn. Eigene Zeitgrenzen gelten in
Ortszeit des Geräts. „Filter löschen“ behält den Suchtext bei.

Jede Seite lädt bis zu 30 Empfänge. „Weitere Empfänge“ verwendet dieselben
Zeitgrenzen und Filter wie die erste Seite. Auch bei gleichem Hash bleiben
Empfänge getrennt. Die Karte nennt die OnAir-Empfangszeit. Antippen öffnet
die Details mit Observer, Signalwerten, Pfadinformationen und JSON-Daten.

**Mobile Mesh Live** (`/mobile/meshlive`) zeigt neue Empfänge auf der Karte.
Durchgezogene Linien führen vom letzten zuordenbaren Sender zum Observer.
Gestrichelte Linien verbinden aufeinanderfolgende Hops im Flood-Pfad.
Die Animation veranschaulicht die Richtung. Sie misst weder die Laufzeit
noch die aktuelle Erreichbarkeit. Antippen einer Strecke öffnet den
zugehörigen Empfang. „Pakete“ zeigt bis zu 30 neue Empfänge, auch solche
ohne darstellbare Strecke. Die Zahl „aktiv“ zählt animierte Strecken.

„Alle“ passt den Ausschnitt an die Nodes an. Unter „Anzeige“ lassen sich
beide Linienarten und der Sparmodus umschalten. Er reduziert Bildrate und
Zeichenauflösung, der Paketstrom bleibt gleich. Bei „Pause“ läuft der
Empfang weiter, die Animation und die Paketliste pausieren. Während ein
Dialog geöffnet ist, pausieren die Animationen. Nach dem Wechsel in den
Hintergrund oder einem Verbindungsabbruch beginnt die Anzeige mit neuen
Empfängen, ohne frühere Ereignisse nachzuspielen.

**Mobile Karte** (`/mobile/map`) lädt beim Öffnen die öffentlichen Standorte.
„Neu laden“ aktualisiert die Daten, „Alle“ zeigt alle gefilterten Positionen.
Zahlen bündeln mehrere Nodes. Antippen öffnet die Auswahl. Die Suche findet
Namen, Public Keys und Präfixe. Repeater ohne freigegebenen Standort bleiben
in der Trefferliste ohne Kartenaktion. Historische Repeater sind zunächst
ausgeblendet. Die Auswahl eines historischen Treffers aktiviert ihre Anzeige.
Die Detailkarte lässt sich am Griff aufziehen oder per Tipp erweitern.

„Standort“ fragt erst nach „Standort einmal anzeigen“ die Browserposition ab.
Die App speichert diese Position nicht und sendet sie nicht an OnAir.
Kartenkacheln kommen direkt von OpenStreetMap. Der Anbieter sieht dadurch
den Kartenausschnitt. „Ausblenden“ entfernt den Standortmarker.

**Mobile Live** (`/mobile/live`) zeigt die zuletzt empfangenen Paketgruppen
zuerst. Jede Karte nennt Uhrzeit, Observer, Hops und SNR des jüngsten Empfangs.
× gibt die Anzahl der Empfänge in der Gruppe an. Antippen öffnet die Details
der letzten bis zu 50 Empfänge einschließlich Paketdaten. Die ersten 40 Gruppen
erscheinen sofort, weitere auf Abruf. Der Live-Puffer umfasst bis zu 500 Gruppen.
Der Typfilter gilt für die jüngste Meldung, die Textsuche durchsucht auch
ältere gepufferte Empfänge der Gruppe.

Beim Scrollen bleibt die Liste stehen. „Neue Empfänge ↑“ springt zum aktuellen
Stand. „Pause“ friert die Anzeige ein, der Empfang läuft weiter. „Fortsetzen“
zeigt den neuesten Stand. Live und Mesh Live beziehen bei geöffneter Ansicht den Paketstrom
über `/ws?stream=delta`. Die Kanäle nutzen weiterhin `/ws?stream=signal`.
Beim Wechsel in den Hintergrund trennt die App die Verbindung.

**Channels** bietet die beim Serverstart aus `channels.json` geladenen Kanäle
einschließlich des Standardkanals **Public** zur Auswahl. Der Verlauf
verwendet die Nachrichtengruppierung von `/mobile`. Neue Nachrichten stehen unten. Beim Lesen älterer Beiträge bleibt
die Position erhalten. **Zum Ende** springt zurück zur neuesten Nachricht.
**Aktualisieren** lädt den aktuellen Kanal neu.

Die Funkanalyse zeigt zur ausgewählten Nachricht die Ausbreitungskarte,
den logischen Pfadverlauf und die Empfangszeiten. Beide Grafiken lassen sich
vergrößern. Ein Klick auf einen Repeater oder seinen Namen wählt den
zugehörigen Empfang in Liste und Karte aus. Bei mehreren Empfängen über
denselben Repeater schalten weitere Klicks in zeitlicher Reihenfolge durch
die Pfade. **Alle Pfade** hebt die Auswahl auf.

Das Diagramm bündelt unbekannte und mehrdeutige Hops jeweils getrennt
nach Präfix, Auflösungsstatus und Hop-Position. „mehrdeutig ×12“ steht für
zwölf Empfänge mit diesem Präfix. Ob sie über denselben Repeater liefen,
bleibt offen. Jeder Empfang lässt sich weiterhin einzeln auswählen.

Mit der Maus über einen mehrdeutigen Hop fahren oder ihn per Tabulatortaste
fokussieren. Der Tooltip zeigt mögliche Repeater aus dem aktuellen
öffentlichen Bestand mit Namen und den ersten sechs Hexzeichen des
öffentlichen Schlüssels. Ignorierte und für das Präfix ausgeblendete
Repeater fehlen in der Liste. Auch ein einzelner sichtbarer Kandidat
belegt keine historische Zuordnung.

Die Funkanalyse bleibt beim Eintreffen neuer Nachrichten auf der Auswahl.
**Neue Empfänge anzeigen** aktualisiert die Analyse der gewählten Nachricht.

Für die Kandidatenliste ergänzt der Desktop die bestehende Abfrage
`GET /api/archive/messages/{id}/propagation` um `topology=true&candidates=true`.
Kanal und Detailcursor bleiben erforderlich. Das zusätzliche Feld
`candidates` ordnet jedem mehrdeutigen Präfix eine Liste von Einträgen
mit `name` und `prefix` zu. Eine leere Liste bedeutet, dass es derzeit
keine öffentlich sichtbaren Treffer gibt. Ohne die Option bleibt die
Antwort für `/mobile` unverändert.

Die Auswahl-API `/api/channels` liefert nur Namen,
keine Schlüssel. Nach Änderungen an `channels.json` den Server neu starten und die
Seite neu laden.

Im Tab **Live** durchsucht **Suche** den lokalen Puffer nach Paket-Hash,
Observer-Name und -ID, Kanal, Nachricht, dekodierter Zusammenfassung,
ADVERT-Name und -Schlüssel, Scope und Hop-Kennungen. Die Auswahllisten
für Pakettyp und Route ergänzen sich mit den beobachteten Werten.
Alle aktiven Filter müssen auf denselben Empfang zutreffen.

**Repeater filtern** sucht gezielt nach Hash oder Namen, auch nach
Teilen davon und unabhängig von Groß-/Kleinschreibung. Gesucht wird im letzten Hop
von Flood-Paketen sowie im Public Key und Namen gültiger direkter Repeater-ADVERTs.
Namen stammen aus der vorhandenen Namensauflösung zum Empfangszeitpunkt;
Zielrouten (DIRECT/TC_DIRECT) zählen nicht als Senderpfad.
Bei gruppierten Paketen erscheinen nur passende gespeicherte Empfänge; Hauptzeile,
RSSI und Reihenfolge der Paketgruppen beziehen sich auf den neuesten Treffer. Der Gesamtzähler
der Empfangsgruppe bleibt erhalten, die Zahl passender Empfänge wird zusätzlich angezeigt.
**Zurücksetzen** zeigt wieder alle Pakete. Der Filter bleibt beim Tabwechsel und
WebSocket-Reconnect erhalten und funktioniert auch in der pausierten Ansicht.
Empfang und Archivierung laufen unabhängig vom Filter weiter.

Über die Uhrzeit lassen sich die Gruppendetails öffnen. Die Zahl bekannter
Observer und der beste SNR beziehen sich auf die angezeigten gespeicherten
Empfänge. „Nur diesen Observer“ übernimmt die Station eines Empfangs als
zusätzlichen Filter. Auf breiten Bildschirmen stehen Empfangspfad und
Rohdaten nebeneinander.

Zeit | Typ | Route | Scope | Inhalt | Last Hop / Pfad | RSSI | SNR | Hops | Hash / Empfänge

**Last Hop / Pfad** zeigt die Hop-Kette mit verfügbaren Namen und Hashes.
Bei DIRECT/TC_DIRECT ist dies der verbleibende Weiterleitungspfad; der erste
Eintrag ist als nächster Hop markiert. Bereits durchlaufene Hops und der letzte
Sender sind daraus nicht bestimmbar, daher steht Last Hop auf `Unbekannt`.
Ein leerer Restpfad bestätigt weder einen ursprünglichen Zero-Hop-Versand noch
den Empfang am Ziel. FLOOD zeigt den aufgezeichneten Empfangspfad.
Die aufgeklappten Details zeigen den jeweiligen Pfad jedes einzelnen Empfangs.
TRACE bleibt separat, da sein Pfadfeld SNR-Messwerte enthält.

Bei mehreren Empfängen zeigt **Hash / Empfänge** für jeden gespeicherten Empfang
Last Hop und Observer. Die zugehörigen Messwerte stehen auf gleicher Höhe in den
Spalten **RSSI** und **SNR**. Die oberste Zeile zeigt die Werte des neuesten Empfangs.
Die Empfangsliste und die aufgeklappten Details sind nach SNR absteigend sortiert.
Bei gleichem SNR steht der neueste Empfang zuerst; fehlende Messwerte stehen am Ende.

**SNR** zeigt in der Liveansicht neben dem dB-Wert eine dreistufige Balkenanzeige,
auch in der Empfangsliste und den aufgeklappten Empfangsdetails: unter −2 dB ein roter Balken,
von −2 bis einschließlich 0 dB zwei orange Balken, über 0 dB drei grüne Balken.
Ohne Messwert erscheinen keine Balken. Die Grenzwerte stehen zentral als
`snrThresholds` in `static/app.js`; eine Einstellungsoberfläche gibt es dafür noch nicht.

**Scope** ist in Live, Archiv, Channels und der Terminal-Ausgabe sichtbar.
Pakete ohne Transport-Codes erscheinen als **Kein Scope**; bei `TC_FLOOD` und
`TC_DIRECT` wird der Regionsname durch Abgleich des Transport-Codes erkannt.
Die bekannten öffentlichen Scopes sind in `onair_scopes.py` hinterlegt:
`de`, `de-ni`, `de-ni-wf`, `bsmesh`, `de-mitte`, `de-nord` und `de-harz`.
Die Schlüsselableitung verwendet das implizite `#` vor dem Namen gemäß MeshCore.
Nach Änderungen den Server neu starten. Nicht erkannte Regionen erscheinen als
**Unbekannt (0x…)** mit dem ersten Transport-Code als 16-Bit-Hexwert (Little Endian).
Mehrere passende Namen werden als **Mehrdeutig** angezeigt. Der Regionsname wird
nicht im Paket übertragen; der berechnete Code ist keine stabile Regions-ID.
Grundlage sind die
[MeshCore-Scope-Berechnung](https://github.com/meshcore-dev/MeshCore/blob/main/src/helpers/TransportKeyStore.cpp)
und das
[MeshCore-Paketformat](https://github.com/meshcore-dev/MeshCore/blob/main/docs/packet_format.md).
In Live zeigt die Hauptzeile den neuesten passenden Empfang, die Details zeigen
den Scope jedes einzelnen Empfangs. In Channels lässt sich unter den Observer-Empfängen
**Scope, Hash und Last Hop** pro Empfang aufklappen. Die Anzeige funktioniert
auch für bestehende Archiveinträge ohne Datenbankmigration.

Bei `GRP_TXT` zeigt Inhalt den Kanal und Nachrichtentext samt Absendernamen.
Bei `ADVERT` zeigt Inhalt den Node-Namen, Typ (Chat, Repeater, Room-Server oder
Sensor) und die Position, sofern enthalten. Die Empfangsdetails enthalten außerdem
Public Key, Advert-Zeitstempel, Flags, optionale Feature-Felder und die Signatur.
Die Ed25519-Signatur wird geprüft und ihr Ergebnis angezeigt. Ungültige oder nicht unterstützte
ADVERT-Payloads werden entsprechend markiert; die Rohdaten bleiben verfügbar.
Lange Texte und Zeilenumbrüche vergrößern die Zeile automatisch.
Der öffentliche Standardkanal wird automatisch entschlüsselt. Eigene Kanäle
in `channels.json` neben den Python-Dateien eintragen, beispielsweise:

```json
{
  "#dein-kanal": null,
  "Mein privater Kanal": "HIER_HEX_ODER_BASE64_SCHLUESSEL_EINTRAGEN"
}
```

`channels.example.json` dient als Vorlage. Nicht benötigte Einträge entfernen
und den Platzhalter durch den tatsächlichen Kanalschlüssel ersetzen (16 oder
32 Byte, als Hex oder Base64). Bei Hashtag-Kanälen reicht der exakte Name mit
`#` und der Wert `null`; daraus wird der Schlüssel abgeleitet.
Nach Änderungen den Server neu starten. `channels.json` wird von Git ignoriert;
Schlüssel werden nicht an den Browser übertragen. Ohne passenden Schlüssel
erscheint „Nicht entschlüsselbar“; Raw- und Payload-Hex bleiben in den Details.
Die Implementierung folgt dem [MeshCore-Payloadformat](https://github.com/meshcore-dev/MeshCore/blob/main/docs/payloads.md)
und der [MeshCore-Verschlüsselung](https://github.com/meshcore-dev/MeshCore/blob/main/src/Utils.cpp).

Auf die Zeit klicken, um die einzelnen Empfänge mit vollständigem Pfad,
Transport-Code, Raw-Hex, Payload-Hex, Header und weiteren Decoder-Feldern zu sehen.
Die Hauptzeile zeigt den neuesten Empfang der Gruppe. Gleiche Observer-Hashes
(ohne Beachtung der Groß-/Kleinschreibung) werden zusammengefasst, auch wenn sich
Route oder Messwerte ändern. Ohne Hash wird jeder Empfang separat angezeigt.
Unter `… Empfänge` steht pro gespeichertem Empfang der letzte Hop untereinander,
mit Namensauflösung über `ALIASES` in `onair_mqtt.py`. Wiederholte Repeater bleiben
als eigene Zeilen erhalten; ein Empfang ohne Hops erscheint als `direct`.
Angezeigt werden die bis zu 50 gespeicherten Empfänge. Der Gruppenzähler zählt
Empfangsbeobachtungen über alle Observer, keine nachgewiesenen Weiterleitungen:
Dasselbe Paket an Observer A und B ergibt zwei Empfänge, auch bei nur einer Aussendung.
Die Webansicht nimmt nur Nachrichten mit `direction: rx` auf.

Maximal 500 zuletzt aktive Gruppen und 50 letzte Empfänge je Gruppe bleiben im RAM.
Der Gruppenzähler zählt auch bereits entfernte Empfangsdetails; nach Verdrängung
der gesamten Gruppe beginnt er bei erneutem Empfang neu. Der Terminal-Zähler
hält separat maximal 5000 Hashes. Die Liveansicht beginnt beim Neustart leer; das Archiv bleibt erhalten.
Die Übergabe von MQTT ist auf 2048 wartende Pakete begrenzt; verworfene Web-Empfänge
werden in der Werkzeugleiste gezählt. Langsame Browser erhalten einen aktuellen
Snapshot. Nach einer WebSocket-Neuverbindung wird die Ansicht ebenfalls synchronisiert.
„Ansicht pausieren“ friert nur die Darstellung ein; der Empfang läuft weiter.

Das aktuelle Frontend fordert über `/ws?stream=delta` Empfangsdeltas an. Ein
`snapshot` enthält alle Gruppen und Rohdaten im Live-Puffer sowie den Status.
Darauf folgen `delta`-Frames mit fortlaufender `seq`, neuen Empfängen und
Rohdaten in Eingangsreihenfolge sowie dem aktuellen Status einschließlich
Noise-Historie. `evictions` ist nur bei Verdrängungen vorhanden und ordnet
Empfangsindizes den an dieser Stelle entfernten Gruppen zu. So beginnt bei
einem späteren Empfang für dieselbe Gruppe der Zähler wieder bei eins.

Bei einer vollen Client-Queue ersetzt ein neuer Snapshot die wartenden Frames.
Seine `seq` ist der Ausgangspunkt für die nächsten Deltas. Bei einer
Sequenzlücke in einem Delta verbindet sich das Frontend erneut und wartet auf
den Snapshot. Bereits geöffnete ältere Seiten erhalten über `/ws` weiterhin
vollständige geänderte Gruppen. Je Frame-Format werden die JSON-Daten einmal
serialisiert und von allen Clients dieses Formats geteilt.

Ein-Byte-Hop-Hashes werden niemals auf Aliase abgebildet. Bekannte Präfixe ab zwei
Byte bleiben wie im vorhandenen Parser aufgelöst. Die Tabellenzeit kommt vom
Observer; die Details enthalten zusätzlich die lokale Empfangszeit mit Zeitzone.
Andere Payload-Typen werden weiterhin als Hex in den Details angezeigt.

## Datenbank und Sicherung

Im geschützten Bereich `/admin` **Datenbank & Sicherung** öffnen. Erst beim
Aufklappen lädt OnAir Schema-Version, logische Datenbankgröße, Paketanzahl,
freien Platz und die letzte erfolgreich erstellte Sicherung seit Dienststart.
Die Paketanzahl stammt aus der zwischengespeicherten Archivstatistik.
Die letzte Sicherung bezeichnet den Stand der Kopie. Sie belegt keinen
erfolgreichen Download.

1. **Sicherung erstellen** wählen. OnAir prüft den Platz und zeigt den
   Fortschritt der Kopie, Integritätsprüfung, Komprimierung und Prüfsumme.
   Der Empfang bleibt aktiv. Bei geschlossenem Abschnitt oder ausgeblendetem
   Tab läuft der Auftrag weiter. Erneutes Öffnen zeigt den aktuellen Stand.
2. Nach der Prüfung den Link `onair-YYYYMMDD-HHMMSSZ.sqlite3.gz` wählen.
   Stand und Ablaufzeit sind UTC. Die Datei ist für 30 Minuten ab Fertigstellung
   in der erstellenden Admin-Sitzung verfügbar. Bei Abmeldung oder Dienstende
   verfällt der Zugriff. Eine neue Sicherung ersetzt den vorherigen Download.
   Pro Dienst ist nur ein Auftrag oder Download zugleich möglich.
3. Datei geschützt ablegen und die angezeigte SHA-256-Prüfsumme mit
   `sha256sum DATEINAME.sqlite3.gz` vergleichen. Zum Prüfen an einem
   separaten Ort mit `gzip -dk DATEINAME.sqlite3.gz` entpacken und
   `sqlite3 -readonly DATEINAME.sqlite3 'PRAGMA integrity_check;'` ausführen.
   Erwartet wird `ok`. Die laufende Datenbank dabei unangetastet lassen.

**Vertraulichkeit.** Die Datei ist unverschlüsselt und enthält das vollständige
Archiv einschließlich intern gespeicherter Standorte, ausgeblendeter Pakete,
Admin-Notizen und gegebenenfalls alter Daten in freien SQLite-Seiten.
Die separate Passkey-Datenbank, Passwort-Verifier, Konfigurationsdateien und
`.env` werden nicht mitgesichert. Es gibt keinen Upload oder Restore in Sprint 17.

**Betrieb.** Die [SQLite Online Backup API](https://sqlite.org/backup.html)
liest einen festen Stand im WAL-Modus. Noch nicht in SQLite gespeicherte
Empfänge und spätere Commits sind darin nicht enthalten. Während der Kopie
kann das WAL wachsen. Die Leseverbindung schließt vor der Prüfung der
eigenständigen Kopie mit `integrity_check`, Schema-Version und letzter Paket-ID.
Die Sicherung benötigt anfangs freien Platz von 202 % der logischen Größe
plus 512 MiB Reserve im Archivverzeichnis. Die laufende Platzprüfung kann
gleichzeitigen externen Speicherverbrauch nicht ausschließen. Für die
Kopierphase gilt ein Zeitlimit von einer Stunde. Besonders große Archive
können CPU und Datenträger auch während der anschließenden Prüfung belasten.

Der temporäre Ordner `.onair-export-*` wird nach der Komprimierung oder
einem regulären Fehler entfernt. Nach einem harten Prozessabbruch auf
verwaiste Kopien prüfen. Die komprimierte Datei liegt in einer privaten
temporären Datei. Start, Ergebnis und Download werden im Dienstlog vermerkt.
Die geschützten Routen nutzen die bestehende Admin-Sitzung. Der Start über
`POST /api/admin/backup` erfordert die vorhandene Origin- und CSRF-Prüfung.
Die Proxy-Grenze für kleine Admin-Anfragen bleibt bestehen.

## SQLite-Archiv und gelernte Namen

Das Widget **Noise Floor · Raw / Step** zeigt je Observer die letzten 500 gültigen
`stats.noise_floor`-Messungen als separaten Step-Plot mit sichtbaren Messpunkten und
eigener Skala. Die Trennung erfolgt anhand der vollständigen `origin_id`, nicht
anhand des Anzeigenamens `origin`. Namen und die ersten drei Bytes der Kennung
stehen am Graphen und neben dem letzten Noise-Floor-Wert in der Kopfzeile; der
Tooltip enthält die vollständige ID und die letzte Empfangszeit. Jede
Statusmeldung bleibt als eigener Messpunkt erhalten, auch bei identischen Werten.
Es gibt keine Glättung, Mittelung oder lineare Interpolation: Die Linie hält den
Wert bis zur nächsten Meldung desselben Observers und springt dort vertikal auf den neuen Wert.
Hover, Berührung oder Tastaturfokus auf einem Punkt zeigen den exakten
ISO-Zeitstempel mit Zeitzone und den ganzzahligen dBm-Wert. Die Zeit ist die lokale
MQTT-Empfangszeit, kein vom Heltec gelieferter Messzeitstempel.

Web- und Terminal-Modus speichern diese Werte dauerhaft in der SQLite-Tabelle
`noise_samples` einschließlich `origin_id`, `origin` und `status_at`; Schema 8 ergänzt die
vorhandene Datenbank automatisch. Historische Werte ohne Observer-ID bleiben in
einer separaten Reihe „Unzugeordnet“. Nach einem Neustart oder Browser-Reconnect
lädt das Widget wieder die letzten 500 Werte **pro Observer**.
Ältere Messungen bleiben in SQLite erhalten. Fehlende, nicht endliche und nicht
ganzzahlige Werte werden ausgelassen, ohne sie zu runden oder durch null zu ersetzen.
Die Ansichtspause gilt auch für den Graphen; der Empfang und die Speicherung laufen
weiter. Observer werden nach 24 Stunden ohne neue Noise-Floor-Statusmeldung im
Graph ausgeblendet (auch ohne weitere MQTT-Meldungen). Dafür zählt
`timestamp` aus der Statusmeldung (`status_at` im Archiv), sofern vorhanden;
offsetlose Zeitstempel werden als UTC interpretiert. Nur bei Live-Meldungen ohne
gültigen Quellzeitstempel dient die lokale Empfangszeit als Ersatz. Alte
MQTT-Retained-Meldungen werden beim Reconnect nicht durch die neue Zustellzeit
wieder aktiv. Retained-Meldungen ohne gültigen Quellzeitstempel werden nicht als
Noise-Floor-Messung übernommen. Historische Einträge behalten ihre ursprünglichen
lokalen Empfangszeiten; sobald eine Statusmeldung mit Quellzeit eintrifft, ist diese
für die Altersprüfung des Observers maßgeblich. Eine neue
Messung blendet sie einschließlich ihrer erhaltenen Historie wieder ein. Die
Archivdaten werden nicht gelöscht. Die Historie bleibt bei kürzeren Verbindungsabbrüchen sichtbar; die Kopfzeile zeigt
den Verbindungsstatus. Es werden keine zusätzlichen Messpunkte erzeugt.

Web- und Terminal-Modus speichern jeden erfolgreich geparsten RX-Empfang inklusive
Wiederholungen, Raw-Paket, decodierter Inhalte, Pfad und Messwerten. Fehlerhafte
Raw-Pakete, die der bisherige Decoder verwirft, werden weiterhin nur protokolliert.
Im Tab **Archiv** zeigt die Archivstatistik gespeicherte Paketempfänge insgesamt
und innerhalb der letzten 24 Stunden sowie die Dateigröße der Datenbank inklusive
vorhandener WAL-, SHM- und Journaldateien. Die Anzeige aktualisiert sich alle
30 Sekunden bei sichtbarem Archiv-Tab. Die Gesamtzahl wird einmal aus dem
Zeitindex ermittelt und danach um neu hinzugekommene Paketzeilen erhöht.
Bei manuellen Änderungen an der Pakettabelle OnAir vorher beenden, damit
beim nächsten Start eine neue Ausgangszählung erfolgt.

Die Datei `onair.sqlite3` wird beim Start neben den Python-Dateien angelegt.
Ein anderer Speicherort lässt sich für eine spätere SSD-Migration einstellen:

```bash
ONAIR_DB_PATH=/pfad/auf/ssd/onair.sqlite3 .venv/bin/python -m uvicorn onair_web:app --host 127.0.0.1 --port 8000
```

Ein eigener Schreibthread bündelt maximal 100 Empfänge oder fünf Sekunden in einer
Transaktion. SQLite verwendet WAL und die voreingestellte FULL-Synchronisierung.
Beim sauberen Beenden wird der Rest geschrieben. Bei Stromausfall können noch
gepufferte Empfänge fehlen. Bei Schreibfehlern wird erneut versucht; maximal
10.000 weitere Empfänge warten im RAM. Überläufe und Schreibfehler werden im
Terminal und in der Live-Werkzeugleiste gemeldet. Ein fehlgeschlagenes abschließendes
Speichern wird als Fehler gemeldet. Liveansicht und Archiv haben getrennte Puffer.

Im Bereich **Archiv** nach Text, Hop, gespeichertem Node-Namen oder Hash suchen.
Typ, Kanal, Observer und lokaler Zeitraum sind optional. Der Observer-Filter
verwendet die vollständige gespeicherte ID. Archiv und Repeater-Tab zeigen
64-stellige Hex-Schlüssel in Großbuchstaben und fassen unterschiedliche
Schreibweisen desselben Schlüssels zusammen. Die Suche und Zeitverteilung
berücksichtigen alle Schreibweisen. Andere IDs bleiben schreibungsabhängig.
Die ursprünglichen Paketdaten bleiben unverändert. Die Trefferliste lädt jeweils 50 einzelne Empfänge. Die Auswahl
öffnet die Details neben der Liste.

- „Suchlink“ erzeugt einen Link zur zuletzt ausgeführten Suche. Die Schnellwahl
  wird dabei in absolute Zeitgrenzen umgerechnet. Der Link enthält auch
  Suchtext und Observer-ID im URL-Fragment. Wer ihn erhält, kann die Kriterien
  lesen. Beim Öffnen fragt der Browser den aktuellen öffentlichen Stand ab.
- „Zeitverteilung“ zählt auf Anforderung alle passenden Empfänge bis zur
  neuesten ID der Trefferliste in 24 gleich langen Zeitabschnitten. Bei
  identischen Zeitgrenzen gibt es einen Abschnitt. Fehlende Grenzen ergeben
  sich aus dem ersten bzw. letzten passenden Empfang. Fokus oder Mauszeiger
  auf einem Balken zeigt Zeitraum und Anzahl. Bei Zeitüberschreitung bitte
  den Zeitraum eingrenzen.
- „Empfangskarte“ öffnet für einen Flood-Empfang die archivierten Standorte
  zum Empfangszeitpunkt. Die gestrichelte Linie verbindet benachbarte Hops,
  die durchgezogene den letzten Hop mit dem Observer. Fehlende Positionen
  und Mehrdeutigkeiten unterbrechen die Linie. TRACE und Restpfade von
  Direktpaketen sind von dieser Darstellung ausgenommen.

Die API `/api/archive` unterstützt `origin_id` für exakte Treffer und
`timeline=true` für die Verteilung mit `start`, `end` (Unix-Sekunden) und
`counts`. Die Verteilung berücksichtigt `before` und ignoriert das Seitenlimit.
`/api/archive/observers` listet die öffentlichen Observer mit ID.
`/api/archive/receptions/{id}/map` liefert die öffentliche Einzelkarte.

Neue Empfänge
sind nach dem nächsten Commit suchbar. Namen und Texte werden in ihrem Zustand zum
Empfang gespeichert; spätere Namensänderungen verändern alte Einträge nicht.
Die Suche durchsucht auch entschlüsselte Kanaltexte, die in der Datenbank im
Klartext liegen. Es gibt zunächst keine automatische Löschung oder Größenbegrenzung.
Für ein einfaches Backup den Monitor sauber stoppen und die Datenbankdatei kopieren;
bei laufendem Betrieb die SQLite-Backup-Funktion verwenden, nicht nur die Hauptdatei.

Gültig signierte ADVERTs speichern Public Key, Namen und erste/letzte Empfangszeit
in `nodes`. Nur neuere Advert-Zeitstempel aktualisieren den Namen. Nach dem Commit
werden Namen für folgende Pakete aufgelöst: manuelle `ALIASES` zuerst, danach ein
passender eindeutiger Public-Key-Präfix aus SQLite. Ein-Byte-Hashes und mehrdeutige
Präfixe bleiben unaufgelöst. Die Signaturprüfung folgt
[MeshCore Mesh.cpp](https://github.com/meshcore-dev/MeshCore/blob/main/src/Mesh.cpp).
Die Datenbank samt WAL/SHM-Dateien wird von Git ignoriert. Bestehende Live-Pakete aus
der Zeit vor der Umstellung werden nicht nachträglich importiert.

Im Bereich **Nodes** nach Namen oder einem Teil des Public Keys suchen, ohne
Beachtung der Groß-/Kleinschreibung. Mit `*` wird der Text vor dem ersten Stern
als Public-Key-Anfang gesucht: `f4*` findet nur Keys, die mit `f4` beginnen.
Ohne `*` bleibt die Suche nach Vorkommen im Namen oder Public Key erhalten.
Eine leere Suche zeigt alle gespeicherten Nodes,
sortiert nach Public Key, mit jeweils 50 Treffern pro Seite. Jeder Node erscheint
einmal mit seinem aktuellen gespeicherten Namen, vollständigem Public Key und
erster/letzter ADVERT-Empfangszeit in lokaler Zeit. Diese Zeiten sind kein Online-Status.
Neue Einträge sind nach dem nächsten Datenbank-Commit suchbar. Die Suche ist auch
über `GET /api/nodes?q=…` verfügbar; `next_after` dient als `after` für die Folgeseite.

## MQTT-RF-Nachbarschaftsberichte (Phase 1)

OnAir erfasst im Terminal- und Webbetrieb das belegte Gessaman-Topic
`meshcore/{IATA}/{DEVICE_PUBLIC_KEY}/neighbors`: genau vier Segmente, drei
ASCII-Buchstaben/Ziffern für IATA und 64 Hexzeichen für den Public Key.
Das Standardabonnement `meshcore/#` schließt diese Meldungen ein. Ein engeres
`ONAIR_MQTT_TOPIC` muss sie ebenfalls abdecken. MeshRank- und individuelle
Topic-Templates werden in dieser Phase nicht automatisch erkannt.

Referenz ist [Gessamans Firmware-Quellstand
`c2c4cb59`](https://github.com/agessaman/MeshCore/tree/c2c4cb59e34c9d305a23bfc5d30f16c6fc3e30b2),
insbesondere `MQTTTopicRouter.h`, `MQTTPayloadBuilder.cpp` und
`examples/simple_repeater/MyMesh.cpp`. `set mqtt.neighbors on` aktiviert dort
die periodische Nachbarerkennung samt Scope-Abfragen; das Standardintervall
beträgt 24 Stunden. OnAir löst selbst keine RF-Abfragen aus.

Schema 15 ergänzt ausschließlich neue Tabellen:

- `rf_neighbor_messages`: vollständiges Original-Topic, lokale UTC-Empfangszeit
  als ISO-8601, unveränderte Payload-Bytes als BLOB sowie MQTT-QoS, Retain,
  DUP und Message-ID (`mid`). Eine interne Empfangskennung verhindert doppelte
  Inserts bei Schreibwiederholungen. Jede erneute MQTT-Zustellung bleibt dagegen
  ein eigener Empfang, auch bei identischem Payload oder Retained-Reconnect.
- `rf_neighbor_reports`: je Empfang ein Snapshot mit Topic-Observer-Public-Key,
  IATA, `origin`, `origin_id`, Original-Zeitstempel und dessen Unix-Zeit in UTC,
  eigenen Scopes/Default-Scope sowie `total_neighbors`, `queried_neighbors`
  und `truncated`. Public Keys werden nur in den strukturierten Daten auf
  Kleinbuchstaben normalisiert. Eine abweichende `origin_id` wird als fehlerhaft
  behandelt, damit keine Observer-Identitäten vermischt werden.
- `rf_neighbor_entries`: Nachbar-Public-Key, SNR in dB, `heard_secs_ago`, daraus
  berechnetes `heard_at`, Scope-String und Antwortstatus je Snapshot und Position.
  Indizes auf Observer/Berichtszeit und Nachbar-Public-Key ermöglichen spätere
  historische Vergleiche. Die bisherige Flood-Pfad-Nachbarschaft bleibt separat.

Fehlende oder explizit null gesetzte optionale Werte bleiben unbekannt (`NULL`).
Insbesondere bedeutet fehlendes `truncated` nicht `false`. Ein gekürzter Bericht
oder ein fehlender Nachbar löscht keine früheren Beobachtungen. Scope-Strings
bleiben unverändert, einschließlich `*`, Reihenfolge und leerem String. Ein leerer
String bei `timeout` oder `send_failed` belegt keine Scope-Abwesenheit. Statuswerte
werden als gemeldete Strings gespeichert, auch bei zukünftigen Erweiterungen.

`heard_secs_ago: null` bedeutet unbekannt; `0` bleibt ein gültiges Alter.
`heard_at` wird ausschließlich aus Berichtszeit minus Alter berechnet. Fehlt
die Berichtszeit, bleibt `heard_at` unbekannt, auch bei einer Live-Zustellung.
Damit verjüngt ein Retained-Reconnect keinen Nachbarn. Zeitstempel mit Offset
werden nach UTC umgerechnet; offsetlose Observer-Zeitstempel gelten wie im
Statuspfad als UTC. SNR und Hörzeit müssen nicht dieselbe RF-Messung beschreiben:
die Firmware kann bei einer Scope-Antwort nur den Hörzeitstempel aktualisieren.

Die Übergabe vor der JSON-Decodierung verwendet eine eigene Warteschlange
(128 wartende Meldungen plus ein aktiver Empfang) und einen eigenen Schreibthread
mit separater SQLite-Verbindung. Der RX-/Status-Writer und dessen Zähler bleiben
unverändert. SQLite serialisiert weiterhin die kurzen Schreibtransaktionen in
derselben WAL-Datenbank. Ungültige Payloads, ungültiges UTF-8, unpassende Feldtypen
oder ungültige Zeitangaben bleiben vollständig als Rohdaten mit `parse_error`
erhalten; es entsteht dann kein strukturierter Snapshot. Unbekannte zusätzliche
JSON-Felder bleiben im Original-Payload erhalten. Queue-Überläufe und Schreibfehler
werden protokolliert; intern stehen `rf_neighbor_saved`, `rf_neighbor_dropped`
und `rf_neighbor_error` bereit. Schreibfehler werden separat erneut versucht,
beim sauberen Beenden werden wartende Empfänge geschrieben und verbleibende
Schreibfehler gemeldet. Noch gepufferte Meldungen können bei Prozessabbruch oder
Stromausfall verloren gehen. Archivierte Berichte werden nicht automatisch gelöscht.

Diese Phase ergänzt keine UI und keine HTTP-Endpunkte. Die neuen Tests in
`tests/test_rf_neighbors.py` verwenden synthetische, am Firmware-Builder
ausgerichtete Payloads und ausschließlich temporäre Testdatenbanken.

## RF-Nachbarn (Sprint 2)

Der neue Tab **RF-Nachbarn** liest die in Phase 1 archivierten, ausgewerteten
Observer-Reports. Observer mit Reports stehen zur Auswahl; Gerätenamen werden
ausschließlich über vollständige Public Keys aus `nodes` und ergänzend
`manual_nodes` zugeordnet. Beim Observer dient der gemeldete `origin` als
Namensersatz. Unbekannte Namen werden ausdrücklich gekennzeichnet.

Der erste Aufruf lädt den neuesten Report des ausgewählten Observers, sortiert
nach **Erhebungszeit** absteigend, bei Gleichstand nach Empfangs-ID. Alte Retained-
Zustellungen verdrängen dadurch keine jüngere Erhebung. Reports ohne Erhebungszeit
folgen am Ende, untereinander nach Empfangs-ID. Erhebung und lokaler MQTT-Empfang
werden getrennt in der Browserzeitzone angezeigt. Die Historienauswahl zeigt
zunächst 20 Reports; **Ältere Reports laden** ergänzt die nächsten 20. Ein Wechsel
des Observers setzt die Historie zurück. **Aktualisieren** lädt die Observerliste
und den neuesten Report erneut. Beim Tabwechsel bleibt eine bereits geladene
Auswahl erhalten. Es gibt weder Polling noch RF-Abfragen aus OnAir; laufende
HTTP-Anfragen werden beim Verlassen des Tabs abgebrochen und verspätete Antworten
verworfen. Andere Live-Ansichten und die globale Live-Pause bleiben unabhängig.

Angezeigt werden erkannte und abgefragte Nachbarn, enthaltene Einträge,
`truncated`, eigene Scopes und Default-Scope sowie je Nachbar voller Public Key,
Name, SNR, Scopes, Scope-Abfragestatus, letzter Hörzeitpunkt und Höralter bei der
Erhebung. Fehlende Werte heißen **Unbekannt**, Nullwerte wie 0 dB und 0 Sekunden
bleiben sichtbar. Ein Timeout bedeutet eine ausgebliebene Scope-Antwort im
Zeitfenster, nicht automatisch eine Funkstörung. Leere Scope-Strings und fehlende
Einträge in gekürzten Reports werden nicht als Scope-Abwesenheit oder
Verschwinden eines Nachbarn interpretiert. Historische Scopes bleiben im Report
gespeichert; die Namensauflösung verwendet die aktuell bekannten Gerätenamen.
Breite Nachbartabellen scrollen auf Mobilgeräten innerhalb der Ansicht.

Die neuen GET-Endpunkte sind:

- `/api/rf-neighbors/observers?limit=500` – Observer mit Reports; maximal 500,
  `more` kennzeichnet weitere Observer.
- `/api/rf-neighbors/reports?observer=<64-Hex-Key>&limit=20&before=<Report-ID>` –
  Historie je Observer mit `next_before`, maximal 100 Reports je Anfrage. Der
  Cursor verwendet Erhebungszeit plus Empfangs-ID, auch bei gleichen oder
  unbekannten Erhebungszeiten. Ein fremder/fehlender Cursor liefert HTTP 404.
- `/api/rf-neighbors/reports/<Report-ID>?observer=<64-Hex-Key>` – Snapshot und
  bis zu 1000 Nachbareinträge. `entries_more` kennzeichnet eine zusätzliche
  Anzeigegrenze unabhängig von Firmware-`truncated`. Ein fehlender Report oder
  eine nicht passende Observer-ID liefert HTTP 404.

Alle neuen Datenbankzugriffe öffnen ausschließlich vorhandene Dateien mit
SQLite `mode=ro`, `query_only=ON`, konsistentem Lesesnapshot und einem
Abfragezeitbudget. Nicht lesbare Datenbanken oder fehlende Tabellen liefern
HTTP 503; die Endpunkte erzeugen und migrieren keine Datenbank. Weder Schema 15
noch MQTT-Empfang und Archivwriter wurden für Sprint 2 verändert.

Offline-Validierung: fünf neue Python-API-/Datenbanktests (u. a. Schreibsperre,
keine Migration, Namensauflösung, Zeitreihenfolge, Cursor und Anzeigegrenzen),
Deno-UI-Tests (u. a. unbekannte Werte, Textsicherheit, Historie, versteckte Tabs,
verspätete Antworten und Fehlerzustände) sowie Chromium mit simuliertem HTTP und
WebSocket bei 1440×900, 390×844 und 844×390 in beiden Themes. Die Prüfungen verwenden
temporäre Datenbanken bzw. synthetische Daten, keine produktiven Dienste.

Ergebnis vom 05.11.2026: **170 Python-Tests und alle 18 Deno-UI-Skripte bestanden**,
ebenso der neue RF-Browsertest und die bestehende TRACE-Kartenregression.
Live-/Discovery-Wechsel wurden im RF-Browsertest mitgeprüft. Aus bestehenden
Python-Tests erscheinen weiterhin SQLite-`ResourceWarning`s. Chromium und die
ASGI-/Thread-Regression liefen wegen Sandbox-Beschränkungen außerhalb der
Sandbox, weiterhin vollständig offline. Ein zusätzlicher ausschließlich
lesender Abgleich der neuen Abfragen mit dem produktiven Archiv lieferte
WF-Ost (`747400`, ein Nachbareintrag) und WF-Rodeland (`777300`, vier Einträge).
Keine produktiven Dienste wurden neu gestartet und keine Migration ausgeführt.

## Aufbau und Prüfung

### Öffentlicher Betrieb: lesende Schnittstellen

Die öffentlichen HTTP-Routen lesen Archivdaten bzw. liefern statische Dateien
und Kanalnamen. Die standardmäßig deaktivierte Repeater-Verwaltung unterstützt
Passkeys über HTTPS sowie den bisherigen Passwortzugang in begrenzten
Client-Netzen. Ihre Änderungen betreffen die Verwaltungsregeln in SQLite.
OnAir bleibt ein passiver MQTT-Subscriber. [Passkey-Betrieb](docs/admin-passkeys.md),
[Passwortzugang über WireGuard](docs/repeater-admin.md#sprint-3--administrationszugang-und-bedienung)

`/ws` ist auf Anwendungsebene ein reiner Server-Datenstream. Eine eingehende
Text- oder Binärnachricht, auch eine leere, beendet die betreffende Verbindung
mit Code `1008` und Grund `Server-only stream`. Client-Inhalte werden weder
interpretiert noch weitergeleitet oder gespeichert. Der Empfangspfad bleibt
für das Erkennen von Verbindungsabbrüchen und das Abweisen solcher Nachrichten
erhalten; WebSocket ist auf Transportebene weiterhin bidirektional.

nginx `limit_except GET { deny all; }` begrenzt HTTP-Methoden (GET schließt dabei
HEAD ein), aber keine WebSocket-Nachrichten nach dem Upgrade. Die Abweisung
erfolgt deshalb zusätzlich im Backend. Siehe die nginx-Dokumentation zu
[limit_except](https://nginx.org/en/docs/http/ngx_http_core_module.html#limit_except)
und [WebSocket-Proxying](https://nginx.org/en/docs/http/websocket.html).

Die Tests prüfen Client-Daten einschließlich leerer Text-/Binärnachrichten,
Close-Code, Listener-Cleanup, ausbleibende MQTT-Aufrufe und Archiv-Einträge sowie
die Ablehnung schreibender HTTP-Methoden. Snapshot und Live-Updates werden
ebenfalls geprüft. Dies ist eine Prüfung des Anwendungscodes; nginx-,
WireGuard-, Firewall- und Broker-ACL-Konfiguration sind damit nicht verifiziert.

- `onair_mqtt.py`: unveränderter Raw-Decoder, `Packet`-Dataclass, Terminal und MQTT.
- `onair_channels.py`: lokale Kanalkonfiguration und GRP_TXT-Entschlüsselung.
- `onair_advert.py`: ADVERT-Decoder mit Signaturprüfung.
- `onair_payload.py`: sichtbare Peer-Header, ACK-/Multipart-ACK-Details, TRACE und CONTROL-Discovery.
- `onair_archive.py`: SQLite-Speicherung, Namensauflösung und Archivsuche.
- `onair_web.py`: FastAPI-Lebenszyklus, begrenzter Gruppenspeicher, WebSocket.
- `static/`: lokale Webseite ohne CDN oder Build-Schritt.
- `tests/test_onair.py`: Decoder, Aliasgrenzen, Wiederholungen, ungültige Eingaben,
  Speichergrenzen sowie HTTP/WebSocket mit simuliertem MQTT-Client.

```bash
.venv/bin/python -m unittest discover -s tests -v
```

PATH, REQ, RESPONSE, TEXT_MSG und ANON_REQ zeigen in der Live-Ansicht, im
aufgeklappten Paket und im Archiv die sichtbaren Ziel-/Absender-Hashes (bei
ANON_REQ den Absender-Public-Key), den ungeprüften MAC und den Chiffretext.
Die 1-Byte-Hashes identifizieren Nodes nicht eindeutig. PATH ist eine
Pfad-Rückgabe: Der zurückgemeldete Pfad und mögliche eingebettete ACKs sind
verschlüsselt, ebenso Request-Typ und REQ-Inhalt. Dafür wäre der gemeinsame
Schlüssel der beteiligten Nodes nötig; `channels.json` entschlüsselt diese
Peer-Pakete nicht. Der sichtbare Routing-Pfad bleibt separat dargestellt.
ACKs zeigen den Bestätigungs-Hash in Wire-Reihenfolge und als Little-Endian-Wert;
Multipart-ACKs zusätzlich die Anzahl weiterer Pakete. Alte Archivpakete werden
beim Lesen ergänzt, ohne die gespeicherten Daten umzuschreiben.
Protokollgrundlage: [MeshCore Mesh.cpp](https://github.com/meshcore-dev/MeshCore/blob/main/src/Mesh.cpp).

CONTROL zeigt Node-Suchanfragen (`DISCOVER_REQ`) mit Typfilter, gewünschter
Public-Key-Länge, Discovery-Tag und optionaler Zeitbegrenzung. Suchantworten
(`DISCOVER_RESP`) zeigen Node-Typ, Public Key oder 8-Byte-Präfix sowie den SNR
der Suchanfrage beim antwortenden Node. Diese Discovery-Daten sind unverschlüsselt;
ein Channel-Schlüssel ist nicht erforderlich. Die Details erscheinen auch in
Rohdaten, Terminal und bestehenden Archivpaketen. Unbekannte CONTROL-Untertypen
bleiben als Hexdaten sichtbar; unvollständige Inhalte werden gekennzeichnet.
Format: [MeshCore Control data](https://github.com/meshcore-dev/MeshCore/blob/main/docs/payloads.md#control-data).

TRACE zeigt Tag, ungeprüften Auth-Code, Flags und die angefragte Route mit
1-, 2-, 4- oder 8-Byte-Hashes. Der äußere Paketpfad enthält hier SNR-Werte
(vorzeichenbehaftete Viertel-dB), keine Node-Hashes. Die Details ordnen jedem
Routen-Hop seinen bereits gesammelten SNR zu; noch ausstehende Messungen bleiben
kenntlich. Der letzte Sender wird nicht aus diesen Messwerten abgeleitet.
Die unverschlüsselten Details erscheinen in Liveansicht, Terminal, Rohdaten und
auch beim Lesen alter Archivpakete. Ein Channel-Schlüssel ist nicht nötig.
Unvollständige Inhalte und nicht unterstützte Flags werden gekennzeichnet.
Format: [MeshCore TRACE-Implementierung](https://github.com/meshcore-dev/MeshCore/blob/main/src/Mesh.cpp).

Der Tab **TRACE** vereint **Messgruppen & Karte** sowie **Chronik & SNR-Verlauf**.
Die Kartenansicht bietet Filter über die gesamte Breite, eine kompakte Gruppenliste
und eine eigene historische Karte mit Empfangsdetails. Auf schmalen Bildschirmen
stehen Liste und Karte untereinander. Auswahl und Kartenausschnitt bleiben beim
Ansichts- und Tabwechsel erhalten; die normale Map hat einen eigenen Ausschnitt.
Erst „Suchen“ lädt Kartenmessgruppen; Kartenbewegungen und Tabwechsel starten
keine Archivsuche.

Die Chronik wertet archivierte TRACE-Empfänge für eine Stunde, 24 Stunden
oder sieben Tage aus und aktualisiert sich bei sichtbarer Chronik alle zehn Sekunden. Sie
gruppiert gleiche Tags, Auth-Codes, Routen und Scopes in festen 60-Sekunden-Fenstern.
Sie zeigt bekannte Node-Namen (mehrdeutige Präfixe bleiben markiert), beteiligte
Observer, gemessene Hops sowie SNR-Minimum und -Maximum je Hop. Der niedrigste
beobachtete SNR wird mit seiner Hop-Position hervorgehoben. Diese passive
Zuordnung ist kein eindeutiger Nachweis einer zusammengehörigen Messung.

Für jede Route gibt es einen **SNR-Verlauf über mehrere Messgruppen**. Jeder
Punkt zeigt das Minimum eines Hops innerhalb einer Gruppe; per Maus, Klick oder
Tastaturfokus erscheinen Zeitpunkt und Wertebereich. Wiederholte Empfänge
derselben Gruppe erzeugen keine zusätzlichen Messpunkte. Fehlende Messwerte
unterbrechen die Linien und belegen keinen Routenausfall. Auch vollständig
gesammelte Hop-Werte bestätigen keinen Empfang am endgültigen Ziel.

`GET /api/traces?hours=24&limit=100` liest höchstens 5000 TRACE-Empfänge,
liefert höchstens 100 Chronikgruppen und 100 Routenverläufe mit jeweils den
neuesten 200 Messgruppen. Die Oberfläche zeigt erreichte Grenzen an.
Die Auswertung unterstützt alte Archivpakete ohne Datenmigration.

**TRACE → Messgruppen & Karte** zeigt Messgruppen als Haupteinträge. Ein Klick öffnet das Ergebnis
oberhalb der Einzelpakete und wählt den Empfang mit größter tatsächlicher
SNR-Abdeckung für die Karte. Bei Gleichstand gewinnt der neueste Empfang,
danach die höchste ID. Gruppenminima sind ausdrücklich aggregiert; Kartenwerte
stammen immer aus einzelnen Empfängen. Die Empfangstabelle erhält den Vergleich
zweier Beobachtungen in Blau/Orange. Filter- und Seitenwechsel behalten die Auswahl.

Der optionale API-Modus `grouped=true` verwendet dieselbe Gruppierung und höchstens
5000 Empfänge pro Zeitraum, mit 50 Messgruppen pro Seite. Zwei Abfrage-Snapshots
werden jeweils bis zu 120 Sekunden gespeichert. Einzelpakete werden lokal in
Tabellenseiten mit 50 Einträgen angezeigt. Ohne den Parameter bleibt die bestehende
Einzelempfangs-API kompatibel. Details, Tests und Grenzen:
[TRACE-Ansicht 2.0](docs/trace-ui-v2.md).

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_trace.py'
deno run --allow-read=static/trace.js tests/test_trace_ui.js
```

Der Tab **Rohdaten** zeigt die RX-Pakete mit derselben Formatierung wie im
Terminal, einschließlich einzelner Wiederholungen. Die letzten 500 Empfänge
bleiben im Arbeitsspeicher und werden beim Öffnen oder Wiederverbinden geladen.
Neue Pakete erscheinen unten. „Automatisch mitlaufen“ steuert das Scrollen;
„Ansicht pausieren“ hält auch diese Anzeige an.

Der Tab **Repeater** zeigt direkt empfangene Sender mit horizontalem RSSI-Balken,
Minimum/Maximum, letzter lokaler Empfangszeit und Gesamtzahl der Empfänge.
Angezeigt werden nur Repeater, die in den letzten acht Stunden empfangen wurden.
Nach acht Stunden ohne Empfang verschwinden sie bei der nächsten Aktualisierung;
bei erneutem Empfang erscheinen sie wieder. Gesamtzähler, Min/Max und gespeicherte
Verläufe beziehen sich weiterhin auf das gesamte Archiv.
Gezählt werden letzte Hops von RX-Flood-Paketen (auch TC_FLOOD) und gültig
signierte Repeater-ADVERTs ohne Hop. Zielrouten (DIRECT/TC_DIRECT) werden nicht
als Senderpfad ausgewertet. Wiederholungen zählen als einzelne Empfänge;
fehlende RSSI-Werte zählen mit, verändern aber Min/Max nicht.

Die Statistik liegt dauerhaft in SQLite; vorhandene Archivdaten werden beim
ersten Start nach dem Update einmalig übernommen. `/api/repeaters` liefert die
Übersicht, der sichtbare Tab lädt sie alle fünf Sekunden nach (zuzüglich der
Archiv-Schreibverzögerung). „Ansicht pausieren“ pausiert auch diese Anzeige.
Die Balkenskala reicht von −140 bis −20 dBm, Werte außerhalb werden nur grafisch
begrenzt. Die Zahlen bleiben unverändert. Im Repeater-Tab werden passende
1-, 2- und 3-Byte-Hop-Präfixe anhand längerer empfangener Kennungen und
gespeicherter Nodes zusammengefasst, wenn die Zuordnung unter den bekannten
Kennungen eindeutig ist. Dafür ist kein ADVERT erforderlich. Zähler und Min/Max
werden kombiniert, RSSI und Empfangszeit stammen vom neuesten Empfang.
Mehrdeutige Hashes bleiben separat. Die einzelnen Hash-Statistiken bleiben in
SQLite erhalten, sodass später erkannte Kollisionen wieder getrennt angezeigt
werden können. Die Aliasauflösung in der Paketansicht bleibt unverändert.

Eine Auswahlleiste über den Repeater-Zeilen zeigt „Alle“ und die einzelnen Repeater.
Ein Klick auf einen Repeater wechselt von „Alle“ zur Einzelauswahl; weitere
Repeater lassen sich hinzufügen und abwählen. „Alle“ beschränkt sich auf Repeater
mit mindestens einem Empfang in den letzten acht Stunden. Unter „Archivierter
Repeater“ lässt sich eine ältere Kennung mit RSSI-Messwerten einzeln anzeigen.
Ihr Verlauf startet mit „Gesamtes Archiv“. Die Auswahl bleibt bei automatischen
Aktualisierungen und Tabwechseln erhalten. Verläufe werden beim Annähern an den
sichtbaren Bereich geladen. Die letzten zwei geladenen Zeiträume pro Repeater
lassen sich wiederverwenden, bis sich die Empfangsstatistik ändert oder die
älteste dargestellte Messung aus dem Zeitfenster fällt.

Die Suche in der 8-Stunden-Übersicht berücksichtigt Namen, Kennungen,
empfangene Hop-Hashes sowie Observer-Namen und -IDs. Der Empfangsfilter
unterscheidet Public Keys und kurze Hop-Kennungen. „Mehrere Observer“
verlangt mindestens zwei verschiedene bekannte Observer-IDs. „Alle“ zeigt
alle aktuellen Treffer. Eine neue Suche oder Filteränderung hebt die
Mehrfachauswahl auf. Archivierte Repeater bleiben separat auswählbar.

„Auf Karte anzeigen“ öffnet die Kartensuche für den ganzen Schlüssel.
„Präfix untersuchen“ übergibt eine kurze Kennung an den Prefix-Explorer.
Ein Empfang belegt keine aktuelle Erreichbarkeit in Gegenrichtung.

Bei vollständigem Public Key gibt es unter dem RSSI-Verlauf zwei aufklappbare
Bereiche. Sie laden bei jedem Öffnen einen Archivstand unabhängig vom
RSSI-Zeitraum. Die automatische Aktualisierung löst keine Zusatzabfragen aus.

- **RF-Nachbarn** zeigt bis zu 20 zuletzt archivierte Einträge, in denen
  Observer genau diesen Schlüssel als Nachbarn melden. Mehrere Meldungen
  desselben Observers sind möglich. „Zuletzt gehört“, Erhebung und MQTT-Empfang
  sind separate Zeiten. Eine Retained-Zustellung ist keine neue Erhebung.
- **TRACE** zeigt bis zu 50 kürzlich gemessene kartierbare Strecken der
  letzten sieben Tage. Letzter SNR, Median und Stichprobengröße gelten je
  Richtung über alle SF am empfangenden Hop. Eine fehlende Gegenrichtung
  belegt keinen Ausfall. Unaufgelöste Hops und fehlende Positionen können
  die Anzeige einschränken.

Die lesenden Endpunkte `/api/repeaters/{key}/rf-neighbors` und
`/api/repeaters/{key}/trace` verlangen 64 Hex-Zeichen und verwenden
dieselben Sichtbarkeitsregeln wie die jeweiligen Fachansichten.

Repeater-Zeilen zeigen links Name, Kennung und darunter je Observer den zuletzt empfangenen RSSI
mit Observer-Name, Empfangszeit und eigenen Min/Max-Markern sowie Empfangsstatistik.
Observer werden anhand ihrer vollständigen ID getrennt; Empfänge ohne ID bleiben
unzugeordnet. Links erscheinen nur Observer, die diesen Repeater in den letzten
8 Stunden empfangen haben. Ältere Messwerte bleiben im Verlauf erhalten.
Die Statistiken je Observer werden einmalig aus dem Archiv aufgebaut (Schema 14). Rechts steht dauerhaft der RSSI-Verlauf aus dem
Archiv (auf schmalen Bildschirmen darunter): letzte Stunde, drei Stunden, 24 Stunden
(Standard für aktuelle Repeater), sieben Tage, gesamtes Archiv oder „Von–bis“.
„Von–bis“ verwendet die lokale Empfangszeit, einschließlich „Von“ und ausschließlich „Bis“.
Jeder Observer erhält eine eigene Kurve mit Legende im gemeinsamen Diagramm;
Messwerte verschiedener Observer werden nicht miteinander verbunden.
Die Zuordnung erfolgt über die vollständige Observer-ID. Ältere Empfänge ohne ID
erscheinen separat als „Unzugeordnet“.
Über „Observer“ lässt sich je Repeater eine Kurve aus dem gewählten Zeitraum
einblenden. „Alle Observer“ zeigt wieder sämtliche Kurven.
Der Verlauf berücksichtigt alle Messwerte im gewählten Zeitraum. Bei mehr als
500 Messwerten wird der gesamte Zeitraum in 125 Zeitabschnitte aufgeteilt;
je Observer und Abschnitt bleiben der erste, letzte, niedrigste und höchste
Messwert erhalten (höchstens 500 Punkte je Observer). Die Anzeige nennt die
Anzahl dargestellter Punkte und zugrunde liegender Messwerte und kennzeichnet
die Verdichtung. Fehlende RSSI-Werte werden ausgelassen. Punkte zeigen echte Empfänge, die Verbindungslinien dienen
der Orientierung. Maus, Touch oder Tastatur zeigen Observer, Empfangszeit und RSSI.
Die Verläufe werden automatisch aktualisiert und berücksichtigen dieselbe
Zuordnung der Hop-Kennungen wie die Übersicht. Gleiche Paket-Hashes fassen
einzelne Empfänge in diesem Verlauf nicht zusammen. `/api/repeater-history` ist
der zugehörige Lese-Endpunkt. Mit `compact=true` liefert er `points` als
`[received, rssi, observer_index]` und `observers` als Liste von
`[origin_id, origin]`. `valid_for` gibt die Sekunden bis zum zeitbedingten
Ablauf an und ist für leere Zeiträume, das gesamte Archiv und feste Zeiträume
`null`. Für feste Zeiträume akzeptiert die API `start` (einschließlich) und
`end` (ausschließlich) in Unix-Sekunden. `/api/repeaters?include_archived=true`
ergänzt die aktuelle Liste um `archived`.
Beim ersten Start wird automatisch eine indizierte Hop-Zuordnung
in der Pakettabelle ergänzt und aus vorhandenen Archivdaten befüllt (Schema 4).

**Kartenlinks und Repeater-Empfänge.** Nach der Auswahl eines Repeaters
zeigt die Seitenleiste den Namen und den vollständigen Public Key.
„Kartenlink kopieren“ erzeugt einen Link der Form `/map#repeater=<Public Key>`.
Bei fehlendem Zugriff auf die Zwischenablage erscheint ein markiertes Textfeld
zum manuellen Kopieren. Der Link enthält nur die 64-stellige HEX-Kennung.
Beim Öffnen gelten die aktuellen Positions- und Sichtbarkeitsregeln.
Historische Standorte bleiben standardmäßig ausgeblendet. Ein Präfix im
Link reicht für die automatische Auswahl nicht aus.

„Repeater-Empfänge“ öffnet die aktuellen oder archivierten direkten Empfänge
zum exakten Schlüssel. Ein Treffer als Observer oder im Namen genügt dafür
nicht. „Auf Karte anzeigen“ führt zurück zur Karte. Im Live-View und im Archiv
öffnet „Repeater auf Karte“ die gleiche Auswahl für gültig signierte
Repeater-ADVERTs. Die Empfangskarte im Archiv zeigt weiterhin den einzelnen
historischen Empfang. In der TRACE-Streckenauswahl führen die beiden Links
unter „Aktuelle Karte“ zu den heutigen Karteneinträgen der Endpunkte.
Sie belegen keinen Standort zum Messzeitpunkt. Die Links aus Live, Archiv
und TRACE lassen sich auch über das Kontextmenü in einem neuen Tab öffnen.

Der Tab **Map** startet mit dem Linkmodus **Ausgewählter Repeater** und ohne
normale Linkstrecken. Die dauerhaft erreichbare Auswahl oberhalb der Karte bietet
**Keine Links**, **Ausgewählter Repeater** und **Alle Links (Expertenmodus)**.
Ein Klick auf einen Repeater hebt ihn hervor und zeigt im Standardmodus seine
direkten Nachbarverbindungen in beiden Richtungen. Im selektiven Modus bleiben nur
der ausgewählte Repeater und seine eindeutig zugeordneten direkten Nachbarn sichtbar.
Der ausgewählte Repeater bleibt bei jeder Zoomstufe als Icon mit Name sichtbar.
Direkte Nachbarn erscheinen bis Zoom 11 als kleine klickbare Punkte, bei 12–13 als
Icons ohne Namen und ab Zoom 14 als Icons mit Namen. Klick/Popup und Hover-Namen bleiben erreichbar. Ohne Auswahl sowie in
**Keine Links** und **Alle Links** erscheinen sämtliche normalerweise sichtbaren Nodes,
unter Zoom 12 ebenfalls als Punkte. Die Auswahl bleibt bei Verschieben, Zoom und automatischen Aktualisierungen
erhalten. **Auswahl aufheben** oder ein Klick auf die freie Karte entfernt sie;
im Standardmodus verschwinden dadurch die Linien. Im Expertenmodus bleiben alle
Links sichtbar. Ein neuer Seitenaufruf stellt den Standardmodus wieder her.

Nachbartabelle und Kartenlinks ignorieren Verbindungen mit bekannter Entfernung
über **500 km**. Genau 500 km bleiben zulässig; Verbindungen ohne eindeutig
bestimmbare Entfernung bleiben in der Tabelle als unbekannt erhalten.
Die Rohdaten werden nicht gelöscht.
Bei ausgewähltem Repeater öffnet **DX-Analyse** im DX-Tab die Liste seiner
direkten Nachbarverbindungen. Eine Gegenstation auswählen, um genau dieses Paar
zu untersuchen. Im Popup einer Kartenverbindung startet **DX-Analyse** direkt
die Auswertung der beiden Endpunkte. Ohne Auswahl ist der Kartenbutton deaktiviert.

Die Repeater-Suche oberhalb der Karte findet Namen, Public-Key-Präfixe und vollständige
Public Keys. Mehrdeutige Präfixe zeigen sämtliche bekannten Repeater-Kandidaten mit
vollständigen Schlüsseln; eine automatische Zuordnung findet nicht statt. Die Auswahl
eines verfügbaren Treffers zentriert die Karte, öffnet die vorhandenen Gerätedetails
und zeigt dessen Links. Kandidaten ohne Kartenposition oder ohne Empfang seit mindestens
vier Wochen werden mit dem Grund angezeigt, bleiben aber entsprechend den bisherigen
Kartenregeln nicht auswählbar. Weitere Treffer sind ohne neue Serverabfrage erreichbar.

**Repeater / Nodes** blendet normale Links aus; **Pfade** aktiviert bei Bedarf den
selektiven Linkmodus. Die historische Karte im Reiter **TRACE**, der Vergleich
zweier TRACE-Empfänge und deren SNR-Beschriftungen sind vom normalen Linkmodus unabhängig. Einzelheiten und
Prüfergebnisse: [Kartenübersicht – Etappe 1](docs/map-selection-stage1.md) und
[Marker und Beschriftungen – Etappe 1.1](docs/map-selection-stage1.1.md) sowie
[Punktdarstellung – Etappe 1.2](docs/map-selection-stage1.2.md).

Die Karte zeichnet die Verbindungen als
Linien mit Richtungspfeilen. Blau bedeutet beide Richtungen beobachtet, Orange
nur eine Richtung beobachtet. Bei sehr kurzen Linien entfallen die Pfeile aus
Platzgründen; die Zähler bleiben per Klick oder Touch verfügbar. Die Linienstärke
wächst mit der Anzahl der archivierten Empfänge. Die
Nachbartabelle im eigenen Tab **Nachbarn** rechts neben **Map** lässt sich nach Name oder Hash durchsuchen und zeigt
auch unaufgelöste Verbindungen, jeweils 100 pro Seite.
Die Spalte **Entfernung (Luftlinie)** sowie die Kartenverbindungen zeigen die
Entfernung in Kilometern aus den zuletzt gespeicherten GPS-Positionen beider
eindeutig zugeordneten Repeater. Fehlende oder ungültige Positionen (einschließlich
0°/0°) erscheinen als **—** und stehen beim Sortieren immer hinten.
Alle Spalten lassen sich per Klick auf die Überschrift sortieren; ein weiterer
Klick kehrt die Reihenfolge um. Die Sortierung gilt über alle gefilterten Seiten
hinweg und bleibt bei automatischen Aktualisierungen erhalten. Standardmäßig
stehen die Verbindungen mit den meisten Empfängen oben.
Die Spalten **A → B** und **B → A** zählen beide Weiterleitungsrichtungen separat;
ein Filter zeigt nur in einer Richtung beobachtete Verbindungen. A → B bedeutet:
erst von A, dann von B weitergeleitet. Einseitige Beobachtung ist kein Beweis für
eine Funk-Einbahnstraße; Verkehr, Routing und Observer-Standorte beeinflussen sie.
Nachbarschaftsdaten werden für den sichtbaren Nachbar-Tab alle 30 Sekunden abgerufen.
Die Karte lädt sie erst, wenn normale Links benötigt werden, und prüft sie dann
im gleichen Takt; Suche, Zoom und Verschieben lösen keine zusätzlichen Linkabfragen aus.
Der Server hält einen gemeinsamen Snapshot für 30 Sekunden im Speicher;
gleichzeitige Anfragen lösen keine mehrfachen Berechnungen aus. Suche, Richtungsfilter,
Sortierung und Seitenauswahl der Tabelle laufen auf dem Server; pro Abruf kommen
höchstens 100 Zeilen zurück. Die Karte lädt separat nur Verbindungen mit zwei
bekannten Positionen und überträgt jeden beteiligten Node einmal. Ein lokaler
Nachbarindex beschränkt im Standardmodus die erzeugten Linien und Pfeile auf
den ausgewählten Repeater. Die gesamte kompakte Linkliste bleibt nach dem ersten
Abruf für Auswahlwechsel im Browser verfügbar.
Beide Endpunkte verwenden ETags: Bei unveränderten Daten antworten sie auf
`If-None-Match` mit HTTP 304 ohne Antwortinhalt. Pro Snapshot werden höchstens
64 Antwortvarianten gespeichert. Nachbarpaare und Richtungszähler werden beim
Archivieren pro Schreibbatch zusammengefasst und dauerhaft gespeichert. Die
Snapshot-Berechnung liest nur diese Paare statt sämtliche historischen Pfade
erneut zu dekodieren. Schleifen zählen weiterhin höchstens einmal pro Empfang
und Richtung. Die Auflösung der Roh-Hashes erfolgt beim Snapshot, sodass neue
Nodes, Hash-Kollisionen und Positionsänderungen weiterhin berücksichtigt werden.
Beim ersten Start nach dem Update wird die Paartabelle einmalig aus den vorhandenen
Pfaden aufgebaut (Schema 11); dieser Start kann daher länger dauern. Weitere
Starts verwenden die gespeicherten Zähler. Die Hash-Auflösung
verwendet einen Präfixindex statt paarweiser Vergleiche aller Kennungen. Die
übrige Karten- und Liveaktualisierung behält ihren bisherigen Takt.

Die Auswertung verwendet ausschließlich benachbarte Hops empfangener Flood- und
TC-Flood-Pfade. A–B und B–A zählen als dieselbe Verbindung, höchstens einmal pro
Empfang, auch bei Schleifen. Wiederholungen und Empfänge mehrerer Observer zählen
erneut. Zusätzlich zählt jede Richtung höchstens einmal pro Empfang. Enthält ein
Pfad beide Richtungen, steigen beide Richtungszähler, der Gesamtzähler aber nur
einmal. Die Richtungssumme kann deshalb größer als die Gesamtzahl sein.
Direct-Pfade, TX-Pakete und Selbstverbindungen werden nicht gezählt.
Sender und Observer werden nicht künstlich an den Pfad angehängt. Die Statistik
umfasst das gesamte Archiv und belegt weder aktuelle Erreichbarkeit noch Funkqualität.
Kurze Hashes werden nur bei eindeutiger Zuordnung mit längeren Kennungen bzw.
bekannten Nodes zusammengeführt. Mehrdeutige Hashes bleiben separat; bekannte
Nicht-Repeater werden ausgeschlossen. Kartenlinien benötigen zwei eindeutig
zugeordnete Repeater mit sichtbaren Positionen.

`GET /api/repeater-neighbors/table` liefert `items`, `page`, `total` (gefiltert),
`total_all` und `one_way_total`. Parameter: `q` (maximal 200 Zeichen), `one_way`,
`sort` (`source`, `target`, `forward_count`, `reverse_count`, `direction`, `count`,
`last_seen`, `distance_km`), `descending`, `page` (ab 0), `limit` (1–100).
`GET /api/repeater-neighbors/map` liefert `nodes` als `[id,name]` und `links` als
`[source_index,target_index,count,forward_count,reverse_count,last_seen,distance_km]`
sowie `total` einschließlich nicht auf der Karte zuordenbarer Verbindungen.

Der bisherige Endpunkt bleibt kompatibel: `GET /api/repeater-neighbors` liefert die Verbindungen mit `source`, `target`,
`count`, `forward_count` (source → target), `reverse_count` (target → source),
`first_seen`, `last_seen` und `distance_km` (Luftlinie in Kilometern, sonst `null`). Die Richtungen werden auch aus bereits gespeicherten
Pfaden ausgewertet; dafür ist keine weitere Migration nötig. Schema 9 baut beim nächsten Start einmalig
die Tabelle `repeater_paths` aus dem vorhandenen Archiv auf und aktualisiert sie
danach mit jedem archivierten Empfang. Rohe Pfade bleiben erhalten, damit später
bekannt gewordene Hash-Kollisionen bei der Zuordnung berücksichtigt werden.

### Routenplaner

Der Tab **Routen** sucht Start und Ziel nach Name, Hash oder Public Key. Bei mehreren
Treffern einen eindeutigen Eintrag aus den Vorschlägen auswählen. **Tauschen** kehrt
Start und Ziel um. Die Suche liefert bis zu fünf unterschiedliche, schleifenfreie
Routen, aufsteigend nach Anzahl der Funkstrecken; gleich kurze Alternativen sind
entsprechend markiert. Eine direkte Nachbarverbindung zählt als eine Funkstrecke.
Standardmäßig sind höchstens 32 Funkstrecken erlaubt (einstellbar von 1 bis 64).

Grundlage sind die Repeater-Nachbarn aus dem gesamten Archiv, auch ohne Position.
Einseitig bekannte Verbindungen sind standardmäßig in beiden Richtungen nutzbar.
Jede Strecke zeigt die beobachteten Richtungen, deren Empfangszähler und den letzten
Beobachtungszeitpunkt. Eine nur in Gegenrichtung beobachtete Strecke wird ausdrücklich
markiert. **Nur in Reiserichtung beobachtet** schließt solche Strecken aus.
Die Kilometerangabe summiert die Luftlinien zwischen den Nodes, sofern alle
Positionen bekannt sind; optimiert wird nach Funkstrecken, nicht nach Entfernung.

Mehrdeutige Hashes werden samt ihren Verbindungen ausgeschlossen. Eindeutige, noch
nicht einem bekannten Node zugeordnete Hashes bleiben mit Kennzeichnung nutzbar.
Nodes ohne Nachbarverbindungen und bekannte Nicht-Repeater stehen nicht zur Auswahl.
Die Routen kombinieren einzelne Beobachtungen: Sie müssen nicht als Ganzes empfangen
worden sein und garantieren keine aktuelle Erreichbarkeit. Die Suche verwendet den
gemeinsamen Nachbar-Datenstand (bis zu 30 Sekunden alt); Ergebnisse werden mit
**Routen suchen** neu berechnet. Es werden keine Pakete ins Mesh gesendet.

`GET /api/routes/nodes` liefert die auswählbaren Nodes. `GET /api/routes` akzeptiert
`start`, `target` (Name oder Hash, eindeutig), `observed_only` (Standard `false`),
`limit` (1–5, Standard 5) und `max_hops` (1–64, Standard 32). Unbekannte oder
mehrdeutige Eingaben ergeben HTTP 400, ungültige Parameter HTTP 422; ohne Verbindung
ist `routes` leer. Identischer Start und Ziel ergibt eine Route mit null Funkstrecken.

```bash
.venv/bin/python -m unittest discover -s tests -p test_routes.py -v
deno run --allow-read=static/routes.js tests/test_routes_ui.js
```

Der Tab **Map** zeigt alle bekannten Nodes mit letzter bekannter Position auf
OpenStreetMap: Repeater als Funkturm (grün), RoomServer als drei Figuren
(orange), Companions als Handfunkgerät (magenta) und weitere Typen als Raute
(violett). Die Symbole haben einen weißen Hintergrund und eine Größe von 36 Pixeln.
Repeater sind als `Funkfeuer [dd42cf]` beschriftet; die sechs Hex-Zeichen sind
die ersten drei Bytes des Public Keys. Ab Zoom 12 erscheinen die Labels in
normaler Größe. Unter Zoom 12 erscheinen die Nodes als farbige Punkte ohne permanente
Labels. Wie in MeshLive schrumpfen die Punkte beim Herauszoomen (mindestens 6 px).
Ein ausgewählter Repeater behält sein hervorgehobenes Icon mit Namen.
Die Details sind bei jeder Zoomstufe erreichbar. Maus oder
Tastaturfokus zeigen Details, Klick/Touch öffnet ein Popup mit Public Key,
Koordinaten, Zeitpunkt der Position und erster/letzter Empfangszeit.
Nodes ohne Position oder mit dem exakten Koordinatenpaar 0/0 werden gezählt,
aber nicht auf der Karte eingezeichnet. Nodes, deren letzter Empfang mindestens
28 Tage zurückliegt, werden standardmäßig ausgeblendet und separat gezählt.
Maßgeblich ist `last_seen`, also der letzte Empfang eines gültig signierten ADVERTs.
Alle Einträge bleiben in der Datenbank; bei erneutem Empfang erscheinen Nodes
mit bekannter Position wieder auf der Karte.
Nodes mit exakt gleichen Koordinaten werden mit festem Bildschirmabstand
untereinander angeordnet, damit Symbole und Repeater-Beschriftungen einzeln
erreichbar bleiben. Verbindungslinien zeigen ihren tatsächlichen Standort;
die Koordinaten in den Details bleiben unverändert. Beim Zoomen und bei
Aktualisierungen wird die Anordnung automatisch angepasst.

`/api/map-nodes` liefert die innerhalb der letzten 28 Tage gehörten Nodes sowie
ältere Repeater mit bekannter Position, ohne Seitengrenze und ohne Position 0/0.
`historical: true` kennzeichnet den letzten bekannten Standort älterer Repeater.
Sie sind auf der Karte standardmäßig ausgeblendet und können über „Historische
Repeater anzeigen“ eingeblendet werden. Die Suche weist bei ausgeblendeten
Treffern auf diese Einstellung hin. Eingeblendete Standorte sind anklickbar und
erscheinen grau mit gestricheltem Rand und dem Hinweis „Historischer Standort“.
Das bedeutet keine aktuelle Erreichbarkeit.
`inactive` zählt alle seit mindestens 28 Tagen nicht per ADVERT gehörten Nodes,
auch die historischen Repeater; `without_position` zählt
die berücksichtigten Nodes ohne nutzbare Position. Gültig
signierte ADVERTs bestimmen Typ und Position; ältere Positionsmeldungen
überschreiben keine neueren. ADVERTs ohne Koordinaten lassen die letzte bekannte
Position bestehen. Beim ersten Start werden die zusätzlichen Node-Felder aus
dem bestehenden Archiv befüllt (Schema 5). Die Anzeige aktualisiert sich alle
fünf Sekunden und berücksichtigt „Ansicht pausieren“. Der Kartenausschnitt
startet bei Wolfenbüttel mit Zoom 10 und bleibt bei Updates erhalten;
„Alle Nodes anzeigen“ passt ihn an das gesamte Netz an.

Leaflet 1.9.4 wird inklusive Lizenz lokal unter `static/vendor/leaflet/`
ausgeliefert, ohne CDN oder Build-Schritt. Nur die Kartenkacheln werden beim
Öffnen des Map-Tabs direkt von `tile.openstreetmap.org` geladen und benötigen
eine Internetverbindung. Quellen: [Leaflet-Dokumentation](https://leafletjs.com/reference.html)
und [OpenStreetMap-Kachelrichtlinie](https://operations.osmfoundation.org/policies/tiles/).

### Netzwerk-Dashboard

Der Tab **Dashboard** unter `/dashboard` kombiniert drei Datenquellen.

- **Archiv** zählt sichtbare Empfänge einschließlich Wiederholungen in den
  letzten 2, 6 oder 24 Stunden bis zur letzten vollen Minute laut Browser.
  Die 24 Balken entsprechen jeweils 5, 15 oder 60 Minuten. Die beiden
  Summen vergleichen die erste mit der zweiten Hälfte desselben Zeitraums.
  Einen Balken wählen und über „Im Archiv öffnen“ die Empfänge untersuchen.
  Bei einer fehlgeschlagenen Abfrage bleibt ein vorhandener Stand mit
  Zeitangabe sichtbar. Ohne Daten erscheint ein Gedankenstrich.
- **Observer** zählt Stationen mit ID und Kontakt vor weniger als 15 Minuten.
  Die Liste zeigt bis zu acht zuletzt gehörte Stationen der letzten 24 Stunden.
- **Live** zeigt die Paketgruppen im ungefilterten Puffer, je Gruppe den Typ
  des neuesten Empfangs und getrennt davon RX- und Archivzähler seit Start.
  Die Anzeige weist auf getrennte Verbindungen und verworfene Daten hin.

Die Live-Auswertung läuft im sichtbaren Dashboard alle zwei Sekunden, die
Archivabfrage einmal pro Minute sowie beim Zeitraumwechsel. „Ansicht pausieren“
hält die Anzeige an. Ausbleibende Meldungen allein belegen keinen Funkausfall.

### Observer-Status

Der Tab **Observer** zeigt je Station den Noise Floor, das zuletzt über MQTT
gemeldete Funkprofil und den Offline-Status. Details zu Datenquellen, Historie
und Zeitabfragen stehen in [Observer-Radioprofile](docs/observer-radio.md).

Suche nach Name oder ID und Filter für Kontakt und Funkprofil lassen sich
kombinieren. Sichtbar sind Kontakte der letzten 24 Stunden. „Offline“ bedeutet
mindestens 15 Minuten ohne beobachteten Kontakt. Bei unterbrochenem Datenstrom
beruht die Anzeige auf dem letzten bekannten Stand. Der Noise Floor beschreibt
den lokalen Rauschpegel. Die Empfangswerte einzelner Nodes stehen im Vergleich.

„Messzeiten und Funkdaten“ zeigt die vollständige ID, den letzten Kontakt,
verfügbare Quell- und Empfangszeiten des Noise Floors sowie Meldezeiten der
einzelnen Funkparameter. Für ein vollständiges aktuelles Profil müssen Frequenz,
Bandbreite, SF und CR mit Meldezeiten aus den letzten 24 Stunden vorliegen.
Widersprüchliche Angaben haben beim Filtern Vorrang vor veralteten Angaben.

Zwei Karten über „Vergleichen“ in der gewünschten Reihenfolge markieren und
„Archivvergleich“ öffnen. Stationen ohne archivierte RX-Daten können im
Vergleich fehlen. „Zurücksetzen“ leert die Filter und die Kartenauswahl.

### Observer-Vergleich · A / B

Der zusätzliche Tab **Observer A / B** vergleicht zwei auswählbare Empfangsstationen.
Die MQTT-Felder `origin_id` (stabile technische Kennung) und `origin` (Anzeigename)
werden pro RX-Empfang im Paket-JSON und als eigene Archivspalten gespeichert.
Gleiche Namen verbinden keine Stationen; eine Namensänderung bei gleicher ID erzeugt
keine neue Station. Observer A und B werden im Tab explizit ausgewählt und die Auswahl
wird lokal im Browser gespeichert. Vollständige hexadezimale Observer-IDs
werden beim Vergleich unabhängig von der Schreibweise zusammengeführt.
Die Gesamtzahlen für gemeinsame und nur einseitig beobachtete Kennungen
bleiben beim Filtern der Tabelle sichtbar.

Die Tabelle zeigt je Node und Observer den besten SNR, besten RSSI, letzten lokalen
Empfang und die RX-Anzahl über das gesamte Archiv. Filter: nur A, nur B oder
beide. Die Bestwerte werden unabhängig ermittelt und können aus verschiedenen
Empfängen stammen. Es gibt keine Gewinnerwertung. Der Tab aktualisiert sich alle
5 Sekunden; neue Daten erscheinen nach dem nächsten Archiv-Commit.

Die Funkwerte gelten für den unmittelbaren Sender: letzter Hop eines Flood-Pakets
oder Absender eines direkt empfangenen, gültig signierten ADVERTs (alle Node-Typen).
DIRECT-Zielpfade, frühere Hops und Absender weitergeleiteter ADVERTs erhalten keine
fremden Funkwerte. Bekannte Aliase und eindeutig auflösbare Hop-Präfixe werden wie
bisher genutzt; mehrdeutige Kennungen bleiben separat.

Paketgruppen bleiben nach `hash` gruppiert. Jeder Empfang bleibt eine eigene
Archivzeile, auch bei identischem `hash` **und** identischer `origin_id`. Die neue
aggregierte Tabelle `observer_receptions` zählt diese Zeilen und ersetzt sie nicht.
Observer stehen in den Empfangsdetails von Live, Channels und Archiv sowie in der
Live-Liste der wiederholten Empfänge. Die bestehende Live-Tabellenstruktur bleibt erhalten.

Beim nächsten Start migriert das Archiv automatisch über Schema 6 (Observer) und Schema 7 (Noise Floor) und baut die
Observer-Statistik aus vorhandenen Paketen auf. Historische Empfänge ohne
`origin_id` bleiben unzugeordnet, werden separat gezählt und gehen nicht in die
A-/B-Zuordnung ein. Fehlende Messwerte erscheinen als „—“, fehlende Empfänge
als „nicht gesehen“. Die Abfrage `GET /api/observer-comparison` liefert Observer
und Node-Statistiken einschließlich ihrer technischen Kennungen. Eine spätere
Observer-Markierung auf Karte oder Topologie kann darauf aufbauen.

Gezielte Regressionstests für den Observer-Vergleich:

```bash
.venv/bin/python -m unittest discover -s tests -p test_observers.py -v
deno run --allow-read=static/observers.js tests/test_observers_ui.js
```

Der JavaScript-Test prüft Darstellung und Filter mit einem kleinen DOM-Testmodell;
er ersetzt keine visuelle Browserprüfung.

Noise-Floor-Regressionstests (Trennung, Migration, Neustart und Step-Kurven):

```bash
.venv/bin/python -m unittest discover -s tests -p test_noise_observers.py -v
deno run --allow-read=static/noise.js tests/test_noise_ui.js
```

Der Tab **Discovery** gruppiert passiv empfangene `DISCOVER_REQ` und
`DISCOVER_RESP` nach Discovery-Tag und Scope innerhalb eines festen
60-Sekunden-Fensters. Die Zuordnung ist eine zeitliche Näherung, kein Nachweis
identischer Suchender. Suchende Nodes werden nicht aus Observern oder Hops
abgeleitet. Antworten ohne mitgehörte Anfrage bleiben sichtbar.

Aufklappbare Gruppen zeigen Suchfilter, Zeitbegrenzung, Observer und antwortende
Nodes mit Public Key, Namen aus der Node-Datenbank und SNR der Suchanfrage beim
antwortenden Node. Wiederholte Antworten derselben Kennung erhöhen den
Empfangszähler; unterschiedliche SNR-Werte erscheinen als Bereich. Eindeutige
8-Byte-Präfixe werden bekannten Public Keys zugeordnet, mehrdeutige bleiben
markiert. Discovery allein erzeugt keine verifizierten Node-Einträge.

Zeiträume: eine Stunde, 24 Stunden oder sieben Tage. Alle zehn Sekunden wird der
sichtbare Tab aktualisiert; die globale Pause gilt auch hier. Die Auswertung
liest vorhandene Archivpakete ohne Migration, höchstens die neuesten 5000
CONTROL-Empfänge im Zeitraum, und zeigt maximal 100 Gruppen. Begrenzungen werden
angezeigt. Fehlende Antworten sind kein Offline-Nachweis. API: `/api/discovery`
mit `hours=1..168` und `limit=1..100`.

### Kartenfilter für kollidierende Repeater-Präfixe

Mindestens zwei unterschiedliche Repeater-Public-Keys mit identischen ersten drei
Bytes (sechs Hex-Zeichen, unabhängig von Groß-/Kleinschreibung) blenden alle
betroffenen Repeater aus Hauptkarte, MeshLive/Replay und TRACE aus. Historische,
positionslose und manuell bekannte Repeater zählen mit; wiederholte ADVERTs
desselben Keys zählen nur einmal. Andere Node-Typen bleiben unbeeinflusst.
Marker, Verbindungslinien und geografische Tooltips werden gemeinsam entfernt.
Pakete, Node-Datensätze und Empfangs-/RSSI-/SNR-Auswertungen bleiben erhalten.
Neue gültige ADVERTs aktualisieren die gemeinsame Kartenregel auch per WebSocket;
einmal gelernte Kollisionen bleiben bis zum Neuladen der Seite gesperrt.
Details und Testnachweise: [Kartenfilter](docs/map-visibility.md).

### MeshLive · animierte Karte

**MeshLive** ergänzt einen eigenen Tab. Die textbasierte **Live**-Ansicht mit ihren
Filtern, Empfangsdetails und ihrem Pause-Schalter bleibt unverändert. Beide verwenden
denselben `/ws`-Datenstrom; MeshLive öffnet weder einen weiteren WebSocket noch eine
MQTT-Verbindung. Leaflet und Canvas werden erst beim Öffnen des Tabs initialisiert.

Zwei unabhängig schaltbare Darstellungen sind standardmäßig aktiv:

- **Beobachtete Empfänge**, durchgezogen: letzter eindeutig aufgelöster Hop eines
  RX-FLOOD/TC_FLOOD → Observer. Ein gültig signierter ADVERT ohne Hop identifiziert
  seinen unmittelbaren Sender ebenfalls. Die Observer-ID muss exakt einem bekannten
  vollständigen Public Key entsprechen; Namen und kurze Observer-Präfixe reichen nicht.
- **Rekonstruierte Flood-Pfade**, dezent gestrichelt: benachbarte Originaleinträge des
  empfangenen Flood-Pfades. Diese Strecken sind aus dem Paket abgeleitet, keine separat
  am Observer gemessenen Empfänge. Unbekannte Zwischenhops werden niemals überbrückt.

DIRECT/TC_DIRECT-Zielrouten, TRACE-SNR-Pfade und TX bleiben ausgeschlossen. Alle
Teilstrecken eines Ereignisses starten gleichzeitig; die Animation behauptet keine
Hop-Zeitmessungen. Alle Spuren haben dieselbe Farbe. Ein Lichtpunkt bewegt sich
700 ms vom Sender zum Empfänger; die zurückbleibende Spur verblasst anschließend
2.300 ms. Nach insgesamt 3.000 ms wird die Animation entfernt. Keine dauerhaften
Funkverbindungslinien. Der Livebetrieb spielt keine historischen Ereignisse nach;
der zusätzliche Replay-Modus wird ausdrücklich gestartet (siehe unten).

Die Konstanten stehen am Anfang von `static/meshlive-model.js`:

| Konstante | Standard | Bedeutung |
| --- | ---: | --- |
| `TRAVEL_MS` | 700 | Bewegung des Lichtpunkts |
| `TOTAL_MS` | 3000 | Gesamtdauer einschließlich Verblassen |
| `MAX_ACTIVE` | 64 | Maximale Zahl gleichzeitig aktiver Spuren |
| `DEDUP_WINDOW_MS` | 10000 | Festes Fenster für Mehrfachbeobachtungen |
| `MAX_DEDUP_ENTRIES` | 5000 | Maximale Zahl gemerkter Streckenereignisse |
| `MAX_DPR` | 2 | Obergrenze der Canvas-Pixeldichte |
| `ACTIVE_DAYS` | 28 | Gleiche Knotensichtbarkeit wie auf der bisherigen Karte |

`TRAVEL_MS` muss positiv und kleiner als `TOTAL_MS` sein. Änderungen am
Deduplizierungsfenster oder Spurenlimit auch in der Kartenhilfe berücksichtigen.

Empfangsnummern verhindern das erneute Verarbeiten derselben WebSocket-Empfänge.
Die anschließende Strecken-Deduplizierung verwendet normalisierten Paket-Hash,
Payload-Typ/-Version/-Inhalt, Transport-Code und das **gerichtete** vollständige
Sender-/Empfängerpaar. Unterschiedliche Pfade oder Observer erzeugen für denselben
Hop keine neue Spur; unterschiedliche Hops desselben Pakets bleiben sichtbar.
Fehlt der Hash, dient der gleiche Inhaltsvergleich als heuristischer Ersatz.
Eine später direkt beobachtete, bereits rekonstruierte Strecke erhält während ihrer
laufenden Animation durchgezogene Darstellung, ohne die Dauer neu zu starten.

Wiederholungen verlängern das feste Zehn-Sekunden-Fenster nicht. Ohne eindeutige
Aussendungskennung sind echte erneute Aussendungen und verspätete Mehrfachmeldungen
nicht perfekt trennbar: Wiederholungen können zusammenfallen, sehr späte Duplikate
erneut erscheinen. Bei ausgeschöpftem Deduplizierungsspeicher werden die ältesten
Einträge verdrängt. Zwei verschiedene Observer-Empfänge derselben Aussendung bleiben
zwei Empfangsbeziehungen; die Ansicht zählt keine physikalischen Aussendungen.

`GET /api/map-nodes?mesh_live=true` liefert nur beim Öffnen, Wiederverbinden oder
manuellen Aktualisieren einen Knotenbestand einschließlich unsichtbarer Identitäten
und bekannter Hop-Kennungen. Damit erzeugen fehlende Positionen oder ausgeblendete
Knoten keine falsche Eindeutigkeit kurzer Präfixe. Neue gültige ADVERTs und
Hop-Kennungen aktualisieren diesen Bestand aus dem Stream; ein verspäteter HTTP-Abruf
überschreibt keine neuere ADVERT-Position. Der bisherige Aufruf ohne Parameter bleibt
unverändert. Keine periodischen Vollabfragen, keine Abfrage der Paketarchivtabelle,
keine Schemaänderung und keine Änderung der Nachbarberechnung.

Positionen stammen aus zuletzt gültig signierten ADVERTs. Fehlende, ungültige,
inaktive oder 0/0-Positionen werden nicht verbunden. Identische Standorte bleiben an
ihren tatsächlichen Koordinaten; Nullstrecken werden übersprungen. Eine im bekannten
Bestand eindeutige Kurzkennung ist kein globaler Identitätsbeweis. Die Signatur eines
ADVERTs bestätigt nicht seine komplette Weiterleitungskette und die Spur zeigt
keinen geografisch gemessenen Funkweg.

**Animation pausieren** wirkt ausschließlich auf MeshLive. Pausieren, Verlassen des
Tabs oder Verbergen des Browserdokuments entfernt laufende Animationen. Währenddessen
eintreffende Ereignisse werden nicht nachgespielt. Initiale und spätere WebSocket-
Snapshots synchronisieren den Stand ohne Animation. Die bestehende Streambegrenzung
(500 Gruppen, 50 Empfänge je Gruppe, begrenzte Queues) kann bei Spitzenlast Ereignisse
auslassen. Zusätzliche Spuren oberhalb des Limits werden ohne Warteschlange verworfen.
Der Status zeigt nicht zuordenbare Streckenkandidaten, verworfene Animationen, den
vorhandenen Server-Verlustzähler und Stream-Abgleiche; diese Werte sind keine
vollständige Funkverluststatistik.

Lokale Tests:

```sh
.venv/bin/python -m unittest discover -s tests -v
deno run --allow-read=static tests/test_meshlive_ui.js
# Python-Umgebung mit Playwright und lokalem /usr/bin/chromium:
python tests/browser_meshlive.py
# Optional: textbasierte Liveansicht zusätzlich gegen einen Git-Stand vergleichen:
python tests/browser_meshlive.py --compare-ref HEAD
```

Der Browsertest verwendet ausschließlich abgefangene HTTP-Anfragen, simulierte
WebSocket-Ereignisse und lokale Kachelersatzbilder. Er startet weder das Backend
noch MQTT und schreibt nicht in das Archiv. Desktop-/Mobilaufnahmen landen unter
`/tmp/meshlive-desktop.png` und `/tmp/meshlive-mobile.png`. Er prüft insbesondere
Live-Filter, Details, Pause/Fortsetzen, bestehende Tabreihenfolge, getrennte Schalter,
Snapshots, Tabwechsel, Kartenbedienung und Animationsbereinigung. Kein Deployment
ist Teil dieser Tests.

### MeshLive Replay · letzte zehn Minuten mit 10×

Im MeshLive-Tab startet **Letzte 10 Minuten wiedergeben** einen isolierten Replay.
Die Karte trägt gut sichtbar **REPLAY · 10×**. Fortschritt, historischer Zeitpunkt,
**Replay pausieren / fortsetzen** und **Replay beenden** stehen in der Seitenleiste.
Die textbasierte Liveansicht und ihre Filter laufen unverändert weiter.

Replay verwendet einmalig `GET /api/meshlive/replay`, ohne zusätzliche WebSocket- oder
MQTT-Verbindung. Der Server bestimmt ein festes Fenster `[jetzt − 600 s, jetzt)`.
Es werden nur bereits archivierte Empfänge geliefert. Der Archivwriter kann die
letzten Sekunden noch zurückhalten; der angezeigte Archivstand ist keine Zusage
vollständiger Funkbeobachtung. Es gibt keinen erzwungenen Commit und keine Ergänzung
mit Live-Ereignissen.

Die Antwort enthält `window_start`, `window_end`, `speed: 10`, `events` mit Archiv-ID,
`received` und kompaktem Paket sowie `bootstrap` mit Knoten, Kollisionskennungen und
historischen `seed_packets`. Zusätzlich werden `archive_latest_received`,
`seed_adverts_scanned` und `seed_scan_limited` geliefert. Das Zeitfenster und die
Grenzen können nicht über Anfrageparameter vergrößert werden. Die Antwort ist
`Cache-Control: no-store`.

Schutzgrenzen in `onair_replay.py`:

- 5.000 Empfangszeilen; eine weitere Zeile erkennt Überlauf, statt still abzuschneiden.
- Maximal 2.000 untersuchte ADVERT-Zeilen für den Positions-Startbestand. Neuere und
  zu alte Empfänge werden erst **nach** der Begrenzung ausgeschlossen, damit auch bei
  ungewöhnlichen Zeitstempeln keine unbeschränkte Suche entsteht.
- Maximal 4 MiB Antwort, zusätzlich 16 MiB eingelesene Paket-JSONs.
- SQLite-Fortschrittsüberwachung mit drei Sekunden SQL-Zeitbudget.

Ereignis- oder Größenüberlauf liefert HTTP 413 und eine verständliche Fehlermeldung.
Ein nicht lesbares Archiv beziehungsweise SQL-Zeitüberschreitung liefert HTTP 503.
Fehlende historische Positionen führen nur zum Auslassen betroffener Strecken;
begrenzte Positionssuche wird ausdrücklich angezeigt. Keine neue Tabelle, kein
neuer Index, keine Änderung an Nachbarstatistiken. Zeitbereich und Sortierung nutzen
`packets_received`, die begrenzte ADVERT-Suche `packets_kind_id`. Alle SELECTs laufen
in einem gemeinsamen, mit `query_only` geschützten Lesesnapshot.

**Historische Positionen:** Ein Knoten-Snapshot ist nur dann als Startbestand erlaubt,
wenn sein `last_seen` vor dem Fensterbeginn liegt. Bei später gehörten Nodes werden
aktuelle Position, Name und Typ im Replay-Startbestand entfernt. Alle Public Keys
bleiben zur konservativen Kollisionsprüfung erhalten. Für diese Nodes liefern gültig
signierte, früher empfangene ADVERTs aus der begrenzten Suche einen Startbestand,
sofern sie in den vorhergehenden 28 Tagen empfangen wurden. Diese ADVERTs durchlaufen
`MeshLiveModel.learn()` und damit dieselben Positionsregeln wie Live, ohne Animation.
ADVERTs innerhalb des Replay-Fensters werden erst zu ihrem eigenen Empfangszeitpunkt
angewendet. Ein alter Geräte-Zeitstempel allein belegt keinen früheren Empfang.
Fehlende Positionen werden nicht aus späteren Meldungen rückwärts ergänzt. Ein
belegter ADVERT-Stand ist weiterhin kein Nachweis tatsächlicher geografischer Bewegung.

**Getrennte Uhren:** `received` plus Archiv-ID bestimmen Reihenfolge und Gleichstände.
Die Deduplizierung nutzt zehn **historische** Sekunden. Die visuelle Replay-Uhr läuft
in realen Wiedergabemillisekunden und steht während Pause still. Nur Ereignisabstände
werden durch zehn geteilt; Sternschnuppen behalten 700 ms Bewegung und 2.300 ms Verblassen.
Zeitabstände zeigen die Ankunft bei OnAir, nicht Hop-Laufzeiten. Die Timeline endet
nach 60 Sekunden; letzte Spuren dürfen bis zu 3 Sekunden ausklingen. Anschließend
kehrt die Ansicht automatisch zu Live zurück.

`MeshLiveReplay` verwendet eine eigene `MeshLiveModel`-Instanz, dieselbe
Streckenrekonstruktion, denselben Deduplizierungsschlüssel und denselben Canvas-Renderer.
Das Replay beginnt mit leerem Deduplizierungszustand. Es ist keine pixelgenaue
Rekonstruktion der damaligen Liveanzeige: deren Zustand vor Fensterbeginn und mögliche
Transportverluste sind nicht gespeichert. Normale Live-Zeitachsen bleiben unverändert.

Bei Tabwechsel oder verborgenem Browserdokument pausiert Replay automatisch; beim
Zurückkehren muss es ausdrücklich fortgesetzt werden. Auch laufende Spuren behalten
ihren Animationsstand. Während Replay werden eingehende Live-Pakete und Snapshots
niemals in dessen Modell übernommen; nur der Live-Empfangsfortschritt wird aktualisiert.
Beim Beenden wird der Replay-Zustand verworfen und der normale Live-Knotenbestand neu
abgeglichen. Aufgelaufene Live-Pakete werden nicht nachgespielt. Ein bereits vor Replay
pausierter Livebetrieb bleibt pausiert.

Ein gemeinsamer `requestAnimationFrame`-Loop bewegt auch die Replay-Uhr in Verkehrspausen.
`MESH_REPLAY.MAX_PER_FRAME` begrenzt die Verarbeitung auf 200 Empfänge pro Frame;
`FRAME_BUDGET_MS` begrenzt sie zusätzlich auf acht Millisekunden. Die vorhandenen
Grenzen von 64 aktiven Spuren und 5.000 Deduplizierungseinträgen bleiben bestehen.
Nach einem Browserstillstand bereits abgelaufene Spuren werden nicht verspätet
abgespielt; die ausgelassenen Empfänge werden angezeigt. Es gibt keine Timer pro Paket.

Zusätzliche lokale Tests:

```sh
.venv/bin/python -m unittest discover -s tests -p test_replay.py -v
deno run --allow-read=static tests/test_replay_ui.js
# Python-Umgebung mit Playwright und lokalem Chromium, ausschließlich simulierte Daten:
python tests/browser_replay.py
python tests/browser_meshlive.py --compare-ref HEAD
```

Der Replay-Browsertest verwendet eine kontrollierte Browseruhr. Er prüft die komplette
60-Sekunden-Timeline samt Nachglühen, eingefrorene Spuren, Live-/Snapshot-Isolation,
Tabwechsel und Sichtbarkeit, HTTP-Limits, leere Fenster, verspätete Antworten nach
Abbruch sowie Desktop-/Mobilbedienung. Screenshots liegen unter
`/tmp/meshlive-replay-desktop.png` und `/tmp/meshlive-replay-mobile.png`.

## Manuelle Repeater per lokaler CLI (Phase 1)

Extern bekannte Repeater können mit vollständigem Public Key, Name, Position und
Quellenangabe in `manual_nodes` gepflegt werden. Die reguläre Anwendungsmigration
legt diese zusätzliche Tabelle ab Schema-Version 12 an. Die CLI migriert nicht,
startet keinen Archiv-Thread und erzeugt niemals eine fehlende Datenbank.
Migration und Nutzung auf einem produktiven System erfordern eine gesonderte Freigabe.

Beispiele (Platzhalter durch belegte Angaben ersetzen):

```sh
python -m onair_manual --db /pfad/onair.sqlite3 add <64-Hexzeichen-Public-Key> \
  --name 'Neuer Repeater' --latitude <Breitengrad> --longitude <Längengrad> \
  --source 'Vom Betreiber bestätigt'
python -m onair_manual --db /pfad/onair.sqlite3 list
python -m onair_manual --db /pfad/onair.sqlite3 show <64-Hexzeichen-Public-Key>
python -m onair_manual --db /pfad/onair.sqlite3 update <64-Hexzeichen-Public-Key> \
  --name 'Neuer Name' --source 'Aktualisierte Betreiberangabe'
python -m onair_manual --db /pfad/onair.sqlite3 delete <64-Hexzeichen-Public-Key>
```

Alternativ liefert `ONAIR_DB_PATH` den Pfad. Im vorhandenen Container kann das
Werkzeug lokal mit `docker compose exec onair python -m onair_manual ...` aufgerufen
werden; dort ist der Datenbankpfad bereits gesetzt. Keine zusätzliche Infrastruktur,
kein HTTP-/WebSocket-Schreibzugriff. Die bestehenden Dateiberechtigungen gelten.

Die Ausgabe ist JSON, Fehler gehen an stderr (Exitcode 1, Aufruffehler 2).
Schlüssel werden auf Kleinschreibung normalisiert; genau 64 Hexzeichen sind nötig.
Ein vorhandener manueller Schlüssel kann nur mit `update` geändert werden.
Name (maximal 128 Zeichen) und Quelle (512 Zeichen) sind Pflicht und dürfen keine
Steuerzeichen enthalten. Koordinaten müssen endlich und innerhalb ±90/±180 liegen;
0/0 als Platzhalter wird abgelehnt. Eine Formatprüfung verifiziert weder die
Eigentümerschaft des Schlüssels noch die Richtigkeit der Quelle.

`created_at` und `updated_at` sind Verwaltungszeiten, keine Empfangs- oder
ADVERT-Zeiten. Das Werkzeug verändert ausschließlich `manual_nodes`. Es erzeugt
keine Pakete, ADVERTs, Beobachter oder Nachbarschaften. `show`/`list` zeigen den
externen Datensatz, die effektiven Werte und deren Herkunft. Ohne echten Empfang
steht dort `Last ADVERT: None (manual)`; vorhandene ADVERT-Empfangszeiten werden als
Unix-Sekunden ausgegeben. Löschen betrifft nur die manuelle Ergänzung.

In MeshLive nach Änderungen **Knoten aktualisieren** wählen. Manuelle Einträge
erscheinen als normale Punkte; ihre Details kennzeichnen die externe Quelle und
Position ausdrücklich als Referenz ohne Aktivitätsnachweis. Ein echter ADVERT-Name
hat Vorrang, eine gültige echte Position ebenfalls. Fehlt eine brauchbare echte
Position, dient die manuelle Position als gekennzeichneter Fallback. Manuelle
Referenzen bekommen keine erfundene 28-Tage-Aktivität. Eine vorhandene echte,
aber inaktive Position wird nicht durch den Fallback wieder aktiviert.

Bei demselben vollständigen Schlüssel entsteht nur ein effektiver Knoten. Andere
Schlüssel und bekannte Hop-Tokens bleiben bei Prefix-Kollisionen berücksichtigt.
Das Aktualisieren selbst animiert nichts. Erst neue tatsächliche Pakete können
zuvor unauflösbare Teilstrecken erzeugen; unbekannte Hops werden nicht überbrückt.
Ein bereits archivierter Pfad kann mit externen Identitäten zwar erklärbarer werden,
wird in Phase 1 aber **nicht nachträglich animiert**.

Text-LiveView, normale Map-/Nodes-Ansichten, Nachbarberechnung und Observer-Verwaltung
verwenden weiterhin ausschließlich ihren bisherigen Datenbestand. Insbesondere
bleibt Replay historisch streng: Es übernimmt weder manuelle Positionen noch
manuelle Identitäten. Noch kein Replay-Schalter für externe Referenzen.

Gezielte Tests (ausschließlich temporäre Datenbanken und simulierte Browserdaten):

```sh
.venv/bin/python -m unittest discover -s tests -p test_manual.py -v
deno run --allow-read=static tests/test_manual_ui.js
python tests/browser_meshlive.py
python tests/browser_replay.py
```

## MeshLive: Knotenpulse und Mesh-Harfe

Live und Replay verwenden 700 ms Bewegung und 2.300 ms kontinuierliches Verblassen
(3.000 ms insgesamt). Am Start einer dargestellten Strecke pulsiert der Sender,
bei Ankunft nach 700 ms der Empfänger: 350 ms weich von 100 auf 150 Prozent und
zurück. Pro Marker wird nur ein Skalierungswert geführt; überlappende Pulse werden
zusammengefasst. Leaflets Positionstransformation bleibt unberührt. Alle Teilstrecken
rekonstruierter Pfade starten weiterhin gleichzeitig, ohne erfundene Hop-Laufzeiten.

Der Schalter **Töne** ist standardmäßig aus. `onair-meshlive-tones` speichert die
Präferenz lokal; ein gespeichertes Ein ist keine Autoplay-Freigabe. Erst eine
Benutzerinteraktion in MeshLive aktiviert den Audio-Kontext. Falls ein Browser die
Aktivierung weiter blockiert, erneut im MeshLive-Tab klicken. Ohne Web Audio oder
Browser-Speicher funktioniert die Karte weiterhin.

`static/meshlive-effects.js` enthält den deterministischen FNV-1a-Hash des auf
Kleinschreibung normalisierten vollständigen Public Keys. Sein Modulo 10 wählt
C4, D4, E4, G4, A4, C5, D5, E5, G5 oder A5. Nur eindeutig identifizierte Repeater
bekommen Töne; gleiche Tonhöhen verschiedener Schlüssel sind erlaubt. Drei
Sinus-Obertöne mit 12 ms Anschlag und unterschiedlich langen exponentiellen
Abklingphasen bilden eine synthetische Harfennote, ohne Audiodateien oder Netzwerkzugriff.

Es erklingen nur Endpunkte tatsächlich gezeichneter, zugelassener Spuren. Innerhalb
des bestehenden festen Paketfensters von zehn Quellzeit-Sekunden klingt jeder
Repeater höchstens einmal pro Paketidentität, auch als Zwischenknoten oder bei
mehreren Observer-Empfängen. Die visuelle Uhr bestimmt Start und Ankunft; bei Replay
werden die 700 ms nicht durch zehn geteilt. Endpunktereignisse, die mehr als 120 ms
verspätet verarbeitet werden, erklingen nicht nachträglich.

Grenzen: acht Stimmen, acht neue Noten pro gleitender Sekunde, drei Oszillatoren je
Stimme und maximal 5.000 Audio-Deduplizierungseinträge. Ratenbegrenzte oder bei
abgeschaltetem Ton konsumierte Ereignisse werden nicht nachgeholt. Eine einzige
wiederverwendete AudioContext-Instanz wird bei Ausschalten, Pause, Tabwechsel und
verborgenem Dokument nach einer kurzen 40-ms-Ausblendung suspendiert. Beendete
Oszillatoren und Gain-Knoten werden getrennt. Replay und Live behalten getrennte
Ereigniszustände; Ende/Start löscht den Effektzustand.

Die Spurgrenze bleibt bei **64**, auch nach Verlängerung der Lebensdauer. Ein
synthetischer Zehn-Sekunden-Test mit 20 Paketen/s und zwei Strecken je Paket ergab:
bei 1.500 ms maximal 60 Spuren ohne Auslassungen, bei 3.000 ms maximal 64 Spuren und
168 gezählt ausgelassene Strecken. Ohne Grenze wären bis zu 120 gleichzeitig nötig.
Eine Erhöhung würde zudem die Lesbarkeit verschlechtern. Beim lokalen Chromium-Test
mit 200 Paketen im Burst, Pulsen und echtem Web Audio betrug die Zeichenzeit im
95. Perzentil 0,4 ms (Desktop) beziehungsweise 0,6 ms (mobiler Viewport). Das ist
keine Leistungszusage für echte Mobilgeräte. Grenzen gelten auch im 10×-Replay.

Tests:

```sh
deno run --allow-read=static tests/test_harp_ui.js
python tests/browser_harp.py
python tests/browser_meshlive.py --compare-ref HEAD
python tests/browser_replay.py
```

Die Browserprüfungen verwenden simulierte Pakete und lokale Kartenkacheln. Sie
prüfen echte Web-Audio-Knoten, Pulse, Speicherung, Pause/Tabwechsel, Replay,
fehlende Web-Audio-Unterstützung und begrenzte Last mit Desktop-/Mobil-Viewport.
Keine Änderungen an Backend, Datenbank, API oder textbasierter LiveView.

## MeshLive auf Smartphones

Die mobile Darstellung verwendet dieselbe Leaflet-Karte, denselben Canvas und
bestehende Bedienelemente. Bis 700 px Breite sowie im schmalen Querformat bis
950 × 500 px gilt ein kompaktes Layout, ausschließlich während MeshLive geöffnet
ist. Kopfzeile und Tab-Leiste bleiben erreichbar; die Tabs lassen sich innerhalb
ihrer Leiste horizontal wischen. Die Seite selbst scrollt nicht horizontal.

Im Hochformat füllt die Karte den verfügbaren Platz oberhalb der Steuerung.
**Töne**, Live-Pause und Replay-Start bleiben direkt erreichbar. **Optionen** öffnet
Filter, „Alle Nodes anzeigen“, Aktualisierung, Status und Erklärungen in einem
begrenzten, scrollbareren Bereich unterhalb der Karte. Im Querformat steht die
Steuerung neben der Karte, ohne Overlay auf der Touch-Fläche. Touch-Ziele sind
mindestens 44 px hoch; Checkboxen sind über ihre ganze Beschriftungsfläche bedienbar.

Replay zeigt Fortschritt, Zeitraum, Pause/Fortsetzen und Beenden direkt an.
Die bestehende feste Auswahl „Letzte 10 Minuten“ bleibt erhalten; es gibt keine neue
Zeitraum-API. Meldungen bleiben bei Bedarf innerhalb ihres Bereichs scrollbar.
Die vorhandene Audio-Präferenz, Benutzeraktivierung und Stopplogik gelten unverändert.

`100dvh` und Safe-Area-Padding berücksichtigen dynamische Browserleisten und
verfügbare Geräteeinzüge. Der vorhandene ResizeObserver passt Leaflet und Canvas an
Layoutwechsel an; zusätzlich wird auf Größenänderungen des Visual Viewport reagiert.
Kartenausschnitt und Zoom bleiben in der bestehenden Speicherung. Animation,
Identitätsauflösung, Deduplizierung, 64-Spuren-Grenze und Audio-Limits sind unverändert.
Desktop behält die bisherige Seitenleiste; andere Tabs erhalten keine neuen Layoutregeln.

Prüfung mit `python tests/browser_meshlive_mobile.py`: 320 × 568, 375 × 667,
390 × 844, 430 × 932, 844 × 390 und Desktop 1440 × 900. Getestet werden sichtbare
Steuerungen, Navigation, CDP-Touch-Panning und Zweifinger-Pinch-Zoom, Canvas-Ausgabe,
Audio-Schalter, Replay-Zustände, Rotation und verringerte Viewport-Höhe. Screenshots
liegen unter `/tmp/meshlive-mobile-<Breite>x<Höhe>.png`.

Gemessene Live-Kartenhöhen im lokalen Test: 351, 450, 627, 715, 271 beziehungsweise
682 px. Ergänzend laufen die bestehenden MeshLive-, Replay- und Harfen-Regressionen.
Es wurden Chromium-Viewports und Touch-Ereignisse emuliert; echte Mobilhardware,
iOS/Safari und physische Notches beziehungsweise Browserleisten wurden nicht geprüft.


### Responsive Bedienung der gesamten Anwendung

Die Tabs unterstützen Smartphone, Tablet und Desktop. Bis 950 px scrollt
die Navigation horizontal und hält den aktiven Tab nach Wechsel oder Rotation
sichtbar. Im Live-Tab lassen sich die Paketfilter einklappen; breite Tabellen und
Messdiagramme scrollen lokal. Kartenbedienung, Popups und Formulare berücksichtigen
kleine Hoch-/Querformate und Safe Areas.

Bestandsaufnahme, Änderungen je Tab, Testmatrix und verbleibende Grenzen:
[Responsive Design](docs/responsive-design.md). Der zusätzliche Offline-Browsertest
ist `tests/browser_responsive.py`.

### Automatische Asset-Versionen

Lokal eingebundene CSS-/JavaScript-Dateien erhalten bei der HTML-Auslieferung einen
SHA-256-Präfix ihres Inhalts als `?v=…`. Unveränderte Versionen dürfen langfristig
gecacht werden; HTML sowie unversionierte oder veraltete Asset-URLs werden erneut
geprüft. Auch `/static/index.html` liefert die aktuellen Versionslinks.

[Implementierung, Abhängigkeiten, nginx-Hinweise und Tests](docs/cache-busting.md).
Es sind weder ein Buildschritt noch manuell gepflegte Versionsnummern nötig.

Bei Smartphone-Querformaten bis 950 px Breite und 500 px Höhe teilen sich Tabs,
Status und zentrale Bedienelemente eine kompakte Zeile. Karte und Bedienung stehen
auch bei 667 px nebeneinander; der Inhalt nutzt die übrige dynamische Viewporthöhe.
Rotation, Scrollen und Karten-Resize prüft zusätzlich `tests/browser_landscape.py`.

### DX: Historische Fernverbindungen

Der eigene Tab **DX** neben **Nachbarn** zeigt die Fernverbindungsanalyse direkt,
ohne ein aufzuklappendes Akkordeon. Das Öffnen des Tabs startet keine Archivabfrage.
Die Analyse startet ausschließlich per Knopfdruck; die bisherige Aktualisierung,
Sortierung, Suche und Karte behalten ihren eigenen Cache. Über „Analysieren“ an
einer Tabellenzeile in **Nachbarn** lässt sich direkt zu **DX** wechseln und
gezielt deren Zeitverlauf öffnen: Nur diese beiden
Repeater werden analysiert, auch nach Zeitraumänderungen und beim Nachladen.
Die ausgewählte Verbindung wird oberhalb der Filter angezeigt; „Alle Verbindungen
untersuchen“ wechselt zurück zur Gesamtübersicht (Start erst per „Analysieren“).
Die Gesamtübersicht im DX-Tab zeigt alle Fernverbindungen innerhalb desselben
Zeitfensters. Filter, Auswahl und Ergebnisse bleiben beim Tabwechsel erhalten.
Die Node-Namen in Übersicht und Detailergebnis öffnen die **Map**, zentrieren den
gewählten Repeater und zeigen seine direkten Nachbarlinks. „Zeitverlauf“ öffnet
weiterhin die Paaranalyse. Für historische Repeater ohne aktuelle Kartenposition
erscheint ein Hinweis statt einer erfundenen Position.

- Mindestentfernung standardmäßig 200 km, wählbar 100/150/200/250/300 km.
  Beim direkten Aufruf einer Tabellenverbindung gilt zunächst 0 km, damit auch
  lokale Verbindungen unter 100 km untersucht werden können.
- Feste Obergrenze **500 km**. Historische Empfänge mit größerer damaliger
  Entfernung zählen weder für Diagramme noch Statistiken oder Einzelbelege.
  Bei beweglichen Repeatern bleiben die Empfänge innerhalb der Grenze erhalten.
- Zeitfenster maximal 31 Tage, Beginn inklusive und Ende exklusiv. Eingaben gelten
  in der angezeigten Browser-Zeitzone; Tages-/Stundendiagramme und Empfangszeiten
  werden immer in `Europe/Berlin` dargestellt.
- Nur unmittelbar benachbarte, eindeutig aufgelöste Repeater in empfangenen
  FLOOD-/TC_FLOOD-Außenpfaden. DIRECT, TX, TRACE-SNR und mehrdeutige Hashes werden
  ausgeschlossen. Der Payload-Typ PATH ist bei Flood ausdrücklich zulässig.
- Anzeige je Verbindung: unterschiedliche Paketinhalte, Empfänge, vollständige
  Pfadvarianten, beide Richtungen sowie erste/letzte Beobachtung je Richtung.
  Tages- und Stundenbalken zählen jeden Inhalt je Verbindung/Richtung einmal,
  beim ersten Empfang **innerhalb des gewählten Zeitfensters**. Alle Empfänge
  einschließlich Wiederholungen stehen daneben. Stunden werden über alle
  gewählten Tage zusammengefasst; die doppelte Herbststunde zählt zur selben
  Tagesstunde. Null bedeutet keine passenden gespeicherten Belege, nicht
  nachgewiesene Funkstille.
- Die Inhaltsidentität ist SHA-256 über Payload-Typ, Version, Payload und
  Transport-Code. Observer, Empfangszeit, Pfad und Observer-Hash sind nicht Teil
  dieses Vergleichs. Damit werden auch Mehrfachempfänge mit fehlendem Hash
  zusammengefasst; unabhängig neu gesendete identische Inhalte lassen sich so
  nicht von Wiederholungen unterscheiden. Ein Paket kann mehrere Links belegen;
  die Zahl der Links ist keine Zahl unabhängiger Ausbreitungsereignisse.
- Entfernungen verwenden die zum Empfang bereits vorliegenden gültig signierten
  Positions-Adverts. Die Auswahl folgt wie `nodes` dem höchsten Advert-Zeitstempel,
  bei Gleichstand dem späteren Empfang. Spätere Positionen werden nicht rückwirkend
  benutzt; fehlende historische Positionen nicht durch aktuelle ersetzt. Es gibt
  keine Interpolation. Bei mobilen Nodes kann selbst die damalige letzte Meldung
  veraltet sein. Ein Entfernungsbereich zeigt Positionsänderungen im Zeitraum.
- Einzelbelege enthalten `packets.id`, Empfang, Observer, Pakettyp, Route,
  Observer-Hash, Inhalts-ID und den vollständigen äußeren Rohpfad. Jeweils 100
  Belege werden nachgeladen, ohne die Zeitverteilung abzuschneiden.

Alle Zeitpunkte sind **Observer-Empfangszeiten**, keine Zeitmessung am entfernten
Hop. Eine Häufung ist rein deskriptiv und beweist weder eine Wetterlage noch
Troposphärenausbreitung oder dauerhafte Erreichbarkeit.

`GET /api/repeater-neighbors/analysis?start=<Unixzeit>&end=<Unixzeit>&minimum=200`
liefert die Verbindungen im Zeitraum. `source=<64-stelliger Public Key>` und
`target=<64-stelliger Public Key>` liefern Diagramme und Einzelbelege für ein Paar;
der Paarfilter wirkt bereits vor dem Lesen der Rohpakete und dem Empfangslimit.
Hier ist `minimum=0` zulässig. `offset=100` blättert die Belege weiter.
A/B sind nach Public Key kanonisch sortiert.
Die bestehende Namenssuche der Nachbartabelle kann zur Auswahl genutzt werden.

Schema 13 ergänzt ausschließlich den partiellen Ausdrucksindex
`packets_flood_path_received` über `(decoded.hops, received, id)` für RX-Flood-Pfade.
Der erste Start baut diesen Index einmalig aus den Rohpaketen auf; die bestehenden
Aggregate bleiben unverändert. Es entstehen keine neuen Tabellen oder Dienste.
Kandidaten stammen aus `repeater_paths`, Identitätsauflösung und Kollisionsprüfung
werden mit der bisherigen Nachbarschaftsauswertung geteilt. Die eigentlichen
Rohpakete werden über Pfad und Zeitspanne im Index gesucht. Gültige Positions-Adverts
werden separat aus dem ADVERT-Bestand gelesen; fehlende Rohzeitpunkte werden nie
anhand aggregierter first_seen/last_seen rekonstruiert.

Bei Paaranalysen filtert SQLite fremde Pfade vor der Python-Auswertung aus.
Rohdatenabfragen bündeln bis zu 128 Pfade über den vorhandenen Index; dafür ist
keine zusätzliche Datenbankmigration erforderlich. Ein lokaler Vergleich auf
demselben Archivstand halbierte die Laufzeit ungefähr (5,2–5,4 auf 2,6 Sekunden).
Messaufbau und Ergebnisvergleich stehen in der verlinkten Validierungsdokumentation;
auf dem VPS können die Laufzeiten abweichen.

Ein eigener, auf zwei Ergebnisse begrenzter Cache hält Resultate 120 Sekunden;
Zeitraum, Mindestentfernung und das kanonische Repeaterpaar gehören zum Cache-Key.
Analyseanfragen blockieren nicht den Lock der bisherigen Nachbaransicht. Mehr als
25.000 passende Rohempfänge in der Gesamtübersicht beziehungsweise 250.000 für
ein einzelnes Repeaterpaar führen zu HTTP 422 mit Aufforderung, den Zeitraum zu
verkürzen oder die Mindestentfernung zu erhöhen; es gibt keine stillschweigende
Teilauswertung. Der Index und die letzten Positionsmeldungen ersetzen keinen
Beweis des tatsächlichen Standorts eines mobilen Repeaters.

Validierung und Messungen: [Fernverbindungsanalyse](docs/fernverbindungsanalyse.md).

## Prefix-Explorer

Der Tab **Prefix-Explorer** analysiert lokal bekannte Repeater-Public-Keys auf
1/2/3-Byte-Belegung und Kollisionen. Heatmap, Hex-Suche, Zeiträume (Standard 30
Tage), paginierte Listen und Luftlinienfilter verwenden ausschließlich das
vorhandene Archiv. Verborgene Kartenstandorte bleiben auch bei Entfernungen
und Bezugspunkten geschützt. Details zu Datenbasis, Cache, API und Tests:
[docs/prefix-explorer.md](docs/prefix-explorer.md).
