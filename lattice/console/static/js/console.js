const workersEl = document.getElementById("workers");
const usersEl = document.getElementById("users");
const jobsEl = document.getElementById("jobs");
const queueEl = document.getElementById("queue");
const metaEl = document.getElementById("meta");
const nodesEl = document.getElementById("nodes");
const linksEl = document.getElementById("links");
const adviceEl = document.getElementById("advice");

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[c]);
}

function render(data) {
  const topo = data.topology || {};
  const gw = topo.gateway || {};
  const workers = topo.workers || [];
  const users = topo.users || [];

  metaEl.textContent =
    `${gw.host || "local"}:${gw.port || 9100} · storage ${gw.storage || "?"} · ` +
    `workers ${workers.length} · users ${users.length}`;

  workersEl.innerHTML = workers.length
    ? workers.map((w) =>
        `<li><strong>${esc(w.name || w.id)}</strong> · ${esc(w.kind)} · load ${esc(w.load)}</li>`
      ).join("")
    : `<li class="empty">No workers. Run Worker.bat</li>`;

  usersEl.innerHTML = users.length
    ? users.map((u) =>
        `<li><strong>${esc(u.name || u.user_id)}</strong> · ${esc(u.status)}</li>`
      ).join("")
    : `<li class="empty">No users online. Run User.bat</li>`;

  const pending = (topo.queue && topo.queue.pending) || [];
  const assigned = (topo.queue && topo.queue.assigned) || [];
  queueEl.textContent = `waiting ${pending.length} · running ${assigned.length}`;

  const jobs = topo.jobs || [];
  jobsEl.innerHTML = jobs.length
    ? jobs.map((j) =>
        `<li>${esc(j.job_id)} · ${esc(j.kernel)} · ${j.done}/${j.total}${j.finished ? " done" : ""}` +
        `${j.insight ? `<div class="empty">${esc(j.insight)}</div>` : ""}</li>`
      ).join("")
    : `<li class="empty">No jobs yet</li>`;

  drawFabric(gw, workers, users);
}

function drawFabric(gw, workers, users) {
  const w = nodesEl.clientWidth || 600;
  const h = nodesEl.clientHeight || 420;
  const cx = w * 0.5;
  const cy = h * 0.42;
  let html = `<div class="node gateway" style="left:${cx}px;top:${cy}px"><div class="label">Gateway</div><div class="sub">EC2 coordinator</div></div>`;
  const pts = [{ x: cx, y: cy, id: "gateway", kind: "gateway" }];

  workers.forEach((worker, i) => {
    const ang = (-Math.PI / 2) + (i * 2 * Math.PI) / Math.max(workers.length, 1);
    const radius = Math.min(w, h) * 0.30;
    const x = cx + Math.cos(ang) * radius;
    const y = cy + Math.sin(ang) * radius;
    const klass = worker.kind === "mpi" ? "mpi" : worker.kind === "cloud" ? "cloud" : "campus";
    html += `<div class="node ${klass}" style="left:${x}px;top:${y}px"><div class="label">${esc(worker.name || worker.id)}</div><div class="sub">worker · ${esc(worker.kind)}</div></div>`;
    pts.push({ x, y, id: worker.id, kind: "worker" });
  });

  // Users sit on a lower arc so they are distinct from workers
  users.forEach((user, i) => {
    const n = Math.max(users.length, 1);
    const x = (w * 0.22) + (i * (w * 0.56) / Math.max(n - 1, 1));
    const y = h * 0.82;
    const label = user.name || user.user_id;
    html += `<div class="node user" style="left:${x}px;top:${y}px"><div class="label">${esc(label)}</div><div class="sub">user · ${esc(user.status || "online")}</div></div>`;
    pts.push({ x, y, id: user.user_id || label, kind: "user" });
  });

  nodesEl.innerHTML = html;
  linksEl.setAttribute("viewBox", `0 0 ${w} ${h}`);
  let lines = "";
  for (let i = 1; i < pts.length; i++) {
    const stroke = pts[i].kind === "user" ? "rgba(212,163,92,0.45)" : "rgba(231,240,234,0.25)";
    lines += `<line x1="${pts[0].x}" y1="${pts[0].y}" x2="${pts[i].x}" y2="${pts[i].y}" stroke="${stroke}" stroke-width="1.5" />`;
  }
  linksEl.innerHTML = lines;
}

async function tick() {
  try {
    const r = await fetch("/api/status");
    const data = await r.json();
    if (data.error) {
      metaEl.textContent = data.error;
      return;
    }
    render(data);
  } catch (e) {
    metaEl.textContent = String(e);
  }
}

document.getElementById("ask").addEventListener("click", async () => {
  const prompt = document.getElementById("prompt").value.trim();
  adviceEl.textContent = "thinking…";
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
  } catch (e) {
    adviceEl.textContent = String(e);
  }
});

tick();
setInterval(tick, 2000);
