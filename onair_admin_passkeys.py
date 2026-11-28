"""WebAuthn credentials and one-time enrollment for the single OnAir administrator."""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from ipaddress import ip_address
import os
from pathlib import Path
import re
from secrets import token_bytes, token_urlsafe
import sqlite3
import stat
import sys
from threading import Lock
import time

from webauthn import generate_authentication_options, generate_registration_options
from webauthn import verify_authentication_response, verify_registration_response
from webauthn.helpers import options_to_json_dict, parse_authentication_credential_json, parse_client_data_json
from webauthn.helpers import parse_registration_credential_json
from webauthn.helpers.structs import AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor
from webauthn.helpers.structs import ResidentKeyRequirement, UserVerificationRequirement

CODE = re.compile(r'[A-Za-z0-9_-]{43}')
SETUP_AGE = 15 * 60
CHALLENGE_AGE = 120
APPLICATION_ID = 0x4F41504B
MAX_CREDENTIALS = 16


class PasskeyDenied(Exception):
    pass


class PasskeyBusy(Exception):
    pass


@dataclass
class Challenge:
    value: bytes
    address: object
    expires: float
    setup_digest: bytes | None


class Passkeys:
    def __init__(self, path, origin, rp_id):
        if not path or not Path(path).expanduser().is_absolute():
            raise ValueError('Pfad der Passkey-Datenbank muss absolut sein.')
        if rp_id != 'localhost':
            try:
                ip_address(rp_id)
            except ValueError:
                labels = rp_id.split('.')
                if len(labels) < 2 or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                                             for label in labels):
                    raise ValueError('Passkeys benötigen einen festen DNS-Hostnamen.') from None
            else:
                raise ValueError('Passkeys benötigen einen festen DNS-Hostnamen.')
        self.path = Path(path).expanduser()
        self.origin, self.rp_id = origin, rp_id
        self.lock = Lock()
        self.challenges = {'login': {}, 'setup': {}}

        with os.fdopen(os.open(self.path, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600), 'rb') as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid():
                raise ValueError('Passkey-Datenbank muss dem OnAir-Benutzer gehören und privat sein.')
        with self.connect() as db, db:
            db.execute('BEGIN IMMEDIATE')
            application_id = db.execute('PRAGMA application_id').fetchone()[0]
            if application_id == 0 and not db.execute('SELECT 1 FROM sqlite_schema LIMIT 1').fetchone():
                db.execute(f'PRAGMA application_id = {APPLICATION_ID}')
                db.execute('CREATE TABLE identity (id INTEGER PRIMARY KEY CHECK (id = 1), '
                           'origin TEXT NOT NULL, handle BLOB NOT NULL)')
                db.execute('INSERT INTO identity VALUES (1, ?, ?)', (origin, token_bytes(32)))
                db.execute('CREATE TABLE credentials (id BLOB PRIMARY KEY NOT NULL, public_key BLOB NOT NULL, '
                           'sign_count INTEGER NOT NULL)')
                db.execute('CREATE TABLE setup (id INTEGER PRIMARY KEY CHECK (id = 1), digest BLOB NOT NULL, '
                           'expires INTEGER NOT NULL, replace_keys INTEGER NOT NULL)')
            elif application_id != APPLICATION_ID:
                raise ValueError('Eigene Datei für die Passkey-Datenbank verwenden.')
            identity = db.execute('SELECT origin, handle FROM identity WHERE id = 1').fetchone()
            if not identity or identity[0] != origin or not isinstance(identity[1], bytes) or len(identity[1]) != 32:
                raise ValueError('OnAir-Origin stimmt nicht mit der Passkey-Datenbank überein.')
            self.handle = identity[1]

    def connect(self):
        return closing(sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True, timeout=2))

    def issue_setup_code(self, *, replace_keys=False):
        code = token_urlsafe(32)
        with self.connect() as db, db:
            db.execute('INSERT OR REPLACE INTO setup VALUES (1, ?, ?, ?)',
                       (sha256(code.encode()).digest(), int(time.time()) + SETUP_AGE, replace_keys))
        return code

    def _check_setup(self, db, digest):
        setup = db.execute('SELECT replace_keys FROM setup WHERE id = 1 AND digest = ? AND expires > ?',
                           (digest, time.time())).fetchone()
        if setup is None:
            raise PasskeyDenied
        return bool(setup[0])

    def options(self, operation, address, setup_code=None):
        digest = None
        if operation == 'setup':
            if not isinstance(setup_code, str) or not CODE.fullmatch(setup_code):
                raise PasskeyDenied
            digest = sha256(setup_code.encode()).digest()
            with self.connect() as db:
                replace_keys = self._check_setup(db, digest)
                excluded = [PublicKeyCredentialDescriptor(id=row[0])
                            for row in db.execute('SELECT id FROM credentials')]
                if len(excluded) >= MAX_CREDENTIALS and not replace_keys:
                    raise PasskeyDenied
            options = generate_registration_options(
                rp_id=self.rp_id, rp_name='MeshCore OnAir', user_id=self.handle,
                user_name='local-admin', user_display_name='OnAir-Administrator',
                exclude_credentials=excluded, timeout=CHALLENGE_AGE * 1000,
                authenticator_selection=AuthenticatorSelectionCriteria(
                    resident_key=ResidentKeyRequirement.REQUIRED,
                    user_verification=UserVerificationRequirement.REQUIRED,
                ),
            )
        else:
            options = generate_authentication_options(
                rp_id=self.rp_id, timeout=CHALLENGE_AGE * 1000,
                user_verification=UserVerificationRequirement.REQUIRED,
            )
        challenge_id = token_urlsafe(32)
        now = time.monotonic()
        # A full queue can be drained by finishing flows or by the challenge timeout.
        active = {key: entry for key, entry in self.challenges[operation].items() if entry.expires > now}
        self.challenges[operation] = active
        if len(active) >= 128:
            raise PasskeyBusy
        active[challenge_id] = Challenge(options.challenge, address, now + CHALLENGE_AGE, digest)
        return {'challenge_id': challenge_id, 'public_key': options_to_json_dict(options)}

    def finish(self, operation, address, challenge_id, credential):
        if not isinstance(challenge_id, str) or not CODE.fullmatch(challenge_id):
            raise PasskeyDenied
        active = self.challenges[operation]
        challenge = active.get(challenge_id)
        if challenge is None or challenge.address != address:
            raise PasskeyDenied
        del active[challenge_id]
        if challenge.expires <= time.monotonic() or not isinstance(credential, dict):
            raise PasskeyDenied
        expected = dict(expected_challenge=challenge.value, expected_rp_id=self.rp_id,
                        expected_origin=self.origin, require_user_verification=True)
        if operation == 'setup':
            return self._register(challenge.setup_digest, credential, expected)
        self._authenticate(credential, expected)
        return False

    def _register(self, digest, credential, expected):
        with self.connect() as db:
            self._check_setup(db, digest)
            registration = parse_registration_credential_json(credential)
            if parse_client_data_json(registration.response.client_data_json).cross_origin:
                raise PasskeyDenied
            result = verify_registration_response(credential=registration, **expected)
            with db:
                db.execute('BEGIN IMMEDIATE')
                replace_keys = self._check_setup(db, digest)
                if replace_keys:
                    db.execute('DELETE FROM credentials')
                elif db.execute('SELECT count(*) FROM credentials').fetchone()[0] >= MAX_CREDENTIALS:
                    raise PasskeyDenied
                try:
                    db.execute('INSERT INTO credentials VALUES (?, ?, ?)',
                               (result.credential_id, result.credential_public_key, result.sign_count))
                except sqlite3.IntegrityError as exc:
                    raise PasskeyDenied from exc
                db.execute('DELETE FROM setup')
        return replace_keys

    def _authenticate(self, credential, expected):
        assertion = parse_authentication_credential_json(credential)
        if (assertion.response.user_handle != self.handle
                or parse_client_data_json(assertion.response.client_data_json).cross_origin):
            raise PasskeyDenied
        with self.connect() as db:
            recorded = db.execute('SELECT public_key, sign_count FROM credentials WHERE id = ?',
                                  (assertion.raw_id,)).fetchone()
            if recorded is None:
                raise PasskeyDenied
            public_key, sign_count = recorded
            result = verify_authentication_response(credential=assertion, credential_public_key=public_key,
                                                    credential_current_sign_count=sign_count, **expected)
            if result.new_sign_count != sign_count:
                with db:
                    change = db.execute('UPDATE credentials SET sign_count = ? WHERE id = ? AND sign_count = ?',
                                        (result.new_sign_count, result.credential_id, sign_count))
                    if change.rowcount != 1:
                        raise PasskeyDenied


def main():
    import argparse
    from onair_admin_auth import AdminAuth

    parser = argparse.ArgumentParser(description='Lokalen Einmalcode für die Passkey-Einrichtung ausgeben.')
    parser.add_argument('--replace', action='store_true',
                        help='Bei erfolgreicher Einrichtung die bisherigen Passkeys und Sitzungen widerrufen.')
    args = parser.parse_args()
    if not sys.stdout.isatty():
        parser.exit(1, 'Ein interaktives Terminal ist erforderlich.\n')
    try:
        auth = AdminAuth.from_env()
        if not auth or not auth.passkeys:
            raise ValueError
        code = auth.passkeys.issue_setup_code(replace_keys=args.replace)
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(1, 'Passkey-Einrichtung konnte nicht vorbereitet werden. Admin-Konfiguration prüfen.\n')
    print(f'OnAir-Einmalcode (15 Minuten gültig) für {auth.origin}/admin/setup')
    print(code)


if __name__ == '__main__':
    main()
