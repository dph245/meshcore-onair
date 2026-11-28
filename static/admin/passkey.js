(() => {
  const setup = location.pathname === '/admin/setup';
  const operation = setup ? 'setup' : 'login';
  const form = document.getElementById('passkey-' + operation);
  const code = document.getElementById('passkey-code');
  const status = document.getElementById('passkey-status');
  const link = document.getElementById('passkey-login-link');
  const credentialType = window.PublicKeyCredential;
  const parse = setup ? credentialType?.parseCreationOptionsFromJSON : credentialType?.parseRequestOptionsFromJSON;
  window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
  link.hidden = !setup;
  if (!parse || !credentialType.prototype.toJSON || !navigator.credentials) {
    status.textContent = 'Für die Passkey-Anmeldung ist ein aktueller Browser mit WebAuthn erforderlich.';
    return;
  }
  form.hidden = false;

  async function post(step, body) {
    const response = await fetch('/api/admin/passkey/' + operation + '/' + step, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
      cache: 'no-store',
      credentials: 'same-origin',
    });
    if (response.status === 204) return;
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || 'Passkey-Anfrage fehlgeschlagen.');
    return result;
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    const button = event.submitter;
    button.disabled = true;
    status.dataset.error = 'false';
    status.textContent = 'Passkey wird vorbereitet …';
    const input = setup ? {setup_code: code.value.trim()} : {};
    code.value = '';
    try {
      const {challenge_id, public_key} = await post('options', input);
      const options = {publicKey: parse.call(credentialType, public_key)};
      status.textContent = 'Bitte den Passkey im Browser bestätigen …';
      const credential = await (setup ? navigator.credentials.create(options) : navigator.credentials.get(options));
      await post('verify', {challenge_id, credential: credential.toJSON()});
      if (setup) {
        form.hidden = true;
        status.textContent = 'Passkey eingerichtet.';
      } else {
        location.replace('/admin');
      }
    } catch (error) {
      status.dataset.error = 'true';
      status.textContent = error instanceof DOMException
        ? 'Der Browser konnte den Passkey nicht bestätigen. Bitte erneut versuchen.'
        : error.message;
    } finally {
      button.disabled = false;
    }
  });
})();
