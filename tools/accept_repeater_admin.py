"""Run the repeater-admin rehearsal on disposable copies of a read-only SQLite source."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
import shutil
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, perf_counter, sleep
from types import SimpleNamespace
from unittest.mock import patch


def timings(values):
    if not values:
        return None
    return dict(n=len(values), median_ms=round(median(values), 2),
                p95_ms=round(sorted(values)[ceil(len(values) * .95) - 1], 2),
                max_ms=round(max(values), 2))


def read_only(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5))


def scalar(db, sql, args=()):
    return db.execute(sql, args).fetchone()[0]


def backup(source, target, timeout):
    start = perf_counter()

    def progress(_status, _remaining, _total):
        if perf_counter() - start > timeout:
            raise TimeoutError('SQLite backup exceeded its deadline')

    target.touch(mode=0o600, exist_ok=False)
    with read_only(source) as src, closing(sqlite3.connect(target, timeout=5)) as dst:
        # Pin one WAL snapshot. A concurrent source commit cannot restart the
        # incremental copy. The duration limit bounds retention of source WAL pages.
        src.execute('BEGIN')
        src.execute('SELECT name FROM sqlite_schema LIMIT 1').fetchone()
        src.backup(dst, pages=8192, progress=progress, sleep=.05)
    return (perf_counter() - start) * 1000


def integrity(path):
    start = perf_counter()
    with read_only(path) as db:
        assert db.execute('PRAGMA quick_check').fetchall() == [('ok',)]
    return (perf_counter() - start) * 1000


def stored_rows_and_projection(path):
    with read_only(path) as db:
        return dict(schema=scalar(db, 'PRAGMA user_version'), packets=scalar(db, 'SELECT COUNT(*) FROM packets'),
                    highest=scalar(db, 'SELECT MAX(id) FROM packets'),
                    traces=scalar(db, 'SELECT COUNT(*) FROM trace_measurement'),
                    observations=scalar(db, 'SELECT COUNT(*) FROM trace_observation'))


def workload(archive, templates, duration):
    start = monotonic()
    sent = 0
    while monotonic() - start < duration:
        in_burst = (monotonic() - start) % 3 < .35
        packet = dict(templates[sent % len(templates)], source_at=None,
                      received_at=datetime.now(timezone.utc).isoformat())
        archive.accept(SimpleNamespace(to_dict=lambda: packet))
        sent += 1
        sleep(.007 if in_burst else .035)
    return sent


def run(source, scratch, repeats, load_seconds, timeout):
    import onair_admin_history as history
    from onair_admin_history import backfill_batch, index_ready
    from onair_admin_repeaters import PreviewRace, list_repeaters, repeater, save
    from onair_archive import Archive
    from onair_trace_history import links
    from onair_trace_positions import POSITION_EVIDENCE_SQL, TracePositionCache
    from onair_web import Dashboard

    result = {'sqlite': sqlite3.sqlite_version}
    if shutil.disk_usage(scratch).free < source.stat().st_size * 3:
        raise ValueError('Scratch filesystem needs three times the source database size')
    with TemporaryDirectory(prefix='onair-acceptance-', dir=scratch) as folder:
        path = Path(folder)
        sealed, trial, rollback = (path / name for name in ('baseline.sqlite3', 'trial.sqlite3', 'rollback.sqlite3'))
        result['backup_ms'] = round(backup(source, sealed, timeout), 2)
        print('SQLite backup completed', file=sys.stderr, flush=True)
        result['backup_quick_check_ms'] = round(integrity(sealed), 2)
        result['inventory'] = original = stored_rows_and_projection(sealed)
        if original['schema'] not in (18, 19):
            raise ValueError('Rehearsal expects schema 18 or 19')
        result['restore_ms'] = round(backup(sealed, trial, timeout), 2)
        print('Separate test database restored', file=sys.stderr, flush=True)
        assert stored_rows_and_projection(trial) == original
        size_before = trial.stat().st_size
        start = perf_counter()
        archive = Archive(trial, interval=.12)
        result['start_and_migrate_ms'] = round((perf_counter() - start) * 1000, 2)
        start = perf_counter()
        Dashboard(archive)
        result['dashboard_start_ms'] = round((perf_counter() - start) * 1000, 2)
        archive.close()
        with archive.connect() as db:
            assert scalar(db, 'PRAGMA user_version') == 19
            window = scalar(db, 'SELECT COALESCE(MAX(received),0) FROM packets') + 1
            traces = []
            for _ in range(3):
                if index_ready(db):
                    break
                start = perf_counter()
                backfill_batch(db)
                traces.append((perf_counter()-start)*1000)
            cursor_before = db.execute('SELECT cursor,observation_cursor FROM trace_repeater_backfill').fetchone()
            resume_pending = not index_ready(db)
        def measured_backfill(db):
            timer = perf_counter()
            result = backfill_batch(db)
            traces.append((perf_counter()-timer)*1000)
            return result
        backfill_timer = patch.object(history, 'backfill_batch', measured_backfill)
        backfill_timer.start()
        start = perf_counter()
        archive = Archive(trial, interval=.12)
        result['restart_ms'] = round((perf_counter() - start) * 1000, 2)
        try:
            deadline = monotonic() + timeout
            with archive.connect() as db:
                while not index_ready(db) or not archive._trace_backfill['done']:
                    if monotonic() > deadline:
                        raise TimeoutError('Backfill did not complete')
                    sleep(.025)
                after_cursor = db.execute('SELECT cursor,observation_cursor FROM trace_repeater_backfill').fetchone()
                result['rows_indexed'] = scalar(db, 'SELECT COUNT(*) FROM trace_repeater_ref')
                result['index_storage_bytes'] = scalar(db, '''SELECT SUM(pgsize) FROM dbstat
                    WHERE name IN ('trace_repeater_ref','trace_repeater_ref_measurement',
                                   'trace_repeater_backfill','repeater_admin_state','repeater_admin_audit',
                                   'repeater_admin_audit_key')''')
                templates = [json.loads(scalar(db, 'SELECT packet_json FROM packets WHERE kind=? ORDER BY id DESC LIMIT 1',
                                                (kind,)))
                             for kind in ('ADVERT','TRACE','GRP_TXT')
                             if scalar(db, 'SELECT 1 FROM packets WHERE kind=? LIMIT 1', (kind,))]
                key, name = db.execute('''SELECT n.public_key,n.name FROM nodes n WHERE n.node_type=2
                    ORDER BY (SELECT COUNT(DISTINCT measurement_id) FROM trace_repeater_ref
                    WHERE token IN (substr(n.public_key,1,2),substr(n.public_key,1,4),substr(n.public_key,1,8),
                                    substr(n.public_key,1,16),n.public_key)) DESC LIMIT 1''').fetchone()
                result['plans'] = {label: [r[3] for r in db.execute('EXPLAIN QUERY PLAN '+sql, args)]
                    for label, sql, args in (
                        ('TRACE candidates','SELECT DISTINCT measurement_id FROM trace_repeater_ref WHERE token IN (?,?,?,?,?)',
                         tuple(key[:l] for l in (2,4,8,16,64))),
                        ('ADVERT max','SELECT MAX(id) FROM packets WHERE kind=?',('ADVERT',)),
                        ('timeline', POSITION_EVIDENCE_SQL, (json.dumps([key]),)),
                        ('audit','SELECT id FROM repeater_admin_audit WHERE public_key=? AND id<? ORDER BY id DESC LIMIT 20',
                         (key, 2**63-1)))}
            result['backfill_resume_verified'] = (
                all(new >= old for old, new in zip(cursor_before, after_cursor))
                and (not resume_pending or after_cursor != cursor_before)
            )
            assert result['backfill_resume_verified']
            result['backfill_batches'] = timings(traces)
            result['backfill_resume_wall_ms'] = round((perf_counter()-start)*1000, 2)

            def measure(operation, count=repeats):
                samples = []
                for _ in range(count):
                    stamp = perf_counter()
                    operation()
                    samples.append((perf_counter()-stamp)*1000)
                return timings(samples)

            def trace():
                return archive.trace_history(links, 0, window, 'all', None, 0, True)

            def cold_trace():
                archive._trace_locations = TracePositionCache()
                return trace()

            result['trace_cold'] = measure(cold_trace)
            result['trace_warm'] = measure(trace)
            with archive.connect() as db:
                result['search_name'] = measure(lambda: list_repeaters(db, name or ''))
                result['search_key'] = measure(lambda: list_repeaters(db, key))

            def prepare(kind):
                with archive.connect() as db, db:
                    db.execute('BEGIN')
                    settings = repeater(db, key)['settings']
                    if kind == 'ignore':
                        settings['ignored'] = not settings['ignored']
                    else:
                        current = settings['override']
                        settings['override'] = dict(latitude=52.452 if current and current['latitude'] == 52.451 else 52.451,
                                                    longitude=10.31, valid_from=None, approximate=True)
                        settings['ignored'] = False
                    return settings, *archive.review_repeater(db, key, settings)

            def admin_cases(count):
                previews = {'ignore': [], 'override': []}
                lock_wait, lock_held, refresh, races = [], [], [], 0
                sqlite_errors = {}
                for index in range(count):
                    kind = ('ignore','override')[index % 2]
                    start = perf_counter()
                    settings, _, mark = prepare(kind)
                    previews[kind].append((perf_counter()-start)*1000)
                    for _ in range(3):
                        try:
                            with archive.connect() as db, db:
                                start = perf_counter()
                                db.execute('BEGIN IMMEDIATE')
                                locked = perf_counter()
                                save(db, key, settings, 'local-rehearsal', mark)
                            lock_wait.append((locked-start)*1000)
                            lock_held.append((perf_counter()-locked)*1000)
                            break
                        except PreviewRace:
                            races += 1
                            settings, _, mark = prepare(kind)
                        except sqlite3.Error as exc:
                            code = getattr(exc, 'sqlite_errorname', type(exc).__name__)
                            sqlite_errors[code] = sqlite_errors.get(code, 0) + 1
                            break
                    start = perf_counter()
                    archive.neighbor_response('table')
                    trace()
                    refresh.append((perf_counter()-start)*1000)
                return dict(previews={k: timings(v) for k,v in previews.items()},
                            lock_wait=timings(lock_wait), write_and_audit_commit=timings(lock_held),
                            cache_neighbors_and_trace=timings(refresh), preview_races=races,
                            failed_writes=count-len(lock_held), sqlite_errors=sqlite_errors)

            result['idle_admin'] = admin_cases(repeats*2)
            sent_counts, write_times = [], []
            jobs_done = Event()
            write_impl = archive._write
            def measured_write(db, batch):
                start = perf_counter()
                try:
                    return write_impl(db, batch)
                except sqlite3.Error as exc:
                    code = getattr(exc, 'sqlite_errorname', type(exc).__name__)
                    writer_errors[code] = writer_errors.get(code, 0) + 1
                    raise
                finally:
                    write_times.append((perf_counter()-start)*1000)
            def seed():
                try:
                    sent_counts.append(workload(archive, templates, load_seconds))
                finally:
                    jobs_done.set()
            def monitor():
                wal = Path(str(trial)+'-wal')
                while not jobs_done.wait(.025):
                    if wal.exists():
                        peaks.append(wal.stat().st_size)
            peaks, writer_errors = [], {}
            with patch.object(archive, '_write', measured_write):
                worker, probe = Thread(target=seed), Thread(target=monitor)
                worker.start()
                probe.start()
                try:
                    result['loaded_admin'] = admin_cases(repeats*2)
                finally:
                    worker.join()
                    probe.join()
                deadline = monotonic() + 10
                while archive.saved < sum(sent_counts)-archive.dropped and monotonic() < deadline:
                    sleep(.02)
            result['simulated_mqtt'] = dict(duration_seconds=load_seconds, sent=sum(sent_counts),
                saved=archive.saved, dropped=archive.dropped, wal_peak_bytes=max(peaks,default=0),
                batches=timings(write_times), sqlite_errors=writer_errors)
            assert archive.saved + archive.dropped == sum(sent_counts)
        finally:
            archive.close()
            backfill_timer.stop()
        result['physical_growth_after_workload_bytes'] = trial.stat().st_size - size_before
        result['migrated_quick_check_ms'] = round(integrity(trial), 2)
        result['rollback_restore_ms'] = round(backup(sealed, rollback, timeout), 2)
        result['rollback_quick_check_ms'] = round(integrity(rollback), 2)
        result['rollback_inventory_verified'] = stored_rows_and_projection(rollback) == original
        assert result['rollback_inventory_verified']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--scratch', type=Path, default=Path.cwd())
    parser.add_argument('--code', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--repeats', type=int, default=12)
    parser.add_argument('--load-seconds', type=float, default=12)
    parser.add_argument('--timeout', type=float, default=180)
    args = parser.parse_args()
    if args.repeats < 2 or args.load_seconds <= 0 or args.timeout <= 0:
        parser.error('use at least two repeats and positive time limits')
    sys.path.insert(0, str(args.code.resolve()))
    print(json.dumps(run(args.source, args.scratch, args.repeats, args.load_seconds, args.timeout), indent=2))


if __name__ == '__main__':
    main()
