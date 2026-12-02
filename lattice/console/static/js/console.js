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

  const POS_KEY = "lattice.topology.positions.v1";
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
      return { x: originX - 280 + index * 220, y: originY + 320 };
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

  function renderLists(topo) {
    const workers = topo.workers || [];
    const users = topo.users || [];
    const jobs = topo.jobs || [];
    const pending = (topo.queue && topo.queue.pending) || [];
    const assigned = (topo.queue && topo.queue.assigned) || [];
    const gw = topo.gateway || {};

    statusLine.textContent =
      `${gw.host || "local"}:${gw.port || 9100}  |  storage ${gw.storage || "?"}  |  ` +
      `workers ${workers.length}  |  submitters ${users.length}`;

    workersEl.innerHTML = workers.length
      ? workers.map((w) =>
          `<li><strong>${esc(w.name || w.id)}</strong> — ${esc(w.kind)} · load ${esc(w.load)}</li>`
        ).join("")
      : `<li class="empty">No workers connected</li>`;

    usersEl.innerHTML = users.length
      ? users.map((u) =>
          `<li><strong>${esc(u.name || u.user_id)}</strong> — ${esc(u.status || "online")}</li>`
        ).join("")
      : `<li class="empty">No submitters online</li>`;

    queueEl.textContent = `Waiting ${pending.length} · Running ${assigned.length}`;
    jobsEl.innerHTML = jobs.length
      ? jobs.map((j) => {
          const running = !j.finished && (j.done || 0) < (j.total || 0);
          return `<li><strong>${esc(j.job_id)}</strong> — ${esc(j.kernel)} · ${j.done}/${j.total}` +
            `${running ? " · running" : j.finished ? " · complete" : ""}` +
            `${j.insight ? `<div class="empty">${esc(j.insight)}</div>` : ""}</li>`;
        }).join("")
      : `<li class="empty">No jobs yet</li>`;
  }

  function renderTopology(topo) {
    const workers = topo.workers || [];
    const users = topo.users || [];
    const jobs = topo.jobs || [];
    const busy = jobs.some((j) => !j.finished && (j.done || 0) < (j.total || 0));
    const assigned = ((topo.queue && topo.queue.assigned) || []).map((t) => t.job_id);
    const activeWorkerIds = new Set(
      workers.filter((w) => Number(w.load) > 0 || busy).map((w) => w.id)
    );

    const nodes = [
      { id: "gateway", kind: "gateway", name: "Gateway", sub: "coordinator" },
      ...workers.map((w, i) => ({
        id: w.id,
        kind: w.kind || "campus",
        name: w.name || w.id,
        sub: `worker · load ${w.load ?? 0}`,
        index: i,
        total: workers.length,
        busy: activeWorkerIds.has(w.id) || Number(w.load) > 0,
      })),
      ...users.map((u, i) => ({
        id: `user:${u.user_id || u.name}`,
        kind: "user",
        name: u.name || u.user_id,
        sub: `submitter · ${u.status || "online"}`,
        index: i,
        total: users.length,
        busy: busy && assigned.length >= 0,
      })),
    ];

    const seen = new Set(nodes.map((n) => n.id));
    Object.keys(state.positions).forEach((id) => {
      if (!seen.has(id) && id !== "gateway") delete state.positions[id];
    });

    nodesEl.innerHTML = "";
    nodes.forEach((n) => {
      const pos = ensurePos(
        n.id,
        n.kind === "user" ? "user" : n.kind === "gateway" ? "gateway" : "worker",
        n.index || 0,
        n.total || 1
      );
      const el = document.createElement("div");
      el.className = `node ${n.kind}${n.busy ? " busy" : ""}`;
      el.dataset.id = n.id;
      el.style.left = `${pos.x}px`;
      el.style.top = `${pos.y}px`;
      el.style.transform = "translate(-50%, -50%)";
      el.tabIndex = 0;
      el.setAttribute("role", "listitem");
      el.setAttribute("aria-label", `${n.kind} ${n.name}`);
      el.innerHTML =
        `<div class="glyph">${glyphFor(n.kind)}</div>` +
        `<div class="label">${esc(n.name)}</div>` +
        `<div class="sub">${esc(n.sub)}</div>`;
      el.addEventListener("pointerdown", onNodePointerDown);
      nodesEl.appendChild(el);
    });

    drawWires(nodes, busy);
  }

  function drawWires(nodes, busy) {
    const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
    const gw = state.positions.gateway || defaultPos("gateway", 0, 1);
    let svg = "";
    nodes.forEach((n) => {
      if (n.id === "gateway") return;
      const p = state.positions[n.id] || gw;
      const active = Boolean(busy && (n.busy || n.kind === "user"));
      const cls = active ? "wire active" : "wire";
      svg += `<line class="${cls}" x1="${gw.x}" y1="${gw.y}" x2="${p.x}" y2="${p.y}" />`;
      if (active) {
        const mx = (gw.x + p.x) / 2;
        const my = (gw.y + p.y) / 2;
        svg += `<circle class="packet" r="3.5" cx="${mx}" cy="${my}">` +
          `<animate attributeName="cx" values="${gw.x};${p.x};${gw.x}" dur="1.4s" repeatCount="indefinite" />` +
          `<animate attributeName="cy" values="${gw.y};${p.y};${gw.y}" dur="1.4s" repeatCount="indefinite" />` +
          `</circle>`;
      }
    });
    wiresEl.innerHTML = svg;
    void byId;
  }

  function onNodePointerDown(e) {
    if (e.button !== 0) return;
    e.stopPropagation();
    const id = e.currentTarget.dataset.id;
    const pos = state.positions[id];
    state.draggingNode = {
      id,
      el: e.currentTarget,
      offsetX: e.clientX / state.scale - pos.x - state.panX / state.scale,
      // correct: convert pointer to world coords
    };
    // Recompute with proper world mapping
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
      if (state.lastTopo) renderTopology(state.lastTopo);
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
  document.getElementById("btnResetView").addEventListener("click", () => {
    fitToNodes();
  });
  document.getElementById("btnFit").addEventListener("click", () => {
    fitToNodes();
  });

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
      renderLists(topo);
      renderTopology(topo);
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

  applyTransform();
  tick();
  setInterval(tick, 2000);
  window.addEventListener("resize", () => {
    if (state.didInitialFit) fitToNodes();
  });
})();
