(() => {
  const el = id => document.getElementById(id);
  const make = (tag, value) => {
    const node = document.createElement(tag);
    if (value != null) node.textContent = value;
    return node;
  };
  const status = (id, message, error = false) => {
    const node = el(id);
    node.textContent = message;
    node.dataset.error = String(error);
  };
  let csrf = '';
  window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
  async function api(path, {method = 'GET', body, signal} = {}) {
    const headers = body === undefined ? {} : {'Content-Type': 'application/json', 'X-CSRF-Token': csrf};
    const response = await fetch('/api/admin' + path, {
      method, headers, signal, cache: 'no-store', credentials: 'same-origin',
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (response.status === 204) return null;
    const result = await response.json();
    if (!response.ok) {
      if (response.status === 401 && path !== '/login') location.replace('/admin/login');
      throw new Error(typeof result.detail === 'string' ? result.detail : 'Anfrage konnte nicht verarbeitet werden.');
    }
    return result;
  }

  const login = el('admin-login');
  if (login) {
    login.addEventListener('submit', async event => {
      event.preventDefault();
      const button = event.submitter;
      const password = el('admin-password');
      button.disabled = true;
      status('admin-login-status', 'Anmeldung wird geprüft …');
      try {
        await api('/login', {method: 'POST', body: {password: password.value}});
        location.replace('/admin');
      } catch (error) {
        status('admin-login-status', error.message, true);
      } finally {
        password.value = '';
        button.disabled = false;
      }
    });
    return;
  }

  const search = el('admin-search');
  const detail = el('admin-detail');
  const edit = el('admin-edit');
  const dialog = el('admin-confirmation');
  const editStatus = 'admin-edit-status';
  const confirmationStatus = 'admin-confirmation-status';
  const listStatus = 'admin-list-status';
  const auditPanel = el('admin-audit');
  let filter = '', cursor = null, selection = null, dirty = false, pending = null, saving = false;
  let listRequest, detailsRequest;
  let auditRequest, auditCursor = null, auditLoaded = false;

  const formatTime = value => value == null ? '—' : new Date(value * 1000).toLocaleString('de-DE', {
    timeZone: 'UTC', dateStyle: 'medium', timeStyle: 'medium',
  }) + ' UTC';
  const dateValue = value => value == null ? '' : new Date(value * 1000).toISOString().slice(0, -1);
  const coordinates = point => `${point.latitude}, ${point.longitude}${point.approximate ? ' (ungefähr)' : ''}`;
  const visibility = ignored => ignored ? 'Ignoriert' : 'Freigegeben';
  const overrideText = point => point
    ? `${coordinates(point)} · ${point.valid_from == null ? 'Gesamte Historie' : 'ab ' + formatTime(point.valid_from)}`
    : 'Keine Überschreibung';
  const source = {advert: 'ADVERT', manual: 'Manuelle Referenz', override: 'Standortüberschreibung'};
  const packetRules = {
    observer_ignored: 'Observer ignoriert',
    flood_hop: 'Geschützter Flood-Hop',
    routing_hop: 'Geschützter Routing-Hop',
    advert_identity: 'Geschützte ADVERT-Identität',
    trace_invalid: 'Ungültige TRACE-Flags',
    trace_hop: 'Geschützter TRACE-Hop',
    discovery_identity: 'Geschützte Discovery-Identität',
    peer_sender_key: 'Geschützter Absenderschlüssel',
    peer_unknown_version: 'Geschützte Adresse bei unbekannter Payload-Version',
    position_override: 'Standort überschrieben, ursprüngliche Paketbytes ausgeblendet',
  };
  const packetResults = el('admin-packet-results');
  const packetMore = el('admin-packet-more');
  let packetRequest, packetQuery, packetBefore;

  function appendPacket(packet) {
    const row = make('tr');
    const reception = make('td', formatTime(new Date(packet.received_at).getTime() / 1000));
    reception.append(make('div', packet.observer || 'Unbekannter Observer'), make('code', packet.observer_id));
    const evidence = make('td', `#${packet.id} · ${packet.kind} · ${packet.route}`);
    evidence.append(make('code', packet.hash), make('div', packet.hops.join(' → ')));
    if (packet.raw_hex) {
      const raw = make('details');
      raw.append(make('summary', 'Archivierte Rohbytes'), make('code', packet.raw_hex));
      evidence.append(raw);
    }
    const signal = make('td', `${packet.rssi == null ? '—' : packet.rssi + ' dBm'} / ${packet.snr == null ? '—' : packet.snr + ' dB'}`);
    const {state, rule, token, addresses} = packet.publication;
    const publication = make('td', state === 'blocked' ? 'Ausgeblendet' : 'Sichtbar');
    if (addresses) {
      const roles = {destination: 'Ziel', sender: 'Absender'};
      for (const [role, address] of Object.entries(addresses)) {
        publication.append(make('div', `${roles[role]} ${address} · mehrdeutig`));
      }
    } else if (rule) {
      publication.append(make('div', packetRules[rule]), make('code', token));
    }
    row.append(reception, evidence, signal, publication);
    packetResults.append(row);
  }

  async function loadPackets(more = false) {
    packetRequest?.abort();
    const controller = packetRequest = new AbortController();
    if (!more) {
      packetBefore = null;
      packetResults.replaceChildren();
      el('admin-packet-table').hidden = true;
      packetMore.hidden = true;
    }
    packetMore.disabled = true;
    status('admin-packet-status', 'Empfänge werden gesucht …');
    try {
      const query = new URLSearchParams(packetQuery);
      if (packetBefore) query.set('before', packetBefore);
      const result = await api('/packet-diagnostics?' + query, {signal: controller.signal});
      if (controller.signal.aborted) return;
      for (const packet of result.items) appendPacket(packet);
      packetBefore = result.next_before;
      packetMore.hidden = !packetBefore;
      const count = packetResults.childElementCount;
      el('admin-packet-table').hidden = !count;
      status('admin-packet-status', count ? `${count} Empfänge geladen` : 'Keine passenden Empfänge im Archiv.');
    } catch (error) {
      if (!controller.signal.aborted) status('admin-packet-status', error.message, true);
    } finally {
      if (!controller.signal.aborted) packetMore.disabled = false;
    }
  }

  el('admin-packet-search').addEventListener('submit', event => {
    event.preventDefault();
    packetQuery = {mode: el('admin-packet-mode').value, q: el('admin-packet-query').value};
    loadPackets();
  });
  packetMore.addEventListener('click', () => loadPackets(true));

  function effectiveText(effective) {
    if (effective.status === 'ignored') return 'Ausgeblendet (Ignore)';
    if (effective.status === 'collision') return 'Ausgeblendet (Präfixkollision)';
    if (!effective.position) return 'Keine bekannte Position';
    return `${coordinates(effective.position)} · ${source[effective.status]}`;
  }

  function appendRepeater(item) {
    const row = make('tr');
    const identity = make('td');
    const button = make('button', item.name || 'Ohne Namen');
    button.type = 'button';
    button.addEventListener('click', () => openRepeater(item.public_key));
    identity.append(button, make('code', item.public_key));
    row.append(identity, make('td', formatTime(item.last_advert_received)),
      make('td', effectiveText(item.effective)), make('td', visibility(item.ignored)));
    el('admin-results').append(row);
  }

  async function loadList(more = false) {
    listRequest?.abort();
    const controller = listRequest = new AbortController();
    const next = el('admin-more');
    next.disabled = true;
    status(listStatus, 'Repeater werden geladen …');
    if (!more) {
      cursor = null;
      el('admin-results').replaceChildren();
      next.hidden = true;
    }
    try {
      const query = new URLSearchParams({q: filter});
      if (cursor) query.set('after', cursor);
      const result = await api('/repeaters?' + query, {signal: controller.signal});
      if (controller.signal.aborted) return;
      for (const item of result.items) appendRepeater(item);
      cursor = result.next_after;
      next.hidden = !cursor;
      const count = el('admin-results').childElementCount;
      status(listStatus, count ? `${count} Repeater geladen` : 'Keine Repeater gefunden.');
    } catch (error) {
      if (!controller.signal.aborted) status(listStatus, error.message, true);
    } finally {
      if (!controller.signal.aborted) next.disabled = false;
    }
  }

  function toggleOverride() {
    const active = el('admin-override').checked;
    el('admin-position-fields').hidden = !active;
    el('admin-position-fields').disabled = !active;
  }

  function showCollisionPartners(item) {
    const list = el('admin-collision-partners');
    list.replaceChildren();
    el('admin-collisions').hidden = !item.collision_partners.length;
    el('admin-collisions-title').textContent = 'Weitere Repeater mit Präfix ' + item.public_key.slice(0, 6);
    for (const partner of item.collision_partners) {
      const row = make('li');
      const button = make('button', partner.name || 'Ohne Namen');
      button.type = 'button';
      button.addEventListener('click', () => openRepeater(partner.public_key));
      row.append(button, make('span', visibility(partner.ignored)), make('code', partner.public_key));
      list.append(row);
    }
  }

  function showRepeater(item, focus) {
    selection = item;
    dirty = false;
    el('admin-detail-title').textContent = item.name || 'Repeater ohne Namen';
    el('admin-key').textContent = item.public_key;
    el('admin-advert-time').textContent = item.last_advert_received == null ? 'Kein gültiger RX-ADVERT' : formatTime(item.last_advert_received);
    const original = item.original_position;
    el('admin-original').textContent = original ? `${coordinates(original)} · ADVERT-Zeit ${formatTime(original.position_time)}`
      : 'Keine ADVERT-Koordinaten';
    const reference = item.reference_position;
    el('admin-reference-row').hidden = !reference;
    el('admin-reference').textContent = reference ? coordinates(reference) : '';
    el('admin-effective').textContent = effectiveText(item.effective);
    showCollisionPartners(item);
    const {ignored, override, note} = item.settings;
    el('admin-ignore').checked = ignored;
    el('admin-override').checked = Boolean(override);
    el('admin-latitude').value = override?.latitude ?? '';
    el('admin-longitude').value = override?.longitude ?? '';
    el('admin-valid-from').value = dateValue(override?.valid_from);
    el('admin-approximate').checked = Boolean(override?.approximate);
    el('admin-note').value = note;
    toggleOverride();
    detail.hidden = false;
    auditRequest?.abort();
    auditLoaded = false;
    auditCursor = null;
    el('admin-audit-items').replaceChildren();
    el('admin-audit-status').textContent = '';
    el('admin-audit-more').hidden = true;
    if (auditPanel.open) loadAudit();
    if (focus) el('admin-detail-title').focus();
  }

  async function openRepeater(key, {discard = false, focus = true} = {}) {
    if (saving || (dirty && !discard && !window.confirm('Ungespeicherte Änderungen verwerfen?'))) return;
    detailsRequest?.abort();
    const controller = detailsRequest = new AbortController();
    el('admin-fields').disabled = true;
    status(editStatus, 'Aktueller Stand wird geladen …');
    try {
      const item = await api('/repeaters/' + key, {signal: controller.signal});
      if (controller.signal.aborted) return;
      showRepeater(item, focus);
      status(editStatus, '');
    } catch (error) {
      if (!controller.signal.aborted) status(selection ? editStatus : listStatus, error.message, true);
    } finally {
      if (!controller.signal.aborted) el('admin-fields').disabled = false;
    }
  }

  function setChanges(result, key) {
    const changes = el('admin-changes');
    changes.replaceChildren();
    function row(label, before, after) {
      changes.append(make('dt', label), make('dd', `Bisher: ${before}\nNeu: ${after}`));
    }
    const {before, after, changed} = result;
    if (changed.includes('ignored')) row('Öffentliche Sichtbarkeit', visibility(before.ignored), visibility(after.ignored));
    if (changed.includes('override')) row('Standortüberschreibung', overrideText(before.override), overrideText(after.override));
    if (changed.includes('note')) row('Interne Notiz', before.note || '—', after.note || '—');
    row('Aktuell wirksamer Standort', effectiveText(result.before_effective), effectiveText(result.after_effective));
    const impact = result.impact;
    el('admin-impact').hidden = !impact;
    if (impact) {
      const measurementLabel = impact.measurements === 1 ? 'betroffene Messung' : 'betroffene Messungen';
      el('admin-impacted-measurements').textContent =
        `${impact.measurements} ${measurementLabel} · ${impact.measurements_shown} neu sichtbar · ${impact.measurements_hidden} ausgeblendet`;
      el('admin-impacted-samples').textContent =
        `Gerichtete Samples · ${impact.samples_mapped} neu kartierbar · ${impact.samples_unmapped} entfallen · ${impact.samples_moved} mit geänderter Geometrie`;
    }
    el('admin-confirmation-name').textContent = `${selection.name || 'Repeater ohne Namen'} · ${key}`;
  }

  async function loadAudit() {
    if (!selection) return;
    auditRequest?.abort();
    const controller = auditRequest = new AbortController();
    const more = el('admin-audit-more');
    more.disabled = true;
    status('admin-audit-status', 'Änderungsprotokoll wird geladen …');
    try {
      const query = auditCursor ? `?before=${auditCursor}` : '';
      const result = await api(`/repeaters/${selection.public_key}/audit${query}`, {signal: controller.signal});
      if (controller.signal.aborted) return;
      const labels = {ignore: 'Ausgeblendet', release: 'Freigegeben', set_override: 'Standort festgelegt',
        clear_override: 'Standortüberschreibung entfernt', edit_note: 'Notiz geändert'};
      for (const entry of result.items) {
        const item = make('li');
        item.append(make('strong', entry.actions.map(action => labels[action] || action).join(' · ')),
          make('div', `${formatTime(Date.parse(entry.changed_at) / 1000)} · ${entry.administrator}`),
          make('code', entry.public_key));
        const states = make('dl');
        for (const [label, value] of [['Vorher', entry.before], ['Nachher', entry.after]]) {
          states.append(make('dt', label),
            make('dd', `${visibility(value.ignored)} · Revision ${value.revision}\n${overrideText(value.override)}\nNotiz: ${value.note || '—'}`));
        }
        item.append(states);
        el('admin-audit-items').append(item);
      }
      auditLoaded = true;
      auditCursor = result.next_before;
      more.hidden = !auditCursor;
      status('admin-audit-status', el('admin-audit-items').children.length ? '' : 'Noch keine Änderungen protokolliert.');
    } catch (error) {
      if (!controller.signal.aborted) status('admin-audit-status', error.message, true);
    } finally {
      if (!controller.signal.aborted) more.disabled = false;
    }
  }

  auditPanel.addEventListener('toggle', () => { if (auditPanel.open && !auditLoaded) loadAudit(); });
  el('admin-audit-more').addEventListener('click', loadAudit);
  search.addEventListener('submit', event => {
    event.preventDefault();
    filter = el('admin-query').value.trim();
    loadList();
  });
  el('admin-more').addEventListener('click', () => loadList(true));
  edit.addEventListener('input', () => { dirty = true; });
  el('admin-override').addEventListener('change', toggleOverride);
  el('admin-reload').addEventListener('click', () => openRepeater(selection.public_key));

  edit.addEventListener('submit', async event => {
    event.preventDefault();
    if (!selection) return;
    const key = selection.public_key;
    const start = el('admin-valid-from').value;
    const proposal = {
      revision: selection.settings.revision,
      ignored: el('admin-ignore').checked,
      note: el('admin-note').value,
      override: el('admin-override').checked ? {
        latitude: el('admin-latitude').valueAsNumber,
        longitude: el('admin-longitude').valueAsNumber,
        valid_from: start ? Date.parse(start + 'Z') / 1000 : null,
        approximate: el('admin-approximate').checked,
      } : null,
    };
    if (start && proposal.override && !Number.isFinite(proposal.override.valid_from)) {
      status(editStatus, 'Gültigkeitsbeginn prüfen.', true);
      return;
    }
    el('admin-review').disabled = true;
    status(editStatus, 'Änderungen werden geprüft …');
    try {
      const result = await api(`/repeaters/${key}/preview`, {method: 'POST', body: proposal});
      if (key !== selection?.public_key) return;
      if (!result.confirmation) {
        dirty = false;
        status(editStatus, 'Keine Änderungen.');
        return;
      }
      pending = {key, body: {...proposal, confirmation: result.confirmation, preview_context: result.preview_context}};
      setChanges(result, key);
      status(editStatus, '');
      status(confirmationStatus, '');
      dialog.showModal();
    } catch (error) {
      status(editStatus, error.message, true);
    } finally {
      el('admin-review').disabled = false;
    }
  });

  el('admin-back').addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', event => { if (saving) event.preventDefault(); });
  dialog.addEventListener('close', () => { pending = null; });
  el('admin-save').addEventListener('click', async () => {
    if (!pending || saving) return;
    const {key, body} = pending;
    saving = true;
    el('admin-save').disabled = el('admin-back').disabled = true;
    try {
      await api('/repeaters/' + key, {method: 'PUT', body});
      dirty = false;
      dialog.close();
      saving = false;
      await openRepeater(key, {discard: true, focus: false});
      status(editStatus, 'Änderungen gespeichert.');
      await loadList();
    } catch (error) {
      status(confirmationStatus, error.message, true);
    } finally {
      saving = false;
      el('admin-save').disabled = el('admin-back').disabled = false;
    }
  });

  const backupPanel = el('admin-backup');
  const start = el('backup-start');
  const refresh = el('backup-refresh');
  const progress = el('backup-progress');
  const phases = {copy: 'SQLite-Kopie erstellen', verify: 'Integrität prüfen',
    compress: 'Mit Gzip komprimieren', hash: 'SHA-256 berechnen'};
  const bytes = n => {
    const unit = n >= 2 ** 30 ? 3 : n >= 2 ** 20 ? 2 : n >= 1024 ? 1 : 0;
    return (n / 1024 ** unit).toLocaleString('de-DE', {maximumFractionDigits: 2}) + [' B', ' KiB', ' MiB', ' GiB'][unit];
  };
  let poll, loading = false, info;
  function showDatabase(data) {
    const fields = [['Schema', data.schema], ['Datenbank', bytes(data.size)],
      ['Archivierte Pakete', data.packets?.toLocaleString('de-DE') ?? '—'],
      ['Freier Speicher', bytes(data.free)], ['Für Sicherung benötigt', bytes(data.required)],
      ['Letzte Sicherung seit Dienststart', formatTime(data.last)]];
    el('backup-info').replaceChildren(...fields.map(([label, value]) => {
      const field = make('div');
      field.append(make('dt', label), make('dd', value));
      return field;
    }));
  }
  async function checkBackup(mode = 'status') {
    clearTimeout(poll);
    if (loading || !csrf || !backupPanel.open || document.hidden) return;
    loading = start.disabled = refresh.disabled = true;
    if (mode === 'start') {
      el('backup-result').hidden = true;
      status('backup-status', 'Sicherung wird gestartet …');
    }
    try {
      if (mode === 'refresh' || !info) {
        info = await api('/database');
        showDatabase(info);
      }
      const job = await api('/backup', mode === 'start' ? {method: 'POST', body: {}} : {});
      const active = Boolean(phases[job.phase]);
      progress.hidden = !active;
      el('backup-result').hidden = job.phase !== 'ready';
      if (active) {
        if (job.percent == null) progress.removeAttribute('value');
        else progress.value = job.percent;
        status('backup-status', phases[job.phase] + (job.percent == null ? ' …' : ' · ' + job.percent + ' %'));
        poll = setTimeout(checkBackup, 1500);
        return;
      }
      if (job.phase === 'busy') {
        status('backup-status', 'Eine andere Sitzung verwendet die Sicherungsfunktion.');
        return;
      }
      if (job.phase === 'ready') {
        const link = el('backup-download');
        link.href = '/api/admin/backup/' + job.id;
        link.download = job.name;
        link.textContent = job.name + ' herunterladen · ' + bytes(job.size);
        el('backup-digest').textContent = job.sha256;
        el('backup-snapshot').textContent = 'Stand ' + formatTime(job.created) + ' · Schema ' + job.schema
          + ' · Letzte Paket-ID ' + (job.last_id ?? '—') + ' · Verfügbar bis ' + formatTime(job.expires);
        info.last = job.created;
        showDatabase(info);
        status('backup-status', 'Integrität geprüft. Eine neue Sicherung ersetzt diesen Download.');
        poll = setTimeout(() => checkBackup('refresh'), Math.max(1000, job.expires * 1000 - Date.now() + 1000));
      } else if (job.phase === 'error') status('backup-status', job.message, true);
      else if (info.free < info.required) status('backup-status', 'Zu wenig freier Speicher.', true);
      else status('backup-status', 'Die Sicherung läuft im Hintergrund. Der Empfang bleibt aktiv.');
      start.disabled = info.free < info.required;
    } catch (error) {
      progress.hidden = el('backup-result').hidden = true;
      status('backup-status', error.message, true);
    } finally {
      loading = refresh.disabled = false;
    }
  }
  start.onclick = () => checkBackup('start');
  refresh.onclick = () => checkBackup('refresh');
  backupPanel.ontoggle = () => checkBackup('refresh');
  document.addEventListener('visibilitychange', () => checkBackup('refresh'));

  el('admin-logout').addEventListener('click', async () => {
    try {
      await api('/logout', {method: 'POST', body: {}});
      location.replace('/admin/login');
    } catch (error) {
      status(listStatus, error.message, true);
    }
  });
  api('/session').then(session => {
    csrf = session.csrf_token;
    checkBackup('refresh');
    loadList();
  }).catch(error => status(listStatus, error.message, true));
})();
