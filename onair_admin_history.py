"""Schema-19 administrative revisions, audit records and indexed TRACE impact."""
from collections import defaultdict
from hashlib import sha256
import json

import onair_trace_history as trace_history
from onair_repeater_policy import RepeaterPolicy

BATCH_SIZE = 100

ROUTE_REFS = '''INSERT OR IGNORE INTO trace_repeater_ref(token,measurement_id)
    SELECT lower(hex(substr(NEW.route, offset, NEW.hash_bytes))), NEW.id
    FROM (WITH RECURSIVE offsets(offset) AS (
        SELECT 1 WHERE NEW.hash_bytes IN (1,2,4,8) AND length(NEW.route)>=NEW.hash_bytes
        UNION ALL SELECT offset+NEW.hash_bytes FROM offsets
          WHERE offset+2*NEW.hash_bytes-1<=length(NEW.route)
    ) SELECT offset FROM offsets);'''

OBSERVER_REF = '''INSERT OR IGNORE INTO trace_repeater_ref(token,measurement_id)
    SELECT lower(NEW.observer_id),NEW.measurement_id
    WHERE NEW.measurement_id IS NOT NULL AND length(NEW.observer_id)=64;'''

DROP_OBSERVER_REF = '''DELETE FROM trace_repeater_ref
    WHERE measurement_id=OLD.measurement_id AND token=lower(OLD.observer_id) AND length(token)=64
    AND NOT EXISTS (SELECT 1 FROM trace_observation
        WHERE measurement_id=OLD.measurement_id AND lower(observer_id)=lower(OLD.observer_id));'''


class TraceIndexPending(ValueError):
    pass


def _trigger(db, name, event, table, body, when=''):
    db.execute(f'CREATE TRIGGER IF NOT EXISTS {name} AFTER {event} ON {table} {when} BEGIN {body} END')


def migrate(db):
    """Add the remaining schema-19 tables. Existing archives are indexed later."""
    for sql in (
        '''CREATE TABLE IF NOT EXISTS repeater_admin_state (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), epoch TEXT NOT NULL,
            public_revision INTEGER NOT NULL, evidence_revision INTEGER NOT NULL)''',
        'INSERT OR IGNORE INTO repeater_admin_state VALUES (1,lower(hex(randomblob(16))),0,0)',
        '''CREATE TABLE IF NOT EXISTS repeater_admin_audit (
            id INTEGER PRIMARY KEY, public_key TEXT NOT NULL, administrator TEXT NOT NULL,
            action TEXT NOT NULL, changed_at REAL NOT NULL,
            before_json TEXT NOT NULL, after_json TEXT NOT NULL)''',
        '''CREATE INDEX IF NOT EXISTS repeater_admin_audit_key
            ON repeater_admin_audit(public_key,id DESC)''',
        '''CREATE TABLE IF NOT EXISTS trace_repeater_ref (
            token TEXT NOT NULL, measurement_id INTEGER NOT NULL,
            PRIMARY KEY(token,measurement_id)) WITHOUT ROWID''',
        '''CREATE INDEX IF NOT EXISTS trace_repeater_ref_measurement
            ON trace_repeater_ref(measurement_id,token)''',
        '''CREATE TABLE IF NOT EXISTS trace_repeater_backfill (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1),
            high INTEGER NOT NULL, cursor INTEGER NOT NULL, observation_high INTEGER NOT NULL,
            observation_cursor INTEGER NOT NULL, done INTEGER NOT NULL)''',
        '''INSERT OR IGNORE INTO trace_repeater_backfill
            SELECT 1,measurement_high,0,observation_high,0,measurement_high=0 AND observation_high=0
            FROM (SELECT COALESCE((SELECT MAX(id) FROM trace_measurement),0) AS measurement_high,
                         COALESCE((SELECT MAX(packet_id) FROM trace_observation),0) AS observation_high)''',
    ):
        db.execute(sql)

    public = 'UPDATE repeater_admin_state SET public_revision=public_revision+1 WHERE singleton=1;'
    evidence = 'UPDATE repeater_admin_state SET evidence_revision=evidence_revision+1 WHERE singleton=1;'
    for operation, row in (('insert', 'NEW'), ('delete', 'OLD')):
        _trigger(db, 'repeater_admin_public_' + operation, operation, 'repeater_admin',
                 public, f'WHEN {row}.ignored=1 OR {row}.latitude IS NOT NULL')
    public_fields = ('ignored', 'latitude', 'longitude', 'valid_from', 'approximate')
    _trigger(db, 'repeater_admin_public_update', 'UPDATE', 'repeater_admin', public,
             'WHEN ' + ' OR '.join(f'OLD.{field} IS NOT NEW.{field}' for field in public_fields))

    for table in ('nodes', 'manual_nodes', 'trace_sample'):
        for op in ('insert', 'update', 'delete'):
            _trigger(db, f'admin_evidence_{table}_{op}', op, table, evidence)
    _trigger(db, 'admin_trace_route_insert', 'INSERT', 'trace_measurement', ROUTE_REFS + evidence)
    _trigger(db, 'admin_trace_route_update', 'UPDATE OF route,hash_bytes', 'trace_measurement',
             'DELETE FROM trace_repeater_ref WHERE measurement_id=OLD.id AND length(token)<64;'
             + ROUTE_REFS + evidence)
    _trigger(db, 'admin_trace_route_delete', 'DELETE', 'trace_measurement',
             'DELETE FROM trace_repeater_ref WHERE measurement_id=OLD.id;' + evidence)
    _trigger(db, 'admin_trace_observer_insert', 'INSERT', 'trace_observation', OBSERVER_REF + evidence)
    _trigger(db, 'admin_trace_observer_update', 'UPDATE', 'trace_observation',
             DROP_OBSERVER_REF + OBSERVER_REF + evidence)
    _trigger(db, 'admin_trace_observer_delete', 'DELETE', 'trace_observation', DROP_OBSERVER_REF + evidence)


def index_ready(db):
    return bool(db.execute('SELECT done FROM trace_repeater_backfill WHERE singleton=1').fetchone()[0])


def backfill_batch(db, limit=BATCH_SIZE):
    """Index at most one bounded projection batch and commit its cursor atomically."""
    with db:
        db.execute('BEGIN IMMEDIATE')
        high, cursor, observation_high, observation_cursor, done = db.execute(
            'SELECT high,cursor,observation_high,observation_cursor,done FROM trace_repeater_backfill').fetchone()
        if done:
            return True
        rows = db.execute('''SELECT id,route,hash_bytes FROM trace_measurement
            WHERE id>? AND id<=? ORDER BY id LIMIT ?''', (cursor, high, limit)).fetchall()
        refs = []
        for ident, route, width in rows:
            refs.extend((token.hex(), ident) for token in trace_history.route_tokens(route, width))
        observers = db.execute('''SELECT packet_id,observer_id,measurement_id FROM trace_observation
            WHERE packet_id>? AND packet_id<=? ORDER BY packet_id LIMIT ?''',
            (observation_cursor, observation_high, limit)).fetchall()
        refs.extend((key.lower(), ident) for _, key, ident in observers
                    if ident is not None and key and len(key) == 64)
        db.executemany('INSERT OR IGNORE INTO trace_repeater_ref VALUES (?,?)', refs)
        last = rows[-1][0] if len(rows) == limit else high
        last_observation = observers[-1][0] if len(observers) == limit else observation_high
        done = last >= high and last_observation >= observation_high
        db.execute('UPDATE trace_repeater_backfill SET cursor=?,observation_cursor=?,done=? WHERE singleton=1',
                   (last, last_observation, done))
    return done


def evidence_watermark(db):
    """Inputs to a checked preview, independent of unrelated MQTT traffic."""
    return tuple(db.execute("""SELECT epoch,public_revision,evidence_revision,
        (SELECT archive_epoch FROM position_active),
        (SELECT source_revision FROM position_active),
        (SELECT MAX(id) FROM packets WHERE kind='ADVERT'),
        (SELECT done FROM trace_backfill),
        (SELECT done FROM trace_repeater_backfill)
        FROM repeater_admin_state WHERE singleton=1""").fetchone())


def fingerprint(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=True,
                             separators=(',', ':')).encode()).hexdigest()


def trace_impact(db, key, settings, *, position_cache=None):
    """Compare the directed projection and visible details without re-reading TRACE packets."""
    if not index_ready(db) or not trace_history.status(db)['done']:
        raise TraceIndexPending('TRACE-Index wird aufgebaut. Bitte kurz darauf erneut prüfen.')
    before = RepeaterPolicy(db)
    after = before.with_settings(key, settings, db)
    result = dict(measurements=0, measurements_shown=0, measurements_hidden=0,
                  samples_mapped=0, samples_unmapped=0, samples_moved=0)
    ids = 'SELECT DISTINCT measurement_id FROM trace_repeater_ref WHERE token IN (?,?,?,?,?)'
    tokens = tuple(key[:size] for size in (2, 4, 8, 16, 64))
    rows = db.execute(f'''SELECT m.id,m.route,m.hash_bytes
        FROM ({ids}) i JOIN trace_measurement m ON m.id=i.measurement_id ORDER BY m.id''', tokens).fetchall()
    if not rows:
        return result, fingerprint([])
    old_identities = trace_history.Identities(db, policy=before, public_routes=True)
    new_identities = trace_history.Identities(db, policy=after, public_routes=True)
    routes = {ident: trace_history.route_tokens(route, width) for ident, route, width in rows}
    observers = defaultdict(list)
    received_at = {}
    for ident, packet, stamp, observer, count, duplicate, received in db.execute(f'''SELECT
        o.measurement_id,o.packet_id,o.event_at,o.observer_id,o.snr_count,o.duplicate_of,o.received
        FROM ({ids}) i JOIN trace_observation o USING(measurement_id)
        ORDER BY o.measurement_id,o.packet_id''', tokens):
        observers[ident].append((packet, stamp, observer, count, duplicate))
        received_at[ident] = min(received, received_at.get(ident, received))
    samples = defaultdict(list)
    for ident, hop, left, right, stamp in db.execute(f'''SELECT s.measurement_id,s.hop,s.source,s.target,s.event_at
        FROM ({ids}) i JOIN trace_sample s USING(measurement_id)
        ORDER BY s.measurement_id,s.hop''', tokens):
        samples[ident].append((hop, left, right, stamp))

    relevant = []
    location_tokens = set()
    for ident, route in routes.items():
        receptions = observers[ident]
        source_ids = [observer for _, _, observer, _, _ in receptions]
        is_visible = trace_history.measurement_visible(before, route, source_ids, received=received_at.get(ident))
        will_show = trace_history.measurement_visible(after, route, source_ids, received=received_at.get(ident))
        if not (is_visible or will_show):
            continue
        hops = [(hop, token) for hop, token in enumerate(route)
                if old_identities.resolve(token) != new_identities.resolve(token)
                or old_identities.resolve(token)['public_key'] == key] if is_visible and will_show else []
        if is_visible == will_show and not hops:
            continue
        relevant.append((ident, is_visible, will_show, hops))
        location_tokens.update(token for _, token in hops)
        for _, left, right, _ in samples[ident]:
            location_tokens.update((left, right))

    locations = trace_history.load_locations(db, (identities.resolve(token)
        for token in location_tokens for identities in (old_identities, new_identities)),
        position_cache, include_non_repeaters=True)
    witness = []
    for ident, is_visible, will_show, hops in relevant:
        receptions = observers[ident]
        result['measurements_shown'] += not is_visible and will_show
        result['measurements_hidden'] += is_visible and not will_show
        sample_changes = []
        for hop, left, right, stamp in samples[ident]:
            old = trace_history.visible_link(old_identities, locations, left, right, stamp, before)[1] if is_visible else None
            new = trace_history.visible_link(new_identities, locations, left, right, stamp, after)[1] if will_show else None
            if old == new:
                continue
            sample_changes.append((hop, stamp, old, new))
            if old is None:
                result['samples_mapped'] += 1
            elif new is None:
                result['samples_unmapped'] += 1
            elif _geometry(old) != _geometry(new):
                result['samples_moved'] += 1
        details = []
        if hops:
            sample_times = {hop: stamp for hop, _, _, stamp in samples[ident]}
            for hop, token in hops:
                # The single-reception comparison falls back to the reception event when the
                # route contains a hop without a projected SNR sample.
                times = set()
                for index in (hop, hop + 1):
                    received = [stamp for _, stamp, _, count, duplicate in receptions
                                if (index == hop or count > index)]
                    if received:
                        times.update((sample_times[index],) if index in sample_times else received)
                    canonical = min((stamp for _, stamp, _, count, duplicate in receptions
                                     if duplicate is None and count > index), default=None)
                    if canonical is not None:
                        times.add(canonical)
                for stamp in sorted(times):
                    old = trace_history.locate(old_identities.resolve(token), locations, stamp, before)
                    new = trace_history.locate(new_identities.resolve(token), locations, stamp, after)
                    if old != new:
                        details.append((hop, stamp, old, new))
        if is_visible != will_show or sample_changes or details:
            result['measurements'] += 1
            witness.append((ident, is_visible, will_show, receptions, sample_changes, details))
    return result, fingerprint(witness)


def _geometry(points):
    return tuple((point['latitude'], point['longitude']) for point in points)
