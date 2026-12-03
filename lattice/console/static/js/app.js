(() => {
  const poolEl = document.getElementById("pool");
  const statsEl = document.getElementById("stats");
  const chartsEl = document.getElementById("charts");
  const recentEl = document.getElementById("recent");
  const whoEl = document.getElementById("who");
  let me = null;

  function showTab(name) {
    document.querySelectorAll(".tab").forEach((el) => el.classList.add("hidden"));
    document.getElementById(`tab-${name}`)?.classList.remove("hidden");
    document.querySelectorAll("nav a[data-tab]").forEach((a) => {
      a.classList.toggle("active", a.dataset.tab === name);
    });
    if (name === "pool") loadPool();
    if (name === "analytics") loadAnalytics();
  }

  document.querySelectorAll("nav a[data-tab]").forEach((a) => {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      showTab(a.dataset.tab);
    });
  });

  document.getElementById("logout").onclick = async () => {
    await fetch("/api/logout", { method: "POST" });
    location.href = "/login";
  };

  async function loadMe() {
    const r = await fetch("/api/me");
    if (!r.ok) {
      location.href = "/login";
      return;
    }
    me = await r.json();
    whoEl.textContent = ` · ${me.username} (${me.role})`;
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
    );
  }

  async function loadPool() {
    const r = await fetch("/api/requests?status=open");
    const d = await r.json();
    const rows = d.requests || [];
    if (!rows.length) {
      poolEl.innerHTML = `<p class="muted">No open requests. Create one under New request.</p>`;
      return;
    }
    poolEl.innerHTML = rows
      .map((req) => {
        const mine = me && req.requester_id === me.id;
        const consents = (req.consents || [])
          .map(
            (c) =>
              `<li>${esc(c.donor_name)} — ${c.cores} cores / ${c.memory_mb} MB` +
              (c.worker_id ? ` · worker ${esc(c.worker_id)}` : "") +
              `</li>`
          )
          .join("");
        return `<article class="card" data-id="${esc(req.id)}">
          <h3>${esc(req.title)}</h3>
          <p class="muted">by ${esc(req.requester_name)} · ${esc(req.kernel)} · ${req.chunks} chunks · ${esc(req.policy)} · consents ${req.consent_count}</p>
          <p>${esc(req.description)}</p>
          <ul>${consents || "<li class='muted'>No consents yet</li>"}</ul>
          ${
            mine
              ? `<button type="button" data-act="submit">Submit to engine</button>`
              : `<div class="consent-form">
                   <label>Cores <input type="number" min="1" value="2" data-f="cores" /></label>
                   <label>RAM MB <input type="number" min="1024" value="2048" data-f="memory_mb" /></label>
                   <label>GPUs <input type="number" min="0" value="0" data-f="gpus" /></label>
                   <button type="button" data-act="consent">I consent — donate to this need</button>
                 </div>`
          }
          <pre class="muted msg"></pre>
        </article>`;
      })
      .join("");

    poolEl.querySelectorAll("button[data-act]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const card = btn.closest(".card");
        const id = card.dataset.id;
        const msg = card.querySelector(".msg");
        msg.textContent = "…";
        if (btn.dataset.act === "consent") {
          const body = {
            cores: Number(card.querySelector('[data-f="cores"]').value || 1),
            memory_mb: Number(card.querySelector('[data-f="memory_mb"]').value || 1024),
            gpus: Number(card.querySelector('[data-f="gpus"]').value || 0),
          };
          const resp = await fetch(`/api/requests/${id}/consent`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          });
          const data = await resp.json();
          msg.textContent = resp.ok
            ? `Consent recorded. Run Worker.bat and enter username "${me.username}" when asked.`
            : data.error || "failed";
          if (resp.ok) loadPool();
        } else if (btn.dataset.act === "submit") {
          const resp = await fetch(`/api/requests/${id}/submit`, { method: "POST" });
          const data = await resp.json();
          msg.textContent = resp.ok
            ? `Submitted job ${data.job?.job_id || ""} (${data.job?.tasks || "?"} tasks)`
            : data.error || "submit failed";
          if (resp.ok) loadPool();
        }
      });
    });
  }

  document.getElementById("reqForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const body = Object.fromEntries(fd.entries());
    body.chunks = Number(body.chunks || 8);
    const msg = document.getElementById("reqMsg");
    msg.textContent = "…";
    const r = await fetch("/api/requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const d = await r.json();
    msg.textContent = r.ok ? `Posted ${d.request.id}` : d.error || "failed";
    if (r.ok) {
      e.target.reset();
      showTab("pool");
    }
  });

  function bar(label, value, max) {
    const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0;
    return `<div class="bar-row"><span>${esc(label)}</span><div class="bar"><span style="width:${pct}%"></span></div><span>${value}</span></div>`;
  }

  async function loadAnalytics() {
    const r = await fetch("/api/analytics");
    const d = await r.json();
    const cells = [
      ["Users", d.users],
      ["Open needs", d.requests_open],
      ["Fulfilled", d.requests_fulfilled],
      ["Consents", d.consents_accepted],
      ["Donors", d.unique_donors],
      ["Live workers", d.live_workers],
      ["Offered cores", d.offered_cores],
      ["Offered MB", d.offered_memory_mb],
    ];
    statsEl.innerHTML = cells
      .map(([k, v]) => `<div class="stat"><div class="n">${esc(v)}</div><div class="muted">${esc(k)}</div></div>`)
      .join("");
    const maxBar = Math.max(d.offered_cores, d.requests_open + d.requests_fulfilled, d.consents_accepted, 1);
    chartsEl.innerHTML =
      bar("Open requests", d.requests_open, maxBar) +
      bar("Fulfilled", d.requests_fulfilled, maxBar) +
      bar("Consents", d.consents_accepted, maxBar) +
      bar("Cores offered", d.offered_cores, maxBar);
    recentEl.innerHTML = (d.recent_requests || [])
      .map(
        (req) => `<article class="card">
        <h3>${esc(req.title)}</h3>
        <p class="muted">${esc(req.requester_name)} · ${esc(req.status)} · consents ${req.consent_count}` +
          (req.job_id ? ` · job ${esc(req.job_id)}` : "") +
          `</p></article>`
      )
      .join("") || `<p class="muted">No requests yet</p>`;
  }

  loadMe().then(() => showTab("pool"));
})();
