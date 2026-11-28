"""Die Repeater-Verwaltung lokal über HTTPS einrichten und testen."""
import argparse
from base64 import b64encode
from contextlib import closing
from getpass import GetPassWarning, getpass
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from onair_admin_auth import read_verifier, write_verifier
from tools.accept_repeater_admin import backup

HOST = '127.0.0.1'
PORT = 8443
ORIGIN = f'https://{HOST}:{PORT}'


def setup(folder, source):
    verifier = folder / 'admin-verifier'
    if not verifier.exists():
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            password = getpass('Admin-Passwort (mindestens 16 Zeichen): ')
            if password != getpass('Passwort wiederholen: '):
                raise ValueError('Passwörter stimmen nicht überein.')
        write_verifier(verifier, password)
    read_verifier(verifier)
    print('Admin-Verifier bereit.')

    key, cert = folder / 'https.key', folder / 'https.crt'
    if not (key.exists() and cert.exists()):
        if key.exists() or cert.exists():
            raise ValueError(f'Unvollständiges HTTPS-Dateipaar in {folder}.')
        with TemporaryDirectory(dir=folder) as temporary:
            temporary = Path(temporary)
            subprocess.run([
                'openssl', 'req', '-x509', '-newkey', 'ec',
                '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-noenc', '-sha256', '-days', '14',
                '-subj', '/CN=OnAir Local Test', '-addext', f'subjectAltName=IP:{HOST}',
                '-keyout', str(temporary / key.name), '-out', str(temporary / cert.name),
            ], check=True)
            key.hardlink_to(temporary / key.name)
            cert.hardlink_to(temporary / cert.name)
    print('HTTPS-Zertifikat und Schlüssel bereit.')

    database = folder / 'onair.sqlite3'
    if not database.exists():
        with TemporaryDirectory(dir=folder) as temporary:
            copy = Path(temporary) / database.name
            print(f'Erstelle SQLite-Kopie von {source} …', flush=True)
            elapsed_ms = backup(source, copy, 180)
            database.hardlink_to(copy)
            print(f'Sicherung abgeschlossen in {elapsed_ms / 1000:.1f} s.')
    print(f'Testarchiv: {database}')
    print('Nächster Schritt: .venv/bin/python tools/local_admin.py start')


def start(folder, disabled):
    database = folder / 'onair.sqlite3'
    if not database.is_file():
        raise ValueError('Testarchiv fehlt. Zuerst setup ausführen.')
    if not disabled:
        read_verifier(folder / 'admin-verifier')
    env = dict(os.environ, ONAIR_ADMIN_ENABLED='false' if disabled else 'true',
               ONAIR_ADMIN_ORIGIN=ORIGIN, ONAIR_ADMIN_CIDRS=f'{HOST}/32',
               ONAIR_ADMIN_TRUSTED_PROXY='', ONAIR_ADMIN_VERIFIER_FILE=str(folder / 'admin-verifier'),
               ONAIR_DB_PATH=str(database), ONAIR_MQTT_HOST=HOST, ONAIR_MQTT_PORT='1',
               ONAIR_MQTT_TLS='false', ONAIR_MQTT_USERNAME='', ONAIR_MQTT_PASSWORD='',
               ONAIR_MQTT_CA_CERTS='')
    os.chdir(ROOT)
    os.execve(sys.executable, [
        sys.executable, '-m', 'uvicorn', 'onair_web:app', '--host', HOST, '--port', str(PORT),
        '--workers', '1', '--no-proxy-headers', '--ssl-certfile', str(folder / 'https.crt'),
        '--ssl-keyfile', str(folder / 'https.key'),
    ], env)


def status(folder):
    database = folder / 'onair.sqlite3'
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        version = db.execute('PRAGMA user_version').fetchone()[0]
        print(f'Schema {version}: {database}')
        if version < 19:
            print('Die Migration erfolgt beim Start der Testinstanz.')
            return
        for table in ('trace_backfill', 'trace_repeater_backfill'):
            print(table, dict(db.execute(f'SELECT * FROM {table} WHERE singleton=1').fetchone()))


def browser(folder):
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    cert = x509.load_pem_x509_certificate((folder / 'https.crt').read_bytes())
    key = cert.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    fingerprint = b64encode(sha256(key).digest()).decode('ascii')
    subprocess.run([
        'chromium', f'--user-data-dir={folder / "chromium-profile"}',
        f'--ignore-certificate-errors-spki-list={fingerprint}', f'{ORIGIN}/admin',
    ], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    setup_args = commands.add_parser('setup', help='Testkopie, Verifier und HTTPS-Dateien einrichten')
    setup_args.add_argument('--source', type=Path, default=ROOT / 'data/onair.sqlite3')
    start_args = commands.add_parser('start', help='OnAir mit HTTPS starten')
    start_args.add_argument('--disabled', action='store_true', help='Admin-Zugang ausgeschaltet lassen')
    commands.add_parser('status', help='Schema und Backfill der Testkopie lesen')
    commands.add_parser('browser', help='Admin-Oberfläche in einem separaten Chromium-Profil öffnen')
    args = parser.parse_args()
    os.umask(0o077)
    folder = Path(os.environ.get('ONAIR_TEST_DIR', '~/.local/share/onair-admin-test')).expanduser().resolve()
    if folder.is_relative_to(ROOT):
        parser.exit(1, 'Das private Testverzeichnis muss außerhalb des Repositories liegen.\n')
    try:
        if args.command == 'setup':
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = folder.stat()
        if not folder.is_dir() or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError(f'Testverzeichnis muss dir gehören und privat sein: {folder}')
        for name in ('onair.sqlite3', 'admin-verifier', 'https.key', 'https.crt'):
            if (folder / name).is_symlink():
                raise ValueError(f'Testdatei darf kein symbolischer Link sein: {name}')
        if args.command == 'setup':
            setup(folder, args.source.expanduser().resolve())
        elif args.command == 'start':
            start(folder, args.disabled)
        elif args.command == 'status':
            status(folder)
        else:
            browser(folder)
    except (OSError, ValueError, GetPassWarning, sqlite3.Error, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'Lokaler OnAir-Test: {exc}\n')


if __name__ == '__main__':
    main()
