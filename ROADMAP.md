# OnAir Roadmap

Stand 17.12.2026. Desktop bleibt der Schwerpunkt für Recherche und Netzanalyse.
Unter `/mobile` gibt es eine eigenständige Smartphone-Oberfläche mit
Touch-Bedienung. Beide nutzen dieselben Observer-Daten, HTTP- und WebSocket-APIs.
Gemeinsame Fachlogik wird wiederverwendet. Die bestehenden mobilen Kanäle bleiben
über den bisherigen Einstieg verfügbar.

| Sprint | Ziel | Umfang |
| --- | --- | --- |
| 1 | Desktop-Archiv | Suche, Zeitwahl, Typ und Kanal, einzelne Empfänge, Signalwerte, grafischer Pfad, Details und Rohdaten |
| 2 | Mobile Grundlage | MOBILE_DESIGN_SYSTEM.md, untere Navigation, Direktlinks, Kanäle und Einstellungen |
| 3 | Mobile Live | Paketkarten, Pause, Filter, stabile Leseposition und Details |
| 4 | Mobile Map | Vollbildkarte, Suche, Filter und aufziehbare Node-Details, Standort nur nach Freigabe |
| 5 | Mobile Mesh Live | Netzaktivität und Paketanimationen, Hintergrundpause, Akku- und Datenverbrauch prüfen |
| 6 | Mobiles Archiv | Vereinfachte Recherche mit Touch-Bedienung |
| 7 | Desktop-Archiv Plus | Observer-Filter, zeitliche Verteilung, verlinkbare Suchen und Kartenintegration |
| 8 | Mobile Feinschliff | PWA, Startbildschirm, Performance und Bedienkomfort auf Geräten prüfen |

Die Software für Sprint 1 bis 8 ist umgesetzt. Offen ist der Praxistest auf
physischen Geräten, insbesondere Installation, Akku- und Datenverbrauch.

Die mobilen Pfade unter `/mobile/` sind `channels`, `live`, `map`,
`meshlive`, `archive`, `repeaters`, `observers`, `network`, `more` und `settings`. Die Hauptnavigation bietet Kanäle,
Live, Karte, Mesh und Mehr. Weitere Desktop-Analysen werden bei konkretem Bedarf
für Smartphones konzipiert.

Der jeweilige Umsetzungs- und Teststand steht in [PROJECT_STATUS.md](PROJECT_STATUS.md).

## Sprints 9 bis 19

Stand 17.12.2026 ist die Software für Sprints 10 bis 17 umgesetzt.
Sprint 18 ist geplant, Sprint 19 optional. Die mobilen
Praxistests aus Sprint 9 laufen parallel weiter. Die [Personalisierung](README.md#persönliche-einstellungen) gilt je Browser und Oberfläche.

| Sprint | Ziel | Umfang |
| --- | --- | --- |
| 9 | Qualitätssicherung | PWA über öffentliches HTTPS auf Smartphones installieren, Bedienung, Akku und Datenverbrauch bei Live und Mesh Live messen, Fehler beheben |
| 10 | Desktop-Repeater | Übersicht, Suche, Filter und zusammenhängende Detailansicht mit Empfangsbelegen und Verweisen auf vorhandene Analysen |
| 11 | Desktop-Observer | Radioprofile, Empfangsqualität, Verfügbarkeit und Vergleich |
| 12 | Desktop Live View | Paketdarstellung, Filter und Detailansichten überarbeiten |
| 13 | Kartenintegration | Einheitliche Darstellung, Auswahl und Verknüpfungen zwischen Ansichten |
| 14 | Netzwerk-Dashboard | Netzzustand, Aktivität, Kennzahlen und zeitliche Entwicklung |
| 15 | Mobile Erweiterungen | Repeater, Observer und kompakter Netzwerkstatus unter `/mobile` |
| 16 | Personalisierung | Favoriten, gespeicherte Filter und individuelle Startansicht |
| 17 | [Datenbank und Sicherung](README.md#datenbank-und-sicherung) | Geschützte Datenbankinformationen, konsistentes SQLite-Online-Backup, Fortschritt, Integritätsprüfung, Gzip-Download und SHA-256 |
| 18 | Wiederherstellung | Begrenzter Upload, isoliertes Entpacken, Integritäts-, Schema- und Platzprüfung, Vergleich, erneute Bestätigung, geprüfte Rückfallsicherung, Writer-Stopp, kontrollierter Wechsel und Neustart mit HTTP-, WebSocket- und MQTT-Prüfung sowie Rückfall bei Fehlern |
| 19 | Automatische Sicherungen (optional) | Zeitplan, Aufbewahrungsregeln, Speicherüberwachung und Protokollierung |

Für Desktop gilt das [Designsystem](DESIGN_SYSTEM.md). Archiv, Repeater,
Observer und Karten sollen sich direkt verlinken lassen. Bestehende Analysen
weiterverwenden und die Abfragekosten bei wachsendem Archiv prüfen.
