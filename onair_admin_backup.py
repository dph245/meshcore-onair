"""One session-owned export per OnAir process. No restore or arbitrary input paths."""
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import logging
from pathlib import Path
import secrets
import shutil
import sqlite3
import tempfile
from threading import Event, Lock, Thread, Timer
import time

from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

LOG = logging.getLogger('uvicorn.error.onair.backup')
LIFETIME = 30 * 60
RESERVE = 512 * 1024**2
BLOCK = 1024**2


class BackupError(Exception):
    pass


def source(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2))


def dimensions(db, path):
    size = db.execute('PRAGMA page_size').fetchone()[0] * db.execute('PRAGMA page_count').fetchone()[0]
    return dict(schema=db.execute('PRAGMA user_version').fetchone()[0], size=size,
                free=shutil.disk_usage(path.parent).free, required=2 * size + size // 50 + RESERVE)


def information(archive):
    with source(archive.path) as db:
        info = dimensions(db, archive.path)
    info['packets'] = archive.archive_stats()['total_packets']
    return info


def export(path, output, report, stop):
    def check():
        if stop.is_set():
            raise BackupError('Sicherung abgebrochen.')
        if shutil.disk_usage(path.parent).free < RESERVE:
            raise BackupError('Speicherreserve unterschritten.')

    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.onair-export-') as folder:
        snapshot = Path(folder).resolve() / 'snapshot.sqlite3'
        with source(path) as db, closing(sqlite3.connect(snapshot)) as target:
            # Pin one WAL snapshot so incoming batches cannot restart the backup indefinitely.
            db.execute('BEGIN')
            info = dimensions(db, path)
            if info['free'] < info['required']:
                raise BackupError('Zu wenig freier Speicher für die Sicherung.')
            stamp = datetime.now(timezone.utc)
            last_id = db.execute('SELECT max(id) FROM packets').fetchone()[0]
            deadline = time.monotonic() + 3600

            def progress(status, remaining, total):
                check()
                if time.monotonic() > deadline:
                    raise BackupError('Zeitlimit für die Datenbankkopie erreicht.')
                report('copy', (total - remaining) * 100 // max(total, 1))

            db.backup(target, pages=512, progress=progress, sleep=.1)
        # Reopen the standalone main file without sidecars, exactly as delivered.
        report('verify', None)
        with closing(sqlite3.connect(snapshot.as_uri() + '?mode=ro&immutable=1', uri=True)) as copy:
            copy.set_progress_handler(stop.is_set, 10000)
            if (copy.execute('PRAGMA integrity_check(1)').fetchone() != ('ok',)
                    or copy.execute('PRAGMA user_version').fetchone()[0] != info['schema']
                    or copy.execute('SELECT max(id) FROM packets').fetchone()[0] != last_id):
                raise BackupError('Integritätsprüfung der Kopie fehlgeschlagen.')
        size = snapshot.stat().st_size
        with snapshot.open('rb') as raw, gzip.GzipFile(filename='', fileobj=output, mode='wb',
                                                     compresslevel=3, mtime=0) as packed:
            while chunk := raw.read(BLOCK):
                check()
                packed.write(chunk)
                report('compress', raw.tell() * 100 // size)
    length = output.tell()
    output.seek(0)
    digest = hashlib.sha256()
    while chunk := output.read(BLOCK):
        check()
        digest.update(chunk)
        report('hash', output.tell() * 100 // length)
    output.seek(0)
    return dict(name=stamp.strftime('onair-%Y%m%d-%H%M%SZ.sqlite3.gz'), created=stamp.timestamp(),
                schema=info['schema'], last_id=last_id, size=length, sha256=digest.hexdigest())


class Backups:
    def __init__(self):
        self.lock = Lock()
        self.owner = self.file = self.timer = self.worker = None
        self.stop = Event()
        self.state = {'phase': 'idle'}
        self.last = None
        self.sending = False

    def status(self, session):
        with self.lock:
            if self.owner is session:
                return self.state.copy()
            return {'phase': 'busy' if self.worker or self.file else 'idle'}

    def start(self, path, session):
        with self.lock:
            if self.worker or self.sending or (self.file and self.owner is not session):
                return False
            self._clear()
            self.owner = session
            self.stop.clear()
            self.state = dict(phase='copy', percent=0, id=secrets.token_hex(16))
            self.worker = Thread(target=self._run, args=(path,), name='onair-backup', daemon=True)
            try:
                self.worker.start()
            except RuntimeError:
                self.worker = None
                self.state = dict(phase='error', message='Sicherung konnte nicht gestartet werden.')
            return True

    def _report(self, phase, percent):
        with self.lock:
            self.state.update(phase=phase, percent=percent)

    def _run(self, path):
        output = None
        LOG.info('Admin-Archivsicherung gestartet')
        try:
            output = tempfile.TemporaryFile(dir=path.parent)
            result = export(path, output, self._report, self.stop)
        except Exception as exc:
            if output:
                try:
                    output.close()
                except OSError:
                    LOG.warning('Temporäre Sicherungsdatei konnte nicht geschlossen werden')
            LOG.warning('Admin-Archivsicherung fehlgeschlagen (%s)', type(exc).__name__)
            message = str(exc) if isinstance(exc, BackupError) else 'Archiv konnte nicht gesichert werden.'
            with self.lock:
                self.worker = None
                if self.stop.is_set():
                    self._clear()
                else:
                    self.state = dict(phase='error', message=message)
            return
        with self.lock:
            self.worker = None
            self.file = output
            if self.stop.is_set():
                self._clear()
                return
            self.last = result['created']
            self.state.update(result, phase='ready', expires=time.time() + LIFETIME)
            self.timer = Timer(LIFETIME, self._expire, args=(self.state['id'],))
            self.timer.daemon = True
            try:
                self.timer.start()
            except RuntimeError:
                self._clear()
                LOG.error('Sicherung verworfen, Ablaufzeit konnte nicht eingerichtet werden')
                return
        LOG.info('Admin-Archivsicherung geprüft und erstellt (%d Bytes)', result['size'])

    def _clear(self):
        if self.timer:
            self.timer.cancel()
        if self.file:
            self.file.close()
        self.file = self.timer = self.owner = None
        self.state = {'phase': 'idle'}

    def _expire(self, key):
        with self.lock:
            if self.state.get('id') == key and not self.sending:
                self._clear()

    def download(self, session, key):
        with self.lock:
            if (self.owner is not session or not self.file or self.sending
                    or self.state['id'] != key or time.time() >= self.state['expires']):
                return None
            self.sending = True
            return Download(self, self.state)

    def release(self):
        with self.lock:
            self.sending = False
            if time.time() >= self.state['expires'] or self.stop.is_set():
                self._clear()

    def discard(self, session):
        with self.lock:
            if self.owner is session:
                self.stop.set()
                if not self.worker and not self.sending:
                    self._clear()

    def close(self):
        with self.lock:
            self.stop.set()
            worker = self.worker
        if worker:
            worker.join()
        with self.lock:
            if not self.sending:
                self._clear()


class Download(Response):
    """Stream a private, unlinked file without buffering it in the browser or proxy."""
    def __init__(self, backups, state):
        self.backups = backups
        super().__init__(media_type='application/gzip', headers={
            'Content-Disposition': f'attachment; filename="{state["name"]}"',
            'Content-Length': str(state['size']), 'X-Accel-Buffering': 'no',
        })

    async def __call__(self, scope, receive, send):
        try:
            LOG.info('Admin-Archivdownload gestartet')
            await send({'type': 'http.response.start', 'status': 200, 'headers': self.raw_headers})
            file = self.backups.file
            await run_in_threadpool(file.seek, 0)
            while chunk := await run_in_threadpool(file.read, BLOCK):
                await send({'type': 'http.response.body', 'body': chunk, 'more_body': True})
            await send({'type': 'http.response.body', 'body': b''})
            LOG.info('Admin-Archivdownload an HTTP-Server übergeben')
        finally:
            self.backups.release()
