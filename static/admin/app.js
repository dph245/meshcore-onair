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
  let filter = '', cursor = null, selection = null, dirty = false, pending = null, saving = false;
  let listRequest, detailsRequest;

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
    el('admin-confirmation-name').textContent = `${selection.name || 'Repeater ohne Namen'} · ${key}`;
  }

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
      pending = {key, body: {...proposal, confirmation: result.confirmation}};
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
    loadList();
  }).catch(error => status(listStatus, error.message, true));
})();
