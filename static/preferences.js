// Explicit, local choices only. Never persist result rows or packet contents.
const personal = (() => {
  const mobile = location.pathname === '/mobile' || location.pathname.startsWith('/mobile/');
  const prefix = 'onair-' + (mobile ? 'mobile' : 'desktop') + '-v1-';
  const fallback = new Map();

  function read(key) {
    if (fallback.has(key)) return fallback.get(key);
    try {
      return JSON.parse(localStorage.getItem(prefix + key));
    } catch { return null; }
  }

  function write(key, value, feedback, message) {
    try {
      localStorage.setItem(prefix + key, JSON.stringify(value));
      fallback.delete(key);
    } catch {
      fallback.set(key, value);
      message = 'Speicher nicht verfügbar. Änderung gilt nur bis zum Neuladen.';
    }
    feedback.textContent = message;
  }

  function element(tag, label = '') {
    const item = document.createElement(tag);
    item.textContent = label;
    if (['button', 'input', 'select'].includes(tag)) item.className = 'ui-control';
    if (tag === 'button') item.type = 'button';
    return item;
  }

  function start(choices, root, feedback) {
    const select = element('select');
    select.setAttribute('aria-label', 'Startansicht');
    for (const [path, title] of choices) select.add(new Option(title, path));
    const path = read('start');
    if (choices.has(path)) {
      select.value = path;
      if (location.pathname === root && !location.search && !location.hash && !history.state) {
        history.replaceState(null, '', path);
      }
    }
    select.onchange = () => write('start', select.value, feedback, 'Startansicht gespeichert.');
    return select;
  }

  function favorites() {
    const values = read('favorites');
    return new Set(Array.isArray(values) ? values.filter(v => typeof v === 'string') : []);
  }

  function toggle(value, feedback) {
    const list = favorites();
    if (list.has(value)) list.delete(value);
    else list.add(value);
    write('favorites', [...list], feedback, list.has(value) ? 'Favorit hinzugefügt.' : 'Favorit entfernt.');
  }

  // Presets are scoped to one view. Only restore values to the supplied controls.
  function presets(scope, controls, apply, dynamic = {}) {
    const key = 'filters-' + scope;
    const saved = read(key);
    const entries = new Map();
    if (Array.isArray(saved)) for (const pair of saved) {
      if (Array.isArray(pair) && typeof pair[0] === 'string' && Array.isArray(pair[1])
          && pair[1].length === controls.length && pair[1].every(v => typeof v === 'string')) {
        entries.set(pair[0], pair[1]);
      }
    }
    const box = element('details');
    box.className = 'presets';
    const title = element('summary', 'Gespeicherte Filter');
    const list = element('div');
    const name = element('input');
    name.placeholder = 'Filtername';
    name.maxLength = 60;
    name.setAttribute('aria-label', name.placeholder);
    const save = element('button', 'Filter speichern');
    const feedback = element('p');
    feedback.setAttribute('role', 'status');
    function persist(message) {
      write(key, [...entries], feedback, message);
      draw();
    }
    function draw() {
      list.replaceChildren();
      for (const [label, values] of entries) {
        const row = element('div');
        row.className = 'preset-row';
        const load = element('button', label);
        load.onclick = () => {
          for (const [i, field] of controls.entries()) {
            const value = values[i];
            if (field.tagName === 'SELECT' && !Array.from(field.options).some(o => o.value === value)) {
              if (!dynamic[i]) {
                feedback.textContent = 'Dieser Filter ist nicht mehr verfügbar.';
                return;
              }
              dynamic[i](value);
            }
            field.value = value;
          }
          apply();
        };
        const remove = element('button', 'Löschen');
        remove.setAttribute('aria-label', label + ' löschen');
        remove.onclick = () => {
          entries.delete(label);
          persist('Filter gelöscht.');
        };
        row.append(load, remove);
        list.append(row);
      }
    }
    save.onclick = () => {
      const label = name.value.trim();
      if (!label || entries.has(label)) {
        feedback.textContent = label ? 'Name bereits vergeben.' : 'Bitte einen Namen eingeben.';
        name.focus();
        return;
      }
      entries.set(label, controls.map(field => field.value));
      name.value = '';
      persist('Filter gespeichert.');
    };
    name.onkeydown = event => {
      if (event.key === 'Enter') { event.preventDefault(); save.click(); }
    };
    const editor = element('div');
    editor.className = 'preset-row';
    editor.append(name, save);
    const content = element('div');
    content.append(list, editor, feedback, element('small', mobile
      ? 'Einschließlich Suchtext, nur in diesem Browser.' : 'Der Suchtext wird mitgespeichert.'));
    box.append(title, content);
    draw();
    return box;
  }
  return {start, favorites, toggle, presets};
})();
