function observerDisplayId(value) {
  return /^[a-f0-9]{64}$/i.test(value) ? value.toUpperCase() : value;
}
function observerLabel(packet, compact = false) {
  if (!packet.origin_id) return packet.origin ? `${packet.origin} (ohne Observer-ID)` : 'Unzugeordnet (ohne Observer-ID)';
  const identity = compact ? packet.origin_id.slice(0, 6) : packet.origin_id;
  return packet.origin ? `${packet.origin} [${identity}]` : identity;
}
let observersLoading = false, observerData = null;
let observerRendered, observerOptionsRendered, observerRenderedCount = 0, observerCoverage = '';
const observerEast = document.getElementById('observer-east');
const observerWest = document.getElementById('observer-west');
const observerFilter = document.getElementById('observer-filter');
let observerSelection = {};
try { observerSelection = JSON.parse(localStorage.getItem('onair-observers') || '{}') || {}; } catch (_) {}

function renderObservers() {
  if (!observerData) return;
  const east = observerEast.value, west = observerWest.value;
  const result = document.getElementById('observers-results');
  const message = document.getElementById('observers-status');
  const unknown = observerData.observers.find(o => o.origin_id == null)?.count || 0;
  const suffix = ` · ${unknown} RX ohne Observer-ID im Archiv · Aktualisierung alle 5 Sekunden`;
  const signature = JSON.stringify([observerData, east, west, observerFilter.value]);
  const unchanged = signature === observerRendered;
  const showCount = count => { message.textContent = `${count} Nodes / Hop-Kennungen · ${observerCoverage} · Stand: ${new Date().toLocaleTimeString('de-DE')}` + suffix; };
  if (!unchanged) result.replaceChildren();
  if (!east || !west || east === west) {
    observerRendered = signature;
    message.textContent = 'Bitte zwei unterschiedliche Observer für Observer A und B auswählen.' + suffix;
    return;
  }
  if (unchanged) { showCount(observerRenderedCount); return; }
  const table = text('table', '', 'ui-table');
  const head = text('thead', ''), headings = text('tr', '');
  for (const label of ['Node', 'Gesehen', `Observer A · ${observerEast.selectedOptions[0].textContent}`, `Observer B · ${observerWest.selectedOptions[0].textContent}`]) {
    const cell = text('th', label); cell.scope = 'col'; headings.append(cell);
  }
  head.append(headings); table.append(head);
  const body = text('tbody', '');
  let count = 0;
  const coverage = {both: 0, east: 0, west: 0};
  for (const item of observerData.items) {
    const a = item.observers.find(o => o.origin_id === east);
    const b = item.observers.find(o => o.origin_id === west);
    if (!a && !b) continue;
    const visibility = a && b ? 'both' : a ? 'east' : 'west';
    coverage[visibility]++;
    if (observerFilter.value !== 'all' && observerFilter.value !== visibility) continue;
    count++;
    const row = text('tr', '');
    const shortHash = item.id.slice(0, 6);
    const label = item.name === item.id ? shortHash
      : item.name.endsWith(`[${item.id}]`)
        ? `${item.name.slice(0, -(item.id.length + 2))}[${shortHash}]` : item.name;
    const name = text('td', label);
    name.title = `Kennung: ${item.id} · Empfangene Kennungen: ${item.tokens.join(', ')}`;
    row.append(name, text('td', {both: 'Von beiden', east: 'Nur A', west: 'Nur B'}[visibility]));
    for (const reception of [a, b]) {
      const cell = text('td', '');
      if (!reception) cell.textContent = 'nicht gesehen';
      else {
        const snr = reception.best_snr;
        cell.append(text('strong', `${snr == null ? '—' : (snr >= 0 ? '+' : '') + snr.toFixed(1)} dB / ${reception.count.toLocaleString('de-DE')} RX`));
        cell.append(text('div', `Bester RSSI: ${measurement(reception.best_rssi, 'dBm')}`, 'muted'));
        cell.append(text('div', `Zuletzt: ${new Date(reception.last_seen * 1000).toLocaleString('de-DE')}`, 'muted'));
      }
      row.append(cell);
    }
    body.append(row);
  }
  table.append(body); result.append(table);
  observerRendered = signature;
  observerCoverage = `Gesamt: ${coverage.both} gemeinsam · ${coverage.east} nur A · ${coverage.west} nur B`;
  observerRenderedCount = count;
  showCount(count);
}
async function loadObservers() {
  if (observersLoading || paused) return;
  observersLoading = true;
  try {
    const response = await fetch('/api/observer-comparison');
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (paused) return;
    observerData = data;
    const optionsSignature = JSON.stringify(data.observers.map(o => [o.origin_id, o.origin]));
    if (optionsSignature !== observerOptionsRendered) {
      for (const [side, select] of [['east', observerEast], ['west', observerWest]]) {
        const selected = select.value || observerSelection[side] || '';
        select.replaceChildren(text('option', 'Observer auswählen …'));
        select.firstChild.value = '';
        for (const observer of data.observers) {
          if (!observer.origin_id) continue;
          const option = text('option', observerLabel({...observer, origin_id: observerDisplayId(observer.origin_id)}, true));
          option.title = observerLabel(observer);
          option.value = observer.origin_id; select.append(option);
        }
        select.value = /^[a-f0-9]{64}$/i.test(selected) ? selected.toLowerCase() : selected;
        if (select.selectedIndex < 0) select.value = '';
      }
      observerOptionsRendered = optionsSignature;
    }
    renderObservers();
  } catch (error) {
    document.getElementById('observers-status').textContent = `Vergleich konnte nicht geladen werden: ${error.message}. Erneuter Versuch in 5 Sekunden; vorhandene Werte bleiben stehen.`;
  } finally { observersLoading = false; }
}
document.getElementById('observers-select').onsubmit = event => event.preventDefault();
for (const select of [observerEast, observerWest, observerFilter]) select.addEventListener('change', () => {
  observerSelection = {east: observerEast.value, west: observerWest.value};
  try { localStorage.setItem('onair-observers', JSON.stringify(observerSelection)); } catch (_) {}
  renderObservers();
});
setInterval(() => { if (!document.getElementById('panel-observers').hidden) loadObservers(); }, 5000);

document.getElementById('observer-search').addEventListener('input', () => filterObserverCards());
for (const id of ['observer-contact', 'observer-profile']) {
  document.getElementById(id).addEventListener('change', () => filterObserverCards());
}
document.getElementById('observer-clear').addEventListener('click', () => {
  for (const id of ['observer-search', 'observer-contact', 'observer-profile']) {
    document.getElementById(id).value = '';
  }
  observerPair.clear();
  filterObserverCards();
});
document.getElementById('observer-compare').addEventListener('click', () => {
  const [east, west] = observerPair;
  if (!east || !west) return;
  observerSelection = {east, west};
  observerEast.value = observerWest.value = '';
  observerFilter.value = 'all';
  observerOptionsRendered = null;
  observerData = null;
  observerRendered = null;
  document.getElementById('observers-results').replaceChildren();
  document.getElementById('observers-status').textContent = paused
    ? 'Für den Archivvergleich die Ansicht fortsetzen.' : 'Archivvergleich wird geladen …';
  try { localStorage.setItem('onair-observers', JSON.stringify(observerSelection)); } catch (_) {}
  selectTab(document.getElementById('tab-observers'));
});
