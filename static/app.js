// Vaglio frontend — no build step, no dependencies.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const state = {
  candidates: [],
  mode: "smart",
  results: [],
  lastQuery: "",
  plan: [],
  error: "",
  searching: false,
  filters: { cities: [], min_education: "", contracts: [], include_unknown: true },
  facets: { cities: [], education_levels: [], contracts: [] },
  reqs: [],
  suggest: null,
  jobResults: [],
  jobTotal: 0,
  matching: false,
};

// ---------------------------------------------------------------- utils
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function initials(name) {
  const parts = String(name || "?").trim().split(/\s+/);
  return ((parts[0]?.[0] || "") + (parts.length > 1 ? parts.at(-1)[0] : "")).toUpperCase() || "?";
}
function colorFor(id) {
  let h = 0;
  for (const ch of String(id)) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return `hsl(${h} 55% 48%)`;
}
function avatar(c, lg = false) {
  return `<span class="avatar ${lg ? "lg" : ""}" style="background:${colorFor(c.id)}">${esc(initials(c.profile?.name))}</span>`;
}
function toast(msg, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), err ? 6000 : 3000);
}
async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  return res;
}
function subtitle(p) {
  const bits = [];
  if (p.title) bits.push(p.title);
  if (p.years_experience != null) bits.push(`${+p.years_experience} yrs`);
  if (p.location) bits.push(p.location);
  return bits.join(" · ") || "—";
}

// ---------------------------------------------------------------- status
async function loadStatus() {
  const el = $("#status");
  try {
    const s = await (await api("/api/status")).json();
    if (s.mode === "cloud") {
      el.className = "status cloud " + (s.ok ? "" : "err");
      el.querySelector("span").textContent = s.ok ? `Cloud · ${s.provider}` : "Cloud: finish settings";
      el.title = s.ok ? `CVs are sent to ${s.provider} (${s.model}). Click to change.` : s.error;
      $("#cloudNotice").hidden = false;
      $("#cloudNotice").querySelector("b").textContent = s.provider;
      return;
    }
    $("#cloudNotice").hidden = true;
    el.className = "status " + (s.ok && s.model_installed ? "ok" : s.ok ? "warn" : "err");
    el.querySelector("span").textContent = !s.ok
      ? "Ollama offline"
      : s.model_installed ? "Local · " + s.model.split("/").pop().replace(/-GGUF.*$/i, "") : "Model not pulled";
    el.title = !s.ok
      ? `Start Ollama (${s.host}) or switch to cloud AI. ${s.error || ""}`
      : s.model_installed
        ? `Runs on this computer.\nScreening: ${s.model}\nAsk tab: ${s.ask_model}${s.ask_model_installed ? "" : " (not pulled)"}\nParser: ${s.parser}\nClick to change.`
        : `Run: ollama pull ${s.model}`;
  } catch {
    el.className = "status err";
    el.querySelector("span").textContent = "Server offline";
  }
}

// ---------------------------------------------------------------- pool
async function loadCandidates() {
  state.candidates = await (await api("/api/candidates")).json();
  renderPool();
}

function renderPool() {
  const f = $("#poolFilter").value.trim().toLowerCase();
  const list = state.candidates.filter((c) => {
    if (!passesFilters(c)) return false;
    if (!f) return true;
    const p = c.profile || {};
    return [p.name, p.title, p.location, c.filename, ...(p.skills || []), ...(p.languages || [])]
      .join(" ").toLowerCase().includes(f);
  });
  $("#poolCount").textContent = list.length === state.candidates.length ? state.candidates.length
    : `${list.length}/${state.candidates.length}`;
  $("#poolEmpty").hidden = state.candidates.length > 0;
  $("#candList").innerHTML = list.map((c) => `
    <li class="cand" data-id="${c.id}" tabindex="0">
      ${avatar(c)}
      <div class="meta">
        <div class="name" dir="auto">${esc(c.profile?.name)}</div>
        <div class="sub" dir="auto">${esc(subtitle(c.profile || {}))}</div>
        ${badges(c)}
      </div>
      <button class="icon-btn del" data-del="${c.id}" aria-label="Remove ${esc(c.profile?.name)}" title="Remove">
        <svg viewBox="0 0 24 24"><path d="M5 7h14M10 11v6M14 11v6M6 7l1 12a2 2 0 002 2h6a2 2 0 002-2l1-12M9 7V4h6v3"/></svg>
      </button>
    </li>`).join("");
}

$("#candList").addEventListener("click", async (e) => {
  const del = e.target.closest("[data-del]");
  if (del) {
    e.stopPropagation();
    const c = state.candidates.find((x) => x.id === del.dataset.del);
    if (!confirm(`Remove ${c?.profile?.name || "this candidate"} from the pool?`)) return;
    await api(`/api/candidates/${del.dataset.del}`, { method: "DELETE" });
    state.candidates = state.candidates.filter((x) => x.id !== del.dataset.del);
    state.results = state.results.filter((r) => r.candidate.id !== del.dataset.del);
    renderPool(); renderResults();
    return;
  }
  const li = e.target.closest(".cand");
  if (li) openDrawer(li.dataset.id);
});
$("#candList").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.classList.contains("cand")) openDrawer(e.target.dataset.id);
});
$("#poolFilter").addEventListener("input", renderPool);

// ---------------------------------------------------------------- upload
const dz = $("#dropzone");
["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("over"); }));
dz.addEventListener("drop", (e) => uploadFiles([...e.dataTransfer.files]));
$("#fileInput").addEventListener("change", (e) => { uploadFiles([...e.target.files]); e.target.value = ""; });

async function uploadFiles(files) {
  if (!files.length) return;
  const q = $("#queue");
  q.hidden = false;
  const rows = files.map((f) => {
    const row = document.createElement("div");
    row.className = "q-item";
    row.innerHTML = `<span class="spinner"></span><span class="q-name">${esc(f.name)}</span><span class="q-state">Waiting</span>`;
    q.append(row);
    return row;
  });

  let ok = 0;
  // one at a time: OCR + LLM extraction are heavy on a laptop
  for (let i = 0; i < files.length; i++) {
    const row = rows[i];
    row.querySelector(".q-state").textContent = "Reading…";
    const fd = new FormData();
    fd.append("file", files[i]);
    try {
      const c = await (await api("/api/upload", { method: "POST", body: fd })).json();
      row.classList.add("done");
      row.querySelector(".spinner").outerHTML = "<span>✓</span>";
      row.querySelector(".q-state").textContent = c.duplicate ? "Already in pool" : `${(c.parse_sec + c.extract_sec).toFixed(1)}s`;
      if (!c.duplicate) { state.candidates.unshift(c); ok++; renderPool(); }
    } catch (err) {
      row.classList.add("fail");
      row.querySelector(".spinner").outerHTML = "<span>✕</span>";
      row.querySelector(".q-state").textContent = "Failed";
      row.title = err.message;
      toast(`${files[i].name}: ${err.message}`, true);
    }
  }
  if (ok) { toast(`${ok} CV${ok > 1 ? "s" : ""} added`); loadFacets(); }
  setTimeout(() => { rows.forEach((r) => r.classList.contains("fail") || r.remove()); if (!q.children.length) q.hidden = true; }, 4000);
  loadStatus();
}

// ---------------------------------------------------------------- search
$$(".seg").forEach((b) => b.addEventListener("click", () => {
  $$(".seg").forEach((x) => x.classList.toggle("active", x === b));
  state.mode = b.dataset.mode;
}));
$("#chips").addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  $("#query").value = chip.textContent;
  runSearch();
});
$("#searchForm").addEventListener("submit", (e) => { e.preventDefault(); runSearch(); });
$("#showNo").addEventListener("change", renderResults);

async function runSearch() {
  const query = $("#query").value.trim();
  if (!query || state.searching) return;
  if (!state.candidates.length) { toast("Upload some CVs first", true); return; }

  state.searching = true;
  state.results = [];
  state.plan = [];
  state.error = "";
  state.lastQuery = query;
  const total = state.candidates.length;
  $("#searchBtn").disabled = true;
  $("#searchBtn span").textContent = "Checking…";
  $("#searchEmpty").hidden = true;
  $("#resultsBar").hidden = false;
  $("#progress").hidden = false;
  $("#progressBar").style.width = "0";
  renderResults(Math.min(total, 3));

  try {
    const res = await api("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, mode: state.mode, filters: state.filters }),
    });
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const ev = JSON.parse(line);
        if (ev.type === "plan") state.plan = ev.criteria;
        else if (ev.type === "result") state.results.push(ev);
        else if (ev.type === "error") state.error = ev.message;
      }
      $("#progressBar").style.width = `${(state.results.length / total) * 100}%`;
      renderResults(Math.max(0, Math.min(3, total - state.results.length)));
    }
  } catch (err) {
    toast(`Search failed: ${err.message}`, true);
  } finally {
    state.searching = false;
    $("#searchBtn").disabled = false;
    $("#searchBtn span").textContent = "Search";
    $("#progress").hidden = true;
    renderResults();
  }
}

const GROUPS = [
  { key: "all", title: "Matches everything", cls: "match" },
  { key: "some", title: "Matches some", cls: "partial" },
  { key: "none", title: "No match", cls: "no" },
];
const KIND_ICON = { language: "🗣", skill: "🛠", experience: "⏱", education: "🎓" };
const STATUS_ICON = { met: "✓", likely: "~", no: "✕" };

function sortedResults() {
  const order = { all: 0, some: 1, none: 2 };
  return [...state.results].sort((a, b) => order[a.group] - order[b.group] || b.score - a.score
    || String(a.candidate.profile?.name).localeCompare(String(b.candidate.profile?.name)));
}

function renderResults(skeletons = 0) {
  const showNo = $("#showNo").checked;
  const res = sortedResults();
  const by = { all: [], some: [], none: [] };
  res.forEach((r) => by[r.group].push(r));

  $("#summary").innerHTML = state.plan.length ? `
    <span class="understood">Understood as</span>
    ${state.plan.map((c) => `<span class="crit-chip">${KIND_ICON[c.kind] || "•"} ${esc(c.label)}</span>`).join("")}` : "";

  let html = "";
  if (state.error) {
    html = `<div class="empty small"><p>${esc(state.error)}</p></div>`;
  } else {
    for (const g of GROUPS) {
      const items = by[g.key];
      if (g.key === "none" && !showNo) {
        if (items.length) html += `<button class="group-more" id="showNoBtn">Show ${items.length} candidate${items.length > 1 ? "s" : ""} with no match</button>`;
        continue;
      }
      if (!items.length) continue;
      html += `<section class="group"><h3 class="group-title"><span class="pill ${g.cls}">${items.length}</span>${g.title}</h3>
        <div class="results-list">${items.map(resultCard).join("")}</div></section>`;
    }
    if (!state.searching && state.results.length && !by.all.length && !by.some.length && !showNo) {
      html = `<div class="empty small"><p>Nobody matches <b>${esc(state.lastQuery)}</b>.</p></div>` + html;
    }
  }
  html += Array.from({ length: skeletons }, () => `<div class="skeleton"></div>`).join("");
  $("#results").innerHTML = html;
  $("#showNoBtn")?.addEventListener("click", (e) => { e.stopPropagation(); $("#showNo").checked = true; renderResults(); });
  if (!state.results.length && !state.searching && !state.error) {
    $("#resultsBar").hidden = true;
    $("#searchEmpty").hidden = false;
  }
}

function resultCard(r) {
  const c = r.candidate, p = c.profile || {};
  const rows = r.checks.map((ch) => {
    const crit = state.plan.find((x) => x.id === ch.id) || { label: "?", kind: "" };
    return `<li class="check ${ch.status}">
      <span class="ck">${STATUS_ICON[ch.status]}</span>
      <div class="ck-body">
        <b>${KIND_ICON[crit.kind] || ""} ${esc(crit.label)}</b>
        ${ch.evidence ? `<q dir="auto">${esc(ch.evidence)}</q>` : ""}
        ${ch.note ? `<small dir="auto">${esc(ch.note)}</small>` : ""}
      </div></li>`;
  }).join("");
  const met = r.checks.filter((x) => x.status !== "no").length;
  return `
  <article class="result ${r.group}" data-id="${c.id}" tabindex="0">
    ${avatar(c)}
    <div class="body">
      <h4 dir="auto">${esc(p.name)}</h4>
      <div class="role" dir="auto">${esc(subtitle(p))}</div>
      <ul class="checks">${rows}</ul>
    </div>
    <div class="right">
      <span class="score-big">${met}/${r.checks.length}</span>
      <span class="score">criteria</span>
    </div>
  </article>`;
}

$("#results").addEventListener("click", (e) => {
  const card = e.target.closest(".result");
  if (card) openDrawer(card.dataset.id);
});
$("#results").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.classList.contains("result")) openDrawer(e.target.dataset.id);
});

$("#exportResults").addEventListener("click", () => {
  if (!state.results.length) return;
  const head = ["Group", "Name", "Title", "Email", "Phone", "File"];
  state.plan.forEach((c) => head.push(c.label, c.label + " (evidence)"));
  const rows = [head];
  const label = { all: "Matches everything", some: "Matches some", none: "No match" };
  sortedResults().filter((r) => $("#showNo").checked || r.group !== "none").forEach((r) => {
    const p = r.candidate.profile || {};
    const row = [label[r.group], p.name, p.title, p.email, p.phone, r.candidate.filename];
    r.checks.forEach((ch) => row.push({ met: "Yes", likely: "Likely", no: "No" }[ch.status], ch.evidence || ch.note));
    rows.push(row);
  });
  const csv = rows.map((r) => r.map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(",")).join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" }));
  a.download = `search-${state.lastQuery.replace(/[^\w]+/g, "-").slice(0, 40) || "results"}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
});

// ---------------------------------------------------------------- ask
$("#askForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#askInput");
  const q = input.value.trim();
  if (!q) return;
  if (!state.candidates.length) { toast("Upload some CVs first", true); return; }
  input.value = "";
  addMsg("user", esc(q));
  const pending = addMsg("bot", `<span class="typing"><i></i><i></i><i></i></span>`);
  try {
    const r = await (await api("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q }),
    })).json();
    pending.innerHTML = `${formatAnswer(r.answer)}<span class="time">${r.sec}s · ${state.candidates.length} CVs</span>`;
  } catch (err) {
    pending.innerHTML = `<span style="color:var(--red)">${esc(err.message)}</span>`;
  }
  $("#chat").scrollTop = $("#chat").scrollHeight;
});

function addMsg(who, html) {
  const m = document.createElement("div");
  m.className = `msg ${who}`;
  m.innerHTML = `<div class="bubble" dir="auto">${html}</div>`;
  $("#chat").append(m);
  $("#chat").scrollTop = $("#chat").scrollHeight;
  return m.querySelector(".bubble");
}
function formatAnswer(t) {
  return esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/^\s*[-*]\s+/gm, "• ");
}

// ---------------------------------------------------------------- drawer
async function openDrawer(id) {
  let c;
  try { c = await (await api(`/api/candidates/${id}`)).json(); }
  catch (err) { toast(err.message, true); return; }
  const p = c.profile || {};
  const fact = (label, val, href) => val
    ? `<div class="fact"><small>${label}</small>${href ? `<a href="${href}" dir="auto">${esc(val)}</a>` : `<span dir="auto">${esc(val)}</span>`}</div>` : "";

  $("#drawerTitle").innerHTML = `${avatar(c, true)}<div style="min-width:0"><h3 dir="auto">${esc(p.name)}</h3><p dir="auto">${esc(p.title || c.filename)}</p></div>`;
  $("#drawerBody").innerHTML = `
    ${p.summary ? `<div class="section"><h5>Summary</h5><p dir="auto" style="margin:0">${esc(p.summary)}</p></div>` : ""}
    <div class="section"><h5>Contact & details</h5><div class="facts">
      ${fact("Email", p.email, p.email ? `mailto:${encodeURIComponent(p.email)}` : null)}
      ${fact("Phone", p.phone, p.phone ? `tel:${p.phone.replace(/[^\d+]/g, "")}` : null)}
      ${fact("Location", p.location)}
      ${fact("Experience", p.years_experience != null ? `${+p.years_experience} years` : "")}
      ${fact("File", c.filename)}
    </div></div>
    ${facetEditor(c)}
    ${(p.languages || []).length ? `<div class="section"><h5>Languages</h5><div class="tags">${p.languages.map((l) => `<span class="tag">🗣 ${esc(l)}</span>`).join("")}</div></div>` : ""}
    ${(p.skills || []).length ? `<div class="section"><h5>Skills</h5><div class="tags">${p.skills.map((s) => `<span class="tag">${esc(s)}</span>`).join("")}</div></div>` : ""}
    ${(p.education || []).length ? `<div class="section"><h5>Education</h5><ul class="edu">${p.education.map((e) => `<li dir="auto">${esc(e)}</li>`).join("")}</ul></div>` : ""}
    <div class="section"><details><summary>Text read from the CV</summary><div class="rawtext" dir="auto">${esc(c.text)}</div></details></div>
    <div class="drawer-actions">
      <a class="btn ghost sm" href="/api/candidates/${c.id}/file" target="_blank" rel="noopener">
        <svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h5"/></svg>Open original</a>
      <button class="btn ghost sm" id="reextract">
        <svg viewBox="0 0 24 24"><path d="M4 12a8 8 0 0114-5.3L20 9M20 4v5h-5M20 12a8 8 0 01-14 5.3L4 15M4 20v-5h5"/></svg>Re-read profile</button>
    </div>
    <small style="color:var(--muted)">Read in ${c.parse_sec}s · profile in ${c.extract_sec}s</small>`;

  $("#reextract").onclick = async (e) => {
    e.target.disabled = true;
    try {
      const upd = await (await api(`/api/candidates/${id}/reextract`, { method: "POST" })).json();
      state.candidates = state.candidates.map((x) => (x.id === id ? upd : x));
      renderPool();
      loadFacets();
      openDrawer(id);
      toast("Profile updated");
    } catch (err) { toast(err.message, true); e.target.disabled = false; }
  };

  wireFacetEditor(c);
  $("#drawerBackdrop").hidden = false;
  $("#drawer").classList.add("open");
  $("#drawer").setAttribute("aria-hidden", "false");
}
function closeDrawer() {
  $("#drawer").classList.remove("open");
  $("#drawer").setAttribute("aria-hidden", "true");
  $("#drawerBackdrop").hidden = true;
}
$("#drawerClose").addEventListener("click", closeDrawer);
$("#drawerBackdrop").addEventListener("click", closeDrawer);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeDrawer(); togglePool(false); } });

// ---------------------------------------------------------------- filters
const EDU_ORDER = ["high_school", "its", "bachelor", "master", "phd"];
const EDU_SHORT = { high_school: "High school", its: "ITS / post-diploma", bachelor: "Bachelor / Laurea", master: "Master / Magistrale", phd: "PhD / Dottorato" };
const canonCity = (s) => String(s || "").trim().toLowerCase();

function passesFilters(c) {
  const f = state.filters, info = c.info || {};
  const unk = f.include_unknown;
  if (f.cities.length) {
    const city = canonCity(info.city);
    if (city) { if (!f.cities.map(canonCity).includes(city)) return false; } else if (!unk) return false;
  }
  if (f.min_education) {
    const have = EDU_ORDER.indexOf(info.education_level || "");
    if (have >= 0) { if (have < EDU_ORDER.indexOf(f.min_education)) return false; } else if (!unk) return false;
  }
  if (f.contracts.length) {
    const have = info.contracts || [];
    if (have.length) { if (!have.some((k) => f.contracts.includes(k))) return false; } else if (!unk) return false;
  }
  return true;
}

function contractShort(key) {
  const o = state.facets.contracts.find((x) => x.key === key);
  return o ? o.label.split(" / ")[0] : key;
}

function badges(c) {
  const i = c.info || {};
  const b = [];
  if (i.city) b.push(`<span class="mini" title="City">📍 ${esc(i.city)}</span>`);
  if (i.education_level) b.push(`<span class="mini" title="Highest education">🎓 ${esc(EDU_SHORT[i.education_level] || i.education_level)}</span>`);
  (i.contracts || []).slice(0, 2).forEach((k) => b.push(`<span class="mini" title="Wants">📝 ${esc(contractShort(k))}</span>`));
  return b.length ? `<div class="minis">${b.join("")}</div>` : "";
}

async function loadFacets() {
  try {
    state.facets = await (await api("/api/facets")).json();
  } catch { /* keep old */ }
  renderFilters();
}

function filterCount() {
  const f = state.filters;
  return f.cities.length + (f.min_education ? 1 : 0) + f.contracts.length;
}

function renderFilters() {
  const f = state.filters;
  const pool = state.facets.cities.map((c) => c.name);
  const extra = f.cities.filter((c) => !pool.map(canonCity).includes(canonCity(c)));
  $("#fCities").innerHTML = [...state.facets.cities.map((c) => ({ name: c.name, count: c.count })), ...extra.map((n) => ({ name: n, count: 0 }))]
    .map((c) => `<button type="button" class="chip toggle-chip ${f.cities.map(canonCity).includes(canonCity(c.name)) ? "on" : ""}" data-city="${esc(c.name)}">
      ${esc(c.name)} <small>${c.count}</small></button>`).join("") || `<span class="hint">Upload CVs to see their cities.</span>`;
  $("#fEdu").innerHTML = `<option value="">Any level</option>` +
    state.facets.education_levels.map((e) => `<option value="${e.key}" ${f.min_education === e.key ? "selected" : ""}>${esc(e.label)} or higher</option>`).join("");
  $("#fContracts").innerHTML = state.facets.contracts.map((c) =>
    `<button type="button" class="chip toggle-chip ${f.contracts.includes(c.key) ? "on" : ""}" data-contract="${c.key}">${esc(c.label)}</button>`).join("");
  $("#fUnknown").checked = f.include_unknown;

  const n = filterCount();
  $("#filterCount").hidden = !n;
  $("#filterCount").textContent = n;
  const chips = [
    ...f.cities.map((c) => `<span class="af">📍 ${esc(c)}<button data-rm-city="${esc(c)}" aria-label="Remove">×</button></span>`),
    ...(f.min_education ? [`<span class="af">🎓 ${esc(EDU_SHORT[f.min_education])}+<button data-rm-edu="1" aria-label="Remove">×</button></span>`] : []),
    ...f.contracts.map((k) => `<span class="af">📝 ${esc(contractShort(k))}<button data-rm-contract="${k}" aria-label="Remove">×</button></span>`),
  ];
  $("#activeFilters").innerHTML = chips.join("");
  const shown = state.candidates.filter(passesFilters).length;
  $("#filterNote").textContent = n ? `${shown} of ${state.candidates.length} candidates` : "";
  renderPool();
}

function setFilters(patch) {
  Object.assign(state.filters, patch);
  renderFilters();
}

$("#filtersToggle").addEventListener("click", () => {
  const open = $("#filtersPanel").hidden;
  $("#filtersPanel").hidden = !open;
  $("#filtersToggle").setAttribute("aria-expanded", open);
});
$("#fCities").addEventListener("click", (e) => {
  const b = e.target.closest("[data-city]"); if (!b) return;
  const name = b.dataset.city, cur = state.filters.cities;
  setFilters({ cities: cur.map(canonCity).includes(canonCity(name)) ? cur.filter((c) => canonCity(c) !== canonCity(name)) : [...cur, name] });
});
$("#fCityAdd").addEventListener("submit", (e) => {
  e.preventDefault();
  const v = $("#fCityInput").value.trim(); if (!v) return;
  if (!state.filters.cities.map(canonCity).includes(canonCity(v))) setFilters({ cities: [...state.filters.cities, v] });
  $("#fCityInput").value = "";
});
$("#fEdu").addEventListener("change", (e) => setFilters({ min_education: e.target.value }));
$("#fContracts").addEventListener("click", (e) => {
  const b = e.target.closest("[data-contract]"); if (!b) return;
  const k = b.dataset.contract, cur = state.filters.contracts;
  setFilters({ contracts: cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k] });
});
$("#fUnknown").addEventListener("change", (e) => setFilters({ include_unknown: e.target.checked }));
$("#fClear").addEventListener("click", () => setFilters({ cities: [], min_education: "", contracts: [] }));
$("#activeFilters").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.rmCity) setFilters({ cities: state.filters.cities.filter((c) => c !== b.dataset.rmCity) });
  if (b.dataset.rmEdu) setFilters({ min_education: "" });
  if (b.dataset.rmContract) setFilters({ contracts: state.filters.contracts.filter((c) => c !== b.dataset.rmContract) });
});

// ---------------------------------------------------------------- candidate filter details (HR can correct)
function facetEditor(c) {
  const i = c.info || {}, fx = c.facets || {};
  const ev = (t) => t ? `<q dir="auto">${esc(t)}</q>` : `<small class="muted">Not found in the CV</small>`;
  const edited = (k) => i[`${k}_edited`] ? `<button class="link-btn" data-reset="${k}" type="button">↺ use CV value</button>` : "";
  return `<div class="section facet-edit" id="facetEdit">
    <h5>Filter details <small class="muted">— read from the CV, you can correct them</small></h5>
    <div class="fe-row"><label>📍 City</label>
      <input id="feCity" type="text" value="${esc(i.city || "")}" placeholder="Unknown" />${edited("city")}
      <div class="fe-ev">${ev(fx.city_evidence)}</div></div>
    <div class="fe-row"><label>🎓 Highest education</label>
      <select id="feEdu" class="select"><option value="">Unknown</option>
        ${state.facets.education_levels.map((e) => `<option value="${e.key}" ${i.education_level === e.key ? "selected" : ""}>${esc(e.label)}</option>`).join("")}
      </select>${edited("education_level")}
      <div class="fe-ev">${ev(fx.education_evidence)}${fx.school ? ` <small class="muted">· ${esc(fx.school)}</small>` : ""}</div></div>
    <div class="fe-row"><label>📝 Contract wanted</label>
      <div class="chips" id="feContracts">${state.facets.contracts.map((o) =>
        `<button type="button" class="chip toggle-chip ${(i.contracts || []).includes(o.key) ? "on" : ""}" data-k="${o.key}">${esc(o.label.split(" / ")[0])}</button>`).join("")}</div>${edited("contracts")}
      <div class="fe-ev">${ev(fx.contracts_evidence)}</div></div>
    <button class="btn primary sm" id="feSave" type="button">Save corrections</button>
  </div>`;
}

function wireFacetEditor(c) {
  const box = $("#facetEdit"); if (!box) return;
  $("#feContracts").addEventListener("click", (e) => { const b = e.target.closest("[data-k]"); if (b) b.classList.toggle("on"); });
  const save = async (body) => {
    try {
      const upd = await (await api(`/api/candidates/${c.id}/facets`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      })).json();
      state.candidates = state.candidates.map((x) => (x.id === c.id ? upd : x));
      await loadFacets();
      openDrawer(c.id);
      toast("Saved");
    } catch (err) { toast(err.message, true); }
  };
  $("#feSave").addEventListener("click", () => save({
    city: $("#feCity").value.trim(),
    education_level: $("#feEdu").value,
    contracts: $$("#feContracts .on").map((b) => b.dataset.k),
  }));
  $$("[data-reset]", box).forEach((b) => b.addEventListener("click", () => save({ reset: [b.dataset.reset] })));
}

// ---------------------------------------------------------------- match a job
const TIERS = {
  excellent: { label: "Excellent match", cls: "t-excellent" },
  good: { label: "Good match", cls: "t-good" },
  partial: { label: "Partial match", cls: "t-partial" },
  weak: { label: "Weak match", cls: "t-weak" },
};

$("#analyzeBtn").addEventListener("click", async () => {
  const text = $("#jobText").value.trim();
  if (text.length < 10) { toast("Paste a job description first", true); return; }
  const btn = $("#analyzeBtn");
  btn.disabled = true; btn.querySelector("span").textContent = "Reading…";
  try {
    const a = await (await api("/api/job/analyze", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, mode: state.mode }),
    })).json();
    state.reqs = a.requirements;
    state.suggest = a.filters;
    $("#reqHint").textContent = `${a.requirements.length} found${a.ai_used ? " · rules + AI" : " · rules only (model offline)"} — click must/nice to change, × to remove`;
    $("#reqCard").hidden = false;
    renderReqs();
    renderSuggest();
    $("#reqCard").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    toast(err.message, true);
  } finally {
    btn.disabled = false; btn.querySelector("span").textContent = "Read requirements";
  }
});

function renderReqs() {
  $("#reqList").innerHTML = state.reqs.map((r, i) => `
    <li class="req ${r.importance}">
      <span class="req-kind" title="${esc(r.kind || "requirement")}">${KIND_ICON[r.kind] || "•"}</span>
      <span class="req-text" dir="auto">${esc(r.text)}</span>
      ${r.source === "ai" ? `<span class="mini" title="Suggested by the AI, found in your text">AI</span>` : ""}
      <button type="button" class="imp" data-imp="${i}" title="Switch must-have / nice-to-have">${r.importance === "must" ? "Must-have" : "Nice-to-have"}</button>
      <button type="button" class="icon-btn sm" data-del="${i}" aria-label="Remove requirement">×</button>
    </li>`).join("") || `<li class="hint">No requirements yet — add some below.</li>`;
  const m = state.reqs.filter((r) => r.importance === "must").length;
  $("#matchHint").textContent = state.reqs.length ? `${m} must-have, ${state.reqs.length - m} nice-to-have` : "";
}

$("#reqList").addEventListener("click", (e) => {
  const imp = e.target.closest("[data-imp]"), del = e.target.closest("[data-del]");
  if (imp) { const r = state.reqs[+imp.dataset.imp]; r.importance = r.importance === "must" ? "nice" : "must"; renderReqs(); }
  if (del) { state.reqs.splice(+del.dataset.del, 1); renderReqs(); }
});
$("#reqAdd").addEventListener("submit", (e) => {
  e.preventDefault();
  const v = $("#reqInput").value.trim(); if (!v) return;
  state.reqs.push({ text: v, importance: "must", source: "you" });   // the server understands it like a search
  $("#reqInput").value = "";
  renderReqs();
});

function renderSuggest() {
  const s = state.suggest || {};
  const bits = [];
  if ((s.cities || []).length) bits.push(`📍 ${s.cities.map(esc).join(", ")}`);
  if ((s.contracts || []).length) bits.push(`📝 ${s.contracts.map((k) => esc(contractShort(k))).join(", ")}`);
  $("#suggestBox").hidden = !bits.length;
  if (!bits.length) return;
  $("#suggestBox").innerHTML = `<span>From the description: <b>${bits.join(" · ")}</b></span>
    <button class="btn ghost sm" id="applySuggest" type="button">Use as filters</button>`;
  $("#applySuggest").addEventListener("click", () => {
    const f = state.filters;
    setFilters({
      cities: [...new Set([...f.cities, ...(s.cities || [])])],
      contracts: [...new Set([...f.contracts, ...(s.contracts || [])])],
    });
    $("#applySuggest").textContent = "✓ Applied";
    $("#applySuggest").disabled = true;
    toast("Filters applied. Candidates whose CV doesn't say are still included — change it under Filters.");
  });
}

$("#matchBtn").addEventListener("click", runMatch);
$("#showWeak").addEventListener("change", () => renderJobResults());

async function runMatch() {
  if (state.matching) return;
  if (!state.reqs.length) { toast("Add at least one requirement", true); return; }
  if (!state.candidates.length) { toast("Upload some CVs first", true); return; }
  state.matching = true;
  state.jobResults = [];
  const btn = $("#matchBtn");
  btn.disabled = true; btn.querySelector("span").textContent = "Matching…";
  $("#jobBar").hidden = false;
  $("#jobProgress").hidden = false;
  $("#jobProgressBar").style.width = "0";
  renderJobResults(3);
  try {
    const res = await api("/api/job/match", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ requirements: state.reqs, filters: state.filters, mode: state.mode }),
    });
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split("\n"); buf = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const ev = JSON.parse(line);
        if (ev.type === "plan") { state.jobPlan = ev.requirements; state.jobTotal = ev.total; state.jobFiltered = ev.filtered_out; }
        else if (ev.type === "result") state.jobResults.push(ev);
      }
      $("#jobProgressBar").style.width = `${(state.jobResults.length / Math.max(1, state.jobTotal)) * 100}%`;
      renderJobResults(Math.max(0, Math.min(3, state.jobTotal - state.jobResults.length)));
    }
  } catch (err) {
    toast(`Matching failed: ${err.message}`, true);
  } finally {
    state.matching = false;
    btn.disabled = false; btn.querySelector("span").textContent = "Find the best candidates";
    $("#jobProgress").hidden = true;
    renderJobResults();
    $("#jobBar").scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function renderJobResults(skeletons = 0) {
  const all = [...state.jobResults].sort((a, b) => b.score - a.score);
  const showWeak = $("#showWeak").checked;
  const visible = all.filter((r) => showWeak || r.tier !== "weak");
  const count = (t) => all.filter((r) => r.tier === t).length;
  $("#jobSummary").innerHTML = all.length || state.matching ? `
    <span class="pill match">${count("excellent")} excellent</span>
    <span class="pill match soft">${count("good")} good</span>
    <span class="pill partial">${count("partial")} partial</span>
    <span class="understood">${state.jobTotal} checked${state.jobFiltered ? ` · ${state.jobFiltered} removed by filters` : ""}</span>` : "";
  let html = visible.map((r, i) => rankCard(r, i + 1)).join("");
  const hidden = all.length - visible.length;
  if (hidden && !state.matching) html += `<button class="group-more" id="showWeakBtn">Show ${hidden} weak match${hidden > 1 ? "es" : ""}</button>`;
  if (!state.matching && state.jobTotal === 0 && state.jobPlan) html = `<div class="empty small"><p>No candidate passes the filters. Loosen them in the filter panel.</p></div>`;
  html += Array.from({ length: skeletons }, () => `<div class="skeleton"></div>`).join("");
  $("#jobResults").innerHTML = html;
  $("#showWeakBtn")?.addEventListener("click", () => { $("#showWeak").checked = true; renderJobResults(); });
}

function rankCard(r, rank) {
  const c = r.candidate, p = c.profile || {}, t = TIERS[r.tier];
  const reqs = state.jobPlan || state.reqs;
  const checks = r.checks.map((ch) => {
    const req = reqs.find((x) => x.id === ch.id) || { text: "?" };
    return `<li class="check ${ch.status}">
      <span class="ck">${STATUS_ICON[ch.status]}</span>
      <div class="ck-body"><b>${KIND_ICON[req.kind] || ""} ${esc(req.text)} <small class="muted">${req.importance === "nice" ? "nice-to-have" : "must-have"}</small></b>
        ${ch.evidence ? `<q dir="auto">${esc(ch.evidence)}</q>` : ""}
        ${ch.note ? `<small dir="auto">${esc(ch.note)}</small>` : ""}</div></li>`;
  }).join("");
  const ok = r.checks.filter((x) => x.status !== "no").length;
  return `<article class="rank-card ${t.cls}">
    <div class="rank-num">${rank}</div>
    <button class="rank-avatar" data-open="${c.id}" aria-label="Open ${esc(p.name)}">${avatar(c)}</button>
    <div class="body">
      <h4><button class="link-btn strong" data-open="${c.id}" dir="auto">${esc(p.name)}</button></h4>
      <div class="role" dir="auto">${esc(subtitle(p))}</div>
      <p class="why" dir="auto">${esc(r.why.summary)}</p>
      ${r.why.facts.length ? `<div class="minis">${r.why.facts.map((f) => `<span class="mini">${esc(f)}</span>`).join("")}</div>` : ""}
      <details class="why-details"><summary>Why — ${ok} of ${r.checks.length} requirements, with proof from the CV</summary>
        <ul class="checks">${checks}</ul></details>
    </div>
    <div class="right">
      <span class="tier ${t.cls}">${t.label}</span>
      <div class="meter" aria-label="Score ${Math.round(r.score * 100)}%"><i style="width:${Math.round(r.score * 100)}%"></i></div>
      <span class="score">${Math.round(r.score * 100)}%</span>
    </div>
  </article>`;
}

$("#jobResults").addEventListener("click", (e) => {
  const o = e.target.closest("[data-open]");
  if (o) openDrawer(o.dataset.open);
});

$("#exportJob").addEventListener("click", () => {
  if (!state.jobResults.length) return;
  const reqs = state.jobPlan || state.reqs;
  const head = ["Rank", "Tier", "Score", "Name", "Email", "Phone", "City", "Education", "Contracts", "Why", "Missing"];
  reqs.forEach((r) => head.push(`${r.text} (${r.importance})`));
  const rows = [head];
  [...state.jobResults].sort((a, b) => b.score - a.score).forEach((r, i) => {
    const p = r.candidate.profile || {}, inf = r.candidate.info || {};
    const row = [i + 1, TIERS[r.tier].label, Math.round(r.score * 100) + "%", p.name, p.email, p.phone, inf.city,
      EDU_SHORT[inf.education_level] || "", (inf.contracts || []).map(contractShort).join("; "), r.why.summary,
      r.why.gaps.map((g) => g.text).join("; ")];
    r.checks.forEach((ch) => row.push(`${{ met: "Yes", likely: "Likely", no: "No" }[ch.status]}${ch.evidence ? ": " + ch.evidence : ""}`));
    rows.push(row);
  });
  const csv = rows.map((r) => r.map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`).join(",")).join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" }));
  a.download = "job-match.csv";
  a.click();
  URL.revokeObjectURL(a.href);
});

// ---------------------------------------------------------------- tabs & mobile pool
$$(".tab").forEach((t) => t.addEventListener("click", () => {
  $$(".tab").forEach((x) => { x.classList.toggle("active", x === t); x.setAttribute("aria-selected", x === t); });
  ["search", "job", "ask"].forEach((k) => { $(`#tab-${k}`).hidden = t.dataset.tab !== k; });
  $(".filterbar").hidden = t.dataset.tab === "ask";
  if (t.dataset.tab === "ask") $("#filtersPanel").hidden = true;
  if (t.dataset.tab === "ask") $("#askInput").focus();
}));
function togglePool(open) {
  $("#pool").classList.toggle("open", open);
  $("#scrim").classList.toggle("show", open);
}
$("#poolToggle").addEventListener("click", () => togglePool(true));
$("#poolClose").addEventListener("click", () => togglePool(false));
$("#scrim").addEventListener("click", () => togglePool(false));

// ---------------------------------------------------------------- AI settings (local / cloud)
let settings = null;

async function openSettings() {
  try { settings = await (await api("/api/settings")).json(); }
  catch (err) { toast(err.message, true); return; }
  const c = settings.cloud;
  $("#cfPreset").innerHTML = settings.presets.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("");
  $("#cfPreset").value = c.preset || "mistral";
  $("#cfBase").value = c.base_url || "";
  $("#cfModel").value = c.model || "";
  $("#cfKey").value = "";
  $("#cfKey").placeholder = c.has_key ? `Saved (${c.key_hint}) — leave empty to keep it` : "Paste your API key";
  $("#cfConsent").checked = !!c.consent;
  $$('input[name="provider"]').forEach((r) => { r.checked = r.value === settings.provider; });
  $("#envLocked").hidden = !settings.env_locked;
  $("#testResult").hidden = true;
  presetNote();
  syncSettingsForm();
  $("#settingsBackdrop").hidden = false;
  $("#settingsModal").hidden = false;
  $(`input[name="provider"][value="${settings.provider}"]`).focus();
}
function closeSettings() {
  $("#settingsBackdrop").hidden = true;
  $("#settingsModal").hidden = true;
}
function chosenProvider() { return $('input[name="provider"]:checked')?.value || "ollama"; }
function syncSettingsForm() {
  const cloud = chosenProvider() === "cloud";
  $("#cloudForm").hidden = !cloud;
  $("#cfTest").hidden = !cloud;
  $("#choiceLocal").classList.toggle("on", !cloud);
  $("#choiceCloud").classList.toggle("on", cloud);
}
function presetNote() {
  const p = (settings?.presets || []).find((x) => x.id === $("#cfPreset").value);
  $("#cfNote").textContent = p ? p.note : "";
  $("#cfModel").placeholder = p && p.model_hint ? `e.g. ${p.model_hint}` : "model name";
}
function settingsBody() {
  return {
    provider: chosenProvider(),
    cloud: {
      preset: $("#cfPreset").value, base_url: $("#cfBase").value.trim(), model: $("#cfModel").value.trim(),
      api_key: $("#cfKey").value.trim(), consent: $("#cfConsent").checked,
    },
  };
}
async function saveSettings() {
  const btn = $("#cfSave"); btn.disabled = true;
  try {
    await api("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(settingsBody()) });
    closeSettings();
    toast(chosenProvider() === "cloud" ? "Cloud AI is on — CVs are sent to your provider" : "AI runs on this computer");
    loadStatus();
    return true;
  } catch (err) { showTest(false, err.message); return false; }
  finally { btn.disabled = false; }
}
function showTest(ok, text) {
  const el = $("#testResult");
  el.hidden = false;
  el.className = "test-result " + (ok ? "ok" : "err");
  el.textContent = text;
}

$("#settingsBtn").addEventListener("click", openSettings);
$("#status").addEventListener("click", openSettings);
$("#settingsClose").addEventListener("click", closeSettings);
$("#cfCancel").addEventListener("click", closeSettings);
$("#settingsBackdrop").addEventListener("click", closeSettings);
$$('input[name="provider"]').forEach((r) => r.addEventListener("change", syncSettingsForm));
$("#cfPreset").addEventListener("change", () => {
  const p = settings.presets.find((x) => x.id === $("#cfPreset").value);
  if (p && p.base_url) $("#cfBase").value = p.base_url;
  presetNote();
});
$("#cfSave").addEventListener("click", saveSettings);
$("#cfTest").addEventListener("click", async () => {
  // save first (the key is only ever stored on the server), then test
  const btn = $("#cfTest"); btn.disabled = true; showTest(true, "Testing…");
  try {
    await api("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(settingsBody()) });
    const t = await (await api("/api/settings/test", { method: "POST" })).json();
    showTest(t.ok, t.ok ? `✓ Connected to ${t.provider} (${t.seconds}s). Settings saved.` : `✕ ${t.error}`);
    if (t.ok) { $("#cfKey").value = ""; $("#cfKey").placeholder = "Saved — leave empty to keep it"; loadStatus(); }
  } catch (err) { showTest(false, err.message); }
  finally { btn.disabled = false; }
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#settingsModal").hidden) closeSettings(); });

// ---------------------------------------------------------------- beta notice
try { if (localStorage.getItem("vaglio-beta-hidden") === "1") $("#beta").hidden = true; } catch {}
$("#betaClose").addEventListener("click", () => {
  $("#beta").hidden = true;
  try { localStorage.setItem("vaglio-beta-hidden", "1"); } catch {}
});

// ---------------------------------------------------------------- boot
loadStatus();
loadCandidates().then(loadFacets).catch((e) => toast(`Could not load candidates: ${e.message}`, true));
setInterval(loadStatus, 30000);
