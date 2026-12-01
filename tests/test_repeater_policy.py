from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from onair_archive import Archive
from onair_mqtt import build_packet
from onair_prefixes import unique_prefix
from onair_repeater_policy import RepeaterPolicy, migrate
from onair_trace_positions import PositionTimeline

KEY = '77730034' + 'a' * 56
COLLIDING_KEY = '77730035' + 'b' * 56
OTHER_KEY = '747400e7' + 'c' * 56
TRACE = '26072C311E292925318256CBA8508BDF260277730034747400E76F33A924BF92B9896F33A924747400E777730034'


class RepeaterPolicyTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / 'onair.sqlite3'
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        with self.db:
            self.db.execute('BEGIN')
            migrate(self.db)
            self.db.execute('CREATE TABLE nodes (public_key TEXT PRIMARY KEY, name TEXT, node_type INTEGER)')
            self.db.execute('CREATE TABLE manual_nodes (public_key TEXT PRIMARY KEY, name TEXT)')

    def test_empty_policy_returns_original_advert_result(self):
        expected = (dict(latitude=52, longitude=11), None)
        policy = RepeaterPolicy(self.db)
        self.assertFalse(policy.is_ignored(KEY))
        self.assertFalse(policy.has_ignored_prefix(KEY[:2]))
        self.assertIs(policy.position_at(KEY, 100, lambda: expected), expected)

    def test_dated_override_takes_precedence_at_inclusive_boundary(self):
        timeline = PositionTimeline([(1, 1, 1, 52, 10), (2, 2, 2, 53, 12)], .025)
        self.db.execute('''INSERT INTO repeater_admin
            (public_key,latitude,longitude,valid_from,approximate) VALUES (?,54,13,10,1)''', (KEY,))
        policy = RepeaterPolicy(self.db)
        for stamp, expected in [(1, (dict(latitude=52, longitude=10), None)),
                                (9.999, (None, 'position_conflict'))]:
            self.assertEqual(policy.position_at(KEY, stamp, lambda: timeline.at(stamp)), expected)
        def fallback():
            self.fail('Active override must not consult ADVERT evidence')
        for stamp in (10, 11):
            point, issue = policy.position_at(KEY.upper(), stamp, fallback)
            self.assertIsNone(issue)
            self.assertEqual(point, dict(latitude=54, longitude=13, approximate=True,
                                         source='admin_override'))
        self.assertEqual(policy.position_at(KEY, None, lambda: (None, 'missing_measurement_time')),
                         (None, 'missing_measurement_time'))

    def test_ignored_identity_stays_in_prefix_resolution_and_wins_over_override(self):
        self.db.execute('''INSERT INTO repeater_admin (public_key,ignored,latitude,longitude)
            VALUES (?,1,54,13)''', (KEY,))
        policy = RepeaterPolicy(self.db)
        self.assertTrue(policy.is_ignored(KEY.upper()))
        self.assertFalse(policy.is_ignored(KEY[:6]))
        keys = sorted((KEY, COLLIDING_KEY, OTHER_KEY))
        self.assertIsNone(unique_prefix(keys, KEY[:6]))
        self.assertTrue(policy.has_ignored_prefix(KEY[:6]))
        self.assertTrue(policy.has_ignored_prefix(KEY[:8].upper()))
        self.assertFalse(policy.has_ignored_prefix(COLLIDING_KEY[:8]))
        self.assertFalse(policy.has_ignored_prefix(''))
        self.assertFalse(policy.is_ignored(COLLIDING_KEY))
        self.assertEqual(policy.position_at(KEY, 10, lambda: self.fail('Ignored key queried')),
                         (None, 'ignored'))
        self.db.execute('UPDATE repeater_admin SET ignored=0 WHERE public_key=?', (KEY,))
        self.assertTrue(policy.is_ignored(KEY))
        released = RepeaterPolicy(self.db)
        self.assertFalse(released.is_ignored(KEY))
        self.assertEqual(released.position_at(KEY, 1, lambda: self.fail('Undated override missed')),
                         (dict(latitude=54, longitude=13, approximate=False, source='admin_override'), None))

    def test_public_policy_does_not_read_notes(self):
        self.db.execute('INSERT INTO repeater_admin (public_key, note) VALUES (?,?)', (KEY, 'intern'))
        self.db.execute('INSERT INTO repeater_admin (public_key, ignored, note) VALUES (?,1,?)',
                        (OTHER_KEY, 'ebenfalls intern'))
        def authorize(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and table == 'repeater_admin' and column == 'note':
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.db.set_authorizer(authorize)
        policy = RepeaterPolicy(self.db)
        self.assertFalse(policy.is_ignored(KEY))
        self.assertTrue(policy.is_ignored(OTHER_KEY))

    def test_database_rejects_invalid_admin_rows(self):
        for key in (KEY.upper(), KEY[:6], KEY + '\0', b'a' * 64, 'x' * 64):
            with self.subTest(key=key), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute('INSERT INTO repeater_admin (public_key) VALUES (?)', (key,))
        for fields in ((None, 11, None, 0, 0, 1), (52, None, None, 0, 0, 1),
                       (91, 11, None, 0, 0, 1), (52, 181, None, 0, 0, 1),
                       (0, 0, None, 0, 0, 1), (float('inf'), 10, None, 0, 0, 1),
                       (52, 11, float('inf'), 0, 0, 1), (52, 11, -1, 0, 0, 1),
                       (None, None, 10, 0, 0, 1), (None, None, None, 1, 0, 1),
                       (52, 11, None, 2, 0, 1), (52, 11, None, 0, 2, 1),
                       (52, 11, None, 0, 0, 1.5)):
            with self.subTest(fields=fields), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute('''INSERT INTO repeater_admin
                    (public_key,latitude,longitude,valid_from,approximate,ignored,revision)
                    VALUES (?,?,?,?,?,?,?)''', (KEY, *fields))


class RepeaterMigrationTests(unittest.TestCase):
    def test_archive_upgrades_from_18_without_changing_packet_and_trace_data(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder) / 'onair.sqlite3'
        archive = Archive(path, interval=.01)
        try:
            archive.accept(build_packet(dict(raw=TRACE, direction='rx')))
        finally:
            archive.close()
        tables = ('packets', 'trace_observation', 'trace_measurement', 'trace_sample', 'trace_backfill')
        with archive.connect() as db, db:
            db.execute('DROP TABLE repeater_admin')
            db.execute('PRAGMA user_version=18')
            before = {table: db.execute(f'SELECT * FROM {table}').fetchall() for table in tables}
            self.assertTrue(all(before.values()))

        upgraded = Archive(path, interval=.01)
        upgraded.close()
        with upgraded.connect() as db, db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 19)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM repeater_admin').fetchone()[0], 0)
            for table in tables:
                self.assertEqual(db.execute(f'SELECT * FROM {table}').fetchall(), before[table])
            db.execute('INSERT INTO repeater_admin (public_key,ignored,note) VALUES (?,1,?)',
                       (KEY, 'Testnotiz'))

        reopened = Archive(path, interval=.01)
        reopened.close()
        with reopened.connect() as db:
            self.assertTrue(RepeaterPolicy(db).is_ignored(KEY))
            self.assertEqual(db.execute('SELECT note,revision FROM repeater_admin').fetchone(),
                             ('Testnotiz', 1))

    def test_migration_uses_callers_transaction_without_reading_archive_rows(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        db = self.enterContext(closing(sqlite3.connect(Path(folder) / 'onair.sqlite3')))
        db.executescript('''CREATE TABLE packets (id INTEGER PRIMARY KEY);
            INSERT INTO packets VALUES (1);
            PRAGMA user_version=18;''')
        def authorize(action, table, *_):
            if table == 'packets' and action in (sqlite3.SQLITE_READ, sqlite3.SQLITE_INSERT,
                                                sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(authorize)
        db.execute('BEGIN')
        migrate(db)
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 19)
        db.rollback()
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 18)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='repeater_admin'").fetchone())
        with db:
            db.execute('BEGIN')
            migrate(db)
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 19)
