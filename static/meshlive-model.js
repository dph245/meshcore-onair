/* MeshLive consumes the existing server-only stream; it never changes packet groups. */
const MESH_LIVE = Object.freeze({
  TRAVEL_MS: 700, TOTAL_MS: 3000, MAX_ACTIVE: 64,
  DEDUP_WINDOW_MS: 10000, MAX_DEDUP_ENTRIES: 5000,
  MAX_DPR: 2, ACTIVE_DAYS: 28, COLOR: '#087f92',
});
const MESH_REPLAY = Object.freeze({SPEED: 10, WINDOW_MS: 600000, MAX_EVENTS: 5000,
  MAX_PER_FRAME: 200, FRAME_BUDGET_MS: 8});

class MeshLiveModel {
  constructor() {
    this.visibility = new RepeaterMapVisibility();
    this.nodes = new Map();
    this.manualNodes = new Map();
    this.positionOverrides = new Map();
    this.hopTokens = new Set();
    this.prefixes = new Map();
    this.terminals = new Set();
    this.seen = new Map();
    this.active = [];
    this.observed = true;
    this.reconstructed = true;
    this.limited = 0;
    this.unmapped = 0;
  }

  identity(value) {
    const id = typeof value === 'string' ? value.toLowerCase() : '';
    if (!/^(?:[0-9a-f]{2}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{64})$/.test(id)) return;
    if (this.terminals.has(id) || (id.length < 64 && this.prefixes.has(id))) return;
    // A longer identity replaces its unresolved ancestor, not another descendant.
    for (const length of [2, 4, 6]) {
      const ancestor = id.slice(0, length);
      if (length >= id.length || !this.terminals.delete(ancestor)) continue;
      for (const size of [2, 4, 6]) {
        if (size > ancestor.length) break;
        const prefix = ancestor.slice(0, size), bucket = this.prefixes.get(prefix);
        bucket?.delete(ancestor);
        if (!bucket?.size) this.prefixes.delete(prefix);
      }
    }
    this.terminals.add(id);
    for (const length of [2, 4, 6]) {
      if (length > id.length) break;
      const prefix = id.slice(0, length);
      if (!this.prefixes.has(prefix)) this.prefixes.set(prefix, new Set());
      this.prefixes.get(prefix).add(id);
    }
  }

  mergeNode(item) {
    const key = item.public_key?.toLowerCase();
    if (!/^[0-9a-f]{64}$/.test(key || '')) return;
    this.identity(key);
    const old = this.nodes.get(key);
    const node = {...item, public_key: key};
    if (old) {
      if (old.advert_time >= node.advert_time) node.name = old.name;
      if (old.advert_time > node.advert_time) node.node_type = old.node_type;
      node.advert_time = Math.max(old.advert_time, node.advert_time);
      node.first_seen = Math.min(old.first_seen, node.first_seen);
      node.last_seen = Math.max(old.last_seen, node.last_seen);
      if (node.position_source !== 'admin_override' && (old.position_source === 'admin_override' ||
          (old.position_time != null && (node.position_time == null || old.position_time > node.position_time)))) {
        for (const field of ['latitude', 'longitude', 'position_time', 'position_source', 'approximate']) {
          if (field in old) node[field] = old[field];
        }
      }
    }
    this.nodes.set(key, node);
    if (node.node_type === 2) this.visibility.addKeys([key]);
    this.hideCollidingAnimations();
    return key;
  }

  bootstrap(data) {
    this.visibility.addKeys(data.map_repeater_keys);
    this.positionOverrides = new Map((data.position_overrides || []).map(point => [point.public_key, point]));
    // Merge instead of replacing: ADVERTs can arrive while the HTTP request runs.
    for (const node of data.nodes || []) this.mergeNode(node);
    for (const token of data.tokens || []) this.hopTokens.add(token);
    // Manual data is an authoritative snapshot, not observations to merge forever.
    this.manualNodes = new Map((data.manual_nodes || []).map(n => [n.public_key.toLowerCase(), n]));
    this.visibility.addKeys([...this.manualNodes.keys()].filter(key => !this.nodes.has(key) || this.nodes.get(key).node_type === 2));
    this.hideCollidingAnimations();
    this.prefixes.clear(); this.terminals.clear();
    for (const key of this.nodeKeys()) this.identity(key);
    for (const token of this.hopTokens) this.identity(token);
    for (const packet of data.seed_packets || []) this.learn(packet);
  }

  nodeKeys() { return new Set([...this.nodes.keys(), ...this.manualNodes.keys()]); }

  validPosition(node) {
    return node && Number.isFinite(node.latitude) && Number.isFinite(node.longitude) &&
      Math.abs(node.latitude) <= 90 && Math.abs(node.longitude) <= 180 &&
      (node.latitude !== 0 || node.longitude !== 0);
  }

  node(key, wallTime = Date.now()) {
    const observed = this.nodes.get(key), manual = this.manualNodes.get(key);
    const override = this.positionOverrides.get(key);
    if (observed && override && wallTime / 1000 >= override.valid_from) {
      return {...observed, latitude: override.latitude, longitude: override.longitude,
        approximate: override.approximate, position_time: override.valid_from, position_source: 'admin_override'};
    }
    if (!manual || observed?.position_source === 'admin_override') return observed;
    const realPosition = this.validPosition(observed);
    return {...(observed || {public_key: key, node_type: 2, advert_time: null,
      position_time: null, first_seen: null, last_seen: null}),
      name: observed?.name || manual.name,
      name_source: observed?.name ? 'advert' : 'manual',
      latitude: realPosition ? observed.latitude : manual.latitude,
      longitude: realPosition ? observed.longitude : manual.longitude,
      position_source: realPosition ? 'advert' : manual.position_source || 'manual',
      approximate: !realPosition && Boolean(manual.approximate),
      manual_source: manual.source, manual_updated_at: manual.updated_at};
  }

  learn(packet) {
    const d = packet.decoded || {};
    if (packet.direction !== 'rx') return;
    if ([0, 1].includes(d.route_type) && d.payload_type !== 9) {
      for (const token of d.hops || []) { this.hopTokens.add(token); this.identity(token); }
    }
    const advert = d.advert, received = Date.parse(packet.received_at) / 1000;
    if (!advert || d.advert_status || advert.signature_status !== 'Gültig' || !Number.isFinite(received)) return;
    return this.mergeNode({...advert, advert_time: advert.timestamp,
      position_time: advert.latitude != null && advert.longitude != null ? advert.timestamp : null,
      first_seen: received, last_seen: received});
  }

  hideCollidingAnimations() {
    this.active = this.active.filter(event => !this.visibility.hidden(event.source, this.node(event.source)?.node_type) &&
      !this.visibility.hidden(event.target, this.node(event.target)?.node_type));
  }

  changedKeys(keys) {
    for (const key of this.visibility.changed) keys.add(key);
    this.visibility.changed.clear();
    return keys;
  }

  position(key, wallTime) {
    const node = this.node(key, wallTime);
    if (!node || this.visibility.hidden(key, node.node_type) || !Number.isFinite(node.latitude) || !Number.isFinite(node.longitude) ||
        Math.abs(node.latitude) > 90 || Math.abs(node.longitude) > 180 ||
        (node.latitude === 0 && node.longitude === 0) ||
        (!['manual', 'admin_override'].includes(node.position_source) &&
          !(node.last_seen > wallTime / 1000 - MESH_LIVE.ACTIVE_DAYS * 86400))) return;
    return [node.latitude, node.longitude];
  }

  resolve(token) {
    if (typeof token !== 'string') return;
    token = token.toLowerCase();
    if (token.length === 64) return this.nodes.has(token) || this.manualNodes.has(token) ? token : undefined;
    const candidates = this.prefixes.get(token);
    if (candidates?.size !== 1) return;
    const key = candidates.values().next().value;
    return this.nodes.has(key) || this.manualNodes.has(key) ? key : undefined;
  }

  edges(packet) {
    const d = packet.decoded || {};
    if (packet.direction !== 'rx' || ![0, 1].includes(d.route_type) || d.payload_type === 9 || !Array.isArray(d.hops)) return [];
    const edges = [];
    const resolveHop = token => d.ambiguous_hops?.includes(token) ? undefined : this.resolve(token);
    // Resolve adjacent ORIGINAL entries: never filter out a gap before pairing.
    for (let i = 1; i < d.hops.length; i++) {
      edges.push({source: resolveHop(d.hops[i - 1]), target: resolveHop(d.hops[i]), reconstructed: true});
    }
    const advert = d.advert;
    const sender = d.hops.length ? resolveHop(d.hops[d.hops.length - 1]) :
      advert?.signature_status === 'Gültig' && !d.advert_status ? this.resolve(advert.public_key) : undefined;
    const observer = typeof packet.origin_id === 'string' ? packet.origin_id.toLowerCase() : '';
    edges.push({source: sender, target: this.nodes.has(observer) || this.manualNodes.has(observer) ? observer : undefined, observed: true});
    return edges;
  }

  style(event) {
    if (this.observed && event.observed) return 'observed';
    if (this.reconstructed && event.reconstructed) return 'reconstructed';
  }

  expireAnimations(now) {
    this.active = this.active.filter(event => now - event.started < MESH_LIVE.TOTAL_MS && this.style(event));
  }

  expire(now, eventTime = now) {
    this.expireAnimations(now);
    // Map insertion order is the fixed window's start order (duplicates never extend it).
    for (const [key, entry] of this.seen) {
      if (eventTime - entry.seenAt < MESH_LIVE.DEDUP_WINDOW_MS) break;
      this.seen.delete(key);
    }
  }

  ingest(packet, now, wallTime, animate = true, timing = {}) {
    const {eventTime = now, started = now} = timing;
    this.expire(now, eventTime);
    const d = packet.decoded || {};
    if (typeof d.payload_hex !== 'string') return;
    const identity = JSON.stringify([packet.observer_hash?.toUpperCase() || null,
      d.payload_type, d.payload_ver, d.payload_hex.toLowerCase(), d.transport_code?.toLowerCase() || null]);
    for (const edge of this.edges(packet)) {
      const {source, target} = edge;
      if (!source || !target) { this.unmapped++; continue; }
      if (source === target) continue;
      const from = this.position(source, wallTime), to = this.position(target, wallTime);
      if (!from || !to) { this.unmapped++; continue; }
      // Coincident real coordinates cannot produce a meaningful directional trail.
      if (from[0] === to[0] && from[1] === to[1]) continue;
      const key = JSON.stringify([identity, source, target]);
      const previous = this.seen.get(key);
      if (previous) {
        previous.observed ||= Boolean(edge.observed);
        previous.reconstructed ||= Boolean(edge.reconstructed);
        continue;
      }
      const event = {...edge, from, to, started, seenAt: eventTime, packetIdentity: identity};
      this.seen.set(key, event);
      while (this.seen.size > MESH_LIVE.MAX_DEDUP_ENTRIES) this.seen.delete(this.seen.keys().next().value);
      if (!animate || !this.style(event)) continue;
      if (this.active.length >= MESH_LIVE.MAX_ACTIVE) { this.limited++; continue; }
      this.active.push(event);
    }
  }
}

class MeshLiveReplay {
  constructor(data, now) {
    if (!Number.isFinite(data.window_start) || !Number.isFinite(data.window_end) ||
        Math.abs((data.window_end - data.window_start) * 1000 - MESH_REPLAY.WINDOW_MS) > 1 ||
        data.speed !== MESH_REPLAY.SPEED || !Array.isArray(data.events) ||
        data.events.length > MESH_REPLAY.MAX_EVENTS || !data.bootstrap) throw Error('Ungültige Replay-Daten.');
    let previous = -Infinity, previousId = -1;
    for (const event of data.events) {
      if (!Number.isFinite(event.received) || event.received < data.window_start || event.received >= data.window_end ||
          event.received < previous || !Number.isSafeInteger(event.id) || event.id < 1 ||
          (event.received === previous && event.id <= previousId) || !event.packet?.decoded) throw Error('Ungültige Replay-Reihenfolge.');
      previous = event.received; previousId = event.id;
    }
    this.data = data;
    this.model = new MeshLiveModel();
    // Phase 1 replay uses only historical ADVERT positions and identities.
    this.model.bootstrap({...data.bootstrap, manual_nodes: []});
    this.anchor = now;
    this.elapsed = 0;
    this.paused = false;
    this.index = 0;
    this.late = 0;
    this.duration = MESH_REPLAY.WINDOW_MS / MESH_REPLAY.SPEED;
    this.lastSourceTime = data.window_start;
  }

  time(now) { return this.elapsed + (this.paused ? 0 : Math.max(0, now - this.anchor)); }
  sourceTime(now) { return this.data.window_start * 1000 + Math.min(this.duration, this.time(now)) * MESH_REPLAY.SPEED; }
  pause(now) { this.elapsed = this.time(now); this.paused = true; }
  resume(now) { if (this.paused) { this.anchor = now; this.paused = false; } }

  advance(now) {
    const changed = new Set(), visualTime = this.time(now), deadline = performance.now() + MESH_REPLAY.FRAME_BUDGET_MS;
    let processed = 0;
    const sourceTime = this.sourceTime(now) / 1000;
    for (const point of this.model.positionOverrides.values()) {
      if (this.lastSourceTime < point.valid_from && point.valid_from <= sourceTime) changed.add(point.public_key);
    }
    this.lastSourceTime = sourceTime;
    if (!this.paused) while (this.index < this.data.events.length && processed < MESH_REPLAY.MAX_PER_FRAME) {
      const event = this.data.events[this.index];
      const due = (event.received - this.data.window_start) * 1000 / MESH_REPLAY.SPEED;
      if (due > visualTime || performance.now() >= deadline) break;
      const key = this.model.learn(event.packet);
      if (key) changed.add(key);
      const animate = visualTime - due < MESH_LIVE.TOTAL_MS;
      if (!animate) this.late++;
      this.model.ingest(event.packet, visualTime, event.received * 1000, animate,
        {eventTime: event.received * 1000, started: due});
      this.index++; processed++;
    }
    this.model.expireAnimations(visualTime);
    if (changed.size && this.model.positionOverrides.size) {
      this.model.active = this.model.active.filter(event => {
        const eventTime = event.seenAt / 1000;
        return [event.source, event.target].every(key => {
          const point = this.model.positionOverrides.get(key);
          return !point || sourceTime < point.valid_from || eventTime >= point.valid_from;
        });
      });
    }
    return changed;
  }

  finished(now) {
    return this.index === this.data.events.length && this.time(now) >= this.duration && !this.model.active.length;
  }
}

function meshLivePhase(age) {
  if (age < 0 || age >= MESH_LIVE.TOTAL_MS) return null;
  return {progress: Math.min(1, age / MESH_LIVE.TRAVEL_MS),
    alpha: age <= MESH_LIVE.TRAVEL_MS ? 1 :
      (MESH_LIVE.TOTAL_MS - age) / (MESH_LIVE.TOTAL_MS - MESH_LIVE.TRAVEL_MS),
    moving: age < MESH_LIVE.TRAVEL_MS};
}
