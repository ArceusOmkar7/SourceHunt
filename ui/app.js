(() => {
  "use strict";

  /* ---------- helpers ---------- */
  const SVG_NS = "http://www.w3.org/2000/svg";
  const $ = (sel, root = document) => root.querySelector(sel);

  // All dynamic content goes through textContent / text nodes: supplier data comes from the open web.
  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else if (v === true) n.setAttribute(k, "");
      else n.setAttribute(k, v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      n.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return n;
  }

  function icon(name) {
    const s = document.createElementNS(SVG_NS, "svg");
    s.setAttribute("class", "i");
    s.setAttribute("aria-hidden", "true");
    const u = document.createElementNS(SVG_NS, "use");
    u.setAttribute("href", `#i-${name}`);
    s.append(u);
    return s;
  }

  async function api(path, opts) {
    let res;
    try {
      res = await fetch(path, opts);
    } catch {
      throw new Error("Cannot reach the server. Check that it is running, then reload.");
    }
    if (!res.ok) {
      let detail = "";
      try { detail = (await res.json()).detail; } catch { /* not JSON */ }
      throw new Error(typeof detail === "string" && detail ? detail : `The server returned an error (${res.status}).`);
    }
    return res.json();
  }

  const safeHref = (u) => {
    try {
      const x = new URL(u);
      return x.protocol === "http:" || x.protocol === "https:" ? x.href : null;
    } catch { return null; }
  };
  const domain = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return ""; } };

  function ago(iso) {
    const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)} min ago`;
    if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
    return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  }
  const clock = (iso) => new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const day = (iso) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

  /* ---------- state ---------- */
  const state = {
    view: "search",  // search | saved | data
    runs: [],
    health: null,
    runId: null,
    run: null,
    results: null,
    selected: null,
    filter: "all",   // all | verified | claimed | none
    tab: "certs",    // certs | score | about
    pending: null,   // { text, kind } while the server waits for an answer to a clarifying question
    flash: null,     // { supplierId, kind, text } result of the last supplier-reply check
    locations: new Map(),
    timer: null,
  };

  const MODE_TEXT = {
    strict: "this city and nearby only",
    rank: "this city first, then all India",
    any: "anywhere in India",
  };

  const STEPS = [
    { id: "understand", title: "Understand the request", nodes: ["parse", "qco"] },
    { id: "discover", title: "Find and adapt the supplier search", nodes: ["discovery", "adaptive"] },
    { id: "certs", title: "Check certificates", nodes: ["rank", "certification"] },
    { id: "recommend", title: "Rank and recommend", nodes: ["recommend"] },
  ];

  const FILTERS = {
    all: () => true,
    verified: (s) => s.certifications.some((c) => c.status === "verified"),
    claimed: (s) => s.certifications.length > 0 && !s.certifications.some((c) => c.status === "verified"),
    none: (s) => s.certifications.length === 0,
  };

  /* ---------- certificate vocabulary (one place, used everywhere) ---------- */
  function certView(c) {
    if (c.status === "verified") return { label: c.method?.startsWith("manual_") ? "Verified by you" : "Verified", tone: "ok", level: 3 };
    if (c.status === "mismatch") return { label: "Problem found", tone: "bad", level: 1 };
    if (c.method === "bis_manual" || c.method === "nabl_manual") return { label: "Not verified", tone: "neutral", level: 1 };
    if (c.status === "unverifiable") return { label: "Not verified", tone: "neutral", level: 1 };
    if (c.issuer_accredited === 1) return { label: "Issuer accredited", tone: "info", level: 2 };
    return { label: "Claimed", tone: "neutral", level: 1 };
  }

  const METHOD_TEXT = {
    manual_iso: "IAF CertSearch · checked by you",
    manual_bis: "BIS · checked by you",
    manual_nabl: "NABL · checked by you",
    iaf_api: "IAF CertSearch",
    iaf_browser: "IAF CertSearch website · automatic check",
    marketplace_index: "Indexed marketplace listing · claim only",
    iaf_bulk: "IAF CertSearch (bulk match)",
    nabl_live: "NABL website (nabl-india.org)",
    nabcb_list: "NABCB list of accredited bodies",
    nabl_list: "NABL list of accredited labs",
    certipedia: "TÜV Rheinland Certipedia",
    bis_manual: "BIS (manual check needed)",
    nabl_manual: "NABL portal (manual check needed)",
    no_route: "no automatic check exists",
  };

  function ladder(level) {
    return el("span", { class: "ladder", "aria-hidden": "true" },
      [1, 2, 3].map((n) => el("i", { class: n <= level ? "on" : "" })));
  }

  function statusChip(c, withStandard) {
    const v = certView(c);
    return el("span", { class: `chip tone-${v.tone}` },
      withStandard ? el("span", { class: "chip-std" }, c.standard.length > 24 ? `${c.standard.slice(0, 23)}…` : c.standard) : null,
      el("span", {}, ladder(v.level), v.label));
  }

  /* ---------- top bar ---------- */
  function renderChrome() {
    const titles = { search: "Find your next supplier.", saved: "Pick up where you left off.", data: "Your sources, connected." };
    $("#page-title").textContent = titles[state.view];
    $("#breadcrumb-title").textContent = { search: "Discover suppliers", saved: "Saved searches", data: "Data sources" }[state.view];
    $("#page-description").textContent = { search: "Discover manufacturers, compare the evidence, and connect directly.", saved: "Your previous searches and supplier shortlists, all in one place.", data: "Manage the sources behind your supplier research." }[state.view];
    $("#searchbar").hidden = state.view !== "search";
    for (const [v, id] of [["search", "#tab-search"], ["saved", "#tab-saved"], ["data", "#tab-data"]]) {
      const a = $(id);
      if (v === state.view) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    }
  }

  function showBanner(text) {
    $("#banner").replaceChildren(icon("alert"), el("span", {}, text));
  }

  function renderSources() {
    const host = $("#sources");
    host.replaceChildren();
    const h = state.health;
    if (!h) return;
    const src = h.sources || {};
    const up = h.ollama_reachable && h.model_installed;
    const item = (label, on, title) => el("li", { class: on === true ? "is-on" : on === false ? "is-off" : "", title }, label);
    host.append(
      item(up ? "Model online" : "Model offline", up, h.model || ""),
      item(src.nabl_live ? "NABL live" : "NABL manual", src.nabl_live ? true : null, "Lab accreditation checked on nabl-india.org"),
      item(src.certipedia ? "Certipedia on" : "Certipedia off", src.certipedia ? true : null, "TÜV Rheinland certificate database"));
  }

  async function loadHealth() {
    try {
      state.health = await api("/health");
      $("#banner").replaceChildren();
      if (!state.health.ollama_reachable || !state.health.model_installed) {
        const where = state.health.llm_provider === "openai" ? "the language model API" : "Ollama";
        showBanner(!state.health.ollama_reachable
          ? `The language model (${where}) is not reachable. Searches will fail until it is running.`
          : `The model "${state.health.model}" is not available from ${where}.`);
      }
    } catch (err) {
      state.health = null;
      showBanner(err.message);
    }
    renderSources();
  }

  /* ---------- reference data + IAF bulk match ---------- */
  async function refreshReference() {
    const btn = $("#ref-update");
    if (!btn) return;
    btn.disabled = true;
    btn.replaceChildren(icon("refresh"), "Updating…");
    let msg;
    try {
      const res = await api("/admin/refresh/all", { method: "POST" });
      const names = { nabcb: "NABCB", bis: "BIS" };
      const parts = [];
      if (res.refreshed.length) parts.push(`Updated ${res.refreshed.map((r) => names[r.kind]).join(" and ")} just now.`);
      for (const e of res.errors || []) parts.push(`Could not update ${names[e.kind]}: ${e.message} The old list was kept.`);
      msg = parts.join(" ");
      await loadHealth();
    } catch (err) {
      msg = `Update failed: ${err.message} Existing data was kept.`;
    }
    if (state.view === "data") { renderView(); const n = $("#ref-note"); if (n) n.textContent = msg; }
  }

  async function loadIafResults(file) {
    if (!file) return;
    const note = $("#iaf-note");
    const btn = $("#iaf-load");
    if (btn) btn.disabled = true;
    if (note) note.textContent = `Reading ${file.name}…`;
    const form = new FormData();
    form.append("file", file);
    let text;
    try {
      const q = state.runId ? `?run_id=${state.runId}` : "";
      const s = await api(`/iaf-import${q}`, { method: "POST", body: form });
      const parts = [`Read ${s.rows} row${s.rows === 1 ? "" : "s"} for ${s.matched_suppliers} of your suppliers.`];
      if (s.verified) parts.push(`${s.verified} certificate${s.verified === 1 ? "" : "s"} verified${s.added ? ` (${s.added} newly found)` : ""}.`);
      if (s.problems) parts.push(`${s.problems} suspended, withdrawn or expired.`);
      if (s.company_only) parts.push(`${s.company_only} matched by name only, with no certificate number.`);
      if (s.unmatched && s.unmatched.length) parts.push(`${s.unmatched.length} name${s.unmatched.length === 1 ? "" : "s"} in the file did not match a saved supplier.`);
      if (!s.rows) parts.splice(0, parts.length, "No rows could be read. Check that this is the Companies list exported from IAF CertSearch.");
      text = parts.join(" ");
    } catch (err) {
      text = `Could not load the file: ${err.message}`;
    }
    $("#iaf-file").value = "";
    const n2 = $("#iaf-note"), b2 = $("#iaf-load");
    if (n2) n2.textContent = text;
    if (b2) b2.disabled = false;
  }

  async function reloadResults() {
    const id = state.runId;
    const res = await api(`/runs/${id}/results`);
    if (state.runId !== id) return;
    state.results = res;
    renderView();
  }

  async function loadRuns() {
    try { state.runs = await api("/runs"); } catch { state.runs = []; }
    if (state.view === "saved" || (state.view === "search" && !state.runId)) renderView();
  }

  /* ---------- routing + polling ---------- */
  function stopPoll() { if (state.timer) { clearTimeout(state.timer); state.timer = null; } }

  function routeFromHash() {
    const h = location.hash;
    const m = /^#run=(\d+)$/.exec(h);
    if (m) { state.view = "search"; openRun(Number(m[1])); return; }
    stopPoll();
    Object.assign(state, { runId: null, run: null, results: null, selected: null, flash: null, filter: "all" });
    if (h === "#saved") { state.view = "saved"; renderView(); loadRuns(); }
    else if (h === "#data") { state.view = "data"; renderView(); loadHealth().then(() => { if (state.view === "data") renderView(); }); }
    else { state.view = "search"; renderView(); }
  }

  function goSearch() {
    state.pending = null;
    setMessage("");
    $("#q").placeholder = "What are you looking for? e.g. steel rods";
    if (location.hash && location.hash !== "#") location.hash = "";
    else { routeFromHash(); $("#q").focus(); }
  }

  async function openRun(id) {
    stopPoll();
    Object.assign(state, { cardPage: 1, runId: id, run: null, results: null, selected: null, flash: null, filter: "all" });
    renderView();
    await refreshRun(id);
  }

  async function refreshRun(id) {
    let run;
    try { run = await api(`/runs/${id}`); }
    catch (err) {
      if (state.runId !== id) return;
      state.run = { status: "failed", error: err.message, events: [] };
      renderView();
      return;
    }
    if (state.runId !== id) return;
    state.run = run;
    if (run.status === "done" || run.status === "failed") {
      try {
        state.results = await api(`/runs/${id}/results`);
        if (state.runId !== id) return;
        if (state.results.order) {
          $("#q").value = state.results.order.product || "";
          $("#location").value = state.results.order.city || "";
        }
        const rec = state.results.recommendation;
        state.selected = (rec && rec.best_supplier_id) || (state.results.suppliers[0] && state.results.suppliers[0].supplier_id) || null;
      } catch (err) {
        state.run = { ...run, status: "failed", error: err.message };
      }
      if (state.runId !== id) return;
      renderView();
      loadRuns();
      loadHealth();
      return;
    }
    renderView();
    state.timer = setTimeout(() => refreshRun(id), 2500);
  }

  /* ---------- search form ---------- */
  function setMessage(text, kind) {
    const m = $("#form-msg");
    m.textContent = text || "";
    m.className = `form-msg${kind ? ` is-${kind}` : ""}`;
  }

  async function onSubmit(e) {
    e.preventDefault();
    const input = $("#q");
    const answer = input.value.trim();
    if (answer.length < 2) {
      setMessage("Enter a product, for example “steel rods”.", "error");
      input.focus();
      return;
    }
    const locationInput = $("#location");
    const place = locationInput.value.trim();
    if (!place) {
      setMessage("Enter a location, for example Vadodara.", "error");
      locationInput.focus();
      return;
    }
    const message = `${answer} in ${place}`;
    const go = $("#go");
    go.disabled = true;
    go.replaceChildren("Understanding request…");
    setMessage("");
    try {
      const res = await api("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, history: [], mode: "strict" }),
      });
      if (res.type === "clarify") {
        state.pending = null;
        setMessage(res.question, "question");
        (/city/i.test(res.question) ? locationInput : input).focus();
      } else {
        state.pending = null;
        input.placeholder = "What are you looking for? e.g. steel rods";
        await loadRuns();
        location.hash = `#run=${res.run_id}`;
      }
    } catch (err) {
      setMessage(err.message, "error");
    } finally {
      go.disabled = false;
      go.replaceChildren(icon("search"), "Search suppliers");
    }
  }

  /* ---------- views ---------- */
  function renderView() {
    document.body.classList.toggle("has-results", state.view === "search" && !!state.results);
    renderChrome();
    const view = $("#view");
    view.replaceChildren();
    if (state.view === "saved") { view.append(renderSaved()); return; }
    if (state.view === "data") { view.append(renderData()); return; }
    if (!state.runId) { view.append(renderStart()); return; }
    const run = state.run;
    view.append(renderRunHead());
    if (!run) { view.append(el("p", { class: "progress-note" }, "Loading…")); return; }
    if (run.status === "failed") view.append(renderFailure(run));
    if (state.results) {
      view.append(renderAdaptive(state.results), renderTiles(state.results), renderLayout(state.results));
    } else if (run.status !== "failed") {
      view.append(renderProgress(run));
    }
    if (run.events && run.events.length) view.append(el("div", { style: "margin-top:20px" }, renderLog(run.events)));
    if (state.results) { renderDetail(); renderSupplierMap(); }
  }

  /* start view: what each check can prove */
  function renderAdaptive(results) {
    const report = results.adaptive_search;
    if (!report || ["disabled", "sufficient"].includes(report.outcome)) return document.createDocumentFragment();
    const offer = report.expansion_offer;
    const note = el("p", { class:"fine", role:"status", "aria-live":"polite" });
    const title = report.outcome === "recovered" ? "Adaptive search improved your shortlist" : "Adaptive search completed";
    const count = report.after.relevant;
    const summary = report.outcome === "unavailable" ? "The search provider was unavailable during recovery. Your existing shortlist and requested location were retained." : `Found ${count} relevant supplier${count === 1 ? "" : "s"} after ${report.attempts.length} additional searches. The requested location was kept unchanged.`;
    const buttons = [];
    async function decide(approved) {
      buttons.forEach((b)=>{b.disabled=true;});
      note.textContent = approved ? "Starting a separate search across India…" : "Keeping your requested area…";
      try {
        const result = await api(`/runs/${results.run.id}/location-decision`, { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({approved}) });
        if (result.type === "started") location.hash = `#run=${result.run_id}`;
        else await reloadResults();
      } catch(error) { note.textContent=error.message; buttons.forEach((b)=>{b.disabled=false;}); }
    }
    if (offer?.status === "pending") {
      buttons.push(el("button",{type:"button",class:"btn btn-primary btn-small",onclick:()=>decide(true)},"Search across India"),
        el("button",{type:"button",class:"btn btn-small",onclick:()=>decide(false)},"Keep current area"));
    }
    return el("section", {class:"adaptive-recovery", "aria-label":"Adaptive search summary"},
      el("div",{},el("h3",{},title),el("p",{},summary),
        offer?.status === "pending" ? el("p",{class:"expansion-question"},offer.message) : null,
        offer?.status === "declined" ? el("p",{class:"fine"},"You chose to keep the current area.") : null,
        offer?.status === "approved" ? el("a",{href:`#run=${offer.run_id}`,class:"text-link"},"Open the approved wider search",icon("arrow")) : null),
      buttons.length ? el("div",{class:"adaptive-actions"},buttons) : null,note);
  }

  function renderStart() {
    const recent = state.runs.slice(0, 5);
    return el("section", { class: "start", "aria-label": "Start discovering suppliers" },
      el("div", { class: "suggestions" }, el("span", {}, "Try a search"),
        ["steel rods in Vadodara", "forged flanges in Jamnagar", "TMT bars in Rajkot"].map((text) =>
          el("button", { class: "example", type: "button", onclick: () => { const [product, city] = text.split(" in "); $("#q").value = product; $("#location").value = city || ""; $("#q").focus(); } }, text, icon("arrow")))),
      el("section", { class: "discovery-intro" },
        el("div", { class: "intro-copy" }, el("h2", {}, "A shorter path to the right manufacturer."),
          el("p", {}, "Start with what you need. Get a ranked shortlist with real product details, source links, and published contact information."),
          el("a", { class: "text-link", href: "#data" }, "See where the data comes from", icon("arrow"))),
        el("ol", { class: "workflow" },
          el("li", {}, icon("search"), el("div", {}, el("h3", {}, "Tell us what you need"), el("p", {}, "A product, a city, and a little context."))),
          el("li", {}, icon("grid"), el("div", {}, el("h3", {}, "Explore your shortlist"), el("p", {}, "Compare capabilities and certificate evidence."))),
          el("li", {}, icon("phone"), el("div", {}, el("h3", {}, "Talk to the seller"), el("p", {}, "Open an email or call a published business number."))))),
      el("section", { class: "panel recent-panel" },
        el("div", { class: "panel-head" }, el("h2", {}, "Recent searches"), el("a", { href: "#saved", class: "text-link" }, "View all", icon("arrow"))),
        recent.length ? el("ul", { class: "recent-list" }, recent.map((r) => el("li", {},
          el("span", { class: "recent-icon" }, icon("search")),
          el("button", { class: "recent-search", type: "button", onclick: () => { location.hash = `#run=${r.id}`; } }, r.order_text, el("small", {}, `Started ${ago(r.created_at)}`)),
          el("span", { class: `run-status ${r.status === "done" ? "is-done" : r.status === "failed" ? "is-failed" : ""}` }, r.status === "done" ? "Completed" : r.status === "failed" ? "Failed" : "In progress"),
          el("button", { class: "open-search", type: "button", "aria-label": `Open ${r.order_text}`, onclick: () => { location.hash = `#run=${r.id}`; } }, icon("arrow")))))
          : el("div", { class: "empty-searches" }, icon("bookmark"), el("div", {}, el("h3", {}, "Your next connection starts here"), el("p", {}, "Run your first search and your supplier shortlists will appear here.")))));
  }

  /* saved searches */
  function renderSaved() {
    const rows = state.runs;
    const chip = (r) => {
      const tone = r.status === "done" ? "ok" : r.status === "failed" ? "bad" : "info";
      const label = r.status === "done" ? "Done" : r.status === "failed" ? "Failed" : "Running";
      return el("span", { class: `chip tone-${tone}` }, el("span", {}, label));
    };
    return el("section", { class: "panel", "aria-label": "Saved searches" },
      el("div", { class: "panel-head" }, el("h2", {}, `Searches (${rows.length})`), el("span", { class: "panel-note" }, "Results are kept, so you can reopen a search without repeating it.")),
      rows.length
        ? el("div", { class: "table-wrap" }, el("table", { class: "grid" },
          el("thead", {}, el("tr", {}, ["Search", "Status", "Started", ""].map((x, i) => el("th", { scope: "col" }, x || el("span", { class: "visually-hidden" }, "Action"))))),
          el("tbody", {}, rows.map((r) => el("tr", {},
            el("td", {}, el("button", { class: "link-btn saved-q", type: "button", onclick: () => { location.hash = `#run=${r.id}`; } }, r.order_text)),
            el("td", {}, chip(r)),
            el("td", {}, ago(r.created_at)),
            el("td", {}, el("button", { class: "btn btn-small", type: "button", onclick: () => { location.hash = `#run=${r.id}`; } }, "Open")))))))
        : el("p", { class: "fine", style: "padding:18px" }, "No searches yet. Use the Search tab to start one."));
  }

  /* reference data */
  async function connectIAF(action) {
    const note = $("#iaf-browser-note");
    const buttons = document.querySelectorAll("[data-iaf-control]");
    buttons.forEach((button) => { button.disabled = true; });
    if (note) note.textContent = action === "connect" ? "Opening the IAF browser. Sign in there and complete OTP if requested." : "Checking the IAF login…";
    try {
      const result = await api(`/iaf-browser/${action}`, { method: "POST" });
      if (state.health) state.health.iaf_browser = result;
      if (state.view === "data") renderView();
    } catch (error) {
      if (note) note.textContent = error.message;
    } finally {
      buttons.forEach((button) => { button.disabled = false; });
    }
  }

  async function checkCurrentIAF() {
    const button = $("#iaf-current-check"), note = $("#iaf-browser-note");
    button.disabled = true;
    note.textContent = "Checking the top suppliers on IAF. This can take a few minutes…";
    try {
      const result = await api(`/runs/${state.runId}/iaf-browser-check`, { method: "POST" });
      state.results = result.results;
      note.textContent = result.checks.map((check) => `${check.supplier}: ${check.detail}`).join(" ");
    } catch (error) { note.textContent = error.message; }
    finally { button.disabled = false; }
  }

  function renderData() {
    const h = state.health;
    if (!h) return el("p", { class: "fine" }, "Loading the status of the reference data…");
    const t = h.tables;
    const src = h.sources || {};
    const meta = h.meta || {};
    const browser = h.iaf_browser || { enabled: false, status: "disabled" };
    const mode = (text, kind) => el("span", { class: `mode${kind ? ` is-${kind}` : ""}` }, text);
    const row = (name, proves, status, badge) => el("tr", {}, el("td", {}, name), el("td", {}, proves), el("td", {}, status), el("td", {}, badge));
    const when = ["nabcb", "bis"].filter((k) => meta[k]).map((k) => `${k === "bis" ? "BIS" : "NABCB"} ${ago(meta[k].fetched_at)}`);
    const notes = [];
    if (when.length) notes.push(`Updated: ${when.join(", ")}. Source: nabcb.qci.org.in, bis.gov.in.`);
    if (src.marketplace_leads) notes.push("IndiaMART seller names are discovered through indexed web results; supplier websites supply the details.");
    notes.push(`${t.suppliers} supplier${t.suppliers === 1 ? "" : "s"} saved.`);
    return el("div", { class: "stack" },
      el("section", { class: "panel no-api" },
        el("div", { class: "panel-head" }, el("h2", {}, "IAF verification without an API"), el("span", { class: `mode${browser.status === "ready" ? " is-auto" : ""}` }, browser.status === "ready" ? "Connected" : "Connect your account")),
        el("div", { class: "no-api-body" },
          el("p", {}, "Connect your IAF account to check your top suppliers during each search. The app matches the company and location, then saves active certificate details and source links."),
          el("p", { class: "fine" }, "Sign in in the separate IAF browser and complete OTP if requested. Your login session stays on this computer. If it expires, checks pause until you reconnect."),
          el("div", { class: "ref-actions" },
            el("button", { type: "button", class: "btn btn-primary btn-small", "data-iaf-control": "connect", disabled: !browser.enabled, onclick: () => connectIAF("connect") }, "Connect IAF"),
            el("button", { type: "button", class: "btn btn-small", "data-iaf-control": "check", disabled: !browser.enabled, onclick: () => connectIAF("check-session") }, "Check connection")),
          state.runId ? el("button", { id: "iaf-current-check", type: "button", class: "btn btn-small", disabled: !browser.enabled, onclick: checkCurrentIAF }, "Check current suppliers on IAF") : null,
          el("p", { id: "iaf-browser-note", class: "fine", role: "status", "aria-live": "polite" }, browser.enabled ? browser.detail : "Browser verification is disabled. Enable IAF_BROWSER_ENABLED in the local server configuration."),
          el("p", { class: "fine" }, "The published free plan includes 10 company profiles per month, capped at 30 per year, with 7-day access. Search suggestions are free; opening a profile uses the allowance. Your account shows the current limits."),
          el("a", { class: "btn btn-primary btn-small", href: "https://www.iafcertsearch.org", target: "_blank", rel: "noopener noreferrer" }, "Open IAF CertSearch", icon("external")),
          el("a", { class: "text-link", href: "https://www.iafcertsearch.org/plans", target: "_blank", rel: "noopener noreferrer" }, "Check current access limits", icon("arrow")),
          el("p", { class: "fine" }, "Bulk matching and exports require eligible paid access. An IAF search suggestion alone does not verify a certificate. Certipedia can independently check certificates issued by TÜV Rheinland."))),
      el("section", { class: "panel" },
        el("div", { class: "panel-head" }, el("h2", {}, "IndiaMART & supplier leads")),
        el("div", { class: "no-api-body" },
          el("p", {}, "IndiaMART storefront names found in web-search results help discover suppliers. We then read the company’s own website for products and published contacts."),
          el("p", { class: "fine" }, "Have a supplier list you collected or have permission to use? Import it as CSV to include those companies in future searches. Imported leads are unverified until their websites are checked."),
          el("p", { class: "fine" }, "CSV columns: name (required), city, state, website, email, phone. IndiaMART’s seller CRM API is for your incoming enquiries, rather than a supplier-directory feed."),
          el("button", { class: "btn btn-small", type: "button", onclick: () => $("#leads-file").click() }, icon("upload"), "Import supplier leads"),
          el("p", { id: "leads-note", class: "fine", role: "status", "aria-live": "polite" }))),
      el("section", { class: "panel", "aria-label": "Checks and data sources" },
        el("div", { class: "panel-head" }, el("h2", {}, "Checks and data sources")),
        el("div", { class: "table-wrap" }, el("table", { class: "grid" },
          el("thead", {}, el("tr", {}, ["Source", "Confirms", "Status", "Mode"].map((x) => el("th", { scope: "col" }, x)))),
          el("tbody", {},
            row("NABCB list", "Issuer of an ISO certificate is accredited in India.", t.nabcb_bodies ? `${t.nabcb_bodies} bodies saved` : "Not loaded", t.nabcb_bodies ? mode("Automatic", "auto") : mode("Not loaded", "warn")),
            row("BIS products", "Product is under a Quality Control Order.", t.qco_products ? `${t.qco_products} products saved; licences are checked by hand` : "Not loaded", t.qco_products ? mode("Manual", "warn") : mode("Not loaded", "warn")),
            row("NABL", "A lab is accredited, by number or name.", src.nabl_live ? "Live check on nabl-india.org" : t.nabl_labs ? `${t.nabl_labs} labs saved` : "Manual lookup", src.nabl_live ? mode("Automatic", "auto") : mode("Manual", "warn")),
            row("TÜV Rheinland Certipedia", "ISO and IATF certificates from TÜV Rheinland.", src.certipedia ? "Live check, no credits used" : "Off", src.certipedia ? mode("Automatic", "auto") : mode("Off", "off")),
            row("IAF CertSearch", "ISO certificates from accredited bodies.", browser.enabled ? browser.detail : h.iaf_configured ? `${h.iaf_credits_left.month} API credits left this month` : "Website lookup — no API needed", browser.enabled ? mode(browser.status === "ready" ? "Connected" : "Needs attention", browser.status === "ready" ? "auto" : "warn") : h.iaf_configured ? mode("Automatic", "auto") : mode("Website lookup"))))),
        el("div", { class: "ref-actions" },
          el("button", { class: "btn", id: "ref-update", type: "button", onclick: refreshReference }, icon("refresh"), "Update from official sites")),
        el("p", { class: "ref-note", id: "ref-note", role: "status", "aria-live": "polite" }, notes.join(" "))),
      el("section", { class: "panel", "aria-label": "IAF CertSearch bulk check" },
        el("div", { class: "panel-head" }, el("h2", {}, "Import an IAF export"), el("span", { class: "panel-note" }, "Optional · requires export access")),
        el("ol", { class: "steps-list" },
          el("li", {}, "Download the list of every saved supplier."),
          el("li", {}, "Upload it in IAF CertSearch under Import Company Data, using an account with bulk verification and export access. ",
            el("a", { href: "https://www.iafcertsearch.org", target: "_blank", rel: "noopener noreferrer" }, "Open IAF CertSearch"), "."),
          el("li", {}, "Export IAF's Companies list, then load it here. Matching certificates become verified.")),
        el("div", { class: "ref-actions" },
          el("a", { class: "btn", id: "iaf-download", href: "/iaf-export", download: true }, icon("download"), "Download supplier list"),
          el("button", { class: "btn", id: "iaf-load", type: "button", onclick: () => $("#iaf-file").click() }, icon("upload"), "Load IAF results")),
        el("p", { class: "ref-note", id: "iaf-note", role: "status", "aria-live": "polite" })));
  }

  /* run header */
  function renderRunHead() {
    const run = state.run;
    const order = state.results && state.results.order;
    const title = state.results ? state.results.run.order_text : (state.runs.find((r) => r.id === state.runId) || {}).order_text || `Search ${state.runId}`;
    const parts = [];
    if (order) {
      const where = [order.city, order.state].filter(Boolean).join(", ");
      parts.push(el("span", {}, "Product: ", el("strong", {}, order.product), ". "));
      if (where) parts.push(el("span", {}, "Location: ", el("strong", {}, where), ` (${MODE_TEXT[order.location_mode] || order.location_mode}). `));
      if (order.product_terms && order.product_terms.length) parts.push(el("span", {}, `Also searched as: ${order.product_terms.join(", ")}.`));
    } else if (run && run.status !== "failed") {
      parts.push(el("span", {}, "Working on it. You can leave this page; the search keeps running and appears under Saved searches."));
    }
    return el("section", { class: "run-head", "aria-labelledby": "sum-title" },
      el("h2", { id: "sum-title" }, title),
      parts.length ? el("p", { class: "run-meta" }, parts) : null);
  }

  function renderFailure(run) {
    return el("div", { class: "failure", role: "alert" },
      el("strong", {}, "This search did not finish."),
      el("span", {}, run.error || "An unknown error stopped the run. The activity log below shows the last step reached."));
  }

  function stepModel(run) {
    const events = run.events || [];
    const last = events[events.length - 1];
    let current = 0;
    if (last) {
      // QCO is logged just before discovery begins, so the step after it is already running.
      if (last.node === "qco") current = 1;
      else {
        const idx = STEPS.findIndex((s) => s.nodes.includes(last.node));
        if (idx >= 0) current = idx;
      }
    }
    const detail = (s, i) => {
      const own = events.filter((e) => s.nodes.includes(e.node));
      if (s.id === "discover") {
        const saved = own.filter((e) => e.message.startsWith("SAVED")).length;
        return saved ? `${saved} supplier${saved === 1 ? "" : "s"} read so far` : (i === current ? "Searching and reading websites. The first one can take a couple of minutes." : "");
      }
      const m = own[own.length - 1];
      return m ? m.message : "";
    };
    return STEPS.map((s, i) => {
      let st = i < current ? "done" : i === current ? "active" : "pending";
      if (run.status === "failed" && i === current) st = "failed";
      return { ...s, state: st, detail: detail(s, i) };
    });
  }

  function renderProgress(run) {
    const steps = stepModel(run);
    return el("div", { style: "margin-top:16px" },
      el("ol", { class: "panel steps", "aria-label": "Search progress", "aria-live": "polite" },
        steps.map((s) => el("li", { class: "step", "data-state": s.state },
          el("span", { class: "step-mark" }, s.state === "done" ? icon("check") : null),
          el("div", {},
            el("div", { class: "step-title" }, s.title,
              s.state === "active" ? el("span", { class: "visually-hidden" }, " (in progress)") : null),
            s.detail ? el("div", { class: "step-detail" }, s.detail) : null)))),
      el("p", { class: "progress-note" },
        run.events && run.events.length ? `Started ${ago(run.events[0].ts)}. ` : "",
        "A search usually takes several minutes because each supplier website is read and checked one at a time."));
  }

  /* summary tiles double as table filters */
  function tileCounts(r) {
    const n = (k) => r.suppliers.filter(FILTERS[k]).length;
    return { all: r.suppliers.length, verified: n("verified"), claimed: n("claimed"), none: n("none") };
  }

  function renderTiles(r) {
    const counts = tileCounts(r);
    const defs = [["all", "All suppliers"], ["verified", "Verified certificates"], ["claimed", "Claimed only"], ["none", "No certifications"]];
    return el("div", { class: "tiles", role: "group", "aria-label": "Filter the suppliers" },
      defs.map(([k, label]) => el("button", {
        class: "tile", type: "button", "data-filter": k, "aria-pressed": String(state.filter === k),
        onclick: () => { state.filter = k; state.cardPage = 1; updateTiles(); fillTable(); },
      }, el("span", { class: "tile-k" }, label), el("span", { class: "tile-n num" }, counts[k]))));
  }

  function updateTiles() {
    for (const b of document.querySelectorAll(".tile")) b.setAttribute("aria-pressed", String(b.dataset.filter === state.filter));
  }

  function renderLayout(r) {
    const left = el("div", { class: "col" }, renderResults(r));
    const map = el("section", { id: "supplier-map-panel", class: "panel supplier-map-panel", "aria-label": "Selected supplier location" },
      el("div", { class: "panel-head" }, el("h2", {}, "Supplier location"), el("span", { class: "panel-note" }, "Zoomed view")),
      el("div", { id: "supplier-map-content", class: "supplier-map-content", "aria-live": "polite" }));
    return el("div", { class: "layout with-supplier-map" }, left, el("aside", { class: "results-sidebar", "aria-label": "Supplier map and details" }, map, el("div", { id: "detail" })));
  }

  async function renderSupplierMap() {
    const host = $("#supplier-map-content");
    const supplier = state.results?.suppliers.find((s) => s.supplier_id === state.selected);
    if (!host) return;
    if (!supplier) { host.textContent = "Select a supplier to see its location."; return; }
    const id = supplier.supplier_id;
    if (host.dataset.supplierId === String(id)) return;
    host.dataset.supplierId = id;
    host.replaceChildren(el("p", { class: "map-supplier-name" }, supplier.name), el("p", { class: "map-loading", role: "status" }, "Finding the supplier’s published location…"));
    try {
      if (!state.locations.has(id)) state.locations.set(id, api(`/suppliers/${id}/location`));
      const result = await state.locations.get(id);
      if (!host.isConnected || state.selected !== id || host.dataset.supplierId !== String(id)) return;
      const mapUrl = safeHref(result.embed_url);
      const externalUrl = safeHref(result.maps_url);
      const parsed = mapUrl && new URL(mapUrl);
      const allowed = parsed && ["www.google.com", "maps.google.com", "www.google.co.in", "maps.google.co.in"].includes(parsed.hostname) && parsed.pathname.startsWith("/maps");
      if (!allowed) throw new Error("The map link is unavailable.");
      const published = result.status === "coordinates" || result.status === "supplier_map";
      host.replaceChildren(
        el("div", { class: "map-location-head" }, el("h3", { class: "map-supplier-name" }, supplier.name),
          el("span", { class: `map-location-kind${published ? " is-published" : ""}` }, published ? "Published location" : "Maps search")),
        el("iframe", { class: "supplier-map-frame", title: `Location of ${supplier.name}`, src: mapUrl, loading: "eager", allowfullscreen: true, referrerpolicy: "strict-origin-when-cross-origin" }),
        el("div", { class: "map-location-footer" },
          result.address ? el("p", { class: "map-address" }, result.address) : null,
          !published ? el("p", { class: "map-location-note" }, "An exact pin wasn’t published. This is a business/address search; confirm the location before visiting.") : el("p", { class: "map-location-note" }, "Location published by the supplier. Confirm the destination before visiting."),
          el("div", { class: "map-location-links" },
            externalUrl ? el("a", { class: "text-link", href: externalUrl, target: "_blank", rel: "noopener noreferrer" }, "Open in Google Maps", icon("external")) : null,
            safeHref(result.source_url) ? el("a", { class: "text-link", href: safeHref(result.source_url), target: "_blank", rel: "noopener noreferrer" }, "Location source", icon("external")) : null)));
    } catch (err) {
      state.locations.delete(id);
      if (host.isConnected && state.selected === id) {
        const query = [supplier.name, supplier.city, supplier.state, "India"].filter(Boolean).join(", ");
        host.replaceChildren(el("p", { class: "map-supplier-name" }, supplier.name), el("p", { class: "map-location-note" }, "The location lookup is unavailable."),
          el("a", { class: "btn btn-small", href: `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`, target: "_blank", rel: "noopener noreferrer" }, "Search in Google Maps", icon("external")));
      }
    }
  }

  function renderRecommendation(r) {
    const rec = r.recommendation;
    if (!rec) return document.createDocumentFragment();
    const best = rec.best_supplier_id && r.suppliers.find((s) => s.supplier_id === rec.best_supplier_id);
    let left = null;
    let actions = null;
    if (best) {
      const where = [best.city, best.state].filter(Boolean).join(", ");
      const site = safeHref(best.website);
      const certs = best.certifications;
      left = el("div", {},
        el("button", { class: "reco-name", type: "button", onclick: () => select(best.supplier_id, true) }, best.name),
        el("p", { class: "reco-sub" }, [where || "Location not stated", site ? domain(site) : null, `Score ${best.score} of 100`].filter(Boolean).join(" · ")),
        certs.length ? el("div", { class: "chips" }, certs.slice(0, 4).map((c) => statusChip(c, true)),
          certs.length > 4 ? el("span", { class: "none-note" }, `+${certs.length - 4} more`) : null)
          : el("p", { class: "none-note", style: "margin-top:12px" }, "No Certifications found"));
      actions = el("div", { class: "reco-actions" }, contactActions(best),
        el("button", { class: "btn", type: "button", onclick: () => select(best.supplier_id, true) }, "View details"));
    }
    const why = el("div", {}, el("p", { class: "reco-text" }, rec.text),
      el("p", { class: "reco-source" }, rec.source === "llm"
        ? "Explanation written by the language model from the stored facts. The ranking itself is calculated by fixed rules."
        : "Explanation generated from the stored facts. The ranking is calculated by fixed rules."));
    return el("section", { class: "panel reco", "aria-labelledby": "reco-title" },
      el("div", { class: "panel-head" }, el("h2", { id: "reco-title" }, "Recommended: contact first")),
      el("div", { class: "reco-body" }, left, why, actions));
  }

  function renderResults(r) {
    const sort = el("select", { id: "supplier-sort", "aria-label": "Sort suppliers", onchange: (e) => { state.cardSort = e.target.value; state.cardPage = 1; fillTable(); } },
      [["score", "Best match"], ["verified", "Verified certificates first"], ["name", "Company name"]].map(([value, label]) => el("option", { value, selected: (state.cardSort || "score") === value }, label)));
    const place = [r.order?.city, r.order?.state].filter(Boolean).join(", ");
    const wrap = el("section", { class: "supplier-results", "aria-labelledby": "list-title" },
      el("div", { class: "results-toolbar" }, el("div", {}, el("h2", { id: "list-title" }, `${r.suppliers.length} supplier${r.suppliers.length === 1 ? "" : "s"} found`), el("p", {}, r.order?.location_mode !== "strict" ? `Across India${place ? ` · preference: ${place}` : ""}` : place ? `In and around ${place}` : "Matching your search")),
        el("label", { class: "sort-control" }, "Sort by", sort)),
      el("div", { id: "rows", class: "supplier-cards", "aria-label": "Supplier results" }),
      el("div", { id: "supplier-pagination", class: "supplier-pagination" }), renderLegend());
    if (r.excluded_by_location) wrap.append(el("p", { class: "fine excluded-note" }, `${r.excluded_by_location} suppliers outside the requested area were excluded.`));
    queueMicrotask(fillTable);
    return wrap;
  }

  function fillTable() {
    const host = $("#rows");
    if (!host || !state.results) return;
    let rows = state.results.suppliers.filter(FILTERS[state.filter]);
    const verifiedCount = (s) => s.certifications.filter((c) => c.status === "verified").length;
    rows.sort(state.cardSort === "name" ? (a,b) => a.name.localeCompare(b.name) : state.cardSort === "verified" ? (a,b) => verifiedCount(b) - verifiedCount(a) || b.score - a.score : (a,b) => b.score - a.score);
    const pages = Math.max(1, Math.ceil(rows.length / 3));
    state.cardPage = Math.max(1, Math.min(state.cardPage || 1, pages));
    const start = (state.cardPage - 1) * 3;
    host.replaceChildren();
    if (!rows.length) host.append(el("div", { class: "panel empty-cards" }, "No suppliers match this filter. Choose All suppliers or try a different product and location."));
    const best = state.results.recommendation?.best_supplier_id;
    for (const supplier of rows.slice(start, start + 3)) {
      const certificates = supplier.certifications;
      const location = [supplier.city, supplier.state].filter(Boolean).join(", ") || "Location not confirmed";
      const products = (supplier.facts?.product || []).map((f) => f.value);
      const materials = (supplier.facts?.material || []).map((f) => f.value);
      const metric = (label, value) => el("div", {}, el("dt", {}, label), el("dd", {}, value));
      const verified = verifiedCount(supplier);
      host.append(el("article", { class: `supplier-card${supplier.supplier_id === state.selected ? " is-selected" : ""}`, "data-id": supplier.supplier_id },
        el("div", { class: "supplier-card-head" },
          el("span", { class: "supplier-emblem", "aria-hidden": "true" }, icon("grid")),
          el("div", { class: "supplier-identity" },
            el("div", { class: "supplier-name-line" }, el("button", { class: "sup-name", type: "button", "aria-current": supplier.supplier_id === state.selected ? "true" : null, onclick: () => select(supplier.supplier_id, true) }, supplier.name),
              supplier.supplier_id === best ? el("span", { class: "recommend-badge" }, icon("check"), "Best match") : null),
            el("p", { class: "supplier-place" }, icon("pin"), location),
            el("a", { class: "supplier-website", href: safeHref(supplier.website), target: "_blank", rel: "noopener noreferrer" }, domain(supplier.website), icon("external"))),
          el("span", { class: "rank-badge", title: `Rank ${supplier.rank}` }, `#${supplier.rank}`)),
        el("div", { class: "card-certificates" }, certificates.length ? certificates.slice(0,4).map((c) => statusChip(c,true)) : el("span", { class: "none-note" }, "No Certifications found")),
        el("dl", { class: "supplier-metrics" },
          metric("Match score", `${supplier.score} / 100`), metric("Location", LOCATION_TEXT[supplier.breakdown?.location?.status] || supplier.city || "Unknown"),
          metric("Certificates", `${verified} verified · ${certificates.length} listed`)),
        products.length || materials.length ? el("p", { class: "supplier-capabilities" }, products.slice(0,2).join(" · "), products.length && materials.length ? " · " : "", materials.slice(0,2).join(" · ")) : null,
        publishedSupply(supplier),
        el("div", { class: "supplier-card-footer" }, el("button", { class: "profile-link", type: "button", onclick: () => select(supplier.supplier_id,true) }, "View certificates & profile", icon("arrow")), contactActions(supplier))));
    }
    const pagination = $("#supplier-pagination");
    const goto = (page) => { state.cardPage = page; fillTable(); $("#list-title")?.scrollIntoView({block:"start",behavior:"smooth"}); };
    if (pagination) pagination.replaceChildren(el("span", {}, rows.length ? `Showing ${start + 1}–${Math.min(start + 3, rows.length)} of ${rows.length} suppliers` : "0 suppliers"),
      el("nav", { "aria-label": "Supplier pages" }, el("button", { type:"button", disabled:state.cardPage === 1, "aria-label":"Previous page", onclick:()=>goto(state.cardPage-1) }, "Previous"),
        Array.from({length:pages},(_,i)=>el("button", {type:"button", "aria-label":`Page ${i+1}`, "aria-current":state.cardPage===i+1 ? "page" : null, onclick:()=>goto(i+1)},i+1)),
        el("button", {type:"button",disabled:state.cardPage===pages,"aria-label":"Next page",onclick:()=>goto(state.cardPage+1)},"Next")));
  }

  function publishedSupply(supplier) {
    const labels = { capacity: "Production capacity", supply_rate: "Supply rate",
      minimum_order: "Minimum order", lead_time: "Lead time" };
    const figures = (supplier.supply_figures || []).filter((item) => labels[item.field] && safeHref(item.url));
    const first = Object.keys(labels).map((field) => figures.find((item) => item.field === field)).filter(Boolean);
    const extra = figures.filter((item) => !first.includes(item));
    const entries = (items) => el("dl", { class: "supply-grid" }, items.map((item) =>
      el("div", {}, el("dt", {}, labels[item.field]), el("dd", {},
        el("strong", {}, item.value),
        item.product ? el("span", { class: "supply-product" }, item.product) : null,
        el("a", { href: safeHref(item.url), target: "_blank", rel: "noopener noreferrer" }, item.source, " ", icon("external"))))));
    return el("section", { class: "published-supply", "aria-label": "Published supply details" },
      el("h3", {}, "Published supply details"),
      first.length ? entries(first) : el("p", { class: "fine" }, "No supply figures found in the sources checked."),
      extra.length ? el("details", {}, el("summary", {}, "More published figures"), entries(extra)) : null);
  }

  function renderLegend() {
    const row = (c, text) => el("div", { class: "row" }, el("dt", {}, statusChip(c, false)), el("dd", {}, text));
    return el("details", { class: "legend" },
      el("summary", {}, "How to read the certificate labels"),
      el("dl", {},
        row({ status: "claimed" }, "The supplier says it holds this. Nothing has confirmed it."),
        row({ status: "claimed", issuer_accredited: 1 }, "The body named as issuer is on the saved NABCB list. The certificate itself is not confirmed."),
        row({ status: "verified" }, "Confirmed by IAF CertSearch (certificate number matches), Certipedia or NABL's own records."),
        row({ status: "unverifiable", method: "bis_manual" }, "BIS has no public lookup. Check the licence number on BIS Care or manakonline.in."),
        row({ status: "mismatch" }, "A check found a problem: an unknown number, or an expired, suspended or withdrawn certificate.")));
  }

  function select(id, scroll) {
    state.selected = id;
    state.flash = null;
    for (const tr of document.querySelectorAll("#rows [data-id]")) {
      const on = Number(tr.dataset.id) === id;
      tr.classList.toggle("is-selected", on);
      const button = $(".sup-name", tr);
      if (button) { if (on) button.setAttribute("aria-current", "true"); else button.removeAttribute("aria-current"); }
    }
    renderDetail();
    renderSupplierMap();
    if (scroll && window.matchMedia("(max-width: 740px)").matches) $("#supplier-map-panel")?.scrollIntoView({ block: "start" });
  }

  /* ---------- supplier detail (tabs) ---------- */
  const LOCATION_TEXT = {
    match: "In the requested city",
    nearby: "In a nearby industrial area",
    state: "Elsewhere in the same state",
    other: "In a different region",
    unknown: "Location could not be confirmed from the website",
    any: "Location was not required",
  };
  const FACT_GROUPS = [
    ["product", "Makes"],
    ["material", "Materials and grades"],
    ["process", "Processes"],
    ["equipment", "Equipment and test labs"],
    ["capacity", "Stated capacity"],
  ];
  const SOURCE_TEXT = {
    "supplier reply": "Details from the supplier's reply.",
    "IAF CertSearch export": "Found in your IAF CertSearch export.",
  };
  const CERT_TYPES = ["ISO 9001:2015", "ISO 14001:2015", "ISO 45001:2018", "IATF 16949:2016", "BIS licence (ISI mark)", "NABL lab accreditation"];
  const TABS = [["certs", "Certificates"], ["score", "Score"], ["about", "About"]];

  function renderDetail() {
    const host = $("#detail");
    if (!host) return;
    host.replaceChildren();
    const s = state.results && state.results.suppliers.find((x) => x.supplier_id === state.selected);
    if (!s) {
      host.append(el("div", { class: "panel" }, el("p", { class: "fine", style: "padding:18px" },
        "Select a supplier to see its certificates, score, contact details and what it says it makes.")));
      return;
    }
    const site = safeHref(s.website);
    const where = [s.city, s.state].filter(Boolean).join(", ");
    const isBest = state.results.recommendation && state.results.recommendation.best_supplier_id === s.supplier_id;
    const kv = (k, ...kids) => el("div", {}, el("dt", {}, k), el("dd", {}, kids));

    const head = el("div", { class: "detail-head" },
      el("h2", { id: "detail-title" }, isBest ? el("span", { class: "tr-tag" }, "Recommended") : null, s.name),
      el("dl", { class: "kvs" },
        kv("Location", where || "Not stated"),
        s.phone ? kv("Phone", el("span", { class: "num" }, s.phone)) : null,
        site ? kv("Website", el("a", { href: site, target: "_blank", rel: "noopener noreferrer" }, domain(site), " ", icon("external"),
          el("span", { class: "visually-hidden" }, " (opens in a new tab)"))) : null,
        kv("Rank", el("span", { class: "num" }, `${s.rank} · Score ${s.score} of 100`))));

    const choose = (id) => { state.tab = id; renderDetail(); const b = $(`#tab-${id}`); if (b) b.focus(); };
    const onKey = (e) => {
      const i = TABS.findIndex(([id]) => id === state.tab);
      let n = null;
      if (e.key === "ArrowRight") n = (i + 1) % TABS.length;
      else if (e.key === "ArrowLeft") n = (i + TABS.length - 1) % TABS.length;
      else if (e.key === "Home") n = 0;
      else if (e.key === "End") n = TABS.length - 1;
      if (n != null) { e.preventDefault(); choose(TABS[n][0]); }
    };
    const bar = el("div", { class: "tabbar", role: "tablist", "aria-label": "Supplier detail" },
      TABS.map(([id, label]) => el("button", {
        type: "button", role: "tab", id: `tab-${id}`, "aria-selected": String(state.tab === id), "aria-controls": "tabpane",
        tabindex: state.tab === id ? "0" : "-1", onclick: () => choose(id), onkeydown: onKey,
      }, id === "certs" ? `${label} (${s.certifications.length})` : label)));

    const panes = { certs: paneCerts, score: paneScore, about: paneAbout };
    const pane = el("div", { class: "tabpane", role: "tabpanel", id: "tabpane", "aria-labelledby": `tab-${state.tab}` }, panes[state.tab](s));
    host.append(el("article", { class: "panel", "aria-labelledby": "detail-title" }, head, contactActions(s), bar, pane));
  }

  function paneCerts(s) {
    const out = el("div", {});
    if (!s.certifications.length) {
      out.append(el("p", { class: "fine", style: "margin-bottom:12px" }, "No Certifications found"));
    }
    const crow = (k, ...kids) => el("div", { class: "kv" }, el("span", { class: "k" }, k), el("span", { class: "v" }, kids));
    for (const c of s.certifications) {
      const src = c.source_url && safeHref(c.source_url);
      out.append(el("div", { class: "cert" },
        el("div", { class: "cert-top" }, el("span", { class: "cert-std" }, c.standard), statusChip(c, false)),
        crow("Number", c.number ? el("span", { class: "num" }, c.number) : "Not published"),
        crow("Issued by", c.issuer || "Not named"),
        c.method === "iaf_browser" ? crow("Expiry", c.expiry || "Not displayed by IAF") : null,
        c.method === "iaf_browser" && c.scope ? crow("Scope", c.scope) : null,
        crow("Checked", c.checked_at
          ? `${day(c.checked_at)}${c.method && c.method !== "no_route" ? ` · ${METHOD_TEXT[c.method] || c.method}` : ""}`
          : "Not checked"),
        c.note ? crow("Result", c.note.replace(/no IAF API; confirm it with the IAF bulk match \(Download supplier list, then IAF's free trial\)/g, "use the free IAF website lookup below and record your result")) : null,
        src ? crow("Source", el("a", { href: src, target: "_blank", rel: "noopener noreferrer" }, c.method === "iaf_browser" ? "IAF certificate page " : ["indiamart.com", "tradeindia.com", "exportersindia.com"].includes(domain(src)) ? "Marketplace listing " : "Supplier's page ", icon("external")))
          : SOURCE_TEXT[c.source_url] ? crow("Source", SOURCE_TEXT[c.source_url]) : null,
        /\b(?:ISO|IATF|AS\s?9100)\b/i.test(c.standard) ? manualIafCheck(s, c) : null));
    }
    out.append(renderReplyForm(s));
    return out;
  }

  function manualIafCheck(s, c) {
    const status = el("p", { class: "fine", role: "status", "aria-live": "polite" });
    const result = el("select", { id: `iaf-result-${c.id}`, required: true },
      el("option", { value: "" }, "Select what you found"),
      el("option", { value: "confirmed" }, "Active — company and certificate match"),
      el("option", { value: "not_found" }, "Not found — still unconfirmed"),
      el("option", { value: "mismatch" }, "Mismatch, expired, or suspended"),
      el("option", { value: "reset" }, "Clear my manual check"));
    const note = el("input", { id: `iaf-evidence-${c.id}`, type: "text", maxlength: 300, placeholder: "IAF profile URL or a short evidence note", required: true });
    const save = el("button", { class: "btn btn-small", type: "submit" }, "Save my check");
    const form = el("form", { class: "manual-iaf-form", onsubmit: async (e) => {
      e.preventDefault(); save.disabled = true; status.textContent = "Saving…";
      try {
        await api(`/certifications/${c.id}/manual-check`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ result: result.value, note: note.value.trim(), run_id: state.runId }) });
        await reloadResults();
      } catch (err) { status.textContent = err.message; save.disabled = false; }
    } },
      el("p", { class: "fine" }, "Copy the certificate number (or company name), search on IAF, and match the company, standard, number, status and validity. This is a check recorded by you."),
      el("div", { class: "contact-actions" },
        el("button", { type: "button", class: "btn btn-small", onclick: () => copyValue(c.number || s.name, status) }, icon("copy"), c.number ? "Copy certificate number" : "Copy company name"),
        el("a", { class: "btn btn-small", href: "https://www.iafcertsearch.org", target: "_blank", rel: "noopener noreferrer" }, "Check on IAF", icon("external"))),
      el("div", { class: "field" }, el("label", { for: `iaf-result-${c.id}` }, "Lookup result"), result),
      el("div", { class: "field" }, el("label", { for: `iaf-evidence-${c.id}` }, "Evidence"), note), save, status);
    return el("details", { class: "manual-iaf" }, el("summary", {}, "Check on IAF without an API"), form);
  }

  function paneScore(s) {
    const bd = s.breakdown;
    if (!bd) return el("p", { class: "fine" }, "No score breakdown is stored for this supplier.");
    const row = (label, pts, max, why) => el("div", { class: "break-row" },
      el("span", { class: "break-label" }, label),
      el("span", { class: "break-pts num" }, `${pts} / ${max}`),
      el("div", { class: "meter", "aria-hidden": "true" }, el("span", { style: `width:${(pts / max) * 100}%` })),
      el("span", { class: "break-why" }, why));
    const certWhy = bd.certificates.notes && bd.certificates.notes.length
      ? bd.certificates.notes.join(". ") + "."
      : "Based on the recognised quality certificates found, weighted by how well each was checked.";
    return el("div", {},
      el("div", { class: "break" },
        row("Location", bd.location.points, 20, LOCATION_TEXT[bd.location.status] || bd.location.status),
        row("Capability match", bd.capability.points, 40, bd.capability.best_match ? `Closest match to your request: “${bd.capability.best_match}”.` : "No close match to the requested product found on the website."),
        row("Certificates", bd.certificates.points, 40, certWhy)),
      el("p", { class: "fine source-note" }, "Capacity, lead time and price are not scored. They are unknown until the supplier replies."));
  }

  function contactActions(s) {
    const email = typeof s.email === "string" && /^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(s.email) && !/[\r\n]/.test(s.email) ? s.email : null;
    const digits = String(s.phone || "").replace(/[^0-9]/g, "");
    const phone = digits.length >= 7 && digits.length <= 15 ? `${String(s.phone).trim().startsWith("+") ? "+" : ""}${digits}` : null;
    const subject = `Enquiry about ${state.results?.order?.product || "your products"}`;
    const body = `Hello ${s.name},\n\nI found your business through Supplier Search and would like to discuss ${state.results?.order?.product || "your products"}. Please share availability and the best way to connect.\n\nThank you.`;
    const site = safeHref(s.website);
    return el("div", { class: "contact-block" },
      el("div", { class: "contact-actions" },
        email ? el("a", { class: "btn btn-primary btn-small", href: `mailto:${encodeURIComponent(email)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`, "aria-label": `Email ${s.name} at ${email}` }, icon("mail"), "Email seller") : el("button", { class: "btn btn-small", type: "button", disabled: true, title: "No email was published in the source we read" }, icon("mail"), "Email unavailable"),
        phone ? el("a", { class: "btn btn-small", href: `tel:${phone}`, "aria-label": `Call ${s.name} at ${s.phone}` }, icon("phone"), "Call seller") : el("button", { class: "btn btn-small", type: "button", disabled: true, title: "No phone number was published in the source we read" }, icon("phone"), "Phone unavailable")),
      el("p", { class: "contact-note" }, email || phone ? "Published business details · Opens your email or calling app" : "Contact details not published.", !email && !phone && site ? el("a", { href: site, target: "_blank", rel: "noopener noreferrer" }, " Visit seller website", icon("external")) : null));
  }

  function paneAbout(s) {
    const groups = FACT_GROUPS.filter(([f]) => s.facts[f] && s.facts[f].length);
    if (!groups.length) return el("p", { class: "fine" }, "No product details could be read from the website.");
    return el("div", {},
      el("dl", { class: "facts" }, groups.map(([f, label]) =>
        el("div", {}, el("dt", {}, label),
          f === "capacity"
            ? el("dd", {}, s.facts[f].map((x) => x.value).join("; "))
            : el("dd", {}, el("ul", {}, s.facts[f].map((x) => el("li", {}, x.value))))))),
      el("p", { class: "fine source-note" }, "Taken from the supplier's own website. Not independently checked."));
  }

  // When the supplier answers the quotation request with certificate numbers, they are checked here at once.
  function renderReplyForm(s) {
    const flash = state.flash && state.flash.supplierId === s.supplier_id ? state.flash : null;
    const status = el("p", { class: `reply-status${flash ? ` is-${flash.kind}` : ""}`, role: "status", "aria-live": "polite" }, flash ? flash.text : "");
    const f = (id, label, input, hint) => el("div", { class: "field" }, el("label", { for: id }, label), input, hint ? el("span", { class: "hint" }, hint) : null);
    const std = el("input", { id: "r-std", type: "text", list: "r-std-list", maxlength: 80, required: true, autocomplete: "off", placeholder: "ISO 9001:2015" });
    const num = el("input", { id: "r-num", type: "text", maxlength: 60, autocomplete: "off", placeholder: "QMS-12345, CM/L-1234567, TC-1234" });
    const iss = el("input", { id: "r-iss", type: "text", maxlength: 120, autocomplete: "off", placeholder: "Name of the certification body" });
    const go = el("button", { class: "btn btn-primary btn-small", type: "submit" }, "Save and check");
    const form = el("form", { class: "reply-form", novalidate: true, onsubmit: (e) => submitReply(e, s, { std, num, iss, go, status }) },
      el("datalist", { id: "r-std-list" }, CERT_TYPES.map((t) => el("option", { value: t }))),
      f("r-std", "Certificate or licence", std),
      el("div", { class: "reply-row" },
        f("r-num", "Number", num, "As printed on the certificate"),
        f("r-iss", "Issued by", iss, "ISO certificates only")),
      el("div", { class: "reply-bar" }, go, status));
    return el("details", { class: "reply", open: flash ? true : null },
      el("summary", {}, "Add details from the supplier's reply"),
      el("p", { class: "fine", style: "margin-top:4px" }, "Enter what the supplier sent back. NABL numbers are checked on nabl-india.org, ISO issuers against the NABCB list, and the score is recalculated."),
      form);
  }

  async function submitReply(e, s, { std, num, iss, go, status }) {
    e.preventDefault();
    const standard = std.value.trim();
    if (standard.length < 2) {
      status.textContent = "Enter the certificate or licence, for example ISO 9001:2015.";
      status.className = "reply-status is-error";
      std.focus();
      return;
    }
    go.disabled = true;
    go.textContent = "Checking…";
    status.textContent = "";
    try {
      const { certification: c } = await api(`/suppliers/${s.supplier_id}/certifications`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ standard, number: num.value.trim(), issuer: iss.value.trim(), run_id: state.runId }),
      });
      const v = certView(c);
      state.flash = { supplierId: s.supplier_id, kind: v.tone === "bad" ? "error" : "ok", text: `Saved. ${c.standard}: ${v.label}.${c.note ? ` ${c.note}` : ""}` };
      await reloadResults();
    } catch (err) {
      status.textContent = err.message;
      status.className = "reply-status is-error";
      go.disabled = false;
      go.textContent = "Save and check";
    }
  }

  async function copyValue(text, status) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const tmp = el("textarea", { class: "visually-hidden", "aria-hidden": "true", tabindex: "-1" });
      tmp.value = text;
      document.body.append(tmp);
      tmp.select();
      document.execCommand("copy");
      tmp.remove();
    }
    status.textContent = "Copied to clipboard.";
    setTimeout(() => { status.textContent = ""; }, 2500);
  }

  function renderLog(events) {
    return el("details", { class: "log" },
      el("summary", {}, `Activity log (${events.length})`),
      el("ol", {}, events.map((e) => el("li", {},
        el("span", { class: "t" }, clock(e.ts)), el("span", { class: "n" }, e.node), el("span", { class: "m" }, e.message)))));
  }

  /* ---------- init ---------- */
  $("#search-form").addEventListener("submit", onSubmit);
  $("#q").addEventListener("input", () => { if ($("#form-msg").classList.contains("is-error")) setMessage(""); });
  $("#iaf-file").addEventListener("change", (e) => loadIafResults(e.target.files[0]));
  $("#leads-file").addEventListener("change", async (e) => {
    const file = e.target.files[0]; if (!file) return;
    const note = $("#leads-note");
    if (note) note.textContent = `Importing ${file.name}…`;
    const data = new FormData(); data.append("file", file);
    try {
      const res = await api("/admin/load/leads", { method: "POST", body: data });
      if (note?.isConnected) note.textContent = `${res.rows_loaded} supplier leads imported. They will be considered in future searches.`;
    } catch (err) { if (note?.isConnected) note.textContent = err.message; }
    e.target.value = "";
  });
  for (const sel of [".brand", "#tab-search"]) $(sel).addEventListener("click", (e) => { e.preventDefault(); goSearch(); });
  window.addEventListener("hashchange", routeFromHash);

  // Render at once; the health check asks the model server and can be slow while a search is running.
  routeFromHash();
  loadRuns();
  loadHealth().then(() => { if (state.view === "data" || (state.view === "search" && !state.runId)) renderView(); });
})();
