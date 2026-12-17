// The network view uses the existing public archive timeline and WebSocket snapshot.
const networkDashboard = (() => {
  const panel = document.getElementById('panel-dashboard');
  const el = id => document.getElementById('dash-' + id);
  const number = new Intl.NumberFormat('de-DE', {useGrouping: 'always'});
  const fmt = n => Number.isFinite(n) ? number.format(n) : '—';
  const time = stamp => new Date(stamp * 1000).toLocaleTimeString('de-DE', {hour:'2-digit', minute:'2-digit'});
  const date = stamp => new Date(stamp * 1000).toLocaleString('de-DE', {dateStyle:'short', timeStyle:'short'});
  let timer, request, nextRead = 0, series, selection, lastStations, lastTypes;
  const visible = () => !panel.hidden && !document.hidden;
  function put(id, value) {
    const node = el(id);
    if (node.textContent !== value) node.textContent = value;
  }

  function live() {
    const data = displayedStatus;
    const online = socket?.readyState === WebSocket.OPEN;
    const stream = !online ? 'WebSocket getrennt' : data.connected == null ? 'Warte auf Daten …'
      : data.connected ? 'MQTT verbunden' : 'MQTT getrennt';
    put('stream', paused ? 'Ansicht pausiert' : stream);
    el('stream').classList.toggle('dash-ok', !paused && online && Boolean(data.connected));
    if (data.received == null) return;
    put('received', fmt(data.received));
    put('saved', fmt(data.archive?.saved) + ' seit Start archiviert');
    const warnings = [];
    if (data.dropped) warnings.push(fmt(data.dropped) + ' bei Überlast verworfen');
    if (data.archive?.dropped) warnings.push(fmt(data.archive.dropped) + ' beim Archivieren verworfen');
    if (data.archive?.error) warnings.push('Archivfehler: ' + data.archive.error);
    put('warning', warnings.join(' · '));
    el('warning').hidden = !warnings.length;

    const now = Date.now();
    const stations = Object.entries(data.observer_activity || {})
      .filter(([id, contact]) => id && now - contact.last_contact * 1000 <= observerActivityLimits.visibleMs)
      .map(([id, contact]) => ({id, ...contact, active: now - contact.last_contact * 1000 < observerActivityLimits.activeMs}))
      .sort((a, b) => b.last_contact - a.last_contact);
    put('active', fmt(stations.filter(item => item.active).length));
    put('contacts', 'Unter 15 min · ' + fmt(stations.length) + ' in 24 h');
    const preview = stations.slice(0, 8);
    const signature = JSON.stringify(preview);
    if (lastStations !== signature) {
      lastStations = signature;
      const rows = preview.map(item => {
        const row = text('div', '', 'dash-station');
        const label = {origin_id: observerDisplayId(item.id), origin: item.origin};
        row.title = observerLabel(label);
        row.append(text('span', observerLabel(label, true)),
          text('span', item.active ? 'Aktiv' : 'Offline', item.active ? 'dash-ok' : ''),
          text('time', date(item.last_contact)));
        return row;
      });
      el('stations').replaceChildren(...(rows.length ? rows : ['Keine bekannten Observer im Zeitfenster.']));
    }
    const types = new Map();
    for (const group of displayedGroups) {
      const type = group.latest.decoded.payload_name || 'Unbekannt';
      types.set(type, (types.get(type) || 0) + 1);
    }
    put('groups', fmt(displayedGroups.length));
    put('buffer', 'Im Live-Puffer · ' + fmt(types.size) + ' Pakettypen');
    const sorted = [...types].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const typeSignature = JSON.stringify(sorted);
    if (lastTypes !== typeSignature) {
      lastTypes = typeSignature;
      const rows = sorted.map(([type, count]) => {
        const row = text('div', '', 'dash-type');
        const track = text('div', '');
        const bar = text('span', '');
        bar.style.width = 100 * count / displayedGroups.length + '%';
        track.append(bar);
        row.append(text('span', type), track, text('span', fmt(count)));
        return row;
      });
      el('types').replaceChildren(...(rows.length ? rows : ['Keine Paketgruppen im Puffer.']));
    }
  }

  function choose(index) {
    const {start, end, counts} = series;
    const width = (end - start) / counts.length;
    const from = start + index * width, to = from + width;
    for (const [i, button] of Array.from(el('chart').children).entries()) {
      button.setAttribute('aria-pressed', String(i === index));
    }
    selection = index;
    put('range', date(from) + ' – ' + time(to) + ' · ' + fmt(counts[index]) + ' Empfänge');
    // Archive searches include their upper bound. Only the last timeline bucket does too.
    const until = index === counts.length - 1 ? end : to - 0.000001;
    el('archive').href = '/archive#search?' + new URLSearchParams({since: from, until});
    el('archive').hidden = false;
  }

  function draw(data) {
    const {start, end, counts} = data;
    if (!Array.isArray(counts) || counts.length !== 24 || !counts.every(n => Number.isSafeInteger(n) && n >= 0)
        || !Number.isFinite(start) || !Number.isFinite(end) || end <= start) throw Error();
    series = data;
    const sum = values => values.reduce((a, b) => a + b, 0);
    const first = sum(counts.slice(0, 12)), second = sum(counts.slice(12));
    const max = Math.max(...counts);
    const width = (end - start) / counts.length;
    put('total', fmt(first + second));
    put('window', (end - start) / 3600 + ' h · inkl. Wiederholungen');
    put('trend', 'Erste Hälfte ' + fmt(first) + ' → zweite Hälfte ' + fmt(second));
    put('status', `${width / 60} Minuten je Balken · Maximum ${fmt(max)} · Ortszeit · Stand ${date(end)}`);
    const chart = el('chart');
    counts.forEach((value, i) => {
      let button = chart.children[i];
      if (!button) {
        button = text('button', '');
        button.type = 'button';
        button.append(text('span', ''));
        button.onclick = () => choose(i);
        chart.append(button);
      }
      button.title = date(start + i * width) + ' – ' + time(start + (i + 1) * width) + ' · ' + fmt(value) + ' Empfänge';
      button.setAttribute('aria-label', button.title);
      button.firstChild.style.height = (max ? 100 * value / max : 0) + '%';
      button.firstChild.hidden = !value;
    });
    el('axis').replaceChildren(...[0, 6, 12, 18, 24].map(i => text('span', time(start + i * width))));
    choose(selection ?? counts.indexOf(max));
  }

  async function refresh() {
    if (!visible() || paused || request || Date.now() < nextRead) return;
    if (!series) put('status', 'Archiv wird geladen …');
    const controller = request = new AbortController();
    const end = Math.floor(Date.now() / 60000) * 60;
    const params = new URLSearchParams({timeline: true, since: end - Number(el('period').value) * 3600, until: end});
    const timeout = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch('/api/archive?' + params, {signal: controller.signal});
      if (!response.ok) throw Error();
      const data = await response.json();
      if (request === controller && visible() && !paused) draw(data);
    } catch {
      if (request === controller) put('status', 'Verlauf nicht verfügbar · neuer Versuch in einer Minute.' +
        (series ? ' Letzter Stand: ' + date(series.end) : ''));
    } finally {
      clearTimeout(timeout);
      if (request === controller) {
        request = null;
        nextRead = Date.now() + 60000;
      }
    }
  }

  function sync() {
    clearInterval(timer);
    if (!visible() || paused) {
      request?.abort();
      request = null;
      if (visible()) {
        put('stream', 'Ansicht pausiert');
        el('stream').classList.remove('dash-ok');
        if (!series) put('status', 'Zum Laden der Archivdaten die Ansicht fortsetzen.');
      }
      el('period').disabled = paused;
      return;
    }
    el('period').disabled = false;
    live();
    refresh();
    timer = setInterval(() => { live(); refresh(); }, 2000);
  }
  el('period').onchange = () => {
    request?.abort();
    request = series = selection = null;
    nextRead = 0;
    el('chart').replaceChildren();
    el('axis').replaceChildren();
    el('archive').hidden = true;
    put('total', '—');
    put('window', 'Inklusive Wiederholungen');
    put('trend', '');
    put('range', '');
    refresh();
  };
  panel.addEventListener('click', event => {
    const link = event.target.closest('a');
    if (!link || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    history.pushState(null, '', link.href);
    showLocationTab();
  });
  document.addEventListener('visibilitychange', sync);
  return {sync};
})();
