"""Index resume, revision durability and automatic activation at the UTC boundary."""
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from onair_admin_history import backfill_batch, index_ready, migrate
from onair_archive import Archive
from onair_web import Dashboard
from test_public_repeater_policy import MOVED, MOVED_SIGNER, VISIBLE, VISIBLE_SIGNER, flood, iso, signed_advert
from test_trace import reception


def write_trace(archive, tag, stamp, path, observer=VISIBLE):
    packet = reception(tag=tag, route=''.join(key[:8] for key in path), flags=2, snrs=(1,), observer=observer)
    packet['received_at'] = iso(stamp)
    with archive.connect() as db:
        archive._write(db, [packet])
        return db.execute('SELECT MAX(id) FROM packets').fetchone()[0]


class AdminHistoryTests(unittest.TestCase):
    def test_migration_and_bounded_resume_without_packet_reads_and_with_live_ingestion(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder) / 'old.sqlite'
        archive = Archive(path, interval=.01)
        archive.close()
        moved, visible = write_trace(archive, 1, 100, (MOVED, VISIBLE)), write_trace(archive, 2, 110, (VISIBLE,))
        def authorize(action, table, *_):
            return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ and table == 'packets' else sqlite3.SQLITE_OK

        with archive.connect() as db:
            original = db.execute('SELECT * FROM packets ORDER BY id').fetchall()
            with db:
                db.execute('DROP TABLE trace_repeater_ref')
                db.execute('DROP TABLE trace_repeater_backfill')
                db.set_authorizer(authorize)
                migrate(db)
            self.assertFalse(index_ready(db))
            self.assertFalse(backfill_batch(db, limit=1))
            self.assertEqual(db.execute('SELECT cursor,observation_cursor FROM trace_repeater_backfill').fetchone(),
                             (moved, moved))
            refs = set(db.execute('SELECT * FROM trace_repeater_ref'))
            self.assertEqual(refs, {(MOVED[:8], moved), (VISIBLE[:8], moved), (VISIBLE, moved)})

        new_trace = write_trace(archive, 3, 120, (MOVED, MOVED), observer='a9'*32)
        # Reopen the archive and let its ordinary writer finish the remaining work.
        reopened = Archive(path, interval=.01)
        try:
            deadline = time.monotonic() + 4
            with reopened.connect() as db:
                while time.monotonic() < deadline and not index_ready(db):
                    time.sleep(.02)
                self.assertTrue(index_ready(db))
                self.assertEqual(set(db.execute('SELECT * FROM trace_repeater_ref')), refs | {
                    (VISIBLE[:8], visible), (VISIBLE, visible), (MOVED[:8], new_trace), ('a9'*32, new_trace)
                })
                self.assertEqual(db.execute('SELECT * FROM packets WHERE id<? ORDER BY id', (new_trace,)).fetchall(),
                                 original)
                self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 19)
        finally:
            reopened.close()

    def test_epoch_and_revision_survive_restart_and_ignore_note_only_edits(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder) / 'store.sqlite'
        archive = Archive(path)
        archive.close()
        epoch, revision = archive.repeater_policy().revision
        self.assertEqual(revision, 0)
        with archive.connect() as db, db:
            db.execute('INSERT INTO repeater_admin(public_key,note) VALUES (?,?)', (MOVED, 'Intern'))
            db.execute('UPDATE repeater_admin SET note=? WHERE public_key=?', ('Neue Notiz', MOVED))
        self.assertEqual(archive.repeater_policy().revision, (epoch, 0))
        with archive.connect() as db, db:
            db.execute('UPDATE repeater_admin SET ignored=1 WHERE public_key=?', (MOVED,))
        reopened = Archive(path)
        reopened.close()
        self.assertEqual(reopened.repeater_policy().revision, (epoch, 1))
        self.assertTrue(reopened.repeater_policy().is_ignored(MOVED))


class ScheduledActivationTests(unittest.IsolatedAsyncioTestCase):
    async def test_idle_websocket_and_warm_current_cache_activate_without_ingestion(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        archive = await asyncio.to_thread(Archive, Path(folder) / 'test.sqlite', .01)
        await asyncio.to_thread(archive.close)
        clock = [int(time.time())]
        threshold = clock[0] + 10
        with archive.connect() as db:
            archive._write(db, [signed_advert(MOVED_SIGNER, clock[0] - 60, 'Mover', 52, 10).to_dict(),
                                signed_advert(VISIBLE_SIGNER, clock[0] - 60, 'Peer', 52, 10.5).to_dict(),
                                flood(clock[0] - 50, (MOVED, VISIBLE)).to_dict()])
            with db:
                db.execute('INSERT INTO repeater_admin(public_key,latitude,longitude,valid_from) VALUES (?,?,?,?)',
                           (MOVED, 53, 10, threshold))
        with patch('onair_web.time.time', side_effect=lambda: clock[0]):
            dashboard = Dashboard(archive)
            await dashboard.refresh_policy()
            baseline = dashboard.status()['public_policy_revision']
            old, old_etag = archive.neighbor_response('table')
            queue = asyncio.Queue(maxsize=8)
            dashboard.listeners[queue] = True
            count = archive.saved
            task = asyncio.create_task(dashboard.pump())
            try:
                # A note-only update is invisible to the public cache and stream.
                with archive.connect() as db, db:
                    db.execute('UPDATE repeater_admin SET note=?,revision=revision+1 WHERE public_key=?',
                               ('Private note', MOVED))
                await dashboard.refresh_policy()
                self.assertEqual(dashboard.status()['public_policy_revision'], baseline)
                self.assertEqual(archive.neighbor_response('table'), (old, old_etag))
                self.assertTrue(queue.empty())
                clock[0] = threshold
                async with asyncio.timeout(4):
                    while True:
                        payload = json.loads(await queue.get())
                        if payload['status']['public_policy_revision'] != baseline:
                            break
                self.assertEqual(payload['type'], 'snapshot')
                self.assertEqual(archive.saved, count)
                new, new_etag = archive.neighbor_response('table')
                self.assertNotEqual(new, old)
                self.assertNotEqual(new_etag, old_etag)
                moved = next(item for item in archive.map_nodes()['items'] if item['public_key'] == MOVED)
                self.assertEqual(moved['latitude'], 53)
                self.assertNotIn('Private note', json.dumps(payload))
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
