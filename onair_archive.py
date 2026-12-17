"""SQLite reception archive; one writer, bounded batches, independent readers."""
import json
import hashlib
from bisect import insort
from collections import OrderedDict
from contextlib import closing
from heapq import merge
from itertools import chain, islice
import logging
import os
from pathlib import Path
from queue import Queue, Empty, Full
import sqlite3
from threading import Thread, Event, Lock
import time
import uuid
from datetime import datetime
from onair_rf_neighbors import topic_identity, parse_report
from onair_prefixes import unique_prefix
from onair_prefix_explorer import PrefixExplorer
from onair_map_visibility import MapVisibility
from onair_repeater_policy import RepeaterPolicy, migrate as migrate_repeater_admin
from onair_repeaters import (record_repeater, repeater_summary, repeater_token,
                             record_repeater_observer, attach_observer_signals)
from onair_scopes import scope_label
from onair_payload import decode_payload_details
from onair_discovery import discovery_sessions
from onair_trace import trace_sessions, WINDOW_SECONDS as TRACE_WINDOW_SECONDS
import onair_trace_history as trace_history
from onair_trace_positions import TracePositionCache
from onair_observers import record_observer, observer_comparison
from onair_observer_radio import PUBLIC_KEY, observer_display_id
from onair_observer_radio import current_radio_profiles, migrate_radio, radio_profile_at, record_radio
from onair_neighbors import (record_path, record_path_pairs, rebuild_path_pairs,
                             neighbor_summary, neighbor_page, neighbor_map)
from onair_distance import INDEX_SQL, analyze as analyze_distance, response as distance_response
import onair_admin_history as admin_history
from onair_mobile_archive import activity as mobile_activity
from onair_mobile_archive import live_messages as mobile_live_messages
from onair_mobile_archive import messages as mobile_messages
from onair_mobile_archive import propagation as mobile_propagation, project_receptions
from onair_mobile_archive import receptions as mobile_receptions
from onair_positions import (MODES as POSITION_MODES, backup_before_migration,
                             migrate as migrate_positions, maintain as maintain_positions,
                             evaluate as evaluate_positions)

ARCHIVE_STATS_TTL = 30


def database_path():
    return Path(os.environ.get('ONAIR_DB_PATH', str(Path(__file__).with_name('onair.sqlite3')))).expanduser().resolve()


def packet_search_text(packet):
    decoded = packet['decoded']
    advert = decoded.get('advert') or {}
    return ' '.join(str(value) for value in (packet['observer_hash'] or '', packet['path'],
        ' '.join(decoded['hops']), decoded.get('group_text') or '', decoded.get('group_channel') or '',
        advert.get('name') or '', advert.get('public_key') or '')).casefold()


class Archive:
    def __init__(self, path=None, interval=5, position_mode=None):
        self.path = Path(path) if path is not None else database_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.interval = interval
        self.position_mode = position_mode or os.environ.get('ONAIR_POSITION_MODE', 'legacy')
        if self.position_mode not in POSITION_MODES:
            raise ValueError('ONAIR_POSITION_MODE muss legacy, compare oder normalized sein')
        self.position_failure = None
        self.queue = Queue(maxsize=10000)
        self.stopping = Event()
        self.error = None
        self.dropped = 0
        self.saved = 0
        self.trace_revision = 0
        self._trace_locations = TracePositionCache()
        self._admin_trace_locations = TracePositionCache()
        self._admin_trace_lock = Lock()
        self._mobile_locations = TracePositionCache()
        self._mobile_map_lock = Lock()
        self.rf_neighbor_queue = Queue(maxsize=128)
        self.rf_neighbor_saved = 0
        self.rf_neighbor_dropped = 0
        self.rf_neighbor_error = None
        self._names_lock = Lock()
        self._neighbors_lock = Lock()
        self._neighbors_json = None
        self._neighbors_items = None
        self._neighbors_responses = OrderedDict()
        self._neighbors_expires = 0
        self._distance_lock = Lock()
        self._distance_cache = OrderedDict()
        self._stats_lock = Lock()
        self._stats_cache = None
        self._stats_expires = 0
        self._stats_count = None
        self.prefix_explorer = PrefixExplorer(self.connect)
        self.position_backup = backup_before_migration(self.path)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript('''
                CREATE TABLE IF NOT EXISTS packets (
                    id INTEGER PRIMARY KEY, received REAL NOT NULL,
                    kind TEXT NOT NULL, channel TEXT, observer_hash TEXT,
                    search_text TEXT NOT NULL, packet_json TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS packets_received ON packets(received);
                CREATE INDEX IF NOT EXISTS packets_kind_id ON packets(kind, id);
                CREATE INDEX IF NOT EXISTS packets_channel_id ON packets(channel, id);
                CREATE INDEX IF NOT EXISTS packets_hash_id ON packets(observer_hash, id);
                CREATE TABLE IF NOT EXISTS nodes (
                    public_key TEXT PRIMARY KEY, name TEXT, advert_time INTEGER NOT NULL,
                    first_seen REAL NOT NULL, last_seen REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS noise_samples (
                    id INTEGER PRIMARY KEY, received_at TEXT NOT NULL,
                    noise_floor INTEGER NOT NULL);
            ''')
            with db:
                db.execute('BEGIN')
                if db.execute('PRAGMA user_version').fetchone()[0] < 3:
                    db.execute('''CREATE TABLE IF NOT EXISTS repeater_receptions (
                        token TEXT PRIMARY KEY, count INTEGER NOT NULL,
                        rssi INTEGER, min_rssi INTEGER, max_rssi INTEGER,
                        last_seen REAL NOT NULL)''')
                    db.execute('DELETE FROM repeater_receptions')
                    for (raw,) in db.execute('SELECT packet_json FROM packets ORDER BY id'):
                        record_repeater(db, json.loads(raw))
                    db.execute('PRAGMA user_version=3')
                if db.execute('PRAGMA user_version').fetchone()[0] < 4:
                    db.execute('ALTER TABLE packets ADD COLUMN repeater_token TEXT')
                    for packet_id, raw in db.execute('SELECT id,packet_json FROM packets'):
                        db.execute('UPDATE packets SET repeater_token=? WHERE id=?',
                                   (repeater_token(json.loads(raw)), packet_id))
                    db.execute('CREATE INDEX packets_repeater_received ON packets(repeater_token,received,id)')
                    db.execute('PRAGMA user_version=4')
                if db.execute('PRAGMA user_version').fetchone()[0] < 5:
                    columns = {row[1] for row in db.execute('PRAGMA table_info(nodes)')}
                    for column in ('node_type INTEGER', 'latitude REAL', 'longitude REAL', 'position_time INTEGER'):
                        if column.split()[0] not in columns:
                            db.execute('ALTER TABLE nodes ADD COLUMN ' + column)
                    for (raw,) in db.execute("SELECT packet_json FROM packets WHERE kind='ADVERT' ORDER BY id"):
                        self._record_node(db, json.loads(raw))
                    db.execute('PRAGMA user_version=5')
                if db.execute('PRAGMA user_version').fetchone()[0] < 6:
                    columns = {row[1] for row in db.execute('PRAGMA table_info(packets)')}
                    for column in ('origin_id', 'origin'):
                        if column not in columns:
                            db.execute('ALTER TABLE packets ADD COLUMN ' + column + ' TEXT')
                    db.execute('CREATE TABLE IF NOT EXISTS observers (origin_id TEXT PRIMARY KEY, origin TEXT, last_seen REAL NOT NULL, count INTEGER NOT NULL)')
                    db.execute('CREATE TABLE IF NOT EXISTS observer_receptions (token TEXT NOT NULL, origin_id TEXT NOT NULL, count INTEGER NOT NULL, best_rssi INTEGER, best_snr REAL, last_seen REAL NOT NULL, PRIMARY KEY(token,origin_id))')
                    db.execute('DELETE FROM observers')
                    db.execute('DELETE FROM observer_receptions')
                    for packet_id, raw in db.execute('SELECT id,packet_json FROM packets ORDER BY id'):
                        packet = json.loads(raw)
                        db.execute('UPDATE packets SET origin_id=?,origin=? WHERE id=?',
                                   (packet.get('origin_id'), packet.get('origin'), packet_id))
                        record_observer(db, packet)
                    db.execute('CREATE INDEX IF NOT EXISTS packets_origin_id ON packets(origin_id,id)')
                    db.execute('PRAGMA user_version=6')
                if db.execute('PRAGMA user_version').fetchone()[0] < 7:
                    columns = {row[1] for row in db.execute('PRAGMA table_info(noise_samples)')}
                    for column in ('origin_id', 'origin'):
                        if column not in columns:
                            db.execute('ALTER TABLE noise_samples ADD COLUMN ' + column + ' TEXT')
                    db.execute('CREATE INDEX IF NOT EXISTS noise_origin_id ON noise_samples(origin_id,id)')
                    db.execute('PRAGMA user_version=7')
                if db.execute('PRAGMA user_version').fetchone()[0] < 8:
                    columns = {row[1] for row in db.execute('PRAGMA table_info(noise_samples)')}
                    if 'status_at' not in columns:
                        db.execute('ALTER TABLE noise_samples ADD COLUMN status_at TEXT')
                    db.execute('PRAGMA user_version=8')
                if db.execute('PRAGMA user_version').fetchone()[0] < 9:
                    db.execute('''CREATE TABLE IF NOT EXISTS repeater_paths (
                        path TEXT PRIMARY KEY, count INTEGER NOT NULL,
                        first_seen REAL NOT NULL, last_seen REAL NOT NULL)''')
                    db.execute('DELETE FROM repeater_paths')
                    for (raw,) in db.execute('SELECT packet_json FROM packets ORDER BY id'):
                        record_path(db, json.loads(raw))
                    db.execute('PRAGMA user_version=9')
                if db.execute('PRAGMA user_version').fetchone()[0] < 10:
                    db.execute('''CREATE TABLE IF NOT EXISTS node_advert_paths (
                        public_key TEXT PRIMARY KEY, received REAL NOT NULL, reception TEXT NOT NULL)''')
                    for (raw,) in db.execute("SELECT packet_json FROM packets WHERE kind='ADVERT' ORDER BY id"):
                        self._record_advert_path(db, json.loads(raw))
                    db.execute('PRAGMA user_version=10')
                if db.execute('PRAGMA user_version').fetchone()[0] < 11:
                    db.execute('''CREATE TABLE IF NOT EXISTS repeater_pairs (
                        source TEXT NOT NULL, target TEXT NOT NULL, count INTEGER NOT NULL,
                        forward_count INTEGER NOT NULL, reverse_count INTEGER NOT NULL,
                        first_seen REAL NOT NULL, last_seen REAL NOT NULL,
                        PRIMARY KEY(source,target)) WITHOUT ROWID''')
                    rebuild_path_pairs(db)
                    db.execute('PRAGMA user_version=11')
                db.execute('''CREATE TABLE IF NOT EXISTS manual_nodes (
                        public_key TEXT PRIMARY KEY CHECK(length(public_key)=64
                            AND public_key NOT GLOB '*[^0-9a-f]*'),
                        name TEXT NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 128),
                        latitude REAL NOT NULL CHECK(latitude BETWEEN -90 AND 90),
                        longitude REAL NOT NULL CHECK(longitude BETWEEN -180 AND 180),
                        source TEXT NOT NULL CHECK(length(trim(source)) BETWEEN 1 AND 512),
                        created_at REAL NOT NULL, updated_at REAL NOT NULL,
                        CHECK(latitude != 0 OR longitude != 0))''')
                if db.execute('PRAGMA user_version').fetchone()[0] < 12:
                    db.execute('PRAGMA user_version=12')
                if db.execute('PRAGMA user_version').fetchone()[0] < 13:
                    # One historical index build; no duplicated event archive.
                    db.execute(INDEX_SQL)
                    db.execute('PRAGMA user_version=13')
                if db.execute('PRAGMA user_version').fetchone()[0] < 14:
                    db.execute('''CREATE TABLE IF NOT EXISTS repeater_observer_signals (
                        token TEXT NOT NULL, origin_id TEXT NOT NULL, origin TEXT,
                        rssi INTEGER, min_rssi INTEGER, max_rssi INTEGER,
                        last_seen REAL NOT NULL, PRIMARY KEY(token,origin_id))''')
                    db.execute('DELETE FROM repeater_observer_signals')
                    for (raw,) in db.execute('SELECT packet_json FROM packets WHERE repeater_token IS NOT NULL ORDER BY id'):
                        record_repeater_observer(db, json.loads(raw))
                    db.execute('PRAGMA user_version=14')
                if db.execute('PRAGMA user_version').fetchone()[0] < 15:
                    db.execute('''CREATE TABLE IF NOT EXISTS rf_neighbor_messages (
                        id INTEGER PRIMARY KEY, reception_id TEXT NOT NULL UNIQUE,
                        topic TEXT NOT NULL, received_at TEXT NOT NULL,
                        payload BLOB NOT NULL, qos INTEGER NOT NULL,
                        retain INTEGER NOT NULL, dup INTEGER NOT NULL, mid INTEGER,
                        parse_error TEXT)''')
                    db.execute('''CREATE TABLE IF NOT EXISTS rf_neighbor_reports (
                        message_id INTEGER PRIMARY KEY REFERENCES rf_neighbor_messages(id),
                        iata TEXT NOT NULL, observer_key TEXT NOT NULL,
                        origin TEXT, origin_id TEXT, source_timestamp TEXT, reported_at REAL,
                        self_scopes TEXT, self_default_scope TEXT,
                        total_neighbors INTEGER, queried_neighbors INTEGER, truncated INTEGER)''')
                    db.execute('''CREATE TABLE IF NOT EXISTS rf_neighbor_entries (
                        message_id INTEGER NOT NULL REFERENCES rf_neighbor_reports(message_id),
                        position INTEGER NOT NULL, pubkey TEXT NOT NULL, snr REAL,
                        heard_secs_ago INTEGER, heard_at REAL, scopes TEXT, status TEXT,
                        PRIMARY KEY(message_id,position))''')
                    db.execute('CREATE INDEX IF NOT EXISTS rf_neighbor_received ON rf_neighbor_messages(received_at,id)')
                    db.execute('CREATE INDEX IF NOT EXISTS rf_neighbor_observer_time ON rf_neighbor_reports(observer_key,reported_at,message_id)')
                    db.execute('CREATE INDEX IF NOT EXISTS rf_neighbor_pubkey ON rf_neighbor_entries(pubkey,message_id)')
                    db.execute('PRAGMA user_version=15')
                if db.execute('PRAGMA user_version').fetchone()[0] < 16:
                    migrate_positions(db)
                if db.execute('PRAGMA user_version').fetchone()[0] < 17:
                    migrate_radio(db)
                if db.execute('PRAGMA user_version').fetchone()[0] < 18:
                    trace_history.migrate(db)
                if db.execute('PRAGMA user_version').fetchone()[0] < 19:
                    migrate_repeater_admin(db)
                admin_history.migrate(db)
            self._trace_backfill = trace_history.status(db)
            self._trace_repeater_index_ready = admin_history.index_ready(db)
            self._load_names(db)
            self._radio_profiles = current_radio_profiles(db)
            self._radio_status = list(self._radio_profiles.values())
        self.worker = Thread(target=self._run, name='onair-archive', daemon=True)
        self.worker.start()
        self.rf_neighbor_worker = Thread(target=self._run_rf_neighbors,
                                         name='onair-rf-neighbors', daemon=True)
        self.rf_neighbor_worker.start()

    def connect(self):
        # Connections are owned by their calling thread and explicitly closed below.
        return closing(sqlite3.connect(self.path, timeout=5))

    def repeater_policy(self):
        with self.connect() as db:
            db.execute('BEGIN')
            return RepeaterPolicy(db)

    def review_repeater(self, db, key, settings):
        from onair_admin_repeaters import preview
        with self._admin_trace_lock:
            return preview(db, key, settings, position_cache=self._admin_trace_locations)

    def archive_stats(self):
        with self._stats_lock:
            if self._stats_cache is not None and time.monotonic() < self._stats_expires:
                return self._stats_cache
            total = recent = size = None
            try:
                size = self._database_size()
            except OSError:
                pass
            try:
                total, recent = self._packet_counts()
            except (OSError, sqlite3.Error):
                pass
            self._stats_cache = dict(total_packets=total, packets_last_24h=recent,
                                     database_bytes=size)
            self._stats_expires = time.monotonic() + ARCHIVE_STATS_TTL
            return self._stats_cache

    def _packet_counts(self):
        uri = self.path.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.execute('BEGIN')
            now = time.time()
            last_id = db.execute('SELECT MAX(id) FROM packets').fetchone()[0]
            # OnAir appends packets at increasing IDs. Run manual table changes
            # with OnAir stopped so the next process starts with a fresh count.
            if last_id is None:
                total = 0
            elif self._stats_count is None or last_id < self._stats_count[1]:
                total = db.execute('SELECT COUNT(*) FROM packets INDEXED BY packets_received').fetchone()[0]
            else:
                total, previous_id = self._stats_count
                if last_id > previous_id:
                    total += db.execute('SELECT COUNT(*) FROM packets WHERE id > ?',
                                        (previous_id,)).fetchone()[0]
            recent = db.execute('SELECT COUNT(*) FROM packets WHERE received BETWEEN ? AND ?',
                                (now - 86400, now)).fetchone()[0]
        self._stats_count = (total, last_id) if last_id is not None else None
        return total, recent

    def _database_size(self):
        size = self.path.stat().st_size
        for suffix in ('-wal', '-shm', '-journal'):
            try:
                size += self.path.with_name(self.path.name + suffix).stat().st_size
            except FileNotFoundError:
                # SQLite creates and removes sidecars as journal state changes.
                pass
        return size

    def _load_names(self, db):
        self.names = dict(db.execute('SELECT public_key, name FROM nodes'))

    @property
    def names(self):
        return self._names

    @names.setter
    def names(self, names):
        keys = sorted(names)
        with self._names_lock:
            self._names = names
            self._name_keys = keys

    def resolve(self, token):
        if len(token) < 4:
            return None
        with self._names_lock:
            return self._names.get(unique_prefix(self._name_keys, token))

    def discovery(self, hours=24, limit=100):
        cutoff = time.time() - hours * 3600
        with self.connect() as db:
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            visible = policy.packet_filter(db)
            rows = db.execute(f'''SELECT id,received,packet_json FROM packets
                WHERE kind='CONTROL' AND received>=? {visible} ORDER BY id DESC LIMIT 5001''',
                              (cutoff,)).fetchall()
            names = dict(db.execute('SELECT public_key,name FROM nodes'))
        sessions, ignored = discovery_sessions(
            [(row_id, received, json.loads(raw)) for row_id, received, raw in rows[:5000]], names)
        return dict(items=sessions[:limit], hours=hours, window_seconds=60,
                    scanned=min(len(rows), 5000), ignored=ignored,
                    truncated=len(rows) > 5000, more_sessions=len(sessions) > limit)

    def traces(self, hours=24, limit=100):
        cutoff = time.time() - hours * 3600
        with self.connect() as db:
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            visible = policy.packet_filter(db)
            rows = db.execute(f'''SELECT id,received,packet_json FROM packets
                WHERE kind='TRACE' AND received>=? {visible} ORDER BY id DESC LIMIT 5001''',
                              (cutoff,)).fetchall()
            names = {key: name for key, name in db.execute('SELECT public_key,name FROM nodes')
                     if not policy.is_ignored(key)}
        sessions, histories, ignored = trace_sessions(
            [(row_id, received, json.loads(raw)) for row_id, received, raw in rows[:5000]], names)
        return dict(items=sessions[:limit], histories=histories[:100], hours=hours,
                    window_seconds=TRACE_WINDOW_SECONDS, scanned=min(len(rows), 5000),
                    ignored=ignored, truncated=len(rows) > 5000,
                    more_sessions=len(sessions) > limit, more_routes=len(histories) > 100)

    def trace_map(self, start, end, before, first, last, hops, grouped=False):
        from onair_trace_map import browse, grouped_snapshot, grouped_page
        if grouped:
            # Small bounded cache: page/group clicks never recompute correlation.
            with self._distance_lock, self.connect() as db:
                db.execute('BEGIN')
                policy = RepeaterPolicy(db)
                key = (start, end, first, last, hops, policy.historical_key)
                cache = getattr(self, '_trace_groups', None)
                if cache is None:
                    cache = self._trace_groups = OrderedDict()
                entry = cache.get(key)
                if entry is None or time.monotonic() >= entry[0]:
                    entry = (time.monotonic() + 120, grouped_snapshot(db, start, end, first, last, hops, policy=policy))
                    cache[key] = entry
                    while len(cache) > 2:
                        cache.popitem(last=False)
                cache.move_to_end(key)
                return grouped_page(entry[1], before)
        with self.connect() as db:
            db.execute('BEGIN')
            return browse(db, start, end, before, first, last, hops)

    def trace_map_detail(self, identity):
        from onair_trace_map import detail
        return self.trace_history(detail, identity)

    def trace_history(self, query, *args):
        # Serialize expensive map requests without blocking the archive writer.
        with self._distance_lock, self.connect() as db:
            deadline = time.monotonic() + 12
            db.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
            db.execute('BEGIN')
            return query(db, *args, position_cache=self._trace_locations)

    def _position_failed(self, exc):
        # Latch comparison failures until restart; never cache a normalized mismatch.
        self.position_failure = str(exc)

    def accept(self, packet):
        self._enqueue(packet.to_dict())

    def accept_noise(self, sample):
        self.accept_observer_status(sample, None)

    def accept_observer_status(self, sample, report):
        if sample is not None or report is not None:
            self._enqueue({'observer_status': (dict(sample) if sample is not None else None, report)})

    def accept_rf_neighbors(self, message):
        # Callback does no JSON parsing or SQLite work. Each delivery is an event;
        # only retries of this same queued event share a reception_id.
        item = dict(message, reception_id=uuid.uuid4().hex)
        try:
            self.rf_neighbor_queue.put_nowait(item)
        except Full:
            self.rf_neighbor_dropped += 1
            logging.error('RF-Nachbarschaftsarchiv voll: Empfang verworfen (%s)',
                          self.rf_neighbor_dropped)

    def _write_rf_neighbors(self, db, message):
        parsed = None
        error = None
        try:
            iata, observer_key = topic_identity(message['topic'])
            parsed = parse_report(message['payload'], observer_key)
        except Exception as exc:
            # Raw data remains usable even after malformed JSON or a future
            # incompatible schema. No payload content is emitted to logs.
            error = type(exc).__name__
        with db:
            row = db.execute('''INSERT INTO rf_neighbor_messages
                (reception_id,topic,received_at,payload,qos,retain,dup,mid,parse_error)
                VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(reception_id) DO NOTHING''',
                (message['reception_id'], message['topic'], message['received_at'],
                 message['payload'], message['qos'], message['retain'], message['dup'],
                 message['mid'], error))
            if not row.rowcount:
                return  # Retry after an already successful commit.
            message_id = row.lastrowid
            if parsed is not None:
                report, entries = parsed
                db.execute('''INSERT INTO rf_neighbor_reports
                    (message_id,iata,observer_key,origin,origin_id,source_timestamp,reported_at,
                     self_scopes,self_default_scope,total_neighbors,queried_neighbors,truncated)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (message_id, iata, observer_key, report['origin'], report['origin_id'],
                     report['source_timestamp'], report['reported_at'], report['self_scopes'],
                     report['self_default_scope'], report['total_neighbors'],
                     report['queried_neighbors'], report['truncated']))
                db.executemany('''INSERT INTO rf_neighbor_entries
                    (message_id,position,pubkey,snr,heard_secs_ago,heard_at,scopes,status)
                    VALUES(?,?,?,?,?,?,?,?)''',
                    [(message_id, n, e['pubkey'], e['snr'], e['heard_secs_ago'],
                      e['heard_at'], e['scopes'], e['status']) for n, e in enumerate(entries)])
        self.rf_neighbor_saved += 1
        if error:
            logging.warning('RF-Nachbarschaftsmeldung nur als Rohdaten archiviert (%s)', error)

    def _run_rf_neighbors(self):
        # Separate queue/connection/transactions: parser failures, overload and
        # retry waits never occupy the existing RX/status writer.
        pending = None
        with self.connect() as db:
            db.execute('PRAGMA foreign_keys=ON')
            while pending is not None or not self.stopping.is_set() or not self.rf_neighbor_queue.empty():
                if pending is None:
                    try:
                        pending = self.rf_neighbor_queue.get(timeout=0.1)
                    except Empty:
                        continue
                try:
                    self._write_rf_neighbors(db, pending)
                except sqlite3.Error as exc:
                    self.rf_neighbor_error = str(exc)
                    logging.exception('RF-Nachbarschaftsarchiv konnte nicht geschrieben werden')
                    if self.stopping.wait(self.interval):
                        return
                    continue
                pending = None
                self.rf_neighbor_error = None

    def _enqueue(self, item):
        try:
            self.queue.put_nowait(item)
        except Full:
            self.dropped += 1
            logging.error('Archiv-Warteschlange voll: Empfang verworfen (%s)', self.dropped)

    def _write(self, db, batch):
        updated_names = {}
        updated_radio = {}
        trace_packets = []
        with db:
            for p in batch:
                if 'observer_status' in p:
                    sample, report = p['observer_status']
                    if sample is not None:
                        db.execute('INSERT INTO noise_samples(received_at,noise_floor,origin_id,origin,status_at) VALUES(?,?,?,?,?)',
                                   (sample['received_at'], sample['noise_floor'],
                                    sample.get('origin_id'), sample.get('origin'), sample.get('status_at')))
                    if report is not None:
                        current = record_radio(db, report)
                        if current is not None:
                            updated_radio[report.origin_id] = current
                    continue
                d = p['decoded']
                record_repeater(db, p)
                record_repeater_observer(db, p)
                record_observer(db, p)
                record_path(db, p)
                received = datetime.fromisoformat(p['received_at']).timestamp()
                ins = db.execute('INSERT INTO packets(received,kind,channel,observer_hash,search_text,packet_json,repeater_token,origin_id,origin) VALUES(?,?,?,?,?,?,?,?,?)',
                    (received, d['payload_name'], d.get('group_channel'), p['observer_hash'], packet_search_text(p),
                     json.dumps(p, ensure_ascii=False), repeater_token(p), p.get('origin_id'), p.get('origin')))
                if d['payload_name'] == 'TRACE':
                    trace_packets.append((ins.lastrowid, received, p))
                node = self._record_node(db, p)
                if node is not None:
                    key, name = node
                    updated_names[key] = name
                self._record_advert_path(db, p)
            trace_history.record_batch(db, trace_packets)
            record_path_pairs(db, batch)
            maintain_positions(db)
        # Publish only after commit. A failed batch leaves the resolver untouched.
        if updated_radio:
            self._radio_profiles.update(updated_radio)
            self._radio_status = list(self._radio_profiles.values())
        if updated_names:
            with self._names_lock:
                for key, name in updated_names.items():
                    if key not in self._names:
                        insort(self._name_keys, key)
                    self._names[key] = name
        if trace_packets or updated_radio or updated_names:
            self.trace_revision += 1
        self.saved += sum('observer_status' not in p for p in batch)

    @staticmethod
    def _record_node(db, packet):
        decoded = packet['decoded']
        a = decoded.get('advert')
        if not a or decoded.get('advert_status') or a.get('signature_status') != 'Gültig':
            return
        received = datetime.fromisoformat(packet['received_at']).timestamp()
        position_time = a['timestamp'] if a.get('latitude') is not None and a.get('longitude') is not None else None
        return db.execute('''INSERT INTO nodes
            (public_key,name,advert_time,first_seen,last_seen,node_type,latitude,longitude,position_time)
            VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(public_key) DO UPDATE SET
            name=CASE WHEN excluded.advert_time > nodes.advert_time THEN excluded.name ELSE nodes.name END,
            node_type=CASE WHEN excluded.advert_time >= nodes.advert_time THEN excluded.node_type ELSE nodes.node_type END,
            advert_time=MAX(nodes.advert_time,excluded.advert_time),
            first_seen=MIN(nodes.first_seen,excluded.first_seen),
            last_seen=MAX(nodes.last_seen,excluded.last_seen),
            latitude=CASE WHEN excluded.position_time >= COALESCE(nodes.position_time,-1) THEN excluded.latitude ELSE nodes.latitude END,
            longitude=CASE WHEN excluded.position_time >= COALESCE(nodes.position_time,-1) THEN excluded.longitude ELSE nodes.longitude END,
            position_time=CASE WHEN excluded.position_time >= COALESCE(nodes.position_time,-1) THEN excluded.position_time ELSE nodes.position_time END
            RETURNING public_key,name''',
            (a['public_key'], a.get('name'), a['timestamp'], received, received,
             a.get('node_type'), a.get('latitude'), a.get('longitude'), position_time)).fetchone()

    @staticmethod
    def _record_advert_path(db, packet):
        decoded = packet['decoded']
        advert = decoded.get('advert')
        if (packet.get('direction') != 'rx' or not advert or decoded.get('advert_status')
                or advert.get('signature_status') != 'Gültig'):
            return
        received = datetime.fromisoformat(packet['received_at']).timestamp()
        reception = dict(received=received, origin=packet.get('origin'),
                         origin_id=packet.get('origin_id'),
                         hops=decoded.get('hops', []) if decoded.get('route_type') in (0, 1) else None)
        db.execute('''INSERT INTO node_advert_paths VALUES(?,?,?)
            ON CONFLICT(public_key) DO UPDATE SET received=excluded.received, reception=excluded.reception
            WHERE excluded.received >= node_advert_paths.received''',
            (advert['public_key'], received, json.dumps(reception, ensure_ascii=False)))

    def mesh_live_nodes(self):
        """On-demand bootstrap only; include invisible identities for collision checks."""
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            nodes = [dict(row) for row in db.execute('''SELECT public_key,name,node_type,
                advert_time,latitude,longitude,position_time,first_seen,last_seen FROM nodes''')]
            tokens = [row[0] for row in db.execute('''SELECT token FROM repeater_receptions
                UNION SELECT source FROM repeater_pairs UNION SELECT target FROM repeater_pairs''')]
            manual = [dict(row) for row in db.execute('SELECT * FROM manual_nodes ORDER BY public_key')]
        visibility = MapVisibility(nodes, manual, policy=policy)
        now = time.time()
        public_nodes = [policy.node_position(n, now) if not visibility.hidden(n['public_key'], n['node_type'])
                        else dict(n, latitude=None, longitude=None, position_time=None)
                        for n in nodes if not policy.is_ignored(n['public_key'])]
        public_manual = []
        for n in manual:
            key = n['public_key']
            if policy.is_ignored(key):
                continue
            if visibility.hidden(key):
                n = dict(n, latitude=None, longitude=None)
            else:
                n = policy.node_position(n, now)
            public_manual.append(n)
        return {'nodes': public_nodes, 'tokens': policy.public_tokens(tokens, now), 'manual_nodes': public_manual,
                'map_repeater_keys': visibility.repeater_keys}

    def mesh_live_replay(self):
        from onair_replay import replay_response
        return replay_response(self.connect)

    def map_nodes(self):
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            rows = db.execute('''SELECT nodes.*, reception FROM nodes
                LEFT JOIN node_advert_paths USING(public_key) ORDER BY public_key''').fetchall()
            manual = [dict(row) for row in db.execute('SELECT public_key,name FROM manual_nodes')]
        visibility = MapVisibility(rows, manual, policy=policy)
        prefixes = {}
        for row in rows:
            if policy.is_ignored(row['public_key']):
                continue
            for length in range(2, len(row['public_key']) + 1, 2):
                token = row['public_key'][:length]
                prefixes[token] = None if token in prefixes else row
        now = time.time()
        cutoff = now - 28 * 24 * 60 * 60
        items = []
        without_position = inactive = 0
        for row in rows:
            key = row['public_key']
            if policy.is_ignored(key):
                continue
            row = policy.node_position(dict(row), now)
            historical = row['last_seen'] <= cutoff
            if historical:
                inactive += 1
            if historical and row['node_type'] != 2:
                continue
            if (row['latitude'] is None or row['longitude'] is None or
                  (row['latitude'] == 0 and row['longitude'] == 0)):
                without_position += 1
            elif not visibility.hidden(row['public_key'], row['node_type']):
                item = dict(row)
                item['historical'] = historical
                raw = item.pop('reception')
                item['advert_path'] = reception = json.loads(raw) if raw else None
                if reception and (policy.is_ignored(reception.get('origin_id')) or
                                  not all(policy.flood_hop_visible(token, reception['received'])
                                          for token in reception.get('hops') or ())):
                    item['advert_path'] = reception = None
                if reception and reception['hops'] is not None:
                    hops = []
                    for token in reception['hops']:
                        collision = policy.historical_collision(token, reception['received'])
                        match = None if collision else prefixes.get(token)
                        hops.append(dict(token=token, name=match['name'] if match else None,
                                         resolved=match is not None,
                                         ambiguous=collision or (token in prefixes and match is None)))
                    reception['hops'] = hops
                items.append(item)
        manual_overrides = [
            policy.node_position(dict(n, node_type=2, first_seen=None, last_seen=None,
                                      historical=False, advert_path=None), now)
            for n in manual if n['public_key'] not in prefixes and not policy.is_ignored(n['public_key'])
            and policy.override_at(n['public_key'], now) and not visibility.hidden(n['public_key'])
        ]
        items.extend(manual_overrides)
        # Reuse the already loaded rows: search must expose every repeater candidate,
        # including identities excluded from marker display by the existing rules.
        visible = {item['public_key'] for item in items}
        repeaters = [dict(public_key=row['public_key'], name=row['name'],
                          unavailable=('Hash-Präfix-Kollision: Standort ausgeblendet'
                                       if visibility.hidden(row['public_key']) else
                                       None if row['public_key'] in visible else 'Keine bekannte Kartenposition'),
                          historical=row['last_seen'] <= cutoff)
                     for row in rows if row['node_type'] == 2 and not policy.is_ignored(row['public_key'])]
        repeaters.extend(dict(public_key=row['public_key'], name=row['name'], unavailable=None, historical=False)
                         for row in manual_overrides)
        return {'items': items, 'repeaters': repeaters,
                'without_position': without_position, 'inactive': inactive,
                'map_repeater_keys': visibility.repeater_keys}

    def neighbors(self, db=None, policy=None, now=None):
        if db is not None:
            return neighbor_summary(db, policy=policy, now=now)
        with self.connect() as db, db:
            db.execute('BEGIN')
            return neighbor_summary(db)

    def distance_analysis(self, start, end, minimum=200, source='', target='', offset=0):
        pair = tuple(sorted((source, target)))
        # Keep expensive requests out of the existing neighbor snapshot lock.
        with self._distance_lock, self.connect() as db:
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            key = (start, end, minimum, pair, self.position_mode, self.position_failure, policy.historical_key)
            cached = self._distance_cache.get(key)
            if cached is None or time.monotonic() >= cached[0]:
                mode = 'legacy' if self.position_failure else self.position_mode
                result = evaluate_positions(db, mode, lambda factory:
                    analyze_distance(db, start, end, minimum, source, target,
                                     positions_factory=factory, policy=policy), self._position_failed)
                cached = (time.monotonic() + 120, result)
                self._distance_cache[key] = cached
                while len(self._distance_cache) > 2:
                    self._distance_cache.popitem(last=False)
            self._distance_cache.move_to_end(key)
            return distance_response(cached[1], source, target, offset)

    def _refresh_neighbors(self):
        # Caller owns the lock; all clients and representations share one snapshot.
        with self.connect() as db:
            db.execute('BEGIN')
            policy, now = RepeaterPolicy(db), time.time()
            key = policy.current_key(now)
            if (self._neighbors_items is None or time.monotonic() >= self._neighbors_expires
                    or key != self._neighbors_policy):
                self._neighbors_items = self.neighbors(db, policy, now)['items']
                self._neighbors_policy = key
                self._neighbors_json = None
                self._neighbors_responses.clear()
                self._neighbors_expires = time.monotonic() + 30

    def neighbors_json(self):
        with self._neighbors_lock:
            self._refresh_neighbors()
            if self._neighbors_json is None:
                self._neighbors_json = json.dumps({'items': self._neighbors_items}, ensure_ascii=False,
                                                 separators=(',', ':')).encode('utf-8')
            return self._neighbors_json

    def route_snapshot(self):
        # Snapshots are replaced, never mutated. Search outside the shared lock.
        with self._neighbors_lock:
            self._refresh_neighbors()
            return self._neighbors_items

    def neighbor_response(self, mode, **options):
        with self._neighbors_lock:
            self._refresh_neighbors()
            key = (mode, tuple(sorted(options.items())))
            if key not in self._neighbors_responses:
                result = (neighbor_map(self._neighbors_items) if mode == 'map'
                          else neighbor_page(self._neighbors_items, **options))
                body = json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                etag = '"' + hashlib.sha256(body).hexdigest() + '"'
                self._neighbors_responses[key] = (body, etag)
                if len(self._neighbors_responses) > 64:
                    self._neighbors_responses.popitem(last=False)
            self._neighbors_responses.move_to_end(key)
            return self._neighbors_responses[key]

    def observer_comparison(self):
        with self.connect() as db, db:
            db.execute('BEGIN')
            return observer_comparison(db)

    def observer_radio_status(self):
        # The archive worker replaces the snapshot after commit and never mutates it.
        return self._radio_status

    def observer_radio_at(self, origin_id, received_at):
        with self.connect() as db, db:
            db.execute('BEGIN')
            return radio_profile_at(db, origin_id, received_at)

    def noise_history(self, limit=500):
        """Latest readings per observer, in receipt order (legacy IDs stay NULL)."""
        with self.connect() as db:
            rows = db.execute('''SELECT received_at,noise_floor,origin_id,origin,status_at FROM (
                SELECT *, ROW_NUMBER() OVER (PARTITION BY origin_id ORDER BY id DESC) AS rank
                FROM noise_samples) WHERE rank <= ? ORDER BY id''',
                              (limit,)).fetchall()
        return [dict(received_at=row[0], noise_floor=row[1],
                     **{key: value for key, value in zip(('origin_id', 'origin', 'status_at'), row[2:])
                        if value is not None}) for row in rows]

    def repeaters(self, hours=8, include_observers=True, *, include_archived=False):
        from onair_mqtt import node_label
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            rows = db.execute('SELECT * FROM repeater_receptions').fetchall()
            signals = db.execute('SELECT * FROM repeater_observer_signals').fetchall() if include_observers else []
            names = dict(db.execute('SELECT public_key,name FROM nodes'))
        items = repeater_summary(rows, names, node_label, policy)
        archived = []
        # Resolve identities using all known tokens before filtering activity.
        if hours:
            since = time.time() - hours * 3600
            if include_archived:
                archived = [{key: item[key] for key in ('id', 'name', 'tokens', 'count', 'last_seen')}
                            for item in items if item['last_seen'] < since and item['min_rssi'] is not None]
            items = [item for item in items if item['last_seen'] >= since]
        if include_observers:
            attach_observer_signals(items, [s for s in signals if not policy.is_ignored(s['origin_id'])])
            if hours:
                for item in items:
                    item['observers'] = [signal for signal in item['observers']
                                         if signal['last_seen'] >= since]
        return {'items': items, 'archived': archived} if include_archived else {'items': items}

    def repeater_history(self, identity, hours=24, limit=500, *, now=None, start=None, end=None):
        empty = {'items': [], 'has_more': False, 'total': 0, 'sampled': False}
        since = start
        if since is None:
            since = (time.time() if now is None else now) - hours * 3600 if hours else 0
        where = """FROM packets WHERE repeater_token = ? AND received >= ?
            AND json_extract(packet_json, '$.rssi') IS NOT NULL"""
        if end is not None:
            where += ' AND received < ?'
        with self.connect() as db:
            # Resolve tokens, read the bounds and stream the rows in the same snapshot.
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            if policy.has_ignored_prefix(identity):
                return empty
            if policy.has_ignored:
                policy.install_packet_filter(db)
                where += ' AND onair_packet_visible(packet_json)'
            db.row_factory = sqlite3.Row
            # Every token is at least one byte. Only candidates in this branch
            # can affect the shared resolver's result for the requested identity.
            prefix = identity[:2]
            bounds = (prefix, prefix + '\uffff')
            candidates = db.execute(
                'SELECT * FROM repeater_receptions WHERE token >= ? AND token < ?', bounds).fetchall()
            names = dict(db.execute(
                'SELECT public_key,name FROM nodes WHERE public_key >= ? AND public_key < ?', bounds))
            items = repeater_summary(candidates, names, str, policy)
            item = next((item for item in items if item['id'] == identity), None)
            if item is None:
                return empty
            db.row_factory = None
            bounds = (since,) if end is None else (since, end)
            params = [(token, *bounds) for token in item['tokens']]
            # A single token can stream in index order. Merge those streams
            # without asking SQLite to sort all matching rows across tokens.
            streams = [db.execute("""SELECT received, json_extract(packet_json, '$.rssi'),
                origin_id, origin, id """ + where + ' ORDER BY received,id', args) for args in params]
            rows = merge(*streams, key=lambda row: (row[0], row[4])) if len(streams) > 1 else streams[0]
            selected = list(islice(rows, max(0, limit) + 1))
            total = len(selected)
            if total > limit and selected:
                start = selected[0][0]
                latest = [db.execute('SELECT received ' + where +
                                     ' ORDER BY received DESC,id DESC LIMIT 1', args).fetchone()
                          for args in params]
                end = max(row[0] for row in latest if row is not None)
                # Keep real first/last/min/max readings per time bucket and observer.
                buckets = {}
                bucket_count = max(1, limit // 4)
                for total, row in enumerate(chain(selected, rows), 1):
                    bucket = min(bucket_count - 1, int((row[0] - start) / (end - start) * bucket_count)) if end > start else 0
                    key = (observer_display_id(row[2]) or None, bucket)
                    if key not in buckets:
                        buckets[key] = [row, row, row, row]
                    else:
                        values = buckets[key]
                        values[1] = row
                        if row[1] < values[2][1]:
                            values[2] = row
                        if row[1] > values[3][1]:
                            values[3] = row
                selected = sorted({row[4]: row for values in buckets.values() for row in values}.values(),
                                  key=lambda row: (row[0], row[4]))
        return {'items': [{'received': row[0], 'rssi': row[1],
                           'origin_id': row[2], 'origin': row[3]} for row in selected],
                'has_more': False, 'total': total, 'sampled': len(selected) < total}

    def _run(self):
        batch = []
        deadline = time.monotonic() + self.interval
        retry_backfill = 0
        with self.connect() as db:
            while not self.stopping.is_set() or batch or not self.queue.empty():
                if len(batch) < 100:
                    try:
                        batch.append(self.queue.get(timeout=0.1))
                    except Empty:
                        pass
                while len(batch) < 100:
                    try:
                        batch.append(self.queue.get_nowait())
                    except Empty:
                        break
                if batch and (len(batch) >= 100 or time.monotonic() >= deadline or self.stopping.is_set()):
                    try:
                        self._write(db, batch)
                    except sqlite3.Error as exc:
                        self.error = str(exc)
                        logging.exception('Archiv konnte nicht geschrieben werden')
                        if self.stopping.wait(self.interval):
                            return
                        continue
                    batch.clear()
                    self.error = None
                    deadline = time.monotonic() + self.interval
                if (not self.stopping.is_set() and self.queue.empty()
                        and not self._trace_backfill['done'] and time.monotonic() >= retry_backfill):
                    try:
                        previous = self._trace_backfill
                        self._trace_backfill = trace_history.backfill_batch(db)
                        self.trace_revision += 1
                        done = self._trace_backfill['done']
                        count = self._trace_backfill['scanned']
                        if done or count // 1000 != previous['scanned'] // 1000:
                            logging.info('TRACE-Backfill: %s Archivempfänge gelesen%s',
                                         count, ' (fertig)' if done else '')
                    except (sqlite3.Error, ValueError, TypeError):
                        logging.exception('TRACE-Backfill unterbrochen, neuer Versuch in 10 Sekunden')
                        retry_backfill = time.monotonic() + 10
                elif (not self.stopping.is_set() and self.queue.empty()
                      and not self._trace_repeater_index_ready and time.monotonic() >= retry_backfill):
                    try:
                        self._trace_repeater_index_ready = admin_history.backfill_batch(db)
                    except (sqlite3.Error, ValueError, TypeError):
                        logging.exception('TRACE-Repeater-Index unterbrochen, neuer Versuch in 10 Sekunden')
                        retry_backfill = time.monotonic() + 10

    def close(self):
        self.stopping.set()
        self.worker.join()
        self.rf_neighbor_worker.join()
        if self.error:
            raise RuntimeError(f'Archiv nicht vollständig gespeichert: {self.error}')
        if self.rf_neighbor_error:
            raise RuntimeError(f'RF-Nachbarschaftsarchiv nicht vollständig gespeichert: {self.rf_neighbor_error}')

    def search_nodes(self, q='', after=None, limit=50):
        clauses, args = ['NOT EXISTS (SELECT 1 FROM repeater_admin a WHERE a.public_key=lower(nodes.public_key) AND a.ignored=1)'], []
        if '*' in q:
            clauses.append('instr(casefold(public_key), ?) = 1')
            args.append(q.split('*', 1)[0].casefold())
        elif q:
            clauses.append('(instr(casefold(COALESCE(name, \'\')), ?) > 0 OR instr(casefold(public_key), ?) > 0)')
            args.extend([q.casefold(), q.casefold()])
        if after is not None:
            clauses.append('public_key > ?')
            args.append(after)
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        with self.connect() as db:
            db.create_function('casefold', 1, str.casefold, deterministic=True)
            db.row_factory = sqlite3.Row
            rows = db.execute('SELECT public_key,name,advert_time,first_seen,last_seen FROM nodes' +
                              where + ' ORDER BY public_key LIMIT ?', args + [limit + 1]).fetchall()
        items = [dict(row) for row in rows[:limit]]
        return {'items': items, 'next_after': items[-1]['public_key'] if len(rows) > limit else None}

    def mobile_messages(self, channel, cursor=None):
        with self.connect() as db:
            return mobile_messages(db, channel, cursor)

    def mobile_receptions(self, channel, ident, cursor, live=False, renew=False):
        with self.connect() as db:
            return mobile_receptions(db, channel, ident, cursor, live, renew)

    def mobile_propagation(self, channel, ident, cursor, renew=False, *, topology=False, candidates=False):
        if topology:
            with self.connect() as db:
                return mobile_propagation(db, channel, ident, cursor, renew, topology=True, candidates=candidates)
        with self._mobile_map_lock, self.connect() as db:
            return mobile_propagation(db, channel, ident, cursor, renew, position_cache=self._mobile_locations)

    def mobile_activity(self, channels):
        with self.connect() as db:
            return mobile_activity(db, channels)

    def mobile_live_messages(self, channel, cursor):
        with self.connect() as db:
            return mobile_live_messages(db, channel, cursor)

    def archive_observers(self):
        with self.connect() as db:
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            observers = {}
            for key, name in db.execute(
                    "SELECT origin_id,origin FROM observers WHERE origin_id!='' ORDER BY last_seen,origin_id"):
                if not policy.is_ignored(key):
                    key = observer_display_id(key)
                    observers[key] = name or observers.get(key)
            return sorted((dict(origin_id=key, origin=name) for key, name in observers.items()),
                          key=lambda item: ((item['origin'] or '').casefold(), item['origin_id']))

    def reception_map(self, ident):
        with self._mobile_map_lock, self.connect() as db:
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            row = db.execute('SELECT received,packet_json FROM packets WHERE id=?', (ident,)).fetchone()
            if not row:
                return None
            received, raw = row
            packet = policy.public_packet(json.loads(raw), received)
            if packet is None:
                return None
            decoded = packet['decoded']
            if (packet.get('direction') != 'rx' or decoded.get('payload_type') == 9
                    or decoded.get('route_type') not in (0, 1)):
                return None
            return project_receptions(db, [(ident, received, packet)], policy, self._mobile_locations)

    def search(self, q='', kind='', channel='', observer_hash='', since=None, until=None, before=None,
               limit=50, *, origin_id='', timeline=False):
        clauses, args = [], []
        for column, value in (('kind', kind), ('channel', channel),
                              ('observer_hash', observer_hash.upper())):
            if value:
                clauses.append(f'{column} = ?')
                args.append(value)
        if origin_id:
            if PUBLIC_KEY.fullmatch(origin_id):
                # Match spellings in the small observer directory. Keep the existing
                # packets_origin_id index usable for both paging and the timeline.
                clauses.append('origin_id IN (SELECT origin_id FROM observers WHERE origin_id=? COLLATE NOCASE)')
            else:
                clauses.append('origin_id=?')
            args.append(origin_id)
        for column, op, value in (('received', '>=', since), ('received', '<=', until), ('id', '<', before)):
            if value is not None:
                clauses.append(f'{column} {op} ?')
                args.append(value)
        with self.connect() as db:
            db.execute('BEGIN')
            policy = RepeaterPolicy(db)
            if q and policy.projects_hop_labels:
                def matches_public_packet(raw):
                    packet = policy.public_packet(json.loads(raw))
                    return packet is not None and query in packet_search_text(packet)

                query = q.casefold()
                db.create_function('onair_packet_matches', 1, matches_public_packet, deterministic=True)
                clauses.append('onair_packet_matches(packet_json)')
            else:
                if q:
                    clauses.append('instr(search_text, ?) > 0')
                    args.append(q.casefold())
                if policy.has_ignored:
                    policy.install_packet_filter(db)
                    clauses.append('onair_packet_visible(packet_json)')
            if policy.has_ignored or timeline:
                deadline = time.monotonic() + 5
                db.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
            where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
            if timeline:
                # Same transaction and visibility predicates as the reception list.
                start, end = since, until
                by_time = not (kind or channel or origin_id or observer_hash or q or policy.has_ignored)
                if start is None or end is None:
                    if by_time:
                        # Two index seeks instead of reading every archived timestamp.
                        source = ' FROM packets INDEXED BY packets_received' + where
                        low, high = (db.execute('SELECT ' + fn + '(received)' + source, args).fetchone()[0]
                                     for fn in ('min', 'max'))
                    else:
                        low, high = db.execute('SELECT min(received),max(received) FROM packets' + where, args).fetchone()
                    if low is None:
                        return dict(start=None, end=None, counts=[])
                    start = low if start is None else start
                    end = high if end is None else end
                counts = [0] * (24 if end > start else 1)
                width = (end - start) / len(counts) or 1
                if by_time:
                    # Covering range counts avoid a temporary GROUP BY tree on the full archive.
                    for i in range(len(counts)):
                        last = i == len(counts) - 1
                        upper = '<=' if last else '<'
                        sql = ('SELECT count(*) FROM packets INDEXED BY packets_received'
                               ' WHERE received>=? AND received' + upper + '?')
                        bounds = [start + i * width, end if last else start + (i + 1) * width]
                        if before is not None:
                            sql += ' AND id<?'
                            bounds.append(before)
                        counts[i] = db.execute(sql, bounds).fetchone()[0]
                    return dict(start=start, end=end, counts=counts)
                sql = ('SELECT min(?,CAST((received-?)/? AS INTEGER)),count(*) FROM packets'
                       + where + ' GROUP BY 1')
                for bucket, count in db.execute(sql, [len(counts) - 1, start, width, *args]):
                    counts[bucket] = count
                return dict(start=start, end=end, counts=counts)
            rows = db.execute('SELECT id,received,packet_json FROM packets' + where + ' ORDER BY id DESC LIMIT ?',
                              args + [limit + 1]).fetchall()
        items = [dict(id=ident, packet=policy.public_packet(json.loads(raw), received))
                 for ident, received, raw in rows[:limit]]
        for item in items:
            decoded = item['packet']['decoded']
            decoded['scope_label'] = scope_label(decoded)
            decoded.update(decode_payload_details(decoded))
            if decoded.get('payload_type') == 9:
                item['packet'].update(path='TRACE (SNR-Pfad)', last_hop='Unbekannt')
        return {'items': items, 'next_before': items[-1]['id'] if len(rows) > limit else None}
