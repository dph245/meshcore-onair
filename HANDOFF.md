# OnAir – Übergabe vom 17.12.2026

## Verifizierter Stand vor dem Schreiben

- Branch `main`, HEAD `aaeee1eaaabbb9e62069facc20c273ad287ef2d1`.
  Der Nutzer beauftragte Commit und Push von Sprint 14 sowie die Übergabe.
  Der Push an `raspi/main` ist erfolgt. Die entfernte ID stimmte mit HEAD überein.
- `git status --short --branch --untracked-files=all` und `git rev-parse --verify HEAD`
  ergaben einen sauberen Index und Arbeitsbaum ohne unversionierte Dateien.
  Der konfigurierte Upstream `github/main` liegt laut lokalem Tracking sechs
  Commits zurück. Nur `raspi` wurde aktualisiert.
- Eigene Änderung danach ausschließlich an dieser versionierten `HANDOFF.md`.
  Sie bleibt lokal und uncommittet. Kein VPS-Deployment in diesem Auftrag.

## Ergebnis und Architektur

[Roadmap](ROADMAP.md) und [Projektstand](PROJECT_STATUS.md) beschreiben die
abgeschlossenen Arbeiten an Archiv und Mobile sowie die Desktop-Sprints
10 bis 13 für Repeater, Observer, Live und Kartenintegration. Sprint 14 ist
jetzt ebenfalls auf raspi. Die Roadmap bezeichnet ihn noch als laufend.

Das [Dashboard](static/dashboard.js) ist der 19. Desktop-Tab unter
`/dashboard`. Der bisherige Einstieg bleibt Live. [Navigation](static/app.js),
[Markup](static/index.html), [Styles](static/style.css) und
[Desktop-Routen](onair_web.py) bilden den Einstieg. Siehe auch
[Bedienung](README.md#netzwerk-dashboard).

- Die bestehende öffentliche Archivsuche liefert 24 Zeitintervalle über
  2, 6 oder 24 Stunden einschließlich Wiederholungen. Balken öffnen das
  passende Archivfenster. Die vorhandenen Sichtbarkeitsregeln bleiben wirksam.
- Der vorhandene WebSocket liefert Kontaktzeiten, Betriebszähler und
  Paketgruppen. Je Gruppe zählt der neueste Empfang für die Pakettypen.
  Diese Verteilung beschreibt den Live-Puffer unabhängig vom Archivzeitraum.
  Fehlende Meldungen belegen keinen Funkausfall.
- Die sichtbare Ansicht aktualisiert Live-Werte alle zwei Sekunden und den
  Verlauf minütlich sowie bei Zeitraumwechsel. Pausieren und Tabwechsel
  stoppen die Abfragen. Kein weiterer MQTT-Subscriber und keine Migration.

## Nutzerentscheidungen und Betriebsgrenzen

- Die Smartphone-Oberfläche bleibt eigenständig unter `/mobile`.
  [Mobile-Design](MOBILE_DESIGN_SYSTEM.md) und [Desktop-Design](DESIGN_SYSTEM.md)
  beachten. Der Nutzer möchte Sprint 9 parallel weiterführen.
- Für [Channels](static/channels.js) bleiben neue Nachrichten unten, Karte
  und Pfad untereinander und vergrößerbar. Mehrdeutige Hops bleiben sichtbar.
  Die Gruppierung nach Präfix, Auflösungsstatus und Hop-Position vermeidet
  überladene Einzelknoten und erhält wiederholte Hops im selben Pfad.
  Öffentliche Kandidaten sind kein historischer Identitätsnachweis.
- [Projektregeln](AGENTS.md) beachten. OnAir bleibt passiv. Tests mit
  temporärem SQLite durchführen. Vollständige Observer-IDs und getrennte
  Quell- und Empfangszeiten erhalten. Fehlende unveränderte Funkprofile in
  WebSocket-Updates aus dem letzten Stand übernehmen.
- Bei späterem Deployment die lokale Compose-Override-Datei für das
  [feste Gateway](docs/admin-passkeys.md#festes-gateway-auf-dem-vps) bewahren.
  Beim früheren Netzwerktest blieben Gateway und Passkey-Anmeldeseite
  erreichbar und neue Pakete wurden archiviert. Keine persönliche Anmeldung
  geprüft. Der aktuelle VPS-Stand wurde für diese Übergabe nicht abgefragt.

## Prüfstand und offene Punkte

Am 17.12.2026 während Sprint 14, siehe [Projektstand](PROJECT_STATUS.md).
Im Übergabeschritt selbst wurden keine Tests gestartet.

- **Host** – 324 Python-Tests und 18 Deno-Skripte bestanden. Der vollständige
  Python-Lauf bestand. Ein separater Asset-Testlauf wurde abgebrochen.
  Der Python-Lauf lag vor dem letzten UI-Feinschliff. Weiterhin
  ResourceWarnings zu offenen SQLite-Verbindungen in der Admin-Historie.
- **Chromium mit simulierten Daten** – [Dashboard](tests/browser_dashboard.py)
  nach dem letzten Feinschliff bestanden, einschließlich Pause mit neuem
  Snapshot, Archivwechsel, Fehler und leerem Ergebnis. [Navigation](tests/browser_tab_links.py)
  für 19 Tabs und [Layout](tests/browser_responsive.py) für neun Größen
  im Sprint bestanden. Kein Lastnachweis am Produktivarchiv.
- **Emulator, Hardware und reale HF** – für Sprint 14 keine solchen Prüfungen
  durchgeführt. Installation der PWA über öffentliches HTTPS und Messungen
  an Smartphones stehen aus. Sehr lange scrollbare Kandidatenlisten in
  Channels sind laut vorheriger Übergabe nicht gesondert belegt.

## Empfohlene nächste Schritte

1. Sprint 15 ist laut Roadmap als Nächstes geplant. Der Nutzer hat ihn in
   diesem Auftrag noch nicht gestartet. Bei Fortsetzung Repeater, Observer
   und kompakten Netzwerkstatus für Mobile umsetzen. Prüfkriterien sind
   bedienbare Touch-Ansichten ohne horizontales Überlaufen, korrekte
   Identitäten und keine zusätzlichen Abfragen bei ausgeblendeter Ansicht.
2. Parallel Sprint 9 auf echten Geräten abschließen. PWA installieren,
   Offline-Start und Wiederverbindung prüfen, Akku und Datenvolumen für
   Live und Mesh Live über vergleichbare Zeiträume dokumentieren.
3. SQLite-Warnungen separat reproduzieren und die verursachenden Verbindungen
   ermitteln. Nachweis durch erneuten Testlauf ohne die betreffenden Warnungen.
4. Bei später beauftragtem VPS-Rollout den freigegebenen Stand prüfen,
   Dashboard und Admin-Anmeldeseite über HTTPS aufrufen und MQTT-Empfang
   durch einen neuen Archiveintrag bestätigen.
