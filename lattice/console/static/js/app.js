(() => {
  const poolEl = document.getElementById("pool");
  const statsEl = document.getElementById("stats");
  const chartsEl = document.getElementById("charts");
  const recentEl = document.getElementById("recent");
  const liveEl = document.getElementById("liveHint");
  const nameEl = document.getElementById("displayName");
  let tab = "pool";
  let poolSig = "";
  let analyticsSig = "";
  const POLL_MS = 2000;
  const NAME_KEY = "lattice_display_name";

  nameEl.value = localStorage.getItem(NAME_KEY) || "";
  nameEl.addEventListener("change", () => {
    localStorage.setItem(NAME_KEY, nameEl.value.trim());
  });
  nameEl.addEventListener("blur", () => {
    localStorage.setItem(NAME_KEY, nameEl.value.trim());
  });

  function myName() {
    return (nameEl.value || "").trim();
  }

  function requireName() {
    const n = myName();
    if (n.length < 2) {
      alert("Enter your name at the top first (min 2 characters).");
      nameEl.focus();
      return null;
    }
    localStorage.setItem(NAME_KEY, n);
    return n;
  }

  function showTab(name) {
    tab = name;
    document.querySelectorAll(".tab").forEach((el) => el.classList.add("hidden"));
    document.getElementById(`tab-${name}`)?.classList.remove("hidden");
    document.querySelectorAll("nav a[data-tab]").forEach((a) => {
      a.classList.toggle("active", a.dataset.tab === name);
    });
    if (name === "pool") loadPool(true);
    if (name === "analytics") loadAnalytics(true);
  }

  document.querySelectorAll("nav a[data-tab]").forEach((a) => {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      showTab(a.dataset.tab);
    });
  });

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
    );
  }

  function typingInPool() {
    const el = document.activeElement;
    return Boolean(el && poolEl.contains(el) && (el.tagName === "INPUT" || el.tagName === "TEXTAREA"));
  }

  function renderPool(rows, recent) {
    const open = rows || [];
    const done = (recent || []).filter((r) => r.status !== "open").slice(0, 5);
    const me = myName().toLowerCase();
    let html = "";
    if (!open.length) {
      html += `<p class="muted">No open requests right now. Create one under New request — this list updates live.</p>`;
    } else {
      html += open
        .map((req) => {
          const mine = me && String(req.requester_name || "").toLowerCase() === me;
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
              ? `<button type="button" data-act="submit"${req.consent_count < 1 ? " disabled" : ""}>Submit to engine</button>`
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
    }
    if (done.length) {
      html += `<h2 class="sub">Recently fulfilled</h2>`;
      html += done
        .map(
          (req) => `<article class="card dim">
          <h3>${esc(req.title)}</h3>
          <p class="muted">${esc(req.requester_name)} · ${esc(req.status)} · consents ${req.consent_count}` +
            (req.job_id ? ` · job ${esc(req.job_id)}` : "") +
            `</p></article>`
        )
        .join("");
    }
    poolEl.innerHTML = html;

    poolEl.querySelectorAll("button[data-act]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const username = requireName();
        if (!username) return;
        const card = btn.closest(".card");
        const id = card.dataset.id;
        const msg = card.querySelector(".msg");
        msg.textContent = "…";
        if (btn.dataset.act === "consent") {
          const body = {
            username,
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
            ? `Consent recorded. Run Worker.bat and enter username "${username}" when asked.`
            : data.error || "failed";
          if (resp.ok) {
            poolSig = "";
            loadPool(true);
          }
        } else if (btn.dataset.act === "submit") {
          const resp = await fetch(`/api/requests/${id}/submit`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ username }),
          });
          const data = await resp.json();
          msg.textContent = resp.ok
            ? `Submitted job ${data.job?.job_id || ""} (${data.job?.tasks || "?"} tasks). Watch Topology for traffic.`
            : data.error || "submit failed";
          if (resp.ok) {
            poolSig = "";
            loadPool(true);
          }
        }
      });
    });
  }

  async function loadPool(force) {
    try {
      const [openR, allR] = await Promise.all([
        fetch("/api/requests?status=open"),
        fetch("/api/requests"),
      ]);
      const openD = await openR.json();
      const allD = await allR.json();
      const rows = openD.requests || [];
      const recent = allD.requests || [];
      const sig = JSON.stringify({
        open: rows.map((r) => [r.id, r.consent_count, r.status, (r.consents || []).map((c) => [c.id, c.worker_id])]),
        recent: recent.slice(0, 8).map((r) => [r.id, r.status, r.job_id, r.consent_count]),
        me: myName().toLowerCase(),
      });
      if (!force && sig === poolSig) {
        if (liveEl) liveEl.textContent = "Live · up to date";
        return;
      }
      if (!force && typingInPool()) {
        if (liveEl) liveEl.textContent = "Live · waiting (editing)";
        return;
      }
      poolSig = sig;
      renderPool(rows, recent);
      if (liveEl) liveEl.textContent = "Live · updated just now";
    } catch (e) {
      if (liveEl) liveEl.textContent = "Live · reconnecting…";
    }
  }

  document.getElementById("reqForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const username = requireName();
    if (!username) return;
    const fd = new FormData(e.target);
    const body = Object.fromEntries(fd.entries());
    body.chunks = Number(body.chunks || 8);
    body.username = username;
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
      poolSig = "";
      showTab("pool");
    }
  });

  function bar(label, value, max) {
    const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0;
    return `<div class="bar-row"><span>${esc(label)}</span><div class="bar"><span style="width:${pct}%"></span></div><span>${value}</span></div>`;
  }

  async function loadAnalytics(force) {
    try {
      const r = await fetch("/api/analytics");
      const d = await r.json();
      const sig = JSON.stringify(d);
      if (!force && sig === analyticsSig) return;
      analyticsSig = sig;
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
    } catch (_) {
      /* ignore */
    }
  }

  function tick() {
    if (document.hidden) return;
    if (tab === "pool") loadPool(false);
    else if (tab === "analytics") loadAnalytics(false);
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) tick();
  });

  nameEl.addEventListener("input", () => {
    poolSig = "";
  });

  showTab("pool");
  setInterval(tick, POLL_MS);
})();
