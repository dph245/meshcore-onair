const repeaterViews = new Map();
const repeaterChoices = new Map();
let selectedRepeaters = null; // null shows all, a Set selects individual repeaters.
const repeaterTimeFormat = new Intl.DateTimeFormat('de-DE', {
  day: 'numeric', month: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit',
});
const repeaterHistoryObserver = typeof IntersectionObserver === 'undefined' ? null
  : new IntersectionObserver(entries => {
    for (const entry of entries) {
      const view = repeaterViews.get(entry.target.dataset.identity);
      if (view?.history !== entry.target) continue;
      view.nearViewport = entry.isIntersecting;
      if (view.nearViewport) loadRepeaterHistory(view);
    }
  }, {rootMargin: '160px 0px'});

function updateRepeaterSelection() {
  let visible = 0;
  for (const [id, view] of repeaterViews) {
    view.element.hidden = selectedRepeaters !== null && !selectedRepeaters.has(id);
    if (!view.element.hidden) {
      visible += 1;
      loadRepeaterHistory(view);
    }
  }
  for (const [id, button] of repeaterChoices) {
    button.setAttribute('aria-pressed', id === 'all'
      ? selectedRepeaters === null : selectedRepeaters === null || selectedRepeaters.has(id));
  }
  document.getElementById('repeaters-selection-empty').hidden = !repeaterViews.size || visible > 0;
}

function renderRepeaterChoices(items) {
  const choices = document.getElementById('repeaters-selection');
  const entries = [{id: 'all', name: 'Alle'}, ...items];
  for (const [id, button] of repeaterChoices) {
    if (!entries.some(item => item.id === id)) {
      button.remove();
      repeaterChoices.delete(id);
    }
  }
  entries.forEach((item, index) => {
    let button = repeaterChoices.get(item.id);
    if (!button) {
      button = text('button', '', 'ui-control');
      button.type = 'button';
      button.addEventListener('click', () => {
        if (item.id === 'all') selectedRepeaters = null;
        else if (selectedRepeaters === null) selectedRepeaters = new Set([item.id]);
        else if (selectedRepeaters.has(item.id)) selectedRepeaters.delete(item.id);
        else selectedRepeaters.add(item.id);
        updateRepeaterSelection();
      });
      repeaterChoices.set(item.id, button);
    }
    button.textContent = item.name;
    button.title = item.id === 'all' ? 'Alle Repeater anzeigen' : `${item.name} · ${item.id}`;
    if (choices.children[index] !== button) choices.insertBefore(button, choices.children[index] || null);
  });
  choices.hidden = !items.length;
  updateRepeaterSelection();
}

function repeaterView(item) {
  let view = repeaterViews.get(item.id);
  if (!view) {
    const element = text('article', '', 'repeater-entry');
    const overview = text('div', '', 'repeater-row');
    const history = text('div', '', 'repeater-history');
    const label = text('label', 'RSSI-Verlauf · Zeitraum ');
    const select = text('select', '', 'ui-control');
    for (const [value, title] of [[1, 'Letzte Stunde'], [3, '3 Stunden'], [24, '24 Stunden'], [168, '7 Tage'], [0, 'Gesamtes Archiv']]) {
      const option = text('option', title);
      option.value = value;
      select.append(option);
    }
    select.value = '24';
    label.append(select);
    const message = text('p', '', 'muted');
    message.setAttribute('role', 'status');
    const plot = text('div', '', 'noise-scroll');
    const tooltip = text('p', 'Messpunkt berühren, mit der Maus zeigen oder per Tab auswählen.', 'muted repeater-tooltip');
    history.append(label, message, plot, tooltip);
    element.append(overview, history);
    view = {element, overview, history, select, message, plot, tooltip, item, cache: new Map(),
      nearViewport: !repeaterHistoryObserver};
    repeaterViews.set(item.id, view);
    if (repeaterHistoryObserver) {
      history.dataset.identity = item.id;
      repeaterHistoryObserver.observe(history);
    }
    select.addEventListener('change', () => {
      view.loading?.controller.abort();
      view.loading = null;
      loadRepeaterHistory(view, true);
    });
  }
  view.item = item;
  return view;
}

function repeaterHistoryVisible(view, explicit = false) {
  return !paused && !document.getElementById('panel-repeaters').hidden &&
    !view.element.hidden && view.element.isConnected && (explicit || view.nearViewport);
}

async function loadRepeaterHistory(view, explicit = false) {
  if (!repeaterHistoryVisible(view, explicit)) return;
  const hours = view.select.value;
  const revision = JSON.stringify([view.item.count, view.item.tokens]);
  const cached = view.cache.get(hours);
  const started = performance.now();
  if (cached?.revision === revision && started < cached.expires) {
    showRepeaterHistory(view, cached.result);
    return;
  }
  if (view.loading) return;
  const request = {controller: new AbortController()};
  view.loading = request;
  view.message.textContent = 'RSSI-Verlauf wird geladen …';
  try {
    const query = new URLSearchParams({identity: view.item.id, hours, compact: 'true'});
    const response = await fetch(`/api/repeater-history?${query}`, {signal: request.controller.signal});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const result = await response.json();
    if (view.loading !== request || !view.element.isConnected) return;
    if (result.points) {
      result.items = result.points.map(([received, rssi, observer]) => {
        const [origin_id, origin] = result.observers[observer];
        return {received, rssi, origin_id, origin};
      });
      delete result.points;
      delete result.observers;
    }
    // Count changes cover new receptions (including late arrivals). The oldest
    // retained point determines when an otherwise unchanged time window expires.
    const expires = result.valid_for === null ? Infinity : started + (result.valid_for ?? 60) * 1000;
    view.cache.delete(hours);
    view.cache.set(hours, {revision, expires, result});
    if (view.cache.size > 2) view.cache.delete(view.cache.keys().next().value);
    if (repeaterHistoryVisible(view, explicit)) showRepeaterHistory(view, result);
  } catch (error) {
    if (view.loading === request) view.message.textContent = `Verlauf konnte nicht geladen werden: ${error.message}. Automatischer erneuter Versuch folgt.`;
  } finally {
    if (view.loading === request) view.loading = null;
  }
}

function showRepeaterHistory(view, result) {
  const {items, sampled, total} = result;
  const previous = view.displayed?.items;
  if (view.chartName !== view.item.name || items.length !== previous?.length ||
      (items !== previous && items.some((p, i) => p.received !== previous[i].received || p.rssi !== previous[i].rssi ||
        p.origin_id !== previous[i].origin_id || p.origin !== previous[i].origin))) {
    renderRepeaterHistory(view, items);
  }
  view.displayed = result;
  view.chartName = view.item.name;
  const message = items.length
    ? `${sampled ? `${items.length} dargestellte Punkte aus ${total} Messwerten · gesamter Zeitraum, je Observer zeitlich verdichtet (erster/letzter Wert und Min/Max)` : `${items.length} Messwerte`} · lokale Empfangszeit · RSSI in dBm`
    : 'Keine RSSI-Messwerte in diesem Zeitraum archiviert.';
  if (view.message.textContent !== message) view.message.textContent = message;
}

function renderRepeaterHistory(view, samples) {
  view.tooltip.textContent = 'Messpunkt berühren, mit der Maus zeigen oder per Tab auswählen.';
  if (!samples.length) {
    view.plot.replaceChildren();
    return;
  }
  const svg = (tag, attributes, content) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    if (content != null) node.textContent = content;
    return node;
  };
  const chart = svg('svg', {viewBox: '0 0 1000 240', class: 'repeater-chart', role: 'group',
    'aria-label': `RSSI-Verlauf für ${view.item.name}`});
  const start = samples[0].received, end = samples[samples.length - 1].received;
  const low = Math.min(...samples.map(p => p.rssi)) - 2;
  const high = Math.max(...samples.map(p => p.rssi)) + 2;
  const x = time => end === start ? 520 : 64 + (time - start) / (end - start) * 912;
  const y = value => 196 - (value - low) / (high - low) * 176;
  const tick = Math.max(1, Math.ceil((high - low) / 6));
  for (let value = Math.ceil(low / tick) * tick; value <= high; value += tick) {
    chart.append(svg('line', {x1: 64, x2: 976, y1: y(value), y2: y(value), class: 'noise-grid'}));
    chart.append(svg('text', {x: 54, y: y(value) + 4, 'text-anchor': 'end'}, value));
  }
  chart.append(svg('text', {x: 12, y: 12}, 'dBm'));
  const timeLabel = time => repeaterTimeFormat.format(time * 1000);
  chart.append(svg('text', {x: 64, y: 225}, timeLabel(start)));
  if (end !== start) chart.append(svg('text', {x: 976, y: 225, 'text-anchor': 'end'}, timeLabel(end)));
  const series = new Map();
  for (const sample of samples) {
    const identity = sample.origin_id || null;
    if (!series.has(identity)) series.set(identity, []);
    series.get(identity).push(sample);
  }
  const legend = text('div', '', 'repeater-legend');
  const colors = ['var(--accent)', 'var(--blue)', 'var(--warning)', 'var(--purple)', 'var(--strong)'];
  for (const [index, identity] of [...series.keys()].sort().entries()) {
    const readings = series.get(identity);
    const observer = identity ? observerLabel(readings[readings.length - 1], true) : 'Unzugeordnet (ohne Observer-ID)';
    const colorIndex = index % colors.length;
    const color = `var(--repeater-series-${colorIndex + 1}, ${colors[colorIndex]})`;
    const dash = ['', '8 4', '2 4', '8 3 2 3'][Math.floor(index / colors.length) % 4];
    const entry = text('span', '', 'repeater-legend-entry');
    const swatch = svg('svg', {width: 32, height: 12, 'aria-hidden': 'true'});
    const line = svg('line', {x1: 0, x2: 32, y1: 6, y2: 6, 'stroke-width': 2, 'stroke-dasharray': dash});
    line.style.stroke = color;
    swatch.append(line);
    entry.append(swatch, text('span', observer));
    legend.append(entry);
    const path = svg('path', {d: readings.map((p, i) => `${i ? 'L' : 'M'} ${x(p.received)} ${y(p.rssi)}`).join(' '), class: 'noise-step', 'stroke-dasharray': dash});
    path.style.stroke = color;
    chart.append(path);
    for (const sample of readings) {
      const label = `${sample.origin_id ? observerLabel(sample, true) : observer} · ${timeLabel(sample.received)} · ${sample.rssi} dBm`;
      const point = svg('circle', {cx: x(sample.received), cy: y(sample.rssi), r: 3.5,
        tabindex: 0, class: 'noise-point', 'aria-label': label});
      point.style.stroke = color;
      point.append(svg('title', {}, label));
      chart.append(point);
    }
  }
  const showPoint = event => {
    const point = event.target.closest('.noise-point');
    if (point) view.tooltip.textContent = point.getAttribute('aria-label');
  };
  for (const event of ['pointerover', 'focusin', 'click']) chart.addEventListener(event, showPoint);
  view.plot.replaceChildren(legend, chart);
}

function renderRepeaterSignal(sample) {
  const position = value => `${Math.max(0, Math.min(100, (value + 140) / 120 * 100))}%`;
  const signal = text('div', '', 'repeater-signal');
  signal.append(text('div', observerLabel(sample, true), 'repeater-observer'));
  signal.title = observerLabel(sample);
  signal.append(text('div', `RSSI ${measurement(sample.rssi, 'dBm')}`, 'repeater-reading'));
  const track = text('div', '', 'signal-track');
  track.setAttribute('role', 'img');
  track.setAttribute('aria-label', `RSSI ${measurement(sample.rssi, 'dBm')}, Minimum ${measurement(sample.min_rssi, 'dBm')}, Maximum ${measurement(sample.max_rssi, 'dBm')}`);
  if (sample.rssi != null) {
    const fill = text('span', '', 'signal-fill');
    fill.style.width = position(sample.rssi);
    track.append(fill);
  }
  for (const [field, title] of [['min_rssi', 'Minimum'], ['max_rssi', 'Maximum']]) {
    if (sample[field] == null) continue;
    const marker = text('span', '', `signal-marker ${field}`);
    marker.style.left = position(sample[field]);
    marker.title = `${title}: ${measurement(sample[field], 'dBm')}`;
    track.append(marker);
  }
  signal.append(track);
  signal.append(text('div', `Min ${measurement(sample.min_rssi, 'dBm')} · Max ${measurement(sample.max_rssi, 'dBm')}`, 'muted'));
  signal.append(text('div', `Zuletzt: ${new Date(sample.last_seen * 1000).toLocaleString('de-DE')}`, 'muted'));
  return signal;
}
