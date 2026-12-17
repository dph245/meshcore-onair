const repeaterViews = new Map();
let requestedRepeater = null;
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

function repeaterObserverCount(item) {
  return new Set((item.observers || []).map(o => o.origin_id?.toUpperCase()).filter(Boolean)).size;
}

function repeaterMatches(item, query, scope) {
  if (scope === 'multi' && repeaterObserverCount(item) < 2) return false;
  if (scope === 'key' && item.id.length !== 64) return false;
  if (scope === 'hop' && item.id.length === 64) return false;
  return !query || [item.name, item.id, ...(item.tokens || []),
    ...(item.observers || []).flatMap(o => [o.origin, o.origin_id])]
    .some(value => value?.toLowerCase().includes(query));
}

function resetRepeaterFilters() {
  requestedRepeater = null;
  document.getElementById('repeater-query').value = '';
  document.getElementById('repeater-scope').value = '';
  selectedRepeaters = null;
}

function updateRepeaterSelection() {
  const archived = archivedRepeaterPicker.value;
  const query = (document.getElementById('repeater-query').value || '').trim().toLowerCase();
  const scope = document.getElementById('repeater-scope').value;
  let visible = 0, matches = 0;
  for (const [id, view] of repeaterViews) {
    const match = !view.isArchived && (requestedRepeater
      ? id.toLowerCase() === requestedRepeater : repeaterMatches(view.item, query, scope));
    if (match) matches++;
    const choice = repeaterChoices.get(id);
    if (choice) choice.hidden = !match;
    view.element.hidden = archived ? id !== archived : !match || (selectedRepeaters !== null && !selectedRepeaters.has(id));
    if (!view.element.hidden) {
      visible++;
      loadRepeaterHistory(view);
    }
  }
  for (const [id, button] of repeaterChoices) {
    button.setAttribute('aria-pressed', !archived && (id === 'all'
      ? selectedRepeaters === null : selectedRepeaters === null || selectedRepeaters.has(id)));
  }
  const empty = document.getElementById('repeaters-selection-empty');
  empty.hidden = (!requestedRepeater && !repeaterViews.size) || visible > 0;
  empty.textContent = requestedRepeater && !matches ? 'Keine direkten Empfänge für diesen Public Key im Archiv.'
    : matches ? 'Keine Repeater ausgewählt. Wähle einen Treffer oder „Alle“.'
    : 'Keine Treffer. Suche oder Empfangsfilter ändern.';
  const total = document.getElementById('repeater-total');
  const summary = archived ? 'Archivansicht' : `Angezeigt: ${visible} von ${matches} Treffern`;
  if (total.textContent !== summary) total.textContent = summary;
}

function renderRepeaterChoices(items) {
  const choices = document.getElementById('repeaters-selection');
  const entries = [{id: 'all', name: 'Alle'}, ...items];
  const ids = new Set(entries.map(item => item.id));
  for (const [id, button] of repeaterChoices) {
    if (!ids.has(id)) {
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
        const fromArchive = !!archivedRepeaterPicker.value;
        if (requestedRepeater) resetRepeaterFilters();
        if (item.id === 'all') selectedRepeaters = null;
        else if (fromArchive || selectedRepeaters === null) selectedRepeaters = new Set([item.id]);
        else if (selectedRepeaters.has(item.id)) selectedRepeaters.delete(item.id);
        else selectedRepeaters.add(item.id);
        if (fromArchive) {
          archivedRepeaterPicker.value = '';
          renderRepeaterResults();
        } else {
          updateRepeaterSelection();
        }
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

function repeaterView(item, isArchived) {
  let view = repeaterViews.get(item.id);
  if (!view) {
    const element = text('article', '', 'repeater-entry');
    const overview = text('div', '', 'repeater-row');
    const history = text('div', '', 'repeater-history');
    const controls = text('div', '', 'repeater-history-controls');
    const label = text('label', 'RSSI-Verlauf · Zeitraum ');
    const select = text('select', '', 'ui-control repeater-period');
    for (const [value, title] of [[1, 'Letzte Stunde'], [3, '3 Stunden'], [24, '24 Stunden'],
      [168, '7 Tage'], [0, 'Gesamtes Archiv'], ['custom', 'Von–bis']]) {
      const option = text('option', title);
      option.value = value;
      select.append(option);
    }
    select.value = isArchived ? '0' : '24';
    label.append(select);
    const filterLabel = text('label', 'Observer ');
    const observerFilter = text('select', '', 'ui-control repeater-observer-filter');
    observerFilter.setAttribute('aria-label', 'Observer im RSSI-Verlauf');
    observerFilter.append(new Option('Alle Observer', ''));
    observerFilter.disabled = true;
    filterLabel.append(observerFilter);
    const fullKey = item.id.length === 64;
    const action = text('button', fullKey ? 'Auf Karte anzeigen' : 'Präfix untersuchen', 'ui-control');
    action.type = 'button';
    action.addEventListener('click', () => {
      if (fullKey) openMapRepeater(view.item.id, view.item.name);
      else {
        window.PrefixExplorer.setPrefix(view.item.id);
        selectTab(document.getElementById('tab-prefix-explorer'));
      }
    });
    controls.append(label, filterLabel, action);
    const message = text('p', '', 'muted');
    message.setAttribute('role', 'status');
    const plot = text('div', '', 'noise-scroll');
    const tooltip = text('p', 'Messpunkt berühren, mit der Maus zeigen oder per Tab auswählen.', 'muted repeater-tooltip');
    history.append(controls, message, plot, tooltip);
    element.append(overview, history);
    view = {element, overview, history, select, observerFilter, message, plot, tooltip, item, cache: new Map(),
      nearViewport: !repeaterHistoryObserver, cancelEvidence: []};
    if (fullKey) {
      history.append(repeaterEvidence(view, 'rf-neighbors', 'RF-Nachbarn · Berichte', renderRepeaterRF),
        repeaterEvidence(view, 'trace', 'TRACE · letzte 7 Tage', renderRepeaterTrace));
    } else {
      history.append(text('div', 'RF-Nachbarn und TRACE benötigen einen vollständigen Public Key.', 'muted'));
    }
    history.insertBefore(repeaterRangeForm(view), message);
    observerFilter.addEventListener('change', () => {
      if (view.displayed && !view.loading) showRepeaterHistory(view, view.displayed);
    });
    repeaterViews.set(item.id, view);
    if (repeaterHistoryObserver) {
      history.dataset.identity = item.id;
      repeaterHistoryObserver.observe(history);
    }
  }
  view.item = item;
  view.isArchived = isArchived;
  return view;
}

function repeaterRangeForm(view) {
  const form = text('form', '', 'repeater-range');
  form.hidden = true;
  const dateField = caption => {
    const label = text('label', caption);
    const input = text('input', '', 'ui-control');
    input.type = 'datetime-local';
    input.required = true;
    label.append(input);
    form.append(label);
    return input;
  };
  const from = dateField('Von (einschließlich)');
  const to = dateField('Bis (ausschließlich)');
  form.append(text('button', 'Anwenden', 'ui-control'));
  const localValue = milliseconds => {
    const date = new Date(milliseconds);
    return new Date(milliseconds - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  };
  const restart = () => {
    view.loading?.controller.abort();
    view.loading = null;
    loadRepeaterHistory(view, true);
  };
  view.select.addEventListener('change', () => {
    form.hidden = view.select.value !== 'custom';
    if (!form.hidden && !from.value && !to.value) {
      const last = view.isArchived ? view.item.last_seen * 1000 : Date.now();
      const end = (Math.floor(last / 60000) + 1) * 60000;
      from.value = localValue(end - 86400000);
      to.value = localValue(end);
    }
    if (!form.hidden && !view.range) {
      showRepeaterHistory(view, {items: [], range: null});
      view.message.textContent = 'Zeitraum wählen und anwenden. Die Angaben verwenden lokale Empfangszeit.';
    }
    restart();
  });
  form.addEventListener('input', () => to.setCustomValidity(''));
  form.addEventListener('submit', event => {
    event.preventDefault();
    const start = new Date(from.value).getTime() / 1000;
    const end = new Date(to.value).getTime() / 1000;
    if (!(start >= 0 && end <= 4102444800 && end > start)) {
      to.setCustomValidity('Von und Bis prüfen. Bis muss nach Von liegen.');
      to.reportValidity();
      return;
    }
    if (localValue(start * 1000) !== from.value || localValue(end * 1000) !== to.value) {
      to.setCustomValidity('Die gewählte lokale Uhrzeit existiert wegen der Zeitumstellung nicht.');
      to.reportValidity();
      return;
    }
    view.range = {start, end};
    restart();
  });
  return form;
}

function repeaterHistoryVisible(view, explicit = false) {
  return !paused && !document.getElementById('panel-repeaters').hidden &&
    !view.element.hidden && view.element.isConnected && (explicit || view.nearViewport);
}

async function loadRepeaterHistory(view, explicit = false) {
  if (!repeaterHistoryVisible(view, explicit)) return;
  const hours = view.select.value;
  const range = hours === 'custom' ? view.range : null;
  if (hours === 'custom' && !range) return;
  const period = range ? `${range.start}/${range.end}` : hours;
  const revision = JSON.stringify([view.item.count, view.item.tokens]);
  const cached = view.cache.get(period);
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
    const query = new URLSearchParams({identity: view.item.id, compact: 'true', ...(range || {hours})});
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
    for (const sample of result.items) sample.origin_id = observerDisplayId(sample.origin_id);
    // Count changes cover new receptions (including late arrivals). The oldest
    // retained point determines when an otherwise unchanged time window expires.
    const expires = result.valid_for === null ? Infinity : started + (result.valid_for ?? 60) * 1000;
    result.range = range;
    view.cache.delete(period);
    view.cache.set(period, {revision, expires, result});
    if (view.cache.size > 2) view.cache.delete(view.cache.keys().next().value);
    if (repeaterHistoryVisible(view, explicit)) showRepeaterHistory(view, result);
  } catch (error) {
    if (view.loading === request) view.message.textContent = `Verlauf konnte nicht geladen werden: ${error.message}. Automatischer erneuter Versuch folgt.`;
  } finally {
    if (view.loading === request) view.loading = null;
  }
}

function repeaterObserverSeries(filter, items) {
  const series = new Map();
  for (const sample of items) {
    const key = JSON.stringify(sample.origin_id || null);
    if (!series.has(key)) series.set(key, []);
    series.get(key).push(sample);
  }
  const choices = [...series].map(([key, readings]) => {
    const latest = readings[readings.length - 1];
    return [key, latest.origin_id ? observerLabel(latest) : 'Unzugeordnet (ohne Observer-ID)'];
  }).sort((a, b) => a[1].localeCompare(b[1], 'de'));
  const selected = filter.value;
  if (selected && !series.has(selected)) choices.push([selected, filter.selectedOptions[0].textContent]);
  const signature = JSON.stringify(choices);
  if (signature !== filter.dataset.options) {
    const options = choices.map(([key, name]) => new Option(name, key));
    filter.replaceChildren(new Option('Alle Observer', ''), ...options);
    filter.value = selected;
    filter.dataset.options = signature;
  }
  filter.disabled = !choices.length;
  return series;
}

function showRepeaterHistory(view, result) {
  const {sampled, total, range} = result;
  if (view.displayed !== result) view.observerSeries = repeaterObserverSeries(view.observerFilter, result.items);
  const selected = view.observerFilter.value;
  const items = selected ? view.observerSeries.get(selected) || [] : result.items;
  const previous = view.visibleSamples;
  if (view.chartName !== view.item.name || items.length !== previous?.length ||
      (items !== previous && items.some((p, i) => p.received !== previous[i].received || p.rssi !== previous[i].rssi ||
        p.origin_id !== previous[i].origin_id || p.origin !== previous[i].origin))) {
    renderRepeaterHistory(view, items);
  }
  view.displayed = result;
  view.visibleSamples = items;
  view.chartName = view.item.name;
  let message;
  if (items.length) {
    const count = sampled
      ? selected ? `${items.length} dargestellte Punkte · zeitlich verdichtet`
        : `${items.length} dargestellte Punkte aus ${total} Messwerten · gesamter Zeitraum, je Observer zeitlich verdichtet (erster/letzter Wert und Min/Max)`
      : `${items.length} Messwerte`;
    message = `${count} · lokale Empfangszeit · RSSI in dBm`;
  } else {
    message = selected ? 'Keine RSSI-Messwerte für diesen Observer im gewählten Zeitraum.'
      : 'Keine RSSI-Messwerte in diesem Zeitraum archiviert.';
  }
  if (range) {
    const format = time => repeaterTimeFormat.format(time * 1000);
    message += ` · ${format(range.start)} bis ${format(range.end)}`;
  }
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

// Independent snapshots: refreshing the RSSI graph must never reload these queries.
function repeaterEvidence(view, kind, title, render) {
  const section = text('details', '', 'repeater-evidence');
  const summary = text('summary', title);
  const status = text('div', '', 'muted');
  status.setAttribute('role', 'status');
  const body = text('div', '');
  section.append(summary, status, body);
  let request;
  function cancel() {
    request?.abort();
    request = null;
  }
  view.cancelEvidence.push(cancel);
  section.addEventListener('toggle', async () => {
    cancel();
    if (!section.open) return;
    const controller = request = new AbortController();
    body.replaceChildren();
    status.textContent = 'Wird geladen …';
    try {
      const response = await fetch(`/api/repeaters/${view.item.id}/${kind}`,
        {signal: controller.signal, cache: 'no-store'});
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (request !== controller) return;
      status.textContent = render(body, data, view.item.id.toLowerCase());
    } catch (error) {
      if (request !== controller) return;
      status.textContent = `Laden fehlgeschlagen (${error.message}). Zum Wiederholen erneut öffnen.`;
    }
  });
  return section;
}

function repeaterStamp(value) {
  if (value == null) return 'unbekannt';
  const date = new Date(typeof value === 'number' ? value * 1000 : value);
  return Number.isNaN(date.getTime()) ? 'unbekannt' : repeaterTimeFormat.format(date);
}

function evidenceRow(body, name, key) {
  const row = text('div', '', 'repeater-evidence-row');
  row.append(text('strong', name || 'Name unbekannt'), text('div', key, 'muted'));
  body.append(row);
  return row;
}

function renderRepeaterRF(body, data) {
  for (const entry of data.items) {
    const row = evidenceRow(body, entry.name, entry.observer_key);
    row.append(text('div', `Zuletzt gehört: ${repeaterStamp(entry.heard_at)} · SNR ${measurement(entry.snr, 'dB')}`));
    const notes = [`Bericht #${entry.message_id}`, `Erhebung: ${repeaterStamp(entry.reported_at)}`,
      `MQTT-Empfang: ${repeaterStamp(entry.received_at)}`];
    if (entry.retain) notes.push('Retained · keine neue Erhebung');
    if (entry.truncated) notes.push('Bericht unvollständig');
    row.append(text('div', notes.join(' · '), 'muted'));
  }
  if (!data.items.length) return 'Kein sichtbarer RF-Bericht nennt diesen Repeater.';
  return 'Diese Observer melden den Repeater als Nachbarn. Neueste Archiveinträge zuerst.' +
    (data.more ? ' Auf 20 Einträge begrenzt.' : '');
}

function renderRepeaterTrace(body, data, key) {
  repeaterMapVisibility.addKeys(data.items.flatMap(link => link.endpoints.map(node => node.public_key)));
  for (const link of data.items) {
    if (link.endpoints.some((node, i) =>
      repeaterMapVisibility.hidden(node.public_key, 2, link.prefix_bytes[i]))) continue;
    const index = link.endpoints.findIndex(node => node.public_key === key);
    if (index < 0) continue;
    const peer = link.endpoints[1 - index];
    const row = evidenceRow(body, peer.name, peer.public_key);
    const {forward, reverse} = link.snr;
    for (const [label, stats] of [['Zum Gegenüber', index ? reverse : forward],
      ['Zum ausgewählten Repeater', index ? forward : reverse]]) {
      const value = stats ? `SNR zuletzt ${stats.last} dB · ${repeaterStamp(stats.last_at)} · Median ${stats.median} dB · n = ${stats.count}`
        : 'Keine Messung';
      row.append(text('div', `${label}: ${value}`));
    }
  }
  const notes = [body.childElementCount ? 'Kartierbare Strecken · SNR am empfangenden Hop · alle SF'
    : 'Keine kartierbare TRACE-Strecke', `bis ${repeaterStamp(data.end)}`];
  if (!data.complete) notes.push('Archivaufbau läuft');
  if (data.more) notes.push('Auswahl auf 50 jüngste Strecken begrenzt');
  return notes.join(' · ');
}
