"""Bounded public group-text projection over the existing reception archive."""
from hashlib import sha256
import json
import time

from cryptography.fernet import Fernet, InvalidToken

from onair_repeater_policy import RepeaterPolicy

WINDOW_SECONDS = 30
PAGE_LIMIT = 30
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


class StaleMobileCursor(ValueError):
    pass


def _read(db, sql, args):
    return db.execute(sql, args).fetchall()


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
                return decoded
        return None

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
                decoded = self.packet(raw)
                if decoded and _identity(decoded) == identity:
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
                decoded = self.packet(raw)
                if decoded and _identity(decoded) == identity:
                    if received > edge[0] + WINDOW_SECONDS:
                        edge = position
                    else:
                        self.non_anchors.add(ident)
            if len(rows) < BATCH and position < seed:
                if high == seed[0]:
                    raise StaleMobileCursor
                position = (high, self.snapshot)
        if phase == 'newer' and position == seed:
            return edge == seed, None
        return None, (phase, position, edge)

    def summary(self, seed, identity, decoded):
        paths = set()
        missing_path = False
        count = 0
        last = seed[0]

        def add(received, decoded):
            nonlocal count, last, missing_path
            count += 1
            last = received
            path = _path(decoded)
            if path is None:
                missing_path = True
            else:
                paths.add(path)

        add(seed[0], decoded)
        rows = self.window(NEWER_SQL, seed[0], seed[0] + WINDOW_SECONDS, seed, COUNT_BUDGET + 1)
        for ident, received, raw in rows[:COUNT_BUDGET]:
            candidate = self.packet(raw)
            if candidate and _identity(candidate) == identity:
                add(received, candidate)
                self.non_anchors.add(ident)
        complete = len(rows) <= COUNT_BUDGET
        return dict(id=seed[1], first_received=seed[0], last_received=last,
                    text=decoded['group_text'], receptions=count, receptions_complete=complete,
                    paths=len(paths), paths_complete=complete and not missing_path)


def messages(db, channel, cursor=None):
    """Return newest groups first, with a continuation at a fixed archive watermark."""
    db.execute('BEGIN')
    policy = RepeaterPolicy(db)
    # Bind the cursor to this exact public policy, without serializing its keys.
    revision = sha256(repr(policy.historical_key).encode()).hexdigest()
    if cursor:
        try:
            name, old_revision, snapshot, upper, progress = json.loads(_cursors.decrypt(cursor.encode()))
        except (InvalidToken, ValueError) as exc:
            raise StaleMobileCursor from exc
        if channel != name or old_revision != revision:
            raise StaleMobileCursor
        if progress:
            phase, position, edge = progress
            progress = (phase, tuple(position), tuple(edge))
    else:
        snapshot = db.execute('SELECT coalesce(max(id),0) FROM packets').fetchone()[0]
        upper, progress = snapshot, None

    state = _Page(db, channel, snapshot, policy)
    deadline = time.monotonic() + 2
    db.set_progress_handler(lambda: time.monotonic() > deadline, 1000)
    items = []
    exhausted = next_group = False
    while not exhausted and not next_group and state.work < SCAN_BUDGET:
        rows = _read(db, CHANNEL_SQL, (channel, upper, BATCH))
        state.work += len(rows)
        for ident, received, raw in rows:
            upper = ident
            if ident not in state.non_anchors:
                decoded = state.packet(raw)
                identity = _identity(decoded) if decoded and isinstance(decoded.get('group_text'), str) else None
                if identity is not None:
                    seed = (received, ident)
                    is_anchor, progress = state.anchor(seed, identity, progress)
                    if progress:
                        break
                    if is_anchor:
                        if len(items) == PAGE_LIMIT:
                            progress = ('newer', seed, seed)
                            next_group = True
                            break
                        items.append(state.summary(seed, identity, decoded))
            upper = ident - 1
            if state.work >= SCAN_BUDGET:
                break
        else:
            exhausted = len(rows) < BATCH

    has_more = next_group or (not exhausted and _read(db, CHANNEL_SQL, (channel, upper, 1)))
    next_cursor = None
    if has_more:
        data = json.dumps((channel, revision, snapshot, upper, progress), separators=(',', ':'))
        next_cursor = _cursors.encrypt(data.encode()).decode()
    return dict(items=items, next_cursor=next_cursor,
                search_limited=bool(has_more and not next_group))
