"""Protected repeater reads and short, revision-checked administrative writes."""
import json
from datetime import datetime, timezone
import re
import sqlite3
import time

from onair_positions import ADVERT_WHERE, KEY_EXPR
from onair_repeater_policy import effective_override
from onair_admin_history import evidence_watermark, fingerprint, trace_impact

KEY = re.compile(r'[a-fA-F0-9]{64}')
PREFIX = re.compile(r'[a-f0-9]{6}')
DEFAULT_SETTINGS = dict(ignored=False, override=None, note='', revision=0)
KNOWN = '''WITH known AS (
    SELECT public_key FROM nodes WHERE node_type=2
    UNION
    SELECT m.public_key FROM manual_nodes m WHERE NOT EXISTS (
        SELECT 1 FROM nodes n WHERE n.public_key=m.public_key AND n.node_type IS NOT 2)
    UNION
    SELECT public_key FROM repeater_admin
)
SELECT k.public_key,
    COALESCE(NULLIF(n.name,''), m.name) AS name, n.node_type, n.public_key AS node_key,
    n.latitude AS advert_latitude, n.longitude AS advert_longitude, n.position_time,
    m.public_key AS manual_key, m.latitude AS manual_latitude, m.longitude AS manual_longitude,
    m.updated_at AS manual_updated_at,
    p.received AS last_advert_received,
    a.ignored, a.latitude, a.longitude, a.valid_from, a.approximate, a.note, a.revision
FROM known k
    LEFT JOIN nodes n USING(public_key)
    LEFT JOIN manual_nodes m USING(public_key)
    LEFT JOIN node_advert_paths p USING(public_key)
    LEFT JOIN repeater_admin a USING(public_key)'''


class UnknownRepeater(ValueError):
    pass


class ChangedRepeater(ValueError):
    pass


class PreviewRace(RuntimeError):
    pass


def public_key(value):
    if not KEY.fullmatch(value):
        raise ValueError('Vollständiger Public Key mit 64 Hexzeichen erforderlich.')
    return value.lower()


def _coordinate(value, minimum, maximum):
    return type(value) in (int, float) and minimum <= value <= maximum


def parse_proposal(body, *, confirmed=False):
    allowed = {'revision', 'ignored', 'override', 'note'}
    if confirmed:
        allowed.update(('confirmation', 'preview_context'))
    if not isinstance(body, dict) or set(body) != allowed:
        raise ValueError('Ungültige Änderung. Bitte Formular neu laden.')
    if type(body['revision']) is not int or not 0 <= body['revision'] < 2**63 - 1:
        raise ValueError('Ungültige Revisionsnummer.')
    if type(body['ignored']) is not bool:
        raise ValueError('Ungültiger Ignore-Status.')
    note = body['note']
    if (not isinstance(note, str) or len(note) > 4096 or
            any(character == '\0' or '\ud800' <= character <= '\udfff' for character in note)):
        raise ValueError('Die Notiz darf höchstens 4.096 Zeichen enthalten.')
    override = body['override']
    if override is not None:
        if not isinstance(override, dict) or set(override) != {'latitude', 'longitude', 'valid_from', 'approximate'}:
            raise ValueError('Unvollständige Standortüberschreibung.')
        lat, lon, stamp = (override[field] for field in ('latitude', 'longitude', 'valid_from'))
        if not _coordinate(lat, -90, 90) or not _coordinate(lon, -180, 180) or (lat == 0 and lon == 0):
            raise ValueError('Bitte gültige Breite und Länge eingeben. 0 / 0 ist ungültig.')
        if stamp is not None and not _coordinate(stamp, 0, 253402300799):
            raise ValueError('Ungültiger Gültigkeitsbeginn.')
        if type(override['approximate']) is not bool:
            raise ValueError('Ungültige Genauigkeitsangabe.')
        override = dict(latitude=float(lat), longitude=float(lon),
                        valid_from=None if stamp is None else float(stamp), approximate=override['approximate'])
    settings = dict(revision=body['revision'], ignored=body['ignored'], override=override, note=note)
    if confirmed and (not isinstance(body['confirmation'], str) or len(body['confirmation']) > 83
                      or not isinstance(body['preview_context'], str)
                      or not re.fullmatch('[0-9a-f]{64}', body['preview_context'])):
        raise ValueError('Ungültige Bestätigung.')
    return settings


def proposal_text(key, settings, context):
    return json.dumps([key, settings, context], sort_keys=True, ensure_ascii=True, separators=(',', ':'))


def _settings(row):
    if row['revision'] is None:
        return DEFAULT_SETTINGS.copy()
    override = None
    if row['latitude'] is not None:
        override = dict(latitude=row['latitude'], longitude=row['longitude'],
                        valid_from=row['valid_from'], approximate=bool(row['approximate']))
    return dict(ignored=bool(row['ignored']), override=override, note=row['note'], revision=row['revision'])


def _position(lat, lon, stamp, source):
    if _coordinate(lat, -90, 90) and _coordinate(lon, -180, 180) and (lat != 0 or lon != 0):
        return dict(latitude=lat, longitude=lon, position_time=stamp, source=source, approximate=False)


def _effective(item, settings, now):
    if settings['ignored']:
        return dict(position=None, status='ignored')
    if item['active_collision_partners']:
        return dict(position=None, status='collision')
    override = settings['override']
    if override:
        point = effective_override(now, **override)
        if point:
            return dict(position=dict(point, position_time=override['valid_from']), status='override')
    position = item['original_position'] or item['reference_position']
    return dict(position=position, status=position['source'] if position else 'unknown')


def _collision_partners(db, key):
    prefix = key[:6]
    rows = db.execute('''WITH candidates AS (
        SELECT public_key FROM nodes WHERE public_key>=? AND public_key<? AND node_type=2
        UNION
        SELECT m.public_key FROM manual_nodes m WHERE m.public_key>=? AND m.public_key<?
            AND NOT EXISTS (SELECT 1 FROM nodes n WHERE n.public_key=m.public_key AND n.node_type IS NOT 2)
    )
    SELECT c.public_key, COALESCE(NULLIF(n.name,''), m.name) AS name, a.ignored
    FROM candidates c
    LEFT JOIN nodes n USING(public_key)
    LEFT JOIN manual_nodes m USING(public_key)
    LEFT JOIN repeater_admin a USING(public_key)
    WHERE c.public_key<>? ORDER BY c.public_key''',
                      (prefix, prefix+'\uffff', prefix, prefix+'\uffff', key))
    return [dict(public_key=row['public_key'], name=row['name'], ignored=bool(row['ignored']))
            for row in rows if KEY.fullmatch(row['public_key'])]


def _describe(db, row, now, *, details=False):
    key = row['public_key']
    received = row['last_advert_received']
    if received is None and row['node_type'] is not None:
        result = db.execute(f'''SELECT received FROM packets INDEXED BY packets_advert_key_received
            WHERE {ADVERT_WHERE} AND {KEY_EXPR}=?
            AND json_extract(packet_json,'$.decoded.advert.signature_status')='Gültig'
            AND json_extract(packet_json,'$.direction')='rx'
            ORDER BY received DESC,id DESC LIMIT 1''', (key,)).fetchone()
        received = result[0] if result else None
    candidate = row['node_type'] == 2 or (row['node_key'] is None and row['manual_key'] is not None)
    partners = _collision_partners(db, key) if candidate else []
    settings = _settings(row)
    original = _position(row['advert_latitude'], row['advert_longitude'], row['position_time'], 'advert')
    reference = _position(row['manual_latitude'], row['manual_longitude'], row['manual_updated_at'], 'manual')
    active_partners = sum(not partner['ignored'] for partner in partners)
    item = dict(public_key=key, name=row['name'], last_advert_received=received,
                original_position=original, reference_position=reference,
                prefix_collision=not settings['ignored'] and bool(active_partners),
                active_collision_partners=active_partners)
    item['effective'] = _effective(item, settings, now)
    if details:
        item['settings'] = settings
        item['collision_partners'] = partners
    else:
        item.update(ignored=settings['ignored'], has_override=settings['override'] is not None)
    return item


def list_repeaters(db, q='', after='', limit=50, *, now=None):
    now = time.time() if now is None else now
    db.row_factory = sqlite3.Row
    db.create_function('admin_casefold', 1, str.casefold, deterministic=True)
    query = q.strip().casefold()
    clauses = ['k.public_key>?']
    values = [after]
    if KEY.fullmatch(query):
        clauses.append('k.public_key=?')
        values.append(query)
    elif PREFIX.fullmatch(query):
        clauses.append('k.public_key>=? AND k.public_key<?')
        values.extend((query, query+'\uffff'))
    elif query:
        clauses.append("instr(admin_casefold(COALESCE(NULLIF(n.name,''), m.name, '')),?)>0")
        values.append(query)
    rows = db.execute(KNOWN + ' WHERE ' + ' AND '.join(clauses) + ' ORDER BY k.public_key LIMIT ?',
                      (*values, limit + 1)).fetchall()
    return dict(items=[_describe(db, row, now) for row in rows[:limit]],
                next_after=rows[limit-1]['public_key'] if len(rows) > limit else None)


def repeater(db, key, *, now=None):
    now = time.time() if now is None else now
    db.row_factory = sqlite3.Row
    row = db.execute(KNOWN + ' WHERE k.public_key=?', (key,)).fetchone()
    if not row:
        raise UnknownRepeater('Repeater nicht gefunden.')
    return _describe(db, row, now, details=True)


def preview(db, key, settings, *, position_cache=None):
    now = time.time()
    item = repeater(db, key, now=now)
    before = item['settings']
    if settings['revision'] != before['revision']:
        raise ChangedRepeater('Der Repeater wurde zwischenzeitlich geändert. Bitte neu laden.')
    changed = [field for field in ('ignored', 'override', 'note') if before[field] != settings[field]]
    result = dict(before=before, after=settings, changed=changed,
                  before_effective=item['effective'], after_effective=_effective(item, settings, now))
    watermark = None
    if 'ignored' in changed or 'override' in changed:
        impact, witness = trace_impact(db, key, settings, position_cache=position_cache)
        result.update(impact=impact, preview_context=fingerprint(
            [witness, result['before_effective'], result['after_effective']]))
        watermark = evidence_watermark(db)
    else:
        result.update(impact=None, preview_context=fingerprint('notes'))
    return result, watermark


def save(db, key, settings, administrator, watermark):
    """Write a single row under a reserved writer lock. Keep revisions even after reset."""
    db.row_factory = sqlite3.Row
    current = db.execute('SELECT * FROM repeater_admin WHERE public_key=?', (key,)).fetchone()
    before = _settings(current) if current else DEFAULT_SETTINGS
    if before == settings:
        # A valid confirmation always has a diff. Preserve the revision on duplicates.
        raise ChangedRepeater('Der Repeater wurde zwischenzeitlich geändert. Bitte neu laden.')
    if before['revision'] != settings['revision']:
        raise ChangedRepeater('Der Repeater wurde zwischenzeitlich geändert. Bitte neu laden.')
    if watermark is not None and evidence_watermark(db) != watermark:
        raise PreviewRace
    # A manual-only identity can disappear between its preview and this transaction.
    if current is None and not db.execute('''SELECT 1 FROM nodes WHERE public_key=? AND node_type=2
        UNION ALL SELECT 1 FROM manual_nodes m WHERE m.public_key=? AND NOT EXISTS
           (SELECT 1 FROM nodes n WHERE n.public_key=m.public_key AND n.node_type IS NOT 2)
        LIMIT 1''', (key, key)).fetchone():
        raise UnknownRepeater('Repeater nicht gefunden.')
    override = settings['override'] or {}
    db.execute('''INSERT INTO repeater_admin
        (public_key,ignored,latitude,longitude,valid_from,approximate,note,revision)
        VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(public_key) DO UPDATE SET
        ignored=excluded.ignored, latitude=excluded.latitude, longitude=excluded.longitude,
        valid_from=excluded.valid_from, approximate=excluded.approximate,
        note=excluded.note, revision=excluded.revision''',
        (key, settings['ignored'], override.get('latitude'), override.get('longitude'),
         override.get('valid_from'), override.get('approximate', False), settings['note'], before['revision'] + 1))
    actions = []
    if before['ignored'] != settings['ignored']:
        actions.append('ignore' if settings['ignored'] else 'release')
    if before['override'] != settings['override']:
        actions.append('set_override' if settings['override'] else 'clear_override')
    if before['note'] != settings['note']:
        actions.append('edit_note')
    after = dict(settings, revision=before['revision'] + 1)
    db.execute('''INSERT INTO repeater_admin_audit
        (public_key,administrator,action,changed_at,before_json,after_json) VALUES (?,?,?,?,?,?)''',
        (key, administrator, ','.join(actions), time.time(), json.dumps(before), json.dumps(after)))


def audit(db, key, before, limit):
    db.row_factory = sqlite3.Row
    rows = db.execute('''SELECT id,public_key,administrator,action,changed_at,before_json,after_json
        FROM repeater_admin_audit WHERE public_key=? AND id<?
        ORDER BY id DESC LIMIT ?''', (key, before, limit + 1)).fetchall()
    items = [dict(id=row['id'], public_key=row['public_key'], administrator=row['administrator'],
                  actions=row['action'].split(','),
                  changed_at=datetime.fromtimestamp(row['changed_at'], timezone.utc).isoformat(),
                  before=json.loads(row['before_json']), after=json.loads(row['after_json']))
             for row in rows[:limit]]
    return dict(items=items, next_before=items[-1]['id'] if len(rows) > limit else None)
