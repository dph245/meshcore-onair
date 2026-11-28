"""On-demand historical neighbor evidence; indexed reads, no new worker/service."""
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import math
import re
from zoneinfo import ZoneInfo

from onair_neighbors import MAX_LINK_DISTANCE_KM, distance_km, resolve_path_tokens
from onair_repeater_policy import registered_policy

ZONE = ZoneInfo('Europe/Berlin')
MAX_RECEPTIONS = 25000
# A scoped query cannot fan out across the whole mesh. Allow busy individual
# links while retaining a finite bound on deduplication and cached evidence.
MAX_PAIR_RECEPTIONS = 250000
MAX_DAYS = 31
PATH_BATCH_SIZE = 128
# The predicate must be identical in the partial index and evidence queries.
FLOOD_WHERE = """json_extract(packet_json,'$.direction')='rx'
    AND json_extract(packet_json,'$.decoded.route_type') IN (0,1)
    AND json_extract(packet_json,'$.decoded.payload_type') != 9
    AND json_array_length(packet_json,'$.decoded.hops') >= 2"""
INDEX_SQL = f"""CREATE INDEX IF NOT EXISTS packets_flood_path_received
    ON packets(json_extract(packet_json,'$.decoded.hops'),received,id)
    WHERE {FLOOD_WHERE}"""


class AnalysisLimitError(ValueError):
    pass


def validate_window(start, end, minimum, scoped=False):
    if (not all(math.isfinite(v) for v in (start, end, minimum))
            or start < 0 or end <= start or end - start > MAX_DAYS * 86400):
        raise ValueError('Zeitraum muss positiv sein und darf höchstens 31 Tage umfassen.')
    lower = 0 if scoped else 100
    if not lower <= minimum <= MAX_LINK_DISTANCE_KM:
        raise ValueError(f'Mindestentfernung muss zwischen {lower} und {MAX_LINK_DISTANCE_KM} km liegen.')


def packet_identity(decoded):
    # The payload rather than a path/observer/session ID identifies repeated content.
    # Including type, version and transport prevents merging unrelated equal payloads.
    data = [decoded.get(k) for k in ('payload_type', 'payload_ver', 'payload_hex', 'transport_code')]
    return hashlib.sha256(json.dumps(data, separators=(',', ':')).encode()).hexdigest()


class Positions:
    """Position state known at reception time, with the same advert ordering as nodes.

    No interpolation or retroactive use of later adverts. Raw adverts may have been
    pruned: in that case historical position is explicitly unavailable.
    """
    def __init__(self, db, start, end, keys=()):
        self.times = defaultdict(list)
        self.values = defaultdict(list)
        newest = {}
        key_filter = "AND json_extract(packet_json,'$.decoded.advert.public_key') IN (?,?)" if keys else ''
        for received, raw in db.execute(f"""SELECT received,
                json_extract(packet_json,'$.decoded.advert') FROM packets
                WHERE kind='ADVERT' AND received<?
                AND json_extract(packet_json,'$.decoded.advert_status') IS NULL
                {key_filter}
                ORDER BY received,id""", (end, *keys)):
            if not raw:
                continue
            a = json.loads(raw)
            key = a.get('public_key')
            stamp = a.get('timestamp')
            if (not key or stamp is None or a.get('signature_status') != 'Gültig'
                    or a.get('latitude') is None or a.get('longitude') is None
                    or stamp < newest.get(key, -1)):
                continue
            newest[key] = stamp
            pos = dict(latitude=a['latitude'], longitude=a['longitude'])
            # Keep the last state before the window and subsequent actual changes.
            if self.times[key] and received < start:
                self.times[key][-1] = received
                self.values[key][-1] = pos
            elif not self.values[key] or self.values[key][-1] != pos:
                self.times[key].append(received)
                self.values[key].append(pos)
        self.bounds = {}
        for key, values in self.values.items():
            valid = [p for p in values if distance_km(p, p) is not None]
            if valid:
                anchor = valid[0]
                self.bounds[key] = (anchor, max(distance_km(anchor, p) for p in valid))

    def at(self, key, received):
        index = bisect_right(self.times[key], received) - 1
        return self.values[key][index] if index >= 0 else None

    def possibly_distant(self, a, b, minimum, overrides=None):
        def bound(key):
            fallback = self.bounds.get(key)
            override = overrides.get(key) if overrides else None
            if override is None:
                return fallback
            if fallback is None:
                return override, 0
            point, radius = fallback
            return point, max(radius, distance_km(point, override))

        left, right = bound(a), bound(b)
        if left is None or right is None:
            return False
        pa, ra = left
        pb, rb = right
        # Triangle bound also finds formerly distant nodes that have since moved.
        separation = distance_km(pa, pb)
        return (separation + ra + rb >= minimum
                and separation - ra - rb <= MAX_LINK_DISTANCE_KM)


def bins(start, end):
    day = datetime.fromtimestamp(start, ZONE).date()
    last = datetime.fromtimestamp(end - .000001, ZONE).date()
    result = {}
    while day <= last:
        result[str(day)] = dict(label=str(day), forward=0, reverse=0,
                                forward_receptions=0, reverse_receptions=0)
        day += timedelta(days=1)
    return result


def analyze(db, start, end, minimum=200, source='', target='', *, positions_factory=None, policy=None):
    pair_filter = tuple(sorted((source, target))) if source or target else None
    if pair_filter and (source == target or not all(re.fullmatch('[0-9a-f]{64}', k) for k in pair_filter)):
        raise ValueError('Zwei unterschiedliche vollständige Repeater-IDs angeben.')
    validate_window(start, end, minimum, scoped=pair_filter is not None)
    policy = policy or registered_policy(db)
    nodes = {r[0]: dict(id=r[0], name=r[1] or r[0], node_type=r[2], latitude=r[3], longitude=r[4])
             for r in db.execute('SELECT public_key,name,node_type,latitude,longitude FROM nodes')}
    tokens = {t for row in db.execute('SELECT source,target FROM repeater_pairs') for t in row}
    resolved = resolve_path_tokens(db, nodes, tokens)
    ambiguous_tokens = {token for token, node in resolved.items() if node['ambiguous']}
    positions = (positions_factory or Positions)(db, start, end, pair_filter or ())
    last_stamp = math.nextafter(end, -math.inf)
    overrides = {key: point for key in nodes if (point := policy.override_at(key, last_stamp))}
    pair_cache = {}
    candidates = {}
    ambiguous_paths = 0
    missing_position_pairs = set()
    path_query = 'SELECT path FROM repeater_paths WHERE first_seen<? AND last_seen>=?'
    path_args = [end, start]
    if pair_filter:
        # A cheap text prefilter avoids decoding the entire mesh in Python.
        # Quoted tokens match both compact and spaced JSON. Resolution still
        # includes all identities, and adjacency is checked below as before.
        for endpoint in pair_filter:
            aliases = sorted(token for token, node in resolved.items()
                             if node['id'] == endpoint and node['resolved'] and not node['ambiguous'])
            path_query += ' AND (' + (' OR '.join('instr(path,?)>0' for _ in aliases) or '0') + ')'
            path_args.extend(json.dumps(token) for token in aliases)
    for raw, in db.execute(path_query, path_args):
        hops = json.loads(raw)
        if not policy.visible_route(hops):
            continue
        directions = set()
        ambiguous = len(hops) > 1 and any(token in ambiguous_tokens for token in hops)
        for left, right in set(zip(hops, hops[1:])):
            key = (left, right)
            if key not in pair_cache:
                a, b = resolved.get(left), resolved.get(right)
                pair_cache[key] = None
                if (a and b and a['resolved'] and b['resolved'] and not a['ambiguous']
                        and not b['ambiguous'] and a['id'] != b['id']
                        and (pair_filter is None or tuple(sorted((a['id'], b['id']))) == pair_filter)):
                    if any(key not in positions.bounds and key not in overrides for key in (a['id'], b['id'])):
                        missing_position_pairs.add(tuple(sorted((a['id'], b['id']))))
                    elif positions.possibly_distant(a['id'], b['id'], minimum, overrides):
                        pair_cache[key] = (a['id'], b['id'])
            if pair_cache[key]:
                directions.add(pair_cache[key])
        ambiguous_paths += ambiguous
        if directions:
            candidates[json.dumps(hops, separators=(',', ':'))] = directions
    limit = MAX_PAIR_RECEPTIONS if pair_filter else MAX_RECEPTIONS
    # A bounded batch of indexed path lookups shares one cursor. Statistics do
    # not depend on row order; evidence is sorted after aggregation below.
    def receptions():
        remaining = limit + 1
        paths = list(candidates)
        for offset in range(0, len(paths), PATH_BATCH_SIZE):
            batch = paths[offset:offset + PATH_BATCH_SIZE]
            placeholders = ','.join('?' for _ in batch)
            cursor = db.execute(f"""SELECT id,received,packet_json FROM packets
                WHERE {FLOOD_WHERE} AND json_extract(packet_json,'$.decoded.hops') IN ({placeholders})
                AND received>=? AND received<? LIMIT ?""",
                                (*batch, start, end, remaining))
            try:
                for row in cursor:
                    yield row
                    remaining -= 1
                    if remaining == 0:
                        return
            finally:
                cursor.close()
    links = {}
    global_packets = set()
    missing_at_reception = 0
    candidate_receptions = 0
    for inspected, (row_id, received, raw) in enumerate(receptions(), 1):
        if inspected > limit:
            count = f'{limit:,}'.replace(',', '.')
            scope = ' für diese Verbindung' if pair_filter else ''
            raise AnalysisLimitError(f'Mehr als {count} passende Empfänge{scope}. Bitte Zeitraum verkürzen oder Mindestentfernung erhöhen.')
        packet = json.loads(raw)
        if not policy.packet_visible(packet):
            continue
        candidate_receptions += 1
        d = packet['decoded']
        path = json.dumps(d['hops'], separators=(',', ':'))
        identity = packet_identity(d)
        matches = defaultdict(list)
        for a, b in candidates[path]:
            pa, _ = policy.position_at(a, received, lambda: (positions.at(a, received), None))
            pb, _ = policy.position_at(b, received, lambda: (positions.at(b, received), None))
            dist = distance_km(pa, pb)
            if dist is None:
                missing_at_reception += 1
                continue
            if dist < minimum or dist > MAX_LINK_DISTANCE_KM:
                continue
            pair = tuple(sorted((a, b)))
            matches[pair].append(('forward' if a == pair[0] else 'reverse', dist))
        for pair, directions in matches.items():
            if pair not in links:
                endpoints = []
                for key in pair:
                    endpoint = nodes[key]
                    if policy.has_override(key):
                        point = policy.override_at(key, last_stamp) or positions.at(key, last_stamp)
                        endpoint = dict(endpoint, latitude=None, longitude=None)
                        if point:
                            endpoint.update(point)
                    endpoints.append(endpoint)
                links[pair] = dict(source=endpoints[0], target=endpoints[1],
                    receptions=0, forward_receptions=0, reverse_receptions=0,
                    first_seen=received, last_seen=received,
                    distance_min_km=directions[0][1], distance_max_km=directions[0][1],
                    _seen=set(), _directions={}, _paths=set(),
                    days=bins(start, end), hours={str(h): dict(label=f'{h:02d}', forward=0, reverse=0,
                        forward_receptions=0, reverse_receptions=0) for h in range(24)}, evidence=[])
            link = links[pair]
            link['receptions'] += 1
            link['first_seen'] = min(link['first_seen'], received)
            link['last_seen'] = max(link['last_seen'], received)
            link['_seen'].add(identity)
            link['_paths'].add(path)
            global_packets.add(identity)
            moment = datetime.fromtimestamp(received, ZONE)
            buckets = [link['days'][str(moment.date())], link['hours'][str(moment.hour)]]
            for direction, dist in directions:
                link['distance_min_km'] = min(link['distance_min_km'], dist)
                link['distance_max_km'] = max(link['distance_max_km'], dist)
                link[direction + '_receptions'] += 1
                link[direction + '_first'] = min(link.get(direction + '_first', received), received)
                link[direction + '_last'] = max(link.get(direction + '_last', received), received)
                for bucket in buckets:
                    bucket[direction + '_receptions'] += 1
                key = (identity, direction)
                link['_directions'][key] = min(link['_directions'].get(key, received), received)
            link['evidence'].append(dict(id=row_id, received=received, kind=d['payload_name'],
                observer_hash=packet.get('observer_hash'), observer=packet.get('origin'),
                path=d['hops'], route=d['route_name'], packet_key=identity,
                directions=[v[0] for v in sorted(directions)]))
    for link in links.values():
        link['packets'] = len(link.pop('_seen'))
        link['paths'] = len(link.pop('_paths'))
        directions = link.pop('_directions')
        # Paths arrive separately. Attribute each content/direction to its first
        # reception in the entire window, regardless of path iteration order.
        for (_, direction), received in directions.items():
            moment = datetime.fromtimestamp(received, ZONE)
            link['days'][str(moment.date())][direction] += 1
            link['hours'][str(moment.hour)][direction] += 1
        for direction in ('forward', 'reverse'):
            link[direction + '_packets'] = sum(d == direction for _, d in directions)
        link['evidence'].sort(key=lambda row: (row['received'], row['id']))
        link['days'] = list(link['days'].values())
        link['hours'] = list(link['hours'].values())
    extent = db.execute('SELECT (SELECT MIN(received) FROM packets), (SELECT MAX(received) FROM packets)').fetchone()
    return dict(start=start, end=end, minimum_km=minimum, timezone='Europe/Berlin',
                archive_first=extent[0], archive_last=extent[1], packet_count=len(global_packets),
                candidate_receptions=candidate_receptions, ambiguous_candidate_paths=ambiguous_paths,
                missing_position_pairs=len(missing_position_pairs), missing_at_reception=missing_at_reception,
                items=sorted(links.values(), key=lambda l: (-l['packets'], l['source']['id'], l['target']['id'])))


def response(result, source='', target='', offset=0):
    """Do not mutate cached results; evidence pages have a stable reception ordering."""
    base = {k: v for k, v in result.items() if k != 'items'}
    if source or target:
        pair = tuple(sorted((source, target)))
        link = next((l for l in result['items'] if (l['source']['id'], l['target']['id']) == pair), None)
        if link is None:
            return dict(base, link=None, evidence=[], more=False)
        return dict(base, link={k: v for k, v in link.items() if k != 'evidence'},
                    evidence=link['evidence'][offset:offset + 100],
                    more=offset + 100 < len(link['evidence']))
    return dict(base, items=[{k: v for k, v in l.items() if k not in ('evidence', 'days', 'hours')}
                             for l in result['items']])
