"""Bounded read-only inspection of archived receptions for administrators."""
import json
import re

from onair_repeater_policy import RepeaterPolicy

PAGE_SIZE = 50
MAX_OBSERVER_IDS = 20
MAX_ROW_ID = 2**63 - 1


def packet_diagnostics(db, mode, query, before):
    query = query.strip()
    if mode == 'id' and re.fullmatch(r'[0-9]{1,19}', query) and 1 <= int(query) <= MAX_ROW_ID:
        rows = db.execute('SELECT id,packet_json FROM packets WHERE id=?', (int(query),)).fetchall()
    elif mode == 'hash' and 1 <= len(query) <= 128:
        rows = db.execute('''SELECT id,packet_json FROM packets WHERE observer_hash=? AND id<?
                          ORDER BY id DESC LIMIT ?''', (query.upper(), before, PAGE_SIZE + 1)).fetchall()
    elif mode == 'observer' and re.fullmatch(r'[0-9a-fA-F]{6,64}', query):
        identities = db.execute('''SELECT origin_id FROM observers WHERE lower(trim(origin_id)) LIKE ?
                                 LIMIT ?''', (query.lower() + '%', MAX_OBSERVER_IDS + 1)).fetchall()
        if len(identities) > MAX_OBSERVER_IDS:
            raise ValueError('Zu viele Observer-IDs. Bitte ein längeres Präfix eingeben.')
        # Bound each index lookup even when a short prefix matches several active stations.
        rows = []
        for (identity,) in identities:
            rows.extend(db.execute('''SELECT id,packet_json FROM packets WHERE origin_id=? AND id<?
                                   ORDER BY id DESC LIMIT ?''', (identity, before, PAGE_SIZE + 1)))
        rows.sort(reverse=True)
    else:
        raise ValueError('Bitte eine gültige Archiv-ID, einen Pakethash oder ein Observer-Präfix eingeben.')

    policy = RepeaterPolicy(db) if rows else None
    items = []
    for ident, raw in rows[:PAGE_SIZE]:
        packet = json.loads(raw)
        decoded = packet['decoded']
        block = policy.packet_block(packet)
        projected = policy.public_packet(packet) if block is None else None
        result = {'state': 'visible'}
        if block:
            result = dict(state='blocked', rule=block[0], token=block[1])
        elif projected['raw_hex'] is None and packet['raw_hex'] is not None:
            result = dict(state='redacted', rule='position_override')
        elif projected['decoded'].get('ambiguous_peer_addresses'):
            result = dict(state='visible', rule='ambiguous_peer_addresses',
                          addresses=projected['decoded']['ambiguous_peer_addresses'])
        items.append(dict(
            id=ident, received_at=packet['received_at'], observer_id=packet.get('origin_id'),
            observer=packet.get('origin'), hash=packet.get('observer_hash'),
            kind=decoded['payload_name'], route=decoded['route_name'],
            rssi=packet['rssi'], snr=packet['snr'], hops=decoded.get('hops', []),
            raw_hex=packet['raw_hex'], publication=result,
        ))
    next_before = items[-1]['id'] if len(rows) > PAGE_SIZE else None
    return dict(items=items, next_before=next_before)
