"""Administrative repeater rules layered over the existing read-side evidence."""
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime
import json

from onair_payload import decode_payload_details
from onair_prefixes import unique_prefix

PEER_TYPES = frozenset((0, 1, 2, 7, 8))
IDENTITY_PAYLOAD_TYPES = PEER_TYPES | {4, 9, 11}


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

    def __init__(self, db=None, *, rows=None):
        if rows is None:
            rows = db.execute('''SELECT public_key,ignored,latitude,longitude,valid_from,approximate
                FROM repeater_admin WHERE ignored=1 OR latitude IS NOT NULL ORDER BY public_key''') if db else ()
        self.signature = tuple(tuple(row) for row in rows)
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
        self._ignored_since = {}
        self._shared_route_prefixes = {}
        if db and self._ignored_keys:
            if self.revision is not None:
                for key in self._ignored_keys:
                    row = db.execute('''SELECT changed_at FROM repeater_admin_audit
                        WHERE public_key=? AND instr(',' || action || ',', ',ignore,')>0
                        ORDER BY id DESC LIMIT 1''', (key,)).fetchone()
                    if row is not None:
                        self._ignored_since[key] = row[0]
            self._load_shared_route_prefixes(db)

    def _load_shared_route_prefixes(self, db):
        branches = {key[:2] for key in self._ignored_keys}
        names, repeaters = {}, defaultdict(list)
        for prefix in sorted(branches):
            bounds = (prefix, prefix + '\uffff')
            for key, name, kind in db.execute('''SELECT public_key,name,node_type FROM nodes
                WHERE public_key>=? AND public_key<?
                UNION ALL SELECT m.public_key,m.name,2 FROM manual_nodes m
                WHERE m.public_key>=? AND m.public_key<?
                AND NOT EXISTS (SELECT 1 FROM nodes n WHERE n.public_key=m.public_key)''', bounds * 2):
                if key in self._ignored:
                    continue
                names[key] = name
                if kind == 2:
                    repeaters[prefix].append(key)
        keys = sorted(names)
        repeater_keys = {prefix: sorted(matches) for prefix, matches in repeaters.items()}
        for key in self._ignored_keys:
            matches = repeater_keys.get(key[:2], ())
            for size in (2, 4, 6, 8, 16):
                token = key[:size]
                index = bisect_left(matches, token)
                if index == len(matches) or not matches[index].startswith(token):
                    break
                self._shared_route_prefixes[token] = names.get(unique_prefix(keys, token))

    def is_ignored(self, public_key):
        return bool(public_key and public_key.strip().lower() in self._ignored)

    @property
    def has_ignored(self):
        return bool(self._ignored)

    @property
    def historical_key(self):
        revision = self.revision if self.revision is not None else self.signature
        if self.projects_hop_labels:
            return revision, tuple(sorted(self._shared_route_prefixes.items())), tuple(sorted(self._ignored_since.items()))
        return revision

    def current_key(self, stamp):
        active_since = sum(key not in self._ignored and valid_from is not None and valid_from <= stamp
                           for key, (_, _, valid_from, _) in self._overrides.items())
        return self.historical_key, active_since

    def ignored_trace_tokens(self):
        return sorted({key[:size] for key in self._ignored for size in (2, 4, 8, 16, 64)})

    def with_settings(self, public_key, settings, db=None):
        rows = [row for row in self.signature if row[0] != public_key]
        override = settings['override'] or {}
        if settings['ignored'] or override:
            rows.append((public_key, settings['ignored'], override.get('latitude'), override.get('longitude'),
                         override.get('valid_from'), override.get('approximate', False)))
        proposed = RepeaterPolicy(db, rows=sorted(rows))
        # A prospective activation begins at confirmation, after the evidence reviewed here.
        if public_key not in self._ignored:
            proposed._ignored_since.pop(public_key, None)
        return proposed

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

    @property
    def projects_hop_labels(self):
        return bool(self._shared_route_prefixes or self._ignored_since)

    def public_tokens(self, tokens, received=None):
        return [token for token in tokens if self.flood_hop_visible(token, received)]

    def flood_hop_visible(self, token, received=None):
        return (len(token) <= 6 and token.lower() in self._shared_route_prefixes
                or self.route_token_visible(token, received))

    def historical_collision(self, token, received):
        """A currently ignored key still competed for this prefix at reception."""
        token = token.lower()
        return token in self._shared_route_prefixes and not self.route_token_visible(token, received)

    def route_token_visible(self, token, received=None):
        token = token.lower()
        if not self.has_ignored_prefix(token):
            return True
        if received is None or len(token) not in (2, 4, 6, 8, 16):
            return False
        # A recorded activation is necessary to relax the historical route protection.
        index = bisect_left(self._ignored_keys, token)
        end = bisect_left(self._ignored_keys, token + '\uffff', index)
        return all(key in self._ignored_since and self._ignored_since[key] <= received
                   for key in self._ignored_keys[index:end])

    def visible_route(self, tokens, received=None):
        return not self.has_ignored or all(self.route_token_visible(token, received) for token in tokens)

    def route_bytes_visible(self, route, size, received=None):
        return self.visible_route((route[offset:offset + size].hex()
                                   for offset in range(0, len(route), size)), received)

    def replay_overrides(self, keys, start, end):
        for key in keys:
            if key not in self._overrides:
                continue
            _, _, valid_from, _ = self._overrides[key]
            if valid_from is not None and start < valid_from < end:
                yield dict(public_key=key, valid_from=valid_from, **self.override_at(key, valid_from))

    def packet_visible(self, packet, received=None):
        return self.packet_block(packet, received) is None

    def packet_block(self, packet, received=None):
        """Return the rule and wire token responsible for suppressing a packet."""
        if not self.has_ignored:
            return None
        if received is None and self._ignored_since and 'received_at' in packet:
            received = datetime.fromisoformat(packet['received_at']).timestamp()
        origin = packet.get('origin_id')
        if self.is_ignored(origin):
            return 'observer_ignored', origin
        decoded = packet['decoded']
        kind = decoded.get('payload_type')
        if kind != 9:
            hops = decoded.get('hops', ())
            flood = packet.get('direction') == 'rx' and decoded.get('route_type') in (0, 1)
            visible = self.flood_hop_visible if flood else self.route_token_visible
            for hop in hops:
                if not visible(hop, received):
                    return ('flood_hop' if flood else 'routing_hop'), hop
        if kind not in IDENTITY_PAYLOAD_TYPES:
            return None
        if kind in PEER_TYPES and kind != 7 and decoded.get('payload_ver', 0) == 0:
            return None
        payload = _payload_hex(decoded)
        if kind == 4:
            advert = decoded.get('advert') or {}
            candidates = (('advert_identity', advert.get('public_key') or ''),
                          ('advert_identity', payload[:64]))
        elif kind == 9:
            if len(payload) < 18:
                return None
            try:
                size = 2 << (int(payload[16:18], 16) & 3)
            except ValueError:
                return 'trace_invalid', payload[16:18]
            stamp = received if (len(payload) - 18) % size == 0 else None
            for index in range(18, len(payload), size):
                token = payload[index:index + size]
                if not self.route_token_visible(token, stamp):
                    return 'trace_hop', token
            return None
        elif kind == 11:
            candidates = (('discovery_identity', payload[12:76]),) if payload.startswith('9') else ()
        elif decoded.get('payload_ver', 0) == 0:
            # Version 0 uses one-byte peer addresses. Only ANON_REQ carries a sender key.
            candidates = (('peer_sender_key', payload[2:66]),) if kind == 7 else ()
        else:
            candidates = (('peer_unknown_version', payload[:2]),
                          ('peer_unknown_version', payload[2:66 if kind == 7 else 4]))
        for reason, token in candidates:
            if not self.route_token_visible(token):
                return reason, token
        return None

    def _public_hop_labels(self, packet, received):
        decoded = packet['decoded']
        hops = decoded.get('hops', ())
        if (decoded.get('payload_type') == 9
                or not any(self.has_ignored_prefix(hop) for hop in hops)):
            return packet
        labels = list(decoded.get('hop_labels') or hops)
        ambiguous = []
        for index, hop in enumerate(hops):
            token = hop.lower()
            if self.has_ignored_prefix(token):
                name = self._shared_route_prefixes.get(token) if len(token) >= 4 else None
                if self.historical_collision(token, received):
                    labels[index] = f'{token} · mehrdeutig'
                    ambiguous.append(hop)
                else:
                    labels[index] = f'{name}[{token}]' if name else token
        projection = dict(decoded, hop_labels=labels)
        if ambiguous:
            projection['ambiguous_hops'] = list(dict.fromkeys(ambiguous))
        return dict(packet, decoded=projection, path=' → '.join(labels),
                    last_hop=labels[-1] if decoded.get('route_type') in (0, 1) else 'Unbekannt')

    def public_packet(self, packet, received=None):
        """Project received data for publication. Keep original bytes in the archive."""
        if received is None and (self.projects_hop_labels or self._overrides) and 'received_at' in packet:
            received = datetime.fromisoformat(packet['received_at']).timestamp()
        if not self.packet_visible(packet, received):
            return None
        if self.projects_hop_labels:
            packet = self._public_hop_labels(packet, received)
        decoded = packet['decoded']
        addresses = self.ambiguous_peer_addresses(decoded)
        if addresses:
            decoded = dict(decoded, ambiguous_peer_addresses=addresses)
            decoded.update(decode_payload_details(decoded))
            packet = dict(packet, decoded=decoded)
        if not self._overrides:
            return packet
        if decoded.get('payload_type') != 4:
            return packet
        advert = decoded.get('advert') or {}
        key = advert.get('public_key') or _payload_hex(decoded)[:64]
        if len(key) != 64 or key.lower() not in self._overrides:
            return packet
        point = self.override_at(key, received)
        if point is None:
            return packet
        decoded = dict(decoded, payload_hex=None)
        if advert:
            decoded['advert'] = dict(advert, signature=None, latitude=point['latitude'],
                                     longitude=point['longitude'], approximate=point['approximate'],
                                     position_source=point['source'])
        return dict(packet, decoded=decoded, raw_hex=None)

    def ambiguous_peer_addresses(self, decoded):
        if (not self.has_ignored or decoded.get('payload_type') not in PEER_TYPES
                or decoded.get('payload_ver', 0) != 0):
            return {}
        payload = _payload_hex(decoded)
        fields = [('destination', payload[:2])]
        if decoded['payload_type'] != 7:
            fields.append(('sender', payload[2:4]))
        return {field: token for field, token in fields
                if len(token) == 2 and self.has_ignored_prefix(token)}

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
