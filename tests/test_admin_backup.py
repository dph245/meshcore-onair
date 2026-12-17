"""Private archive export on disposable SQLite WAL files."""
from contextlib import closing
import asyncio
import gzip
import hashlib
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from onair_admin_backup import BackupError, Backups, export


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / 'sample.sqlite'
        self.db = self.enterContext(closing(sqlite3.connect(self.path, timeout=1)))
        self.db.executescript('''PRAGMA journal_mode=WAL;
            PRAGMA user_version=19;
            CREATE TABLE packets(id INTEGER PRIMARY KEY, payload BLOB);
            INSERT INTO packets VALUES(1, randomblob(3000000));''')
        self.backups = Backups()
        self.addCleanup(self.backups.close)
        self.owner = object()

    def test_pinned_wal_cutoff_and_download_digest(self):
        stages = []
        def report(stage, percent):
            if stage == 'copy' and not stages:
                self.assertLess(percent, 100)
                with self.db:
                    self.db.execute('INSERT INTO packets VALUES(2, 42)')
            stages.append(stage)
        with tempfile.TemporaryFile(dir=self.folder) as output:
            result = export(self.path, output, report, Event())
            data = output.read()
        self.assertEqual({'copy', 'verify', 'compress', 'hash'}, set(stages))
        self.assertEqual(result['last_id'], 1)
        self.assertEqual(hashlib.sha256(data).hexdigest(), result['sha256'])
        self.assertEqual(self.db.execute('SELECT max(id) FROM packets').fetchone()[0], 2)
        snapshot = self.folder / 'independent.sqlite3'
        snapshot.write_bytes(gzip.decompress(data))
        with closing(sqlite3.connect(snapshot)) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))
            self.assertEqual(db.execute('SELECT id FROM packets').fetchall(), [(1,)])
            self.assertEqual(db.execute('PRAGMA user_version').fetchone(), (19,))

    def test_mismatched_snapshot_rejected_before_compression(self):
        def alter_copy(stage, percent):
            if stage == 'verify':
                snapshot, = self.folder.glob('.onair-export-*/snapshot.sqlite3')
                with closing(sqlite3.connect(snapshot)) as db:
                    db.execute('PRAGMA user_version=1')

        with tempfile.TemporaryFile(dir=self.folder) as output:
            with self.assertRaises((BackupError, sqlite3.DatabaseError)):
                export(self.path, output, alter_copy, Event())
            self.assertEqual(output.tell(), 0)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone(), (19,))
        self.assertFalse(list(self.folder.glob('.onair-export-*')))

    def test_low_disk_and_failed_compression_never_publish(self):
        for target, options in [('onair_admin_backup.RESERVE', dict(new=10**30)),
                                ('onair_admin_backup.gzip.GzipFile', dict(side_effect=OSError('private')))]:
            with patch(target, **options):
                self.backups.start(self.path, self.owner)
                worker = self.backups.worker
                if worker:
                    worker.join(5)
            state = self.backups.status(self.owner)
            self.assertEqual(state['phase'], 'error')
            self.assertNotIn('private', state['message'])
            self.assertIsNone(self.backups.file)
            self.assertFalse(list(self.folder.glob('.onair-export-*')))

    def test_logout_during_copy(self):
        entered, resume = Event(), Event()
        def hold(*args):
            entered.set()
            resume.wait(5)
            return export(*args)
        with patch('onair_admin_backup.export', hold):
            self.backups.start(self.path, self.owner)
            worker = self.backups.worker
            self.assertTrue(entered.wait(2))
            self.backups.discard(self.owner)
            resume.set()
            worker.join(5)
        self.assertEqual(self.backups.status(self.owner), {'phase': 'idle'})
        self.assertIsNone(self.backups.file)
        self.assertFalse(list(self.folder.glob('.onair-export-*')))

    def test_one_worker_and_expiration(self):
        entered, resume = Event(), Event()
        def hold(*args):
            entered.set()
            resume.wait(5)
            return export(*args)
        with patch('onair_admin_backup.export', hold):
            self.assertTrue(self.backups.start(self.path, self.owner))
            worker = self.backups.worker
            self.assertTrue(entered.wait(2))
            self.assertFalse(self.backups.start(self.path, self.owner))
            self.assertFalse(self.backups.start(self.path, object()))
            resume.set()
            worker.join(5)
        state = self.backups.status(self.owner)
        self.assertEqual(state['phase'], 'ready')
        self.assertEqual(self.backups.status(object()), {'phase': 'busy'})
        self.assertIsNone(self.backups.download(object(), state['id']))
        self.assertIsNone(self.backups.download(self.owner, 'wrong'))
        response = self.backups.download(self.owner, state['id'])
        self.assertFalse(self.backups.start(self.path, self.owner))

        async def disconnect(message):
            if message['type'] == 'http.response.body':
                raise OSError('simulated client disconnect')

        with self.assertRaises(OSError):
            asyncio.run(response({}, None, disconnect))
        self.assertFalse(self.backups.sending)
        output = self.backups.file
        self.backups._expire(state['id'])
        self.assertTrue(output.closed)
        self.assertEqual(self.backups.status(self.owner), {'phase': 'idle'})
