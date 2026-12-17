"""Bounded public group-text projection over the existing reception archive."""
from bisect import bisect_left
from hashlib import sha256
import json
from math import isfinite
import time

from cryptography.fernet import Fernet, InvalidToken

from onair_observer_radio import PUBLIC_KEY, observer_identity
from onair_prefixes import classify_prefix
from onair_repeater_policy import RepeaterPolicy
from onair_trace_history import Identities, load_locations, locate

WINDOW_SECONDS = 30
PAGE_LIMIT = 30
DETAIL_LIMIT = 30
MAP_LIMIT = 128
SCAN_BUDGET = 2000
COUNT_BUDGET = 512
BATCH = 64

# The timeline uses the same archive-ID order and channel index as Archive.search.
CHANNEL_SQL = """SELECT id,received,packet_json FROM packets INDEXED BY packets_channel_id
    WHERE channel=? AND id<=? AND kind='GRP_TXT' ORDER BY id DESC LIMIT ?"""

# The received index also orders ties by rowid. Always include the time fallback:
# restricting candidates to a reported hash would miss absent or incorrect hashes.
TIME_SQL = """SELECT id,received,packet_json FROM packets INDEXED BY packets_received
    WHERE received BETWEEN ? AND ? AND (received,id) {op} (?,?)
    AND id<=? AND kind='GRP_TXT' AND channel=? ORDER BY received {order},id {order} LIMIT ?"""
OLDER_SQL = TIME_SQL.format(op='<', order='DESC')
NEWER_SQL = TIME_SQL.format(op='>', order='ASC')

_cursors = Fernet(Fernet.generate_key())
_detail_cursors = Fernet(Fernet.generate_key())
_live_cursors = Fernet(Fernet.generate_key())


class StaleMobileCursor(ValueError):
    pass


def _watermark(db):
    return db.execute('SELECT coalesce(max(id),0) FROM packets').fetchone()[0]


def _read(db, sql, args):
    return db.execute(sql, args).fetchall()


def _snapshot_policy(db):
    db.execute('BEGIN')
    deadline = time.monotonic() + 2
    db.set_progress_handler(lambda: time.monotonic() > deadline, 1000)
    policy = RepeaterPolicy(db)
    # Bind cursors to the public policy without serializing its keys.
    return policy, sha256(repr(policy.historical_key).encode()).hexdigest()


def _encode(cipher, data):
    return cipher.encrypt(json.dumps(data, separators=(',', ':')).encode()).decode()


def _decode(cipher, cursor):
    try:
        return json.loads(cipher.decrypt(cursor.encode()))
    except (InvalidToken, ValueError) as exc:
        raise StaleMobileCursor from exc


def _identity(decoded):
    version, payload = decoded.get('payload_ver'), decoded.get('payload_hex')
    if version not in (0, 1, 2, 3) or not isinstance(payload, str):
        return None
    try:
        return version, bytes.fromhex(payload)
    except ValueError:
        return None


def _path(decoded):
    size, count, hops = (decoded.get(key) for key in ('hash_size', 'hop_count', 'hops'))
    if size not in (1, 2, 3) or not isinstance(hops, list) or len(hops) != count:
        return None
    try:
        path = tuple(bytes.fromhex(hop) for hop in hops)
    except (ValueError, TypeError):
        return None
    if all(len(hop) == size for hop in path):
        return path
    return None


class _Page:
    def __init__(self, db, channel, snapshot, policy):
        self.db = db
        self.channel = channel
        self.snapshot = snapshot
        self.policy = policy
        self.work = 0
        self.non_anchors = set()

    def packet(self, raw):
        packet = json.loads(raw)
        if packet.get('direction') == 'rx' and self.policy.packet_visible(packet):
            decoded = packet['decoded']
            if decoded.get('payload_type') == 5:
                return packet
        return None

    def match(self, raw, identity):
        packet = self.packet(raw)
        return packet if packet and _identity(packet['decoded']) == identity else None

    def window(self, sql, low, high, position, limit):
        rows = _read(self.db, sql, (low, high, *position, self.snapshot, self.channel, limit))
        self.work += max(1, len(rows))
        return rows

    def anchor(self, seed, identity, progress):
        # A gap >30 s is a known group boundary. Walk back to one, then replay
        # chronologically; a sliding-window match alone cannot establish an anchor.
        phase, position, edge = progress or ('older', seed, seed)
        while phase == 'older' and self.work < SCAN_BUDGET:
            low = edge[0] - WINDOW_SECONDS
            rows = self.window(OLDER_SQL, low, position[0], position, BATCH)
            for ident, received, raw in rows:
                position = (received, ident)
                if self.match(raw, identity):
                    edge = position
            if len(rows) < BATCH:
                if edge[0] - WINDOW_SECONDS >= low:
                    phase, position = 'newer', edge
                else:
                    # Resume just above the inclusive boundary already searched.
                    position = (low, 0)
        while phase == 'newer' and position < seed and self.work < SCAN_BUDGET:
            high = min(seed[0], position[0] + WINDOW_SECONDS)
            rows = self.window(NEWER_SQL, position[0], high, position, BATCH)
            for ident, received, raw in rows:
                position = (received, ident)
                if position >= seed:
                    position = seed
                    if seed[0] > edge[0] + WINDOW_SECONDS:
                        edge = seed
                    break
                if self.match(raw, identity):
                    if received > edge[0] + WINDOW_SECONDS:
                        edge = position
                    else:
                        self.non_anchors.add(ident)
            if len(rows) < BATCH and position < seed:
                if high == seed[0]:
                    raise StaleMobileCursor
                position = (high, self.snapshot)
        if phase == 'newer' and position == seed:
            return edge, None
        return None, (phase, position, edge)

    def summary(self, seed, identity, packet, *, detail=False):
        paths = set()
        observers = set()
        missing_path = False
        missing_observer = False
        count = 0
        last = seed[0]

        def add(received, candidate):
            nonlocal count, last, missing_path, missing_observer
            count += 1
            last = received
            if detail:
                observer = observer_identity(candidate.get('origin_id'))
                if observer is None:
                    missing_observer = True
                else:
                    observers.add(observer)
            path = _path(candidate['decoded'])
            if path is None:
                missing_path = True
            else:
                paths.add(path)

        add(seed[0], packet)
        rows = self.window(NEWER_SQL, seed[0], seed[0] + WINDOW_SECONDS, seed, COUNT_BUDGET + 1)
        for ident, received, raw in rows[:COUNT_BUDGET]:
            candidate = self.match(raw, identity)
            if candidate:
                add(received, candidate)
                if not detail:
                    self.non_anchors.add(ident)
        complete = len(rows) <= COUNT_BUDGET
        result = dict(id=seed[1], first_received=seed[0], last_received=last,
                      text=packet['decoded']['group_text'], receptions=count, receptions_complete=complete,
                      paths=len(paths), paths_complete=complete and not missing_path)
        if detail:
            result.update(observers=len(observers), observers_complete=complete and not missing_observer)
        return result


def messages(db, channel, cursor=None):
    """Return newest groups first, with a continuation at a fixed archive watermark."""
    policy, revision = _snapshot_policy(db)
    if cursor:
        name, old_revision, snapshot, upper, progress = _decode(_cursors, cursor)
        if channel != name or old_revision != revision:
            raise StaleMobileCursor
        if progress:
            phase, position, edge = progress
            progress = (phase, tuple(position), tuple(edge))
    else:
        snapshot = _watermark(db)
        upper, progress = snapshot, None

    state = _Page(db, channel, snapshot, policy)
    items = []
    exhausted = next_group = False
    while not exhausted and not next_group and state.work < SCAN_BUDGET:
        rows = _read(db, CHANNEL_SQL, (channel, upper, BATCH))
        state.work += len(rows)
        for ident, received, raw in rows:
            upper = ident
            if ident not in state.non_anchors:
                packet = state.packet(raw)
                decoded = packet['decoded'] if packet else None
                identity = _identity(decoded) if decoded and isinstance(decoded.get('group_text'), str) else None
                if identity is not None:
                    seed = (received, ident)
                    anchor, progress = state.anchor(seed, identity, progress)
                    if progress:
                        break
                    if anchor == seed:
                        if len(items) == PAGE_LIMIT:
                            progress = ('newer', seed, seed)
                            next_group = True
                            break
                        message = state.summary(seed, identity, packet)
                        message['detail_cursor'] = _encode(
                            _detail_cursors, (channel, revision, snapshot, ident, None))
                        items.append(message)
            upper = ident - 1
            if state.work >= SCAN_BUDGET:
                break
        else:
            exhausted = len(rows) < BATCH

    has_more = next_group or (not exhausted and _read(db, CHANNEL_SQL, (channel, upper, 1)))
    next_cursor = None
    if has_more:
        next_cursor = _encode(_cursors, (channel, revision, snapshot, upper, progress))
    result = dict(items=items, next_cursor=next_cursor,
                  search_limited=bool(has_more and not next_group))
    if not cursor:
        latest = _latest(db, channel, snapshot, policy)
        result['live_cursor'] = _encode(_live_cursors, (channel, revision, snapshot, latest))
        result['latest'] = latest
    return result


def _text_identity(packet):
    decoded = packet['decoded'] if packet else {}
    return _identity(decoded) if isinstance(decoded.get('group_text'), str) else None


def _latest(db, channel, snapshot, policy):
    state = _Page(db, channel, snapshot, policy)
    for _, received, raw in db.execute(CHANNEL_SQL, (channel, snapshot, BATCH)):
        if _text_identity(state.packet(raw)) is not None:
            return received
    return None


def activity(db, channels):
    policy, _ = _snapshot_policy(db)
    snapshot = _watermark(db)
    return {channel: _latest(db, channel, snapshot, policy) for channel in channels}


def live_messages(db, channel, cursor):
    """Refresh only anchors affected by newly committed channel rows."""
    policy, revision = _snapshot_policy(db)
    name, old_revision, before, latest = _decode(_live_cursors, cursor)
    snapshot = _watermark(db)
    if (channel, revision) != (name, old_revision) or snapshot < before:
        raise StaleMobileCursor
    rows = _read(db, """SELECT id,received,packet_json FROM packets INDEXED BY packets_channel_id
        WHERE channel=? AND id>? AND id<=? AND kind='GRP_TXT' ORDER BY id LIMIT ?""",
                 (channel, before, snapshot, BATCH + 1))
    if len(rows) > BATCH:
        return {'reset': True}
    state = _Page(db, channel, snapshot, policy)
    changed = {}
    for ident, received, raw in rows:
        packet = state.packet(raw)
        identity = _text_identity(packet)
        if identity is None:
            continue
        if latest is not None and received < latest:
            # A clock reversal can change existing anchors, not just their totals.
            return {'reset': True}
        latest = received
        if ident in state.non_anchors:
            continue
        seed = (received, ident)
        anchor, progress = state.anchor(seed, identity, None)
        if progress or state.work >= SCAN_BUDGET:
            return {'reset': True}
        if anchor[1] not in changed:
            if anchor != seed:
                raw = db.execute('SELECT packet_json FROM packets WHERE id=?', (anchor[1],)).fetchone()[0]
                packet = state.packet(raw)
            item = state.summary(anchor, identity, packet)
            item['new'] = anchor[1] > before
            item['detail_cursor'] = _encode(_detail_cursors, (channel, revision, snapshot, anchor[1], None))
            changed[anchor[1]] = item
    return dict(items=list(changed.values()), latest=latest,
                live_cursor=_encode(_live_cursors, (channel, revision, snapshot, latest)))


def _signal(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def _receptions(db, rows, policy):
    paths = [_path(packet['decoded']) for _, _, packet in rows]
    names = {}
    keys = []
    if any(paths):
        # Typed ADVERT identities take precedence over entries in manual_nodes.
        names = {key: name for key, name in db.execute('''SELECT lower(public_key),name FROM manual_nodes
            WHERE NOT EXISTS (SELECT 1 FROM nodes WHERE public_key=manual_nodes.public_key)
            UNION ALL SELECT lower(public_key),name FROM nodes WHERE node_type=2''')
                     if not policy.is_ignored(key)}
        keys = sorted(names)
    hops = {}
    current_prefixes = set()
    items = []
    for (ident, received, packet), path in zip(rows, paths):
        ambiguous_hops = []
        if path is not None:
            for token in path:
                prefix = token.hex()
                if policy.historical_collision(prefix, received):
                    ambiguous_hops.append(prefix)
                else:
                    current_prefixes.add(prefix)
                if prefix not in hops:
                    key, ambiguous = classify_prefix(keys, prefix)
                    state = 'ambiguous' if ambiguous else 'unknown' if key is None else 'resolved'
                    hops[prefix] = dict(state=state, name=names.get(key))
        route = 'unknown'
        if path is not None:
            if packet['decoded'].get('route_type') in (0, 1):
                route = 'forwarded' if path else 'direct'
            elif packet['decoded'].get('route_type') in (2, 3):
                route = 'destination'
        item = dict(id=ident, received_at=received, origin=packet.get('origin'),
                    origin_id=observer_identity(packet.get('origin_id')),
                    rssi_dbm=_signal(packet.get('rssi')), snr_db=_signal(packet.get('snr')),
                    route=route, hops=None if path is None else [token.hex() for token in path])
        if ambiguous_hops:
            item['ambiguous_hops'] = list(dict.fromkeys(ambiguous_hops))
        items.append(item)
    for prefix in hops.keys() - current_prefixes:
        hops[prefix] = dict(state='ambiguous', name=None)
    return items, hops


def _detail_anchor(db, channel, ident, cursor, renew):
    policy, revision = _snapshot_policy(db)
    name, old_revision, snapshot, anchor_id, after = _decode(_detail_cursors, cursor)
    if (channel, ident) != (name, anchor_id) or (old_revision != revision and not renew):
        raise StaleMobileCursor
    if renew:
        if after is not None:
            raise StaleMobileCursor
        snapshot = _watermark(db)
    row = db.execute("""SELECT received,packet_json FROM packets
        WHERE id=? AND id<=? AND channel=? AND kind='GRP_TXT'""", (ident, snapshot, channel)).fetchone()
    state = _Page(db, channel, snapshot, policy)
    packet = state.packet(row[1]) if row else None
    identity = _identity(packet['decoded']) if packet else None
    if identity is None:
        raise StaleMobileCursor

    seed = (row[0], ident)
    if renew:
        anchor, progress = state.anchor(seed, identity, None)
        if progress or anchor != seed:
            raise StaleMobileCursor
        state.work = 0
    return state, revision, seed, packet, identity, after


def receptions(db, channel, ident, cursor, live=False, renew=False):
    """Read chronological receptions for an anchor issued by messages()."""
    if live and renew:
        raise StaleMobileCursor
    state, revision, seed, packet, identity, after = _detail_anchor(db, channel, ident, cursor, renew)
    snapshot, high = state.snapshot, seed[0] + WINDOW_SECONDS
    if live:
        current = _watermark(db)
        if after is not None or current < snapshot:
            raise StaleMobileCursor
        refreshed = _encode(_detail_cursors, (channel, revision, current, ident, None))
        candidates = _read(db, """SELECT id,received,packet_json FROM packets INDEXED BY packets_received
            WHERE received BETWEEN ? AND ? AND id>? AND id<=? AND channel=? AND kind='GRP_TXT'
            ORDER BY received,id LIMIT ?""", (seed[0], high, snapshot, current, channel, COUNT_BUDGET + 1))
        if len(candidates) > COUNT_BUDGET:
            return {'reset': True, 'live_cursor': refreshed}
        rows = [(row_id, received, match) for row_id, received, raw in candidates
                if (match := state.match(raw, identity))]
        items, hops = _receptions(db, rows, state.policy)
        result = dict(items=items, hops=hops, live_cursor=refreshed)
        if rows:
            state.snapshot = current
            result['message'] = state.summary(seed, identity, packet, detail=True)
            result['message']['channel'] = channel
        return result

    rows = []
    message = None
    if after is None:
        message = state.summary(seed, identity, packet, detail=True)
        message['channel'] = channel
        rows.append((ident, seed[0], packet))
    position, exhausted, search_limited = _collect_receptions(
        state, seed, identity, rows, tuple(after) if after is not None else seed, DETAIL_LIMIT)
    next_cursor = None if exhausted else _encode(_detail_cursors, (channel, revision, snapshot, ident, position))
    items, hops = _receptions(db, rows, state.policy)
    result = dict(items=items, hops=hops, next_cursor=next_cursor, search_limited=search_limited)
    if message is not None:
        result['message'] = message
    if renew:
        result['live_cursor'] = _encode(_detail_cursors, (channel, revision, snapshot, ident, None))
    return result


def _collect_receptions(state, seed, identity, rows, position, capacity):
    high = seed[0] + WINDOW_SECONDS
    while state.work < SCAN_BUDGET:
        limit = min(BATCH, SCAN_BUDGET - state.work)
        batch = state.window(NEWER_SQL, seed[0], high, position, limit)
        for row_id, received, raw in batch:
            candidate = state.match(raw, identity)
            if candidate:
                if len(rows) == capacity:
                    return position, False, False
                rows.append((row_id, received, candidate))
            position = (received, row_id)
        if len(batch) < limit:
            return position, True, False
    return position, False, True


def propagation(db, channel, ident, cursor, renew=False, *, position_cache=None, topology=False,
                candidates=False):
    """Project the public flood receptions of a message with or without locations."""
    state, _, seed, packet, identity, after = _detail_anchor(db, channel, ident, cursor, renew)
    if after is not None:
        raise StaleMobileCursor
    rows = [(ident, seed[0], packet)]
    _, exhausted, _ = _collect_receptions(state, seed, identity, rows, seed, MAP_LIMIT)

    return project_receptions(db, rows, state.policy, position_cache, topology=topology,
                              candidates=candidates, limited=not exhausted)


def project_receptions(db, rows, policy, position_cache, *, topology=False, candidates=False, limited=False):
    """Resolve public flood paths without connecting across missing positions."""
    identities = Identities(db, policy=policy)
    keys = sorted(key for key, record in identities.nodes.items()
                  if record['node_type'] == 2 and not policy.is_ignored(key))
    resolved = {}
    for _, received, packet in rows:
        decoded = packet['decoded']
        if decoded.get('route_type') not in (0, 1):
            continue
        for token in _path(decoded) or ():
            historical = policy.historical_collision(token.hex(), received)
            if (token, historical) in resolved:
                continue
            key, ambiguous = classify_prefix(keys, token.hex())
            if historical:
                key, ambiguous = None, True
            status = 'ambiguous' if ambiguous else 'unknown'
            if key is not None:
                status = 'collision' if identities.visibility.hidden(key, prefix_bytes=len(token)) else 'resolved'
            resolved[token, historical] = dict(public_key=key, state=status)

    observers = {}
    for _, _, packet in rows:
        key = observer_identity(packet.get('origin_id'))
        if key in observers:
            continue
        # Legacy labels are not location identities. Exact Observer IDs can use signed ADVERTs.
        if key is None or not PUBLIC_KEY.fullmatch(key):
            observers[key] = dict(public_key=None, state='unknown')
        elif identities.visibility.hidden(key, identities.nodes.get(key, {}).get('node_type', 2)):
            observers[key] = dict(public_key=key, state='collision')
        else:
            observers[key] = dict(public_key=key, state='resolved')

    if topology:
        result = _topology(rows, identities, resolved, observers, policy, limited=limited)
        if candidates:
            # Use the same non-ignored repeater keys as the route resolver.
            # Historical ambiguity can persist with fewer than two public matches.
            prefixes = {token.hex() for (token, _), record in resolved.items()
                        if record['state'] in ('ambiguous', 'collision')}
            result['candidates'] = {}
            for prefix in sorted(prefixes):
                matches = keys[bisect_left(keys, prefix):bisect_left(keys, prefix + 'g')]
                result['candidates'][prefix.upper()] = [
                    dict(name=identities.nodes[key]['name'], prefix=key[:6].upper())
                    for key in matches if not identities.visibility.hidden(key, prefix_bytes=len(prefix) // 2)
                ]
        return result

    locations = load_locations(db, (*resolved.values(), *observers.values()), position_cache)
    points, point_ids, paths = [], {}, []

    def reference(record, stamp, kind, label):
        if record['state'] != 'resolved':
            return record['state']
        point, issue = locate(record, locations, stamp, policy)
        if point is None:
            return issue
        key = (kind, record['public_key'], point['latitude'], point['longitude'], bool(point.get('approximate')))
        if key not in point_ids:
            point_ids[key] = len(points)
            points.append(dict(kind=kind, name=label, lat=key[2], lon=key[3], approximate=key[4]))
        return point_ids[key]

    for row_id, received, packet in rows:
        decoded = packet['decoded']
        path = _path(decoded) if decoded.get('route_type') in (0, 1) else None
        hops = []
        for token in path or ():
            record = resolved[token, policy.historical_collision(token.hex(), received)]
            label = identities.nodes.get(record['public_key'], {}).get('name') or token.hex()
            hops.append(reference(record, received, 'repeater', label))
        observer_key = observer_identity(packet.get('origin_id'))
        label = packet.get('origin') or identities.nodes.get(observer_key, {}).get('name') or 'Observer unbekannt'
        observer = reference(observers[observer_key], received, 'observer', label)
        item = dict(id=row_id, received_at=received, hops=None if path is None else hops, observer=observer)
        if isinstance(observer, str) or points[observer]['name'] != label:
            item['observer_name'] = label
        if hops and isinstance(hops[-1], int) and isinstance(observer, int):
            rssi, snr = _signal(packet.get('rssi')), _signal(packet.get('snr'))
            if rssi is not None or snr is not None:
                item['signal'] = [rssi, snr]
        paths.append(item)
    return dict(points=points, paths=paths, limited=limited)


def _topology(rows, identities, resolved, observers, policy, *, limited):
    nodes, references, paths = [], {}, []

    def reference(kind, record, label):
        key = (kind, record['public_key'])
        if key not in references:
            references[key] = len(nodes)
            nodes.append(dict(kind=kind, name=label))
        return references[key]

    for ident, received, packet in rows:
        decoded = packet['decoded']
        path = _path(decoded) if decoded.get('route_type') in (0, 1) else None
        hops = []
        for token in path or ():
            record = resolved[token, policy.historical_collision(token.hex(), received)]
            prefix = token.hex().upper()
            if record['state'] == 'resolved':
                label = identities.nodes[record['public_key']]['name'] or prefix
                hops.append(reference('repeater', record, label))
            else:
                hops.append(f"{record['state']}:{prefix}")
        key = observer_identity(packet.get('origin_id'))
        record = observers[key]
        label = packet.get('origin') or identities.nodes.get(key, {}).get('name') or 'Observer unbekannt'
        observer = reference('observer', record, label) if record['state'] == 'resolved' else None
        item = dict(id=ident, received_at=received, hops=None if path is None else hops, observer=observer)
        if observer is None or nodes[observer]['name'] != label:
            item['observer_name'] = label
        paths.append(item)
    return dict(text=rows[0][2]['decoded']['group_text'], nodes=nodes, paths=paths, limited=limited)
