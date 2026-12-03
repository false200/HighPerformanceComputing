(() => {
  const workersEl = document.getElementById("workers");
  const usersEl = document.getElementById("users");
  const jobsEl = document.getElementById("jobs");
  const queueEl = document.getElementById("queue");
  const statusLine = document.getElementById("statusLine");
  const nodesEl = document.getElementById("nodes");
  const wiresEl = document.getElementById("wires");
  const worldEl = document.getElementById("world");
  const viewport = document.getElementById("viewport");
  const adviceEl = document.getElementById("advice");
  const zoomLabel = document.getElementById("zoomLabel");

  const POS_KEY = "lattice.topology.positions.v2";
  const TRAFFIC_HOLD_MS = 2500;
  const RECENT_JOB_MS = 3000;

  const state = {
    scale: 1,
    panX: 0,
    panY: 0,
    positions: loadPositions(),
    draggingNode: null,
    panning: false,
    panOrigin: null,
    lastTopo: null,
    didInitialFit: false,
    nodeIndex: new Map(),
    trafficUntil: 0,
    lastJobSig: "",
    edges: [],
  };

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[c]);
  }

  function loadPositions() {
    try {
      return JSON.parse(localStorage.getItem(POS_KEY) || "{}") || {};
    } catch {
      return {};
    }
  }

  function savePositions() {
    localStorage.setItem(POS_KEY, JSON.stringify(state.positions));
  }

  function applyTransform() {
    worldEl.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.scale})`;
    zoomLabel.textContent = `${Math.round(state.scale * 100)}%`;
  }

  function setZoom(next, cx, cy) {
    const rect = viewport.getBoundingClientRect();
    const pivotX = cx ?? rect.width / 2;
    const pivotY = cy ?? rect.height / 2;
    const beforeX = (pivotX - state.panX) / state.scale;
    const beforeY = (pivotY - state.panY) / state.scale;
    state.scale = Math.min(2.5, Math.max(0.35, next));
    state.panX = pivotX - beforeX * state.scale;
    state.panY = pivotY - beforeY * state.scale;
    applyTransform();
  }

  function defaultPos(kind, index, total) {
    const originX = 900;
    const originY = 700;
    if (kind === "gateway") return { x: originX, y: originY };
    if (kind === "user") {
      const n = Math.max(total, 1);
      const span = Math.min(520, 160 * Math.max(n - 1, 1));
      const start = originX - span / 2;
      return { x: start + (n === 1 ? 0 : (index * span) / (n - 1)), y: originY + 320 };
    }
    const ang = (-Math.PI / 2) + (index * 2 * Math.PI) / Math.max(total, 1);
    return {
      x: originX + Math.cos(ang) * 280,
      y: originY + Math.sin(ang) * 220,
    };
  }

  function ensurePos(id, kind, index, total) {
    if (!state.positions[id]) {
      state.positions[id] = defaultPos(kind, index, total);
      savePositions();
    }
    return state.positions[id];
  }

  function glyphFor(kind) {
    if (kind === "gateway") return "GW";
    if (kind === "user") return "U";
    if (kind === "mpi") return "MPI";
    if (kind === "cloud") return "CL";
    return "WK";
  }

  function trafficActive() {
    return Date.now() < state.trafficUntil;
  }

  function bumpTraffic(ms = TRAFFIC_HOLD_MS) {
    state.trafficUntil = Math.max(state.trafficUntil, Date.now() + ms);
  }

  function observeJobs(topo) {
    const jobs = topo.jobs || [];
    const workers = topo.workers || [];
    const pending = (topo.queue && topo.queue.pending) || [];
    const assigned = (topo.queue && topo.queue.assigned) || [];
    const nowSec = Date.now() / 1000;
    const liveLoad = workers.some((w) => Number(w.load) > 0);
    const running = jobs.some((j) => !j.finished && (j.done || 0) < (j.total || 0));
    const newestFin = jobs.reduce((m, j) => Math.max(m, Number(j.finished_at || 0)), 0);
    const recentMs = newestFin > 0 ? (nowSec - newestFin) * 1000 : Infinity;
    const sig = jobs.map((j) => `${j.job_id}:${j.done}/${j.total}:${j.finished}`).join("|")
      + `|p${pending.length}|a${assigned.length}|L${liveLoad ? 1 : 0}`;
    // Packets only while a worker actually has load
    if (liveLoad) {
      bumpTraffic(TRAFFIC_HOLD_MS);
    } else if (newestFin > 0 && recentMs < RECENT_JOB_MS) {
      state.trafficUntil = Math.max(state.trafficUntil, newestFin * 1000 + RECENT_JOB_MS);
    } else {
      state.trafficUntil = 0;
    }
    state.lastJobSig = sig;
  }

  function renderLists(topo) {
    const workers = topo.workers || [];
    const users = topo.users || [];
    const jobs = topo.jobs || [];
    const pending = (topo.queue && topo.queue.pending) || [];
    const assigned = (topo.queue && topo.queue.assigned) || [];
    const gw = topo.gateway || {};
    const live = trafficActive();

    statusLine.textContent =
      `${gw.host || "local"}:${gw.port || 9100}  |  storage ${gw.storage || "?"}  |  ` +
      `workers ${workers.length}  |  submitters ${users.length}` +
      (live ? "  |  TRAFFIC ACTIVE" : "");

    workersEl.innerHTML = workers.length
      ? workers.map((w) =>
          `<li><strong>${esc(w.name || w.id)}</strong> — ${esc(w.kind)} · load ${esc(w.load)}` +
          `${live && Number(w.load) > 0 ? " · sending/receiving" : live ? " · standby" : ""}</li>`
        ).join("")
      : `<li class="empty">No workers connected</li>`;

    usersEl.innerHTML = users.length
      ? users.map((u) =>
          `<li><strong>${esc(u.name || u.user_id)}</strong> — ${esc(u.status || "online")}` +
          `${live ? " · uplink/downlink" : ""}</li>`
        ).join("")
      : `<li class="empty">No submitters online</li>`;

    queueEl.textContent = `Waiting ${pending.length} · Running ${assigned.length}` +
      (live ? " · animating fabric" : "");
    jobsEl.innerHTML = jobs.length
      ? jobs.map((j) => {
          const running = !j.finished && (j.done || 0) < (j.total || 0);
          return `<li><strong>${esc(j.job_id)}</strong> — ${esc(j.kernel)} · ${j.done}/${j.total}` +
            `${running ? " · running" : j.finished ? " · complete" : ""}` +
            `${j.insight ? `<div class="empty">${esc(j.insight)}</div>` : ""}</li>`;
        }).join("")
      : `<li class="empty">No jobs yet</li>`;
  }

  function buildNodeModels(topo) {
    const workers = topo.workers || [];
    const users = topo.users || [];
    const live = trafficActive();
    return [
      {
        id: "gateway",
        kind: "gateway",
        name: "Gateway",
        sub: live ? "routing shards" : "coordinator",
        busy: live,
      },
      ...workers.map((w, i) => ({
        id: w.id,
        kind: w.kind || "campus",
        name: w.name || w.id,
        sub: Number(w.load) > 0 ? `compute · load ${w.load}` : `worker · load ${w.load ?? 0}`,
        index: i,
        total: workers.length,
        busy: Number(w.load) > 0,
        role: "worker",
        load: Number(w.load) || 0,
      })),
      ...users.map((u, i) => ({
        id: `user:${u.user_id || u.name}`,
        kind: "user",
        name: u.name || u.user_id,
        sub: `submitter · ${u.status || "online"}`,
        index: i,
        total: users.length,
        busy: false,
        role: "user",
      })),
    ];
  }

  function syncNodes(topo) {
    const models = buildNodeModels(topo);
    const ids = new Set(models.map((n) => n.id));
    Object.keys(state.positions).forEach((id) => {
      if (!ids.has(id) && id !== "gateway") delete state.positions[id];
    });

    // Remove stale DOM nodes
    [...state.nodeIndex.keys()].forEach((id) => {
      if (!ids.has(id)) {
        state.nodeIndex.get(id).remove();
        state.nodeIndex.delete(id);
      }
    });

    models.forEach((n) => {
      const kindKey = n.kind === "user" ? "user" : n.kind === "gateway" ? "gateway" : "worker";
      const pos = ensurePos(n.id, kindKey, n.index || 0, n.total || 1);
      let el = state.nodeIndex.get(n.id);
      if (!el) {
        el = document.createElement("div");
        el.dataset.id = n.id;
        el.tabIndex = 0;
        el.setAttribute("role", "listitem");
        el.addEventListener("pointerdown", onNodePointerDown);
        nodesEl.appendChild(el);
        state.nodeIndex.set(n.id, el);
      }
      el.className = `node ${n.kind}${n.busy ? " busy" : ""}`;
      el.setAttribute("aria-label", `${n.kind} ${n.name}`);
      el.style.left = `${pos.x}px`;
      el.style.top = `${pos.y}px`;
      el.style.transform = "translate(-50%, -50%)";
      el.innerHTML =
        `<div class="glyph">${glyphFor(n.kind)}</div>` +
        `<div class="label">${esc(n.name)}</div>` +
        `<div class="sub">${esc(n.sub)}</div>`;
    });

    // Static wires + edge metadata for packet rAF
    const gw = state.positions.gateway || defaultPos("gateway", 0, 1);
    state.edges = models
      .filter((n) => n.id !== "gateway")
      .map((n) => {
        const p = state.positions[n.id] || gw;
        return {
          id: n.id,
          role: n.role || (n.kind === "user" ? "user" : "worker"),
          x1: gw.x,
          y1: gw.y,
          x2: p.x,
          y2: p.y,
        };
      });

    const active = trafficActive();
    // viewBox only — never set huge width/height attrs (those pad the page)
    wiresEl.setAttribute("viewBox", "0 0 4000 3000");
    wiresEl.removeAttribute("width");
    wiresEl.removeAttribute("height");
    wiresEl.innerHTML = state.edges.map((e) =>
      `<line class="wire${active ? " active" : ""}" data-edge="${esc(e.id)}" x1="${e.x1}" y1="${e.y1}" x2="${e.x2}" y2="${e.y2}" />`
    ).join("") + `<g id="packetLayer"></g>`;
  }

  function drawPackets(now) {
    const layer = wiresEl.querySelector("#packetLayer");
    if (!layer) return;
    if (!trafficActive()) {
      layer.innerHTML = "";
      wiresEl.querySelectorAll(".wire.active").forEach((el) => el.classList.remove("active"));
      return;
    }

    const topo = state.lastTopo || {};
    const loadById = {};
    (topo.workers || []).forEach((w) => {
      loadById[w.id || w.worker_id] = Number(w.load) || 0;
    });
    const usersOnline = (topo.users || []).length > 0;
    const busyWorkerEdges = state.edges.filter(
      (e) => e.role !== "user" && (loadById[e.id] > 0 || loadById[e.id.replace(/^w-/, "")] > 0)
    );
    // Edge ids are usually "w-<id>" from render — match liberally
    const busy = state.edges.filter((e) => {
      if (e.role === "user") return usersOnline && trafficActive();
      const raw = String(e.id || "");
      const wid = raw.startsWith("w-") ? raw.slice(2) : raw;
      return (loadById[wid] || loadById[raw] || 0) > 0;
    });

    wiresEl.querySelectorAll(".wire").forEach((el) => {
      const id = el.getAttribute("data-edge");
      const on = busy.some((e) => e.id === id);
      el.classList.toggle("active", on);
    });
    if (!busy.length) {
      layer.innerHTML = "";
      state.trafficUntil = 0;
      return;
    }

    const t = now / 1000;
    let svg = "";
    busy.forEach((e, edgeIdx) => {
      // Users: job uplink + result downlink. Workers: shard out + result in.
      const streams = e.role === "user"
        ? [
            { dir: 1, color: "#f0a04b", speed: 0.45, count: 3, label: "JOB", r: 6, side: 14 },
            { dir: -1, color: "#f5d76e", speed: 0.55, count: 2, label: "RES", r: 5, side: -34 },
          ]
        : [
            { dir: 1, color: "#3dcf7a", speed: 0.5, count: 3, label: "SHARD", r: 6, side: 14 },
            { dir: -1, color: "#e0b15a", speed: 0.62, count: 2, label: "OUT", r: 5, side: -34 },
          ];

      // Perpendicular offset so inbound/outbound labels don't stack into "OUTRD"
      const dx = e.x2 - e.x1;
      const dy = e.y2 - e.y1;
      const len = Math.max(1, Math.hypot(dx, dy));
      const nx = -dy / len;
      const ny = dx / len;

      streams.forEach((stream, sIdx) => {
        for (let i = 0; i < stream.count; i++) {
          const phase = (t * stream.speed + i / stream.count + edgeIdx * 0.11 + sIdx * 0.29) % 1;
          const u = stream.dir === 1 ? phase : 1 - phase;
          const x = e.x1 + dx * u;
          const y = e.y1 + dy * u;
          svg += `<circle class="packet" r="${stream.r}" cx="${x}" cy="${y}" fill="${stream.color}"></circle>`;
          // One label per stream, only near mid-wire to cut clutter
          if (i === 0 && phase > 0.35 && phase < 0.65) {
            const lx = x + nx * stream.side;
            const ly = y + ny * stream.side;
            svg += `<text class="packet-label" x="${lx}" y="${ly}">${stream.label}</text>`;
          }
        }
      });
    });
    layer.innerHTML = svg;
  }

  function onNodePointerDown(e) {
    if (e.button !== 0) return;
    e.stopPropagation();
    const id = e.currentTarget.dataset.id;
    const pos = state.positions[id];
    const world = clientToWorld(e.clientX, e.clientY);
    state.draggingNode = {
      id,
      el: e.currentTarget,
      grabX: world.x - pos.x,
      grabY: world.y - pos.y,
    };
    e.currentTarget.setPointerCapture(e.pointerId);
  }

  function clientToWorld(clientX, clientY) {
    const rect = viewport.getBoundingClientRect();
    return {
      x: (clientX - rect.left - state.panX) / state.scale,
      y: (clientY - rect.top - state.panY) / state.scale,
    };
  }

  viewport.addEventListener("pointerdown", (e) => {
    if (e.target.closest(".node") || e.button !== 0) return;
    state.panning = true;
    viewport.classList.add("panning");
    state.panOrigin = { x: e.clientX - state.panX, y: e.clientY - state.panY };
    viewport.setPointerCapture(e.pointerId);
  });

  viewport.addEventListener("pointermove", (e) => {
    if (state.draggingNode) {
      const world = clientToWorld(e.clientX, e.clientY);
      const x = world.x - state.draggingNode.grabX;
      const y = world.y - state.draggingNode.grabY;
      state.positions[state.draggingNode.id] = { x, y };
      state.draggingNode.el.style.left = `${x}px`;
      state.draggingNode.el.style.top = `${y}px`;
      if (state.lastTopo) syncNodes(state.lastTopo);
      return;
    }
    if (state.panning && state.panOrigin) {
      state.panX = e.clientX - state.panOrigin.x;
      state.panY = e.clientY - state.panOrigin.y;
      applyTransform();
    }
  });

  function endPointer() {
    if (state.draggingNode) {
      savePositions();
      state.draggingNode = null;
    }
    state.panning = false;
    state.panOrigin = null;
    viewport.classList.remove("panning");
  }

  viewport.addEventListener("pointerup", endPointer);
  viewport.addEventListener("pointercancel", endPointer);

  viewport.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = viewport.getBoundingClientRect();
    const factor = e.deltaY > 0 ? 0.9 : 1.1;
    setZoom(state.scale * factor, e.clientX - rect.left, e.clientY - rect.top);
  }, { passive: false });

  function fitToNodes() {
    const ids = Object.keys(state.positions);
    if (!ids.length) return;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    ids.forEach((id) => {
      const p = state.positions[id];
      minX = Math.min(minX, p.x);
      minY = Math.min(minY, p.y);
      maxX = Math.max(maxX, p.x);
      maxY = Math.max(maxY, p.y);
    });
    const rect = viewport.getBoundingClientRect();
    if (rect.width < 40 || rect.height < 40) return;
    const pad = 160;
    const w = Math.max(maxX - minX, 240);
    const h = Math.max(maxY - minY, 240);
    const sx = (rect.width - pad) / w;
    const sy = (rect.height - pad) / h;
    state.scale = Math.min(1.35, Math.max(0.45, Math.min(sx, sy)));
    state.panX = (rect.width - (minX + maxX) * state.scale) / 2;
    state.panY = (rect.height - (minY + maxY) * state.scale) / 2;
    applyTransform();
  }

  document.getElementById("btnZoomIn").addEventListener("click", () => setZoom(state.scale * 1.15));
  document.getElementById("btnZoomOut").addEventListener("click", () => setZoom(state.scale / 1.15));
  document.getElementById("btnResetView").addEventListener("click", () => fitToNodes());
  document.getElementById("btnFit").addEventListener("click", () => fitToNodes());

  document.getElementById("ask").addEventListener("click", async () => {
    const prompt = document.getElementById("prompt").value.trim();
    adviceEl.textContent = "Requesting advice…";
    try {
      const r = await fetch("/api/ai/assist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt }),
      });
      const data = await r.json();
      if (data.error) {
        adviceEl.textContent = data.error;
        return;
      }
      adviceEl.textContent = `chunks=${data.chunks}  policy=${data.policy}\n\n${data.advice || ""}`;
    } catch (err) {
      adviceEl.textContent = String(err);
    }
  });

  async function tick() {
    try {
      const r = await fetch("/api/status");
      const data = await r.json();
      if (data.error) {
        statusLine.textContent = data.error;
        return;
      }
      const topo = data.topology || {};
      state.lastTopo = topo;
      observeJobs(topo);
      renderLists(topo);
      syncNodes(topo);
      if (!state.didInitialFit) {
        requestAnimationFrame(() => {
          fitToNodes();
          state.didInitialFit = true;
        });
      }
    } catch (err) {
      statusLine.textContent = String(err);
    }
  }

  function loop(now) {
    drawPackets(now);
    requestAnimationFrame(loop);
  }

  applyTransform();
  tick();
  setInterval(tick, 500);
  requestAnimationFrame(loop);
  window.addEventListener("resize", () => {
    if (state.didInitialFit) fitToNodes();
  });
})();
