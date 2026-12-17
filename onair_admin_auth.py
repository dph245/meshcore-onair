"""Server-side authentication and request boundary for the optional administration."""
from collections import OrderedDict, deque
from dataclasses import dataclass
from getpass import GetPassWarning, getpass
from hashlib import scrypt, sha256
import hmac
from ipaddress import ip_address, ip_network
import logging
import os
from pathlib import Path
import re
from secrets import token_urlsafe, token_bytes
import stat
from threading import BoundedSemaphore, Lock
import time
from urllib.parse import unquote, urlsplit
import warnings

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse

from onair_admin_backup import Backups

COOKIE = '__Host-onair-admin'
COOKIE_FLAGS = dict(secure=True, httponly=True, samesite='strict', path='/')
MAX_AGE = 8 * 3600
IDLE_AGE = 30 * 60
LOGIN_INTERVAL = 60
LOGIN_LIMIT = 5
PASSKEY_POSTS = frozenset(f'/api/admin/passkey/{operation}/{step}'
                          for operation in ('login', 'setup') for step in ('options', 'verify'))
PREVIEW_AGE = 5 * 60
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
ADMIN_LOG_PATH = re.compile(r'/(?:api/)?admin(?:/|$)')
HEADERS = {
    'Cache-Control': 'no-store',
    'Content-Security-Policy': ("default-src 'none'; script-src 'self'; style-src 'self'; "
                                "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; "
                                "base-uri 'none'"),
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
}


def _password_digest(password, salt):
    return scrypt(password.encode(), salt=salt, n=2**16, r=8, p=1, maxmem=128*1024**2, dklen=32)


def _verifier_path(path):
    path = Path(path).expanduser().resolve()
    if path.is_relative_to(Path(__file__).resolve().parent):
        raise ValueError('Verifier muss außerhalb des OnAir-Verzeichnisses liegen.')
    return path


def write_verifier(path, password):
    path = _verifier_path(path)
    if len(password) < 16 or len(password.encode()) > 512:
        raise ValueError('Passwort muss mindestens 16 Zeichen und höchstens 512 UTF-8-Bytes haben.')
    salt = token_bytes(16)
    digest = _password_digest(password, salt)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='ascii') as output:
        output.write(f'onair-scrypt-v1${salt.hex()}${digest.hex()}\n')


def read_verifier(path):
    path = _verifier_path(path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 128 or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError('Verifier-Datei ist ungültig oder nicht privat.')
    verifier = path.read_text(encoding='ascii').strip()
    match = re.fullmatch(r'onair-scrypt-v1\$([a-f0-9]{32})\$([a-f0-9]{64})', verifier)
    if not match:
        raise ValueError('Ungültiger Verifier.')
    return tuple(bytes.fromhex(value) for value in match.groups())


def _address(value):
    address = ip_address(value)
    return getattr(address, 'ipv4_mapped', None) or address


def _header(request, name):
    values = request.headers.getlist(name)
    return values[0] if len(values) == 1 else ''


def _key(token):
    return sha256(token.encode()).digest() if TOKEN.fullmatch(token) else b''


@dataclass
class Session:
    address: object
    csrf: str
    created: float
    last_seen: float
    administrator: str = 'local-admin'


class AdminAuth:
    def __init__(self, origin, networks, verifier, trusted_proxy=None, *, passkey_db=None):
        parsed = urlsplit(origin)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.path or parsed.query or parsed.fragment
                or origin != f'https://{parsed.netloc.lower()}' or not re.fullmatch(r'[a-z0-9.\-:\[\]]+', parsed.netloc)
                or parsed.port == 443):
            raise ValueError('Admin-Origin muss eine kanonische HTTPS-Origin sein.')
        self.origin, self.host = origin, parsed.netloc
        self.networks = tuple(ip_network(value) for value in networks)
        if (passkey_db is None and not self.networks) or any(network.prefixlen == 0 for network in self.networks):
            raise ValueError('Admin-Netze müssen explizit begrenzt sein.')
        self.proxy = _address(trusted_proxy) if trusted_proxy else None
        self.passkeys = None
        if passkey_db is not None:
            from onair_admin_passkeys import Passkeys
            self.passkeys = Passkeys(passkey_db, origin, parsed.hostname)
        else:
            self.salt, self.digest = verifier
        self.backups = Backups()
        self.sessions = OrderedDict()
        self.attempts = OrderedDict()
        self.lock = Lock()
        self.verifications = BoundedSemaphore(2)
        self.preview_key = token_bytes(32)

    @classmethod
    def from_env(cls):
        if os.environ.get('ONAIR_ADMIN_ENABLED', '').strip().lower() not in ('1', 'true'):
            return None
        networks = [value.strip() for value in os.environ.get('ONAIR_ADMIN_CIDRS', '').split(',') if value.strip()]
        mode = os.environ.get('ONAIR_ADMIN_AUTH', 'password').strip()
        origin = os.environ.get('ONAIR_ADMIN_ORIGIN', '')
        proxy = os.environ.get('ONAIR_ADMIN_TRUSTED_PROXY', '').strip()
        if mode == 'passkey':
            return cls(origin, networks, None, proxy, passkey_db=os.environ.get('ONAIR_ADMIN_PASSKEY_DB', ''))
        if mode == 'password':
            return cls(origin, networks, read_verifier(os.environ.get('ONAIR_ADMIN_VERIFIER_FILE', '')), proxy)
        raise ValueError('Ungültiges Admin-Anmeldeverfahren.')

    def client_address(self, request):
        if _header(request, 'host').lower() != self.host or not request.client:
            return None
        try:
            peer = _address(request.client.host)
            if self.proxy is None:
                if request.scope['scheme'] != 'https':
                    return None
                address = peer
            else:
                if peer != self.proxy or _header(request, 'X-OnAir-Proto') != 'https':
                    return None
                address = _address(_header(request, 'X-OnAir-Client-IP'))
        except ValueError:
            return None
        if (self.passkeys and not self.networks) or any(address in network for network in self.networks):
            return address

    def allow_mutation(self, request, session=None):
        if (_header(request, 'origin') != self.origin
                or _header(request, 'content-type').split(';', 1)[0].strip().lower() != 'application/json'):
            return False
        if session is None:
            return True
        csrf = _header(request, 'X-CSRF-Token')
        return bool(TOKEN.fullmatch(csrf) and hmac.compare_digest(csrf, session.csrf))

    def _prune_sessions(self, now):
        for key, entry in list(self.sessions.items()):
            if now - entry.created >= MAX_AGE or now - entry.last_seen >= IDLE_AGE:
                self.backups.discard(self.sessions.pop(key))

    def take_attempt(self, bucket):
        now = time.monotonic()
        with self.lock:
            for key, times in list(self.attempts.items()):
                while times and now - times[0] >= LOGIN_INTERVAL:
                    times.popleft()
                if not times:
                    del self.attempts[key]
            times = self.attempts.get(bucket)
            if (times is not None and len(times) >= LOGIN_LIMIT) or (
                    times is None and len(self.attempts) >= 256):
                return False
            self.attempts.setdefault(bucket, deque()).append(now)
            return True

    def login(self, address, password, previous_token=''):
        """Return a fresh cookie and session, or an HTTP status for failure."""
        if not self.take_attempt(address) or not self.verifications.acquire(blocking=False):
            return 429, None
        try:
            match = hmac.compare_digest(_password_digest(password, self.salt), self.digest)
        finally:
            self.verifications.release()
        if not match:
            return 401, None
        return self.new_session(address, previous_token, address)

    def new_session(self, address, previous_token, attempt_bucket):
        with self.lock:
            now = time.monotonic()
            self._prune_sessions(now)
            self.attempts.pop(attempt_bucket, None)
            previous = self.sessions.pop(_key(previous_token), None)
            if previous:
                self.backups.discard(previous)
            if len(self.sessions) >= 128:
                self.backups.discard(self.sessions.popitem(last=False)[1])
            token = token_urlsafe(32)
            session = Session(address, token_urlsafe(32), now, now)
            self.sessions[_key(token)] = session
            return token, session

    def session(self, token, address):
        key = _key(token)
        with self.lock:
            now = time.monotonic()
            self._prune_sessions(now)
            entry = self.sessions.get(key)
            if entry and address == entry.address:
                entry.last_seen = now
                self.sessions.move_to_end(key)
                return entry

    def logout(self, token):
        with self.lock:
            entry = self.sessions.pop(_key(token), None)
            if entry:
                self.backups.discard(entry)

    def revoke_sessions(self):
        with self.lock:
            for entry in self.sessions.values():
                self.backups.discard(entry)
            self.sessions.clear()

    def confirm_changes(self, session, proposal, token=None):
        now = int(time.monotonic())
        if token is None:
            stamp = str(now)
        else:
            match = re.fullmatch(r'([0-9]{1,18})\.([0-9a-f]{64})', token)
            if not match:
                return False
            stamp = match[1]
            if not 0 <= now - int(stamp) < PREVIEW_AGE:
                return False
        signature = hmac.new(self.preview_key, f'{stamp}:{session.csrf}:{proposal}'.encode(), sha256).hexdigest()
        signed = f'{stamp}.{signature}'
        return signed if token is None else hmac.compare_digest(token, signed)


class AdminAccessLogFilter(logging.Filter):
    """Suppress administrative request targets, including query strings."""

    def filter(self, record):
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:
            # Uvicorn emits (client address, method, request target, version, status).
            target = unquote(str(args[2]).partition('?')[0])
            return ADMIN_LOG_PATH.search(target) is None
        return True


ADMIN_ACCESS_LOG_FILTER = AdminAccessLogFilter()


class AdminBoundary:
    """Default-deny network, transport, session and CSRF gate for the entire namespace."""

    def __init__(self, app):
        self.app = app
        logging.getLogger('uvicorn.access').addFilter(ADMIN_ACCESS_LOG_FILTER)

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '')
        root_path = scope.get('root_path', '')
        if root_path and (path == root_path or path.startswith(root_path + '/')):
            path = path[len(root_path):]
        protected = any(path == root or path.startswith(root + '/') for root in ('/admin', '/api/admin'))
        if not protected:
            await self.app(scope, receive, send)
            return
        if scope['type'] == 'websocket':
            await send({'type': 'websocket.close', 'code': 1008})
            return

        async def secured(message):
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    headers[name] = value
            await send(message)

        request = Request(scope)
        auth = getattr(request.app.state, 'admin_auth', None)
        address = auth.client_address(request) if auth else None
        if address is None:
            response = JSONResponse({'detail': 'Nicht gefunden.'}, status_code=404)
        else:
            session = auth.session(request.cookies.get(COOKIE, ''), address)
            method = request.method
            login = (method, path) == ('GET', '/admin/login')
            if auth.passkeys:
                login |= (method == 'GET' and path == '/admin/setup') or (method == 'POST' and path in PASSKEY_POSTS)
            else:
                login |= (method, path) == ('POST', '/api/admin/login')
            if not login and session is None:
                response = (RedirectResponse('/admin/login', status_code=303) if method in ('GET', 'HEAD')
                            and path == '/admin' else JSONResponse({'detail': 'Anmeldung erforderlich.'}, status_code=401))
            elif method not in ('GET', 'HEAD', 'OPTIONS') and not auth.allow_mutation(request, None if login else session):
                response = JSONResponse({'detail': 'Anfrage aus Sicherheitsgründen abgelehnt.'}, status_code=403)
            else:
                request.state.admin_address = address
                request.state.admin_session = session
                await self.app(scope, receive, secured)
                return
        await response(scope, receive, secured)


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Administrations-Verifier außerhalb des Projektverzeichnisses anlegen.')
    parser.add_argument('path')
    args = parser.parse_args()
    if not os.isatty(0):
        parser.exit(1, 'Ein interaktives Terminal ist erforderlich.\n')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            password = getpass('Admin-Passwort: ')
            if password != getpass('Passwort wiederholen: '):
                parser.exit(1, 'Passwörter stimmen nicht überein.\n')
        write_verifier(args.path, password)
    except (OSError, ValueError, GetPassWarning):
        parser.exit(1, 'Verifier konnte nicht privat angelegt werden. Terminal, Zielpfad und Passwortlänge prüfen.\n')


if __name__ == '__main__':
    main()
