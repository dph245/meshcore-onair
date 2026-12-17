"""Local, subscribe-only dashboard. Run one Uvicorn worker."""
import asyncio
from gzip import compress
from hashlib import sha256
import json
import logging
import sqlite3
from collections import OrderedDict, deque
from datetime import datetime
from dataclasses import replace
from threading import Lock
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from queue import Empty, Full, Queue
import time

from typing import Annotated, Literal

from fastapi import Request, FastAPI, WebSocket, WebSocketDisconnect, Query, HTTPException, Path as PathParam
import onair_mqtt
import onair_channels
from onair_admin import router as admin_router
from onair_admin_auth import AdminAuth, AdminBoundary
from onair_archive import Archive
from onair_mobile_archive import StaleMobileCursor
from onair_replay import ReplayLimitError
from onair_distance import AnalysisLimitError, MAX_PAIR_RECEPTIONS
from onair_positions import PositionUnavailable
from onair_repeater_policy import RepeaterPolicy
import onair_trace_history as trace_history
from onair_neighbors import MAX_LINK_DISTANCE_KM
from onair_routes import route_nodes, plan_routes
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.datastructures import MutableHeaders
from onair_assets import VersionedStaticFiles, index_response, render_page
import onair_rf_neighbor_view as rf_neighbor_view

from onair_mqtt import BROKER_HOST, BROKER_PORT, create_client, noise_sample
from onair_observer_radio import (MAX_CLOCK_LEAD, observer_identity, radio_report,
                                  status_origin_id, status_reported_time)

MAX_RAW_PACKETS = 500
MAX_GROUPS = 500
MAX_RECEPTIONS = 50
MOBILE_SIGNAL = "signal"
MOBILE_SIGNAL_LIFETIME = 35
MOBILE_CATCHUP_WINDOW = 6.5
STATIC = Path(__file__).parent / "static"


def contact_time(reported_at, received_at, retained=False):
    if reported_at is None:
        return None if retained else received_at
    if reported_at <= received_at + MAX_CLOCK_LEAD:
        return min(reported_at, received_at)
    return None


def _encode_websocket_message(message) -> str | Exception:
    try:
        # Match Starlette's send_json text frames.
        return json.dumps(message, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError, RecursionError, OverflowError) as error:
        # Leave encoding failures with the affected senders, without retaining the message.
        return error.with_traceback(None)


class PacketStore:
    def __init__(self):
        self.groups = OrderedDict()
        self.received = 0
        self.raw_packets = deque(maxlen=MAX_RAW_PACKETS)

    def add(self, packet, item=None):
        if item is None:
            item = packet.to_dict()
        self.raw_packets.append(packet.raw_text)
        key = packet.group_id
        group = self.groups.get(key)
        if group is None:
            group = {"id": key, "count": 0, "first_seen": packet.received_at, "receptions": []}
        group["count"] += 1
        group["latest"] = item
        group["receptions"].append(item)
        group["receptions"] = group["receptions"][-MAX_RECEPTIONS:]
        self.groups[key] = group
        self.groups.move_to_end(key)
        removed = None
        if len(self.groups) > MAX_GROUPS:
            removed, _ = self.groups.popitem(last=False)
        self.received += 1
        return group, removed

    def snapshot(self):
        return {"type": "snapshot", "groups": list(self.groups.values()),
                "raw_packets": list(self.raw_packets)}


class Dashboard:
    def __init__(self, archive=None):
        self.archive = archive
        self.status_lock = Lock()
        self.noise_history = {}
        self.latest_noise = {}
        self.observer_activity = {}
        self._activity_snapshot = None
        for sample in archive.noise_history() if archive else []:
            received = status_reported_time({'timestamp': sample['received_at']})
            reported = status_reported_time({'timestamp': sample.get('status_at')})
            # Legacy rows have no retain flag. Only a known source time can
            # restore activity without mistaking a replay for a new contact.
            observed = contact_time(reported, received, retained=True) if received is not None else None
            identity = self._record_noise(sample, observed)
            self._record_contact(identity, sample.get('origin'), observed)
        for radio in archive.observer_radio_status() if archive else []:
            self._record_contact(radio['origin_id'], radio.get('origin'), radio['last_confirmed_at'])
        self.store = PacketStore()
        self.incoming = Queue(maxsize=2048)
        self.listeners = {}  # Queue -> legacy (False), packet delta (True) or MOBILE_SIGNAL
        self.sequence = 0
        self.signal_sequence = 0
        self._recent_channels = {}  # Channel -> (internal packet number, wire marker, monotonic expiry)
        self._signal_catchup_until = 0
        self._websocket_snapshot = None
        self._policy_lock = asyncio.Lock()
        self.public_policy = RepeaterPolicy()
        self._policy_key = self.public_policy.current_key(time.time())
        self.public_revision = 0
        self.public_policy_revision = None
        self.dropped = 0
        self.connected = False
        self.noise_floor = None

    def accept_status(self, data):
        sample = noise_sample(data)
        received = data.get('_mqtt_received_at')
        if received is None:
            received = time.time()
        observed = contact_time(status_reported_time(data), received, data.get('_mqtt_retained'))
        identity = status_origin_id(data)
        with self.status_lock:
            if sample is not None:
                self._record_noise(sample, observed)
                self.noise_floor = sample['noise_floor'] if len(self.noise_history) == 1 else None
            if data.get('status') != 'offline' and (
                    identity is not None or sample is not None and not sample.get('origin_id')):
                self._record_contact(identity or '', data.get('origin'), observed)
        if self.archive is not None:
            self.archive.accept_observer_status(sample, radio_report(data))

    def _record_noise(self, sample, observed):
        origin_id = sample.get('origin_id')
        self.noise_history.setdefault(origin_id, deque(maxlen=500)).append(sample)
        identity = observer_identity(origin_id) or ''
        previous = self.latest_noise.get(identity)
        if previous is None or previous[0] is None or (observed is not None and observed >= previous[0]):
            self.latest_noise[identity] = (observed, sample)
        return identity

    def _record_contact(self, identity, origin, observed):
        if observed is None:
            return
        # Second resolution matches the age check and coalesces busy RX streams.
        observed = int(observed)
        previous = self.observer_activity.get(identity)
        if previous is not None and observed <= previous['last_contact']:
            return
        if isinstance(origin, str) and origin.strip():
            origin = origin.encode('utf-8', errors='replace').decode('utf-8')
        else:
            origin = previous['origin'] if previous else None
        self.observer_activity[identity] = dict(origin=origin, last_contact=observed)
        self._activity_snapshot = None

    def accept_reception_contact(self, packet, data):
        identity = observer_identity(packet.origin_id)
        if identity is not None:
            received = datetime.fromisoformat(packet.received_at).timestamp()
            observed = contact_time(status_reported_time(data), received)
            with self.status_lock:
                self._record_contact(identity, packet.origin, observed)

    def accept_packet(self, packet):
        # Called from the MQTT thread; no event-loop or browser work here.
        try:
            self.incoming.put_nowait(packet)
        except Full:
            self.dropped += 1

    def status(self):
        with self.status_lock:
            history = [sample for series in self.noise_history.values() for sample in series]
            observers = [sample for _, sample in self.latest_noise.values()]
            if self._activity_snapshot is None:
                self._activity_snapshot = self.observer_activity.copy()
            activity = self._activity_snapshot
        radio = self.archive.observer_radio_status() if self.archive else ()
        noise_floor = self.noise_floor
        if self.public_policy is None:
            history, observers, radio, activity = [], [], (), {}
            noise_floor = None
        elif self.public_policy.has_ignored:
            allowed = lambda sample: not self.public_policy.is_ignored(sample.get('origin_id'))
            history = list(filter(allowed, history))
            observers = list(filter(allowed, observers))
            radio = tuple(filter(allowed, radio))
            activity = {key: entry for key, entry in activity.items() if not self.public_policy.is_ignored(key)}
            if not observers:
                noise_floor = None
        return {"connected": self.connected, "received": self.store.received,
                "archive": self.archive_status() if hasattr(self, 'archive_status') else None,
                "noise_floor": noise_floor,
                "noise_history": history,
                "noise_observers": observers,
                "radio_observers": radio,
                "trace_revision": getattr(self.archive, 'trace_revision', 0),
                "public_view_revision": self.public_revision,
                "public_policy_revision": self.public_policy_revision,
                "observer_activity": activity,
                "dropped": self.dropped, "max_groups": MAX_GROUPS,
                "max_receptions": MAX_RECEPTIONS}

    async def refresh_policy(self):
        read = getattr(self.archive, 'repeater_policy', None)
        if read is None:
            return
        async with self._policy_lock:
            try:
                policy = await asyncio.to_thread(read)
            except sqlite3.Error:
                policy = None
            stamp = time.time()
            key = policy.current_key(stamp) if policy is not None else None
            if key == self._policy_key:
                return
            previous = self.public_policy
            revision = ':'.join(map(str, (*policy.revision, key[1]))) if policy and policy.revision else None
            if revision and policy.projects_hop_labels:
                revision += ':' + sha256(repr(policy.historical_key).encode()).hexdigest()
            if policy is None:
                revision = 'unavailable'
            self.public_policy, self._policy_key = policy, key
            self.public_policy_revision = revision
            if (previous is not None and previous.revision is None and policy and policy.revision
                    and previous.signature == policy.signature):
                self._websocket_snapshot = None
                return
            self.public_revision += 1
            self.store = PacketStore()
            self.sequence += 1
            self.signal_sequence += 1
            self._recent_channels.clear()
            self._websocket_snapshot = None
            if self.listeners:
                snapshots = {}
                for queue, profile in self.listeners.items():
                    signal = profile == MOBILE_SIGNAL
                    if signal not in snapshots:
                        snapshots[signal] = (self.signal_snapshot() if signal
                                             else self.snapshot_payload(self.status()))
                    while not queue.empty():
                        queue.get_nowait()
                    queue.put_nowait(snapshots[signal])

    def _signal_status(self, archive):
        return {"connected": self.connected, "archive_error": bool(isinstance(archive, dict) and archive.get("error")),
                "public_view_revision": self.public_revision,
                "public_policy_revision": self.public_policy_revision}

    def signal_snapshot(self):
        archive = self.archive_status() if hasattr(self, 'archive_status') else None
        now = time.monotonic()
        self._signal_catchup_until = now + MOBILE_CATCHUP_WINDOW
        return _encode_websocket_message({
            "type": "snapshot", "seq": self.signal_sequence, "status": self._signal_status(archive),
            "channels": {name: marker for name, (_, marker, until) in self._recent_channels.items()
                         if until > now},
        })

    def _broadcast_signal(self, receptions, status, previous_status):
        now = time.monotonic()
        self._recent_channels = {name: entry for name, entry in self._recent_channels.items()
                                 if entry[2] > now}
        channels = {}
        # The pump supplies only the public projection. Keep one watermark per channel.
        for packet in receptions:
            decoded = packet["decoded"]
            name = decoded.get("group_channel")
            if (packet["direction"] != "rx" or not isinstance(name, str)
                    or not isinstance(decoded.get("group_text"), str)):
                continue
            stamp = datetime.fromisoformat(packet["received_at"]).timestamp()
            number = packet["number"]
            previous = self._recent_channels.get(name)
            reversed_clock = False
            if previous is not None:
                previous_number, (_, previous_stamp, previous_reversed), _ = previous
                if number <= previous_number and stamp <= previous_stamp:
                    continue
                reversed_clock = stamp < previous_stamp or (name in channels and previous_reversed)
            marker = [self.signal_sequence + 1, stamp, reversed_clock]
            channels[name] = marker
            self._recent_channels[name] = (number, marker, now + MOBILE_SIGNAL_LIFETIME)

        archive = status["archive"]
        previous_archive = previous_status["archive"] if previous_status else None
        archive = archive if isinstance(archive, dict) else {}
        previous_archive = previous_archive if isinstance(previous_archive, dict) else {}
        resync = previous_status is not None and status["dropped"] != previous_status["dropped"]
        if resync:
            self._signal_catchup_until = now + MOBILE_CATCHUP_WINDOW
        # Writer progress is a wake-up for pending public receptions or catch-up.
        # The archive's global packet count stays server-side.
        committed = (bool(self._recent_channels or now < self._signal_catchup_until)
                     and archive.get("saved", 0) != previous_archive.get("saved", 0))
        compact = self._signal_status(archive)
        status_changed = (previous_status is None or any(
            compact[key] != previous_status[key] for key in compact if key != "archive_error"
        ) or compact["archive_error"] != bool(previous_archive.get("error")))
        if not (channels or committed or resync or status_changed):
            return None
        self.signal_sequence += 1
        return {"type": "delta", "seq": self.signal_sequence, "status": compact,
                "channels": channels, "committed": committed, "resync": resync}

    def snapshot_payload(self, status):
        # Status includes the store's monotonically increasing reception count.
        if self._websocket_snapshot is None or self._websocket_snapshot[0] != status:
            payload = _encode_websocket_message({
                **self.store.snapshot(), "seq": self.sequence, "status": status,
            })
            self._websocket_snapshot = (status, payload)
        return self._websocket_snapshot[1]

    def remove_listener(self, queue):
        self.listeners.pop(queue, None)
        if not self.listeners:
            self._websocket_snapshot = None

    def _broadcast(self, receptions, changed, evictions, status, raw_packets, previous_status):
        # The pump publishes the entire batch without yielding. A snapshot at seq N
        # includes this batch, so the first update following it must be N + 1.
        self.sequence += 1
        self._websocket_snapshot = None
        signal = self._broadcast_signal(receptions, status, previous_status)
        if not self.listeners:
            return
        updates = {}
        update_status = status.copy()
        if previous_status is not None:
            if status.get('trace_revision') == previous_status.get('trace_revision'):
                update_status.pop('trace_revision', None)
            if status["radio_observers"] == previous_status["radio_observers"]:
                update_status.pop("radio_observers")
            previous_activity = previous_status["observer_activity"]
            activity = status["observer_activity"]
            changed_activity = ({key: entry for key, entry in activity.items()
                                 if entry is not previous_activity.get(key)}
                                if activity is not previous_activity else {})
            if changed_activity:
                update_status["observer_activity"] = changed_activity
            else:
                update_status.pop("observer_activity")
        for queue, delta in self.listeners.items():
            if delta == MOBILE_SIGNAL:
                if signal is None:
                    continue
                if queue.full():
                    while not queue.empty():
                        queue.get_nowait()
                    if "signal_snapshot" not in updates:
                        updates["signal_snapshot"] = self.signal_snapshot()
                    queue.put_nowait(updates["signal_snapshot"])
                else:
                    if MOBILE_SIGNAL not in updates:
                        updates[MOBILE_SIGNAL] = _encode_websocket_message(signal)
                    queue.put_nowait(updates[MOBILE_SIGNAL])
                continue
            if queue.full():
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(self.snapshot_payload(status))
            else:
                if delta not in updates:
                    if delta:
                        body = {"type": "delta", "receptions": receptions}
                        if evictions:
                            body["evictions"] = evictions
                    else:
                        body = {"type": "update", "groups": list(changed.values()),
                                "removed": list(evictions.values())}
                    updates[delta] = _encode_websocket_message({
                        **body, "seq": self.sequence, "status": update_status,
                        "raw_packets": raw_packets,
                    })
                queue.put_nowait(updates[delta])

    async def pump(self):
        previous_status = None
        while True:
            await self.refresh_policy()
            receptions, changed, evictions, raw_packets = [], {}, {}, []
            for _ in range(200):
                try:
                    packet = self.incoming.get_nowait()
                except Empty:
                    break
                if self.public_policy is None:
                    continue
                item = None
                if self.public_policy.signature:
                    item = self.public_policy.public_packet(packet.to_dict())
                    if item is None:
                        continue
                    if self.public_policy.has_ignored:
                        group = self.store.groups.get(packet.group_id)
                        packet = replace(packet, repeat_count=group['count'] + 1 if group else 1,
                                         first_number=group['receptions'][0]['first_number'] if group else packet.number)
                        item.update(repeat_count=packet.repeat_count, first_number=packet.first_number)
                    packet = replace(packet, raw_hex=item['raw_hex'], decoded=item['decoded'],
                                     path=item['path'], last_hop=item['last_hop'])
                group, evicted = self.store.add(packet, item)
                receptions.append(group["latest"])
                raw_packets.append(self.store.raw_packets[-1])
                changed[group["id"]] = group
                if evicted is not None:
                    # Apply eviction at this reception, even if the same ID returns
                    # later in the batch and starts a new group.
                    evictions[len(receptions) - 1] = evicted
                    changed.pop(evicted, None)
            status = self.status()
            if receptions or status != previous_status:
                self._broadcast(receptions, changed, evictions, status, raw_packets, previous_status)
                previous_status = status
            await asyncio.sleep(0.25)


@asynccontextmanager
async def lifespan(app):
    try:
        app.state.admin_auth = AdminAuth.from_env()
    except (OSError, ValueError, sqlite3.Error):
        logging.error('OnAir-Administration deaktiviert. HTTPS-Origin, Zugangsregeln und Anmeldedaten prüfen.')
        app.state.admin_auth = None
    archive = Archive()
    app.state.archive = archive
    onair_mqtt.learned_alias = archive.resolve
    dashboard = Dashboard(archive)
    dashboard.archive_status = lambda: {"saved": archive.saved, "error": archive.error,
                                       "dropped": archive.dropped}
    app.state.dashboard = dashboard
    def accept_packet(packet):
        archive.accept(packet)
        dashboard.accept_packet(packet)
    client = None
    pump = None
    try:
        client = create_client(accept_packet, status_sink=dashboard.accept_status,
                               rf_neighbor_sink=archive.accept_rf_neighbors,
                               reception_contact_sink=dashboard.accept_reception_contact)
        original_connect, original_disconnect = client.on_connect, client.on_disconnect

        def connected(*args):
            dashboard.connected = args[3] == 0
            original_connect(*args)

        def disconnected(*args):
            dashboard.connected = False
            dashboard.noise_floor = None
            original_disconnect(*args)

        client.on_connect, client.on_disconnect = connected, disconnected
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.connect_async(BROKER_HOST, BROKER_PORT, keepalive=60)
        client.loop_start()
        pump = asyncio.create_task(dashboard.pump())
        yield
    finally:
        auth = app.state.admin_auth
        app.state.admin_auth = None
        if auth:
            await asyncio.to_thread(auth.backups.close)
        try:
            if client is not None:
                client.disconnect()
                await asyncio.to_thread(client.loop_stop)
        finally:
            if pump is not None:
                pump.cancel()
                with suppress(asyncio.CancelledError):
                    await pump
            try:
                await asyncio.to_thread(archive.close)
            finally:
                onair_mqtt.learned_alias = None


class PublicApiCache:
    """Unversioned API results must be fetched again after a visibility change."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not scope['path'].startswith('/api/'):
            await self.app(scope, receive, send)
            return

        async def uncached(message):
            if message['type'] == 'http.response.start':
                MutableHeaders(scope=message).setdefault('Cache-Control', 'no-store')
            await send(message)

        await self.app(scope, receive, uncached)


app = FastAPI(title="MeshCore OnAir", lifespan=lifespan)
app.add_middleware(PublicApiCache)
app.add_middleware(AdminBoundary)
app.include_router(admin_router)
app.mount("/static", VersionedStaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return index_response(STATIC)


# Serve only known desktop links. Unknown URLs must still return 404.
DESKTOP_TABS = (
    "live", "raw", "dashboard", "observer-status", "observers", "repeaters", "channels",
    "archive", "nodes", "map", "neighbors", "rf-neighbors", "prefix-explorer",
    "dx", "routes", "discovery", "trace", "noise", "meshlive",
)
for slug in DESKTOP_TABS:
    app.add_api_route(f"/{slug}", index, methods=["GET"], include_in_schema=False)


@app.get("/channels/{channel:path}", include_in_schema=False)
def channel_index(channel: str):
    if channel and channel not in onair_channels.CHANNELS:
        raise HTTPException(404, 'Unbekannter Kanal.')
    return index_response(STATIC)


@app.get("/mobile/worker.js", include_in_schema=False)
def mobile_worker():
    return Response((STATIC / 'mobile' / 'worker.js').read_bytes(), media_type='text/javascript',
                    headers={'Cache-Control': 'no-cache', 'Service-Worker-Allowed': '/mobile'})


@app.get("/mobile/manifest.webmanifest", include_in_schema=False)
def mobile_manifest():
    return Response((STATIC / 'mobile' / 'manifest.webmanifest').read_bytes(),
                    media_type='application/manifest+json', headers={'Cache-Control': 'no-cache'})


@app.get("/mobile/repeaters", include_in_schema=False)
@app.get("/mobile/observers", include_in_schema=False)
@app.get("/mobile/network", include_in_schema=False)
@app.get("/mobile/archive", include_in_schema=False)
@app.get("/mobile/meshlive", include_in_schema=False)
@app.get("/mobile/map", include_in_schema=False)
@app.get("/mobile/live", include_in_schema=False)
@app.get("/mobile/channels", include_in_schema=False)
@app.get("/mobile/more", include_in_schema=False)
@app.get("/mobile/settings", include_in_schema=False)
@app.get("/mobile", response_class=HTMLResponse)
def mobile():
    return HTMLResponse(render_page(STATIC / 'mobile' / 'index.html', STATIC),
                        headers={'Cache-Control': 'no-cache'})


@app.get("/api/archive/observers")
def archive_observers():
    return JSONResponse(app.state.archive.archive_observers(), headers={'Cache-Control': 'no-store'})


@app.get("/api/archive/receptions/{ident}/map")
def archive_reception_map(ident: int = PathParam(ge=1, le=2**63 - 1)):
    result = app.state.archive.reception_map(ident)
    if result is None:
        raise HTTPException(404, 'Keine öffentliche Empfangskarte verfügbar.')
    return JSONResponse(result, headers={'Cache-Control': 'no-store'})


@app.get("/api/archive")
def search_archive(q: str = Query('', max_length=200), kind: str = '', channel: str = '',
                   observer_hash: str = '', since: float | None = None, until: float | None = None,
                   before: int | None = Query(None, ge=1), limit: int = Query(50, ge=1, le=100),
                   origin_id: str = '', timeline: bool = False):
    if timeline and (any(t is not None and not 0 <= t <= 253402300799 for t in (since, until))
                     or (since is not None and until is not None and since > until)):
        raise HTTPException(422, 'Ungültiger Zeitraum.')
    try:
        return app.state.archive.search(q, kind, channel, observer_hash, since, until, before, limit,
                                        origin_id=origin_id, timeline=timeline)
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, 'Archiv momentan nicht verfügbar. Bitte Suche eingrenzen.') from exc


@app.get('/api/archive/messages')
def search_mobile_messages(channel: str = Query(min_length=1),
                           cursor: str | None = Query(None, max_length=4096),
                           live: bool = False):
    if channel not in onair_channels.CHANNELS:
        raise HTTPException(404, 'Unbekannter Kanal.')
    try:
        if live:
            if not cursor:
                raise StaleMobileCursor
            return app.state.archive.mobile_live_messages(channel, cursor)
        return app.state.archive.mobile_messages(channel, cursor)
    except StaleMobileCursor as exc:
        raise HTTPException(409, 'Archivansicht bitte neu laden.') from exc
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, 'Archiv momentan nicht verfügbar.') from exc


@app.get('/api/archive/messages/{ident}/receptions')
def search_mobile_receptions(ident: int = PathParam(ge=1), channel: str = Query(min_length=1),
                             cursor: str = Query(min_length=1, max_length=4096),
                             live: bool = False, renew: bool = False):
    if channel not in onair_channels.CHANNELS:
        raise HTTPException(404, 'Unbekannter Kanal.')
    try:
        return app.state.archive.mobile_receptions(channel, ident, cursor, live, renew)
    except StaleMobileCursor as exc:
        raise HTTPException(409, 'Archivansicht bitte neu laden.') from exc
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, 'Archiv momentan nicht verfügbar.') from exc


@app.get('/api/archive/messages/{ident}/propagation')
def mobile_propagation(ident: int = PathParam(ge=1), channel: str = Query(min_length=1),
                       cursor: str = Query(min_length=1, max_length=4096), renew: bool = False,
                       topology: bool = False, candidates: bool = False):
    if channel not in onair_channels.CHANNELS:
        raise HTTPException(404, 'Unbekannter Kanal.')
    try:
        return app.state.archive.mobile_propagation(channel, ident, cursor, renew, topology=topology,
                                                    candidates=candidates)
    except StaleMobileCursor as exc:
        raise HTTPException(409, 'Archivansicht bitte neu laden.') from exc
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, 'Archiv momentan nicht verfügbar.') from exc


@app.get('/api/mobile/activity')
def mobile_channel_activity(channel: list[str] | None = Query(None, max_length=64)):
    names = tuple(dict.fromkeys(channel)) if channel else tuple(onair_channels.CHANNELS)
    if any(name not in onair_channels.CHANNELS for name in names):
        raise HTTPException(404, 'Unbekannter Kanal.')
    try:
        return app.state.archive.mobile_activity(names)
    except sqlite3.OperationalError as exc:
        raise HTTPException(503, 'Archiv momentan nicht verfügbar.') from exc


@app.get('/api/archive/stats')
def archive_stats():
    return JSONResponse(app.state.archive.archive_stats(), headers={'Cache-Control': 'no-store'})


@app.get("/api/channels")
def list_channels():
    return {'channels': list(onair_channels.CHANNELS)}


@app.get('/api/discovery')
def discovery(hours: int = Query(24, ge=1, le=168),
              limit: int = Query(100, ge=1, le=100)):
    return app.state.archive.discovery(hours, limit)


def rf_neighbor_query(query, *args):
    try:
        result = query(app.state.archive.path, *args)
    except sqlite3.Error:
        raise HTTPException(503, 'RF-Nachbarschaftsarchiv momentan nicht lesbar') from None
    if result is None:
        raise HTTPException(404, 'RF-Nachbarschaftsreport nicht gefunden')
    return result


@app.get('/api/rf-neighbors/observers')
def rf_neighbor_observers(limit: int = Query(500, ge=1, le=500)):
    return rf_neighbor_query(rf_neighbor_view.observers, limit)


@app.get('/api/rf-neighbors/reports')
def rf_neighbor_reports(observer: str = Query(..., pattern=r'^[0-9A-Fa-f]{64}$'),
                        before: int | None = Query(None, ge=1),
                        limit: int = Query(20, ge=1, le=100)):
    return rf_neighbor_query(rf_neighbor_view.history, observer, before, limit)


@app.get('/api/rf-neighbors/reports/{message_id}')
def rf_neighbor_report(message_id: int, observer: str = Query(..., pattern=r'^[0-9A-Fa-f]{64}$')):
    return rf_neighbor_query(rf_neighbor_view.detail, observer, message_id)


@app.get("/api/observer-comparison")
def compare_observers():
    return app.state.archive.observer_comparison()


@app.get('/api/traces')
def traces(hours: int = Query(24, ge=1, le=168),
           limit: int = Query(100, ge=1, le=100)):
    return app.state.archive.traces(hours, limit)


@app.get('/api/map-traces')
def map_traces(start: float = Query(..., ge=0, le=4102444800),
               end: float = Query(..., ge=0, le=4102444800),
               before: int = Query(9223372036854775807, ge=1, le=9223372036854775807),
               first: str = Query('', pattern=r'^(?:[0-9a-f]{2}|[0-9a-f]{4}|[0-9a-f]{8}|[0-9a-f]{16})?$'),
               last: str = Query('', pattern=r'^(?:[0-9a-f]{2}|[0-9a-f]{4}|[0-9a-f]{8}|[0-9a-f]{16})?$'),
               hops: int | None = Query(None, ge=0, le=255),
               grouped: bool = False):
    if end <= start or end - start > 31 * 86400:
        raise HTTPException(422, 'Zeitraum muss positiv sein und darf höchstens 31 Tage umfassen.')
    return app.state.archive.trace_map(start, end, before, first, last, hops, grouped=grouped)


@app.get('/api/map-traces/{identity}')
def map_trace_detail(identity: int):
    if not 1 <= identity <= 9223372036854775807:
        raise HTTPException(422, 'Ungültige Empfangs-ID.')
    try:
        item = app.state.archive.trace_map_detail(identity)
    except (sqlite3.OperationalError, PositionUnavailable) as exc:
        raise HTTPException(503, 'Historische Positionen momentan nicht verfügbar. Bitte erneut versuchen.') from exc
    if item is None:
        raise HTTPException(404, 'Keine auswertbare TRACE-Beobachtung.')
    return JSONResponse(item, headers={'Cache-Control': 'no-store'})


def trace_response(query, *args, encoding=None):
    try:
        result = app.state.archive.trace_history(query, *args)
    except (sqlite3.OperationalError, PositionUnavailable) as exc:
        raise HTTPException(503, 'TRACE-Historie momentan nicht verfügbar.') from exc
    if result is None:
        raise HTTPException(404, 'TRACE-Messung nicht gefunden.')
    headers = {'Cache-Control': 'no-store'}
    if encoding is not None:
        headers['Vary'] = 'Accept-Encoding'
    response = JSONResponse(result, headers=headers)
    if encoding is not None and len(response.body) >= 1024 and accepts_gzip(encoding):
        headers['Content-Encoding'] = 'gzip'
        return Response(compress(response.body, compresslevel=3, mtime=0),
                        media_type=response.media_type, headers=headers)
    return response


def accepts_gzip(header):
    for item in header.lower().split(','):
        coding, *parameters = item.split(';')
        if coding.strip() != 'gzip':
            continue
        for parameter in parameters:
            key, _, value = parameter.partition('=')
            if key.strip() == 'q':
                try:
                    return 0 < float(value) <= 1
                except ValueError:
                    return False
        return True
    return False


@app.get('/api/trace-links')
def trace_links(request: Request, start: float = Query(0, ge=0, le=4102444800),
                end: float = Query(4102444800, ge=0, le=4102444800),
                sf: str = Query('all', pattern=r'^(all|unknown|[5-9]|1[0-2])$'),
                a: str | None = Query(None, pattern=r'^[0-9a-f]{64}$'),
                b: str | None = Query(None, pattern=r'^[0-9a-f]{64}$'),
                offset: int = Query(0, ge=0, le=10000000), compact: bool = False):
    if end <= start or (a is None) != (b is None) or a is not None and a >= b:
        raise HTTPException(422, 'Zeitraum und sortiertes Repeater-Paar prüfen.')
    return trace_response(trace_history.links, start, end, sf, (a, b) if a else None, offset, compact,
                          encoding=request.headers.get('Accept-Encoding', ''))


@app.get('/api/trace-measurements/{identity}')
def trace_measurement(identity: int):
    if not 1 <= identity <= 9223372036854775807:
        raise HTTPException(422, 'Ungültige Messungs-ID.')
    return trace_response(trace_history.measurement, identity)


@app.get('/api/repeaters/{key}/rf-neighbors')
def repeater_rf_neighbors(key: Annotated[str, PathParam(pattern=r'^[0-9a-fA-F]{64}$')]):
    return rf_neighbor_query(rf_neighbor_view.mentions, key)


@app.get('/api/repeaters/{key}/trace')
def repeater_trace(key: Annotated[str, PathParam(pattern=r'^[0-9a-fA-F]{64}$')]):
    end = time.time()
    return trace_response(trace_history.repeater_links, key.lower(), end - 7 * 86400, end)


@app.get("/api/repeaters")
def list_repeaters(include_archived: bool = False):
    return app.state.archive.repeaters(include_archived=include_archived)


@app.get("/api/repeater-history")
def repeater_history(identity: str = Query(..., pattern='^(?:[0-9a-fA-F]{2}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{64})$'),
                     hours: int = Query(24, ge=0, le=8760), compact: bool = False,
                     start: Annotated[float | None, Query(ge=0, le=4102444800)] = None,
                     end: Annotated[float | None, Query(ge=0, le=4102444800)] = None):
    if (start is not None or end is not None) and (start is None or end is None or end <= start):
        raise HTTPException(422, 'Von und Bis angeben. Bis muss nach Von liegen.')
    now = time.time()
    result = app.state.archive.repeater_history(identity.lower(), hours, now=now, start=start, end=end)
    if not compact:
        return result
    observers = {}
    points = []
    items = result.pop('items')
    for item in items:
        observer = (item['origin_id'], item['origin'])
        points.append((item['received'], item['rssi'], observers.setdefault(observer, len(observers))))
    # The oldest reading survives sampling and is the first one to expire.
    valid_for = None
    if items and hours and start is None:
        valid_for = max(0, items[0]['received'] + hours * 3600 - now)
    return JSONResponse(dict(result, points=points, observers=list(observers), valid_for=valid_for),
                        headers={'Cache-Control': 'no-store'})


@app.get('/api/prefix-explorer')
def prefix_explorer(days: int = 30,
                    prefix: str = Query('', max_length=6),
                    reference: str = Query('', max_length=64),
                    reference_q: str = Query('', max_length=128),
                    radius: int = 0,
                    sort: Literal['prefix', 'count', 'distance'] = 'prefix',
                    offset: int = Query(0, ge=0, le=10000000)):
    try:
        return JSONResponse(app.state.archive.prefix_explorer.query(
            days, prefix, reference, radius, sort, offset, reference_q=reference_q), headers={'Cache-Control': 'no-store'})
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get("/api/nodes")
def search_nodes(q: str = Query('', max_length=200),
                 after: str | None = Query(None, min_length=64, max_length=64, pattern='^[0-9a-fA-F]{64}$'),
                 limit: int = Query(50, ge=1, le=100)):
    return app.state.archive.search_nodes(q.strip(), after.lower() if after else None, limit)


@app.get("/api/map-nodes")
def map_nodes(mesh_live: bool = False):
    if mesh_live:
        return app.state.archive.mesh_live_nodes()
    return app.state.archive.map_nodes()


@app.get('/api/meshlive/replay')
def mesh_live_replay():
    try:
        return Response(content=app.state.archive.mesh_live_replay(), media_type='application/json',
                        headers={'Cache-Control': 'no-store'})
    except ReplayLimitError as error:
        raise HTTPException(status_code=413, detail=str(error)) from error
    except (sqlite3.Error, ValueError, KeyError, TypeError) as error:
        raise HTTPException(status_code=503, detail='Replay-Archiv momentan nicht lesbar. Bitte erneut versuchen.') from error


@app.get("/api/repeater-neighbors")
def repeater_neighbors():
    return Response(content=app.state.archive.neighbors_json(), media_type='application/json')


def conditional_neighbors(request, mode, **options):
    body, etag = app.state.archive.neighbor_response(mode, **options)
    headers = {'ETag': etag, 'Cache-Control': 'private, no-cache'}
    matches = [tag.strip().removeprefix('W/') for tag in request.headers.get('if-none-match', '').split(',')]
    if etag in matches or '*' in matches:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type='application/json', headers=headers)


@app.get('/api/repeater-neighbors/map')
def repeater_neighbors_map(request: Request):
    return conditional_neighbors(request, 'map')


@app.get('/api/repeater-neighbors/analysis')
def repeater_distance_analysis(
        start: float = Query(..., ge=0, le=4102444800),
        end: float = Query(..., ge=0, le=4102444800),
        minimum: float = Query(200, ge=0, le=MAX_LINK_DISTANCE_KM),
        source: str = Query('', pattern=r'^(?:[0-9a-f]{64})?$'),
        target: str = Query('', pattern=r'^(?:[0-9a-f]{64})?$'),
        offset: int = Query(0, ge=0, le=MAX_PAIR_RECEPTIONS)):
    if bool(source) != bool(target) or (source and source == target):
        raise HTTPException(422, 'Zwei unterschiedliche vollständige Repeater-IDs angeben.')
    if not source and minimum < 100:
        raise HTTPException(422, 'Für die Gesamtübersicht mindestens 100 km wählen.')
    try:
        return app.state.archive.distance_analysis(start, end, minimum, source, target, offset)
    except AnalysisLimitError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get('/api/repeater-neighbors/table')
def repeater_neighbors_table(request: Request, q: str = Query('', max_length=200),
                             one_way: bool = False,
                             sort: Literal['source', 'target', 'forward_count', 'reverse_count',
                                           'direction', 'count', 'last_seen', 'distance_km'] = 'count',
                             descending: bool = True, page: int = Query(0, ge=0),
                             limit: int = Query(100, ge=1, le=100)):
    return conditional_neighbors(request, 'table', q=q, one_way=one_way, sort=sort,
                                 descending=descending, page=page, limit=limit)


@app.get('/api/routes/nodes')
def routing_nodes():
    return route_nodes(app.state.archive.route_snapshot())


@app.get('/api/routes')
def routing_plan(start: str = Query(..., min_length=1, max_length=200),
                 target: str = Query(..., min_length=1, max_length=200),
                 observed_only: bool = False, limit: int = Query(5, ge=1, le=5),
                 max_hops: int = Query(32, ge=1, le=64)):
    try:
        return plan_routes(app.state.archive.route_snapshot(), start, target,
                           observed_only, limit, max_hops)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.websocket("/ws")
async def websocket(websocket: WebSocket):
    await websocket.accept()
    dashboard = websocket.app.state.dashboard
    await dashboard.refresh_policy()
    queue = asyncio.Queue(maxsize=8)
    stream = websocket.query_params.get("stream")
    profile = MOBILE_SIGNAL if stream == MOBILE_SIGNAL else stream == "delta"
    snapshot = (dashboard.signal_snapshot() if profile == MOBILE_SIGNAL
                else dashboard.snapshot_payload(dashboard.status()))
    queue.put_nowait(snapshot)
    dashboard.listeners[queue] = profile

    async def send():
        while True:
            payload = await queue.get()
            if isinstance(payload, Exception):
                raise type(payload)(*payload.args)
            await asyncio.wait_for(websocket.send_text(payload), timeout=10)
            del payload  # An idle sender should not keep its last frame alive.

    async def monitor_client():
        # Observe disconnects, but never parse or dispatch client data.
        # Text and binary application messages (including empty ones) are forbidden.
        message = await websocket.receive()
        return 1008 if message['type'] == 'websocket.receive' else 1000

    client_task = asyncio.create_task(monitor_client())
    tasks = [asyncio.create_task(send()), client_task]
    close_code = 1000
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if client_task in done:
            close_code = client_task.result()
        for task in done:
            task.result()
    except (WebSocketDisconnect, TimeoutError, OSError):
        pass
    finally:
        dashboard.remove_listener(queue)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with suppress(WebSocketDisconnect, RuntimeError, OSError):
            await websocket.close(code=close_code,
                                  reason='Server-only stream' if close_code == 1008 else '')
