"""Reception statistics for the immediate transmitter of flood packets."""
from datetime import datetime
from onair_prefixes import unique_prefix
from onair_observer_radio import observer_display_id


def repeater_token(packet):
    d = packet['decoded']
    # A direct route contains a destination path, not a transmitter history.
    if packet.get('direction') != 'rx' or d['route_type'] not in (0, 1):
        return
    if d['hops']:
        token = d['hops'][-1]
    else:
        a = d.get('advert')
        if (not a or d.get('advert_status') or a.get('node_type') != 2
                or a.get('signature_status') != 'Gültig'):
            return
        token = a['public_key']
    return token


def record_repeater(db, packet):
    token = repeater_token(packet)
    if token is None:
        return
    db.execute('''INSERT INTO repeater_receptions
        VALUES(?,1,?,?,?,?) ON CONFLICT(token) DO UPDATE SET
        count=count+1,
        rssi=CASE WHEN excluded.last_seen >= last_seen THEN excluded.rssi ELSE rssi END,
        min_rssi=CASE WHEN min_rssi IS NULL THEN excluded.min_rssi
                     WHEN excluded.min_rssi IS NULL THEN min_rssi ELSE MIN(min_rssi,excluded.min_rssi) END,
        max_rssi=CASE WHEN max_rssi IS NULL THEN excluded.max_rssi
                     WHEN excluded.max_rssi IS NULL THEN max_rssi ELSE MAX(max_rssi,excluded.max_rssi) END,
        last_seen=MAX(last_seen,excluded.last_seen)''',
        (token, packet['rssi'], packet['rssi'], packet['rssi'],
         datetime.fromisoformat(packet['received_at']).timestamp()))


def record_repeater_observer(db, packet):
    token = repeater_token(packet)
    if token is None:
        return
    db.execute('''INSERT INTO repeater_observer_signals
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(token,origin_id) DO UPDATE SET
        origin=CASE WHEN excluded.last_seen >= last_seen THEN excluded.origin ELSE origin END,
        rssi=CASE WHEN excluded.last_seen >= last_seen THEN excluded.rssi ELSE rssi END,
        min_rssi=CASE WHEN min_rssi IS NULL THEN excluded.min_rssi
                     WHEN excluded.min_rssi IS NULL THEN min_rssi ELSE MIN(min_rssi,excluded.min_rssi) END,
        max_rssi=CASE WHEN max_rssi IS NULL THEN excluded.max_rssi
                     WHEN excluded.max_rssi IS NULL THEN max_rssi ELSE MAX(max_rssi,excluded.max_rssi) END,
        last_seen=MAX(last_seen,excluded.last_seen)''',
        (token, packet.get('origin_id') or '', packet.get('origin'),
         packet.get('rssi'), packet.get('rssi'), packet.get('rssi'),
         datetime.fromisoformat(packet['received_at']).timestamp()))


def attach_observer_signals(items, rows):
    by_token = {token: item for item in items for token in item['tokens']}
    signals = {item['id']: {} for item in items}
    for row in rows:
        item = by_token.get(row['token'])
        if item is None:
            continue
        signal = dict(row)
        del signal['token']
        signal['origin_id'] = observer_display_id(signal['origin_id']) or None
        observer = signal['origin_id']
        previous = signals[item['id']].get(observer)
        if previous is None:
            signals[item['id']][observer] = signal
            continue
        for field, aggregate in (('min_rssi', min), ('max_rssi', max)):
            values = [v for v in (previous[field], signal[field]) if v is not None]
            previous[field] = aggregate(values) if values else None
        if signal['last_seen'] >= previous['last_seen']:
            for field in ('rssi', 'origin', 'last_seen'):
                previous[field] = signal[field]
    for item in items:
        item['observers'] = sorted(signals[item['id']].values(),
                                   key=lambda s: ((s['origin'] or '').casefold(), s['origin_id'] or ''))


def repeater_summary(rows, names, label, policy=None):
    rows = list(rows)
    # Use the longest known identifiers, including observed hops without ADVERTs.
    # Keep raw counters separate in SQLite so later collisions can be split again.
    candidates = sorted(set(names) | {row['token'] for row in rows})
    # A candidate is extended by another key exactly when its next neighbor
    # starts with it. Retain only identities with no such extension.
    identities = [candidate for index, candidate in enumerate(candidates)
                  if index + 1 == len(candidates) or not candidates[index + 1].startswith(candidate)]
    result = {}
    for row in rows:
        item = dict(row)
        token = item.pop('token')
        match = unique_prefix(identities, token)
        identity = token if match is None else match
        if policy and (policy.has_ignored_prefix(token) or policy.is_ignored(identity)):
            continue
        item.update(id=identity, name=names.get(identity) or label(identity), tokens=[token])
        previous = result.get(identity)
        if previous:
            previous['count'] += item['count']
            previous['tokens'].append(token)
            for field, aggregate in (('min_rssi', min), ('max_rssi', max)):
                values = [v for v in (previous[field], item[field]) if v is not None]
                previous[field] = aggregate(values) if values else None
            if item['last_seen'] >= previous['last_seen']:
                previous.update(last_seen=item['last_seen'], rssi=item['rssi'])
        else:
            result[identity] = item
    return sorted(result.values(), key=lambda item: (item['name'].casefold(), item['id']))
