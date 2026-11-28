"""Administrative repeater rules layered over the existing read-side evidence."""
from bisect import bisect_left
from datetime import datetime
import json


def effective_override(stamp, latitude, longitude, valid_from, approximate):
    if stamp is not None and (valid_from is None or stamp >= valid_from):
        return dict(latitude=latitude, longitude=longitude, approximate=approximate,
                    source='admin_override')


def registered_policy(db):
    """Allow offline readers of pre-19 archives and projected benchmark fixtures."""
    has_store = db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='repeater_admin'").fetchone()
    return RepeaterPolicy(db if has_store else None)


def migrate(db):
    """Add the administrative store inside the archive migration transaction."""
    db.execute('''CREATE TABLE IF NOT EXISTS repeater_admin (
        public_key TEXT PRIMARY KEY CHECK(typeof(public_key)='text' AND length(public_key)=64
            AND instr(public_key,char(0))=0 AND public_key NOT GLOB '*[^0-9a-f]*'),
        ignored INTEGER NOT NULL DEFAULT 0 CHECK(ignored IN (0,1)),
        latitude REAL,
        longitude REAL,
        valid_from REAL,
        approximate INTEGER NOT NULL DEFAULT 0 CHECK(approximate IN (0,1)),
        note TEXT NOT NULL DEFAULT '' CHECK(typeof(note)='text' AND instr(note,char(0))=0),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(typeof(revision)='integer' AND revision>=1),
        CHECK((latitude IS NULL AND longitude IS NULL AND valid_from IS NULL AND approximate=0)
            OR (latitude IS NOT NULL AND longitude IS NOT NULL
                AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180
                AND (latitude<>0 OR longitude<>0)
                AND (valid_from IS NULL OR valid_from BETWEEN 0 AND 253402300799)))
    ) WITHOUT ROWID''')
    db.execute('PRAGMA user_version=19')


class RepeaterPolicy:
    """A snapshot of public read rules from the caller's SQLite transaction."""

    def __init__(self, db=None, *, rows=()):
        self.signature = tuple(tuple(row) for row in db.execute('''SELECT
            public_key,ignored,latitude,longitude,valid_from,approximate
            FROM repeater_admin WHERE ignored=1 OR latitude IS NOT NULL ORDER BY public_key''')) if db else tuple(rows)
        self.revision = None
        if db and db.execute("SELECT 1 FROM sqlite_schema WHERE name='repeater_admin_state'").fetchone():
            self.revision = tuple(db.execute('SELECT epoch,public_revision FROM repeater_admin_state').fetchone())
        self._ignored = set()
        self._overrides = {}
        for key, ignored, latitude, longitude, valid_from, approximate in self.signature:
            if ignored:
                self._ignored.add(key)
            if latitude is not None:
                self._overrides[key] = (latitude, longitude, valid_from, bool(approximate))
        self._ignored_keys = sorted(self._ignored)

    def is_ignored(self, public_key):
        return bool(public_key and public_key.strip().lower() in self._ignored)

    @property
    def has_ignored(self):
        return bool(self._ignored)

    @property
    def historical_key(self):
        return self.revision if self.revision is not None else self.signature

    def current_key(self, stamp):
        active_since = sum(key not in self._ignored and valid_from is not None and valid_from <= stamp
                           for key, (_, _, valid_from, _) in self._overrides.items())
        return self.historical_key, active_since

    def ignored_trace_tokens(self):
        return sorted({key[:size] for key in self._ignored for size in (2, 4, 8, 16, 64)})

    def with_settings(self, public_key, settings):
        rows = [row for row in self.signature if row[0] != public_key]
        override = settings['override'] or {}
        if settings['ignored'] or override:
            rows.append((public_key, settings['ignored'], override.get('latitude'), override.get('longitude'),
                         override.get('valid_from'), override.get('approximate', False)))
        return RepeaterPolicy(rows=sorted(rows))

    def has_ignored_prefix(self, token):
        """Identify sensitive unresolved tokens without changing identity resolution."""
        token = token.lower()
        if not token:
            return False
        index = bisect_left(self._ignored_keys, token)
        return index < len(self._ignored_keys) and self._ignored_keys[index].startswith(token)

    def override_at(self, public_key, stamp):
        fields = self._overrides.get(public_key.lower()) if public_key else None
        if fields is not None:
            return effective_override(stamp, *fields)

    def has_override(self, public_key):
        return public_key.lower() in self._overrides

    def position_at(self, public_key, stamp, fallback):
        """Resolve an identified repeater at an OnAir event time; defer evidence lookup."""
        if self.is_ignored(public_key):
            return None, 'ignored'
        point = self.override_at(public_key, stamp)
        if point is not None:
            return point, None
        return fallback()

    def node_position(self, node, stamp):
        """Return a public node with a documented effective position."""
        point = self.override_at(node['public_key'], stamp)
        if point is None:
            return node
        fields = self._overrides[node['public_key'].lower()]
        return dict(node, latitude=point['latitude'], longitude=point['longitude'],
                    approximate=point['approximate'], position_source=point['source'],
                    position_time=fields[2])

    def public_keys(self, keys):
        return [key for key in keys if not self.is_ignored(key)]

    def public_tokens(self, tokens):
        return [token for token in tokens if not self.has_ignored_prefix(token)]

    def visible_route(self, tokens):
        return not self.has_ignored or not any(self.has_ignored_prefix(token) for token in tokens)

    def route_bytes_visible(self, route, size):
        return self.visible_route(route[offset:offset + size].hex() for offset in range(0, len(route), size))

    def replay_overrides(self, keys, start, end):
        for key in keys:
            if key not in self._overrides:
                continue
            _, _, valid_from, _ = self._overrides[key]
            if valid_from is not None and start < valid_from < end:
                yield dict(public_key=key, valid_from=valid_from, **self.override_at(key, valid_from))

    def packet_visible(self, packet):
        if not self.has_ignored:
            return True
        if self.is_ignored(packet.get('origin_id')):
            return False
        decoded = packet['decoded']
        kind = decoded.get('payload_type')
        if kind != 9 and not self.visible_route(decoded.get('hops', ())):
            return False
        if kind not in (0, 1, 2, 4, 7, 8, 9, 11):
            return True
        payload = _payload_hex(decoded)
        if kind == 4:
            advert = decoded.get('advert') or {}
            candidates = (advert.get('public_key') or '', payload[:64])
        elif kind == 9:
            if len(payload) < 18:
                return True
            try:
                size = 2 << (int(payload[16:18], 16) & 3)
            except ValueError:
                return False
            candidates = (payload[index:index + size] for index in range(18, len(payload), size))
        elif kind == 11:
            candidates = (payload[12:76],) if payload.startswith('9') else ()
        else:
            candidates = (payload[:2], payload[2:66 if kind == 7 else 4])
        return self.visible_route(candidates)

    def public_packet(self, packet, received=None):
        """Project received data for publication. Keep original bytes in the archive."""
        if not self.packet_visible(packet):
            return None
        if not self._overrides:
            return packet
        decoded = packet['decoded']
        if decoded.get('payload_type') != 4:
            return packet
        advert = decoded.get('advert') or {}
        key = advert.get('public_key') or _payload_hex(decoded)[:64]
        if len(key) != 64 or key.lower() not in self._overrides:
            return packet
        if received is None:
            received = datetime.fromisoformat(packet['received_at']).timestamp()
        point = self.override_at(key, received)
        if point is None:
            return packet
        decoded = dict(decoded, payload_hex=None)
        if advert:
            decoded['advert'] = dict(advert, signature=None, latitude=point['latitude'],
                                     longitude=point['longitude'], approximate=point['approximate'],
                                     position_source=point['source'])
        return dict(packet, decoded=decoded, raw_hex=None)

    def install_packet_filter(self, db):
        db.create_function('onair_packet_visible', 1,
                           lambda raw: raw is not None and self.packet_visible(json.loads(raw)),
                           deterministic=True)

    def packet_filter(self, db, column='packet_json'):
        if not self.has_ignored:
            return ''
        self.install_packet_filter(db)
        return f' AND onair_packet_visible({column})'


def _payload_hex(decoded):
    payload = decoded.get('payload_hex')
    return ''.join(payload.split()).lower() if isinstance(payload, str) else ''
