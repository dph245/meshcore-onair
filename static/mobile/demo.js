// Frei erfundene Kanäle, Teilnehmer und Empfangsbelege für die Designabnahme.
const demo = (() => {
  const sites = {
    west: 'Hafen West',
    north: 'Nordring',
    depot: 'Depot Süd',
  };
  const receipts = [
    [
      ['west', 1, -86, 7.5, ['2F', 'A7']],
      ['north', 3, -101, 2.25, ['2F', 'A7']],
      ['depot', 7, -112, -5.5, ['2F', '6C', '91']],
      ['west', 11, -95, 3, ['2F', '91']],
    ],
    [
      ['north', 1, -79, 9.25, []],
      ['west', 5, -98, 3.5, ['4B']],
    ],
    [
      ['depot', 2, -104, -1, ['6C', '91']],
    ],
  ];
  const day = '2026-11-30';

  function channel(id, name, tone, rows) {
    return {
      id, name, tone,
      messages: rows.map(([time, sender, text, sample = 1, date = day], index) => ({
        id: String(index), time, date, sender, text,
        receptions: receipts[sample].map(([site, second, rssi, snr, path]) => ({
          observer: sites[site], second, rssi, snr, path,
        })),
      })),
    };
  }

  return [
    channel('public', 'Public', 'mint', [
      ['16:32', 'Klee', 'Ist jemand am Nordring unterwegs? Ich prüfe heute die kleine Antenne am Handgerät.', 1, '2026-11-29'],
      ['16:38', 'Mira', 'Bin noch am Hafen. Morgen kann ich am Nordring mithören.', 2, '2026-11-29'],
      ['16:40', 'Klee', 'Passt, ich melde mich dann vom Steg.', 1, '2026-11-29'],
      ['08:09', 'Mira', 'Moin! Observer am Hafen läuft seit heute wieder mit eigener Antenne.', 2],
      ['08:15', 'Jaro', 'Guten Morgen zusammen. Empfang aus dem Nordring ist gerade deutlich ruhiger.', 1],
      ['08:36', 'Klee', 'Bin jetzt am Kanal, ungefähr auf Höhe der Schleuse. Geht das schon über Nordring?', 2],
      ['08:37', 'Jaro', 'Hier ist die Nachricht angekommen. Ich sehe einen Hop.', 1],
      ['09:03', 'Mira', 'Ich gehe kurz mit dem Handgerät raus und melde mich vom Deich.', 2],
      ['09:12', 'Klee', 'Jetzt am alten Steg. Zwei Meldungen kamen hier mit demselben Pfad an.', 1],
      ['09:24', 'Jaro', 'Nordring ist bei mir stabil. Gerade auch den Umweg über das Depot gesehen.', 1],
      ['09:28', 'Mira', 'Test vom Deich. Der kleine Repeater am Hafen ist wieder erreichbar.', 0],
    ]),
    channel('radio', 'Funktechnik', 'blue', [
      ['08:18', 'Nika', 'Ich vergleiche heute die kurze Stabantenne mit dem Dipol.', 2],
      ['09:14', 'Nika', 'Mit dem Dipol liegen die Werte etwa 4 dB höher. Ich messe später noch einmal.'],
    ]),
    channel('city', 'Stadtmesh', 'violet', [
      ['08:45', 'Ivo', 'Wer hört den Knoten an der alten Feuerwache?'],
      ['08:51', 'Ivo', 'Der Knoten am Wasserturm hört Richtung Innenstadt wieder mit.', 0],
    ]),
    channel('coast', 'Küste & Deich', 'blue', [
      ['08:32', 'Lina', 'Vom Süddeich geht es heute bis zum Hafen durch.'],
    ]),
    channel('repeaters', 'Repeater', 'sand', [
      ['08:16', 'Jaro', 'Akku am Depot getauscht. Der nächste Test kann raus.', 0],
    ]),
    channel('field', 'Unterwegs', 'mint', [
      ['07:58', 'Lina', 'Melde mich nachher vom Radweg an der Schleuse.', 2],
    ]),
    channel('workshop', 'Werkbank', 'violet', [
      ['07:40', 'Nika', 'Die neue Halterung passt. Ich bringe morgen zwei mit.'],
    ]),
    channel('radio-check', 'Funkproben', 'sand', [
      ['20:11', 'Klee', 'Letzter Durchgang für heute. Danke fürs Mithören!', 0, '2026-11-29'],
    ]),
    channel('local', 'Nachbarschaft', 'mint', [
      ['18:46', 'Ivo', 'Bin morgen ab neun wieder am Knoten im Viertel.', 2, '2026-11-29'],
    ]),
    channel('portable', 'Portable', 'blue', [
      ['17:23', 'Mira', 'Der Aufbau am Feldweg hat auch bei Wind gehalten.', 1, '2026-11-29'],
    ]),
  ];
})();
