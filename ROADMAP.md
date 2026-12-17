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
`meshlive`, `archive`, `more` und `settings`. Die Hauptnavigation bietet Kanäle,
Live, Karte, Mesh und Mehr. Weitere Desktop-Analysen werden bei konkretem Bedarf
für Smartphones konzipiert.

Der jeweilige Umsetzungs- und Teststand steht in [PROJECT_STATUS.md](PROJECT_STATUS.md).
