function mobileArchive(screen, signal, node, action) {
  const sheet = node('dialog', 'packet-sheet');
  const {card, openSheet} = mobilePacketCards(node, action, sheet, true);
  const input = node('input', '');
  input.type = 'search';
  input.maxLength = 200;
  input.placeholder = 'Text, Node, Hop oder Hash';
  input.setAttribute('aria-label', input.placeholder);
  const submit = node('button', 'archive-action', 'Suchen');
  const filters = action('Filter', editFilters);
  const summary = node('span', 'archive-summary', 'Alle Zeiträume');
  const form = node('form', 'reception-search', input, submit, node('div', '', filters, summary));
  const status = node('p', 'archive-feedback', 'Leere Suche zeigt die neuesten Empfänge.');
  status.setAttribute('role', 'status');
  const list = node('div', 'packet-list archive-hits');
  const more = action('Weitere Empfänge', () => load(true));
  const retry = action('Erneut versuchen', () => load(false));
  more.hidden = retry.hidden = true;
  const hint = node('p', 'archive-feedback');
  hint.hidden = true;
  const paging = node('div', 'archive-footer', hint, more, retry);
  screen.replaceChildren(form, status, list, paging, sheet);
  screen.scrollTop = 0;
  signal.addEventListener('abort', () => sheet.close());
  let applied = {}, query, before;
  const ranges = [['', 'Alle Zeiträume'], ['1', 'Letzte Stunde'], ['6', 'Letzte 6 Stunden'],
    ['24', 'Letzte 24 Stunden'], ['168', 'Letzte 7 Tage'], ['custom', 'Eigener Zeitraum']];

  function editFilters() {
    const kind = node('select', '', new Option('Alle Typen', ''));
    for (const type of ['REQ', 'RESPONSE', 'TEXT_MSG', 'ACK', 'ADVERT', 'GRP_TXT', 'GRP_DATA',
      'ANON_REQ', 'PATH', 'TRACE', 'MULTIPART', 'CONTROL', 'RAW_CUSTOM']) kind.add(new Option(type, type));
    kind.value = applied.kind || '';
    const channel = node('input', '');
    channel.placeholder = 'Alle Kanäle';
    channel.value = applied.channel || '';
    const names = node('datalist', '');
    names.id = 'archive-channel-options';
    channel.setAttribute('list', names.id);
    fetch('/api/channels', {signal}).then(response => response.json()).then(data => {
      for (const name of data.channels) names.append(new Option(name, name));
    }).catch(() => { /* Kanalnamen können auch frei eingegeben werden. */ });
    const range = node('select', '');
    for (const [value, label] of ranges) range.add(new Option(label, value));
    range.value = applied.range || '';
    const since = node('input', ''), until = node('input', '');
    since.type = until.type = 'datetime-local';
    since.value = applied.since || '';
    until.value = applied.until || '';
    const dates = node('div', 'archive-dates', node('label', '', 'Von (Ortszeit)', since),
      node('label', '', 'Bis (Ortszeit)', until));
    range.onchange = () => {
      dates.hidden = since.disabled = until.disabled = range.value !== 'custom';
      until.setCustomValidity('');
    };
    range.onchange();
    since.oninput = until.oninput = () => until.setCustomValidity('');
    const fields = node('form', '', node('label', '', 'Zeitraum', range), dates,
      node('label', '', 'Pakettyp', kind), node('label', '', 'Kanal', channel), names,
      node('button', 'apply-filter', 'Anwenden und suchen'),
      action('Filter löschen', () => {
        applied = {};
        sheet.close();
        load(false);
      }, ''));
    fields.onsubmit = event => {
      event.preventDefault();
      if (!dates.hidden && since.value && until.value && since.value > until.value) {
        until.setCustomValidity('Das Ende liegt vor dem Beginn.');
        until.reportValidity();
        return;
      }
      applied = {kind: kind.value, channel: channel.value.trim(), range: range.value};
      if (!dates.hidden) Object.assign(applied, {since: since.value, until: until.value});
      sheet.close();
      load(false);
    };
    fields.append(personal.presets('archive', [input, range, kind, channel, since, until], () => {
      range.onchange();
      fields.requestSubmit();
    }));
    openSheet('Archivfilter', fields);
  }

  function buildQuery() {
    const params = new URLSearchParams({limit: 30});
    const {kind, channel, range, since, until} = applied;
    const q = input.value.trim();
    if (q) params.set('q', q);
    if (kind) params.set('kind', kind);
    if (channel) params.set('channel', channel);
    let period = ranges.find(([key]) => key === (range || ''))[1];
    if (range === 'custom') {
      if (since) params.set('since', new Date(since).getTime() / 1000);
      if (until) params.set('until', new Date(until).getTime() / 1000);
      period = [since && 'ab ' + since.replace('T', ' '), until && 'bis ' + until.replace('T', ' ')]
        .filter(Boolean).join(' ') || ranges[0][1];
    } else if (range) {
      const now = Date.now() / 1000;
      params.set('since', now - Number(range) * 3600);
      params.set('until', now);
    }
    summary.textContent = [period, kind, channel].filter(Boolean).join(' · ');
    return params;
  }

  async function load(append) {
    if (submit.disabled) return;
    if (!append) {
      query = buildQuery();
      before = null;
      list.replaceChildren();
      more.hidden = true;
      screen.scrollTop = 0;
      input.blur();
    }
    hint.hidden = true;
    more.textContent = append ? 'Lade weitere Empfänge …' : 'Weitere Empfänge';
    const params = new URLSearchParams(query);
    if (append) params.set('before', before);
    submit.disabled = filters.disabled = more.disabled = true;
    retry.hidden = true;
    status.textContent = 'Suche läuft …';
    try {
      const response = await fetch('/api/archive?' + params, {signal, cache: 'no-store'});
      if (!response.ok) throw Error();
      const data = await response.json();
      if (signal.aborted) return;
      const rows = data.items.map(({packet}) => card({latest: packet, receptions: [packet], count: 1}));
      list.append(...rows);
      before = data.next_before;
      more.hidden = before == null;
      more.textContent = 'Weitere Empfänge';
      const count = list.childElementCount;
      status.textContent = count ? count + (count === 1 ? ' Empfang' : ' Empfänge') +
        (more.hidden ? ' · Ende der Treffer' : ' geladen') : 'Keine Treffer. Suche oder Filter ändern.';
    } catch {
      if (signal.aborted) return;
      status.textContent = 'Archiv nicht verfügbar. Zeitraum oder Suche eingrenzen.';
      if (append) {
        hint.hidden = false;
        hint.textContent = 'Laden fehlgeschlagen. Die bisherigen Treffer bleiben erhalten.';
        more.textContent = 'Nachladen erneut versuchen';
      } else retry.hidden = false;
    } finally {
      submit.disabled = filters.disabled = more.disabled = false;
    }
  }
  form.onsubmit = event => { event.preventDefault(); load(false); };
}
