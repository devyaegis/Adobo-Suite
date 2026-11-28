"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const COLORS = ["#d0453f", "#2f6fdb", "#2f9e5b", "#9b4dca", "#e07b2a", "#139ab0", "#c2399a", "#7a8a1a", "#5a5fd6", "#a0522d", "#1f8f7a", "#b8860b"];
const color = (i) => COLORS[i % COLORS.length];
const level = (p) => (p == null ? "na" : p < 10 ? 0 : p < 25 ? 1 : p < 50 ? 2 : 3);
const fmtDate = (s) => new Date(s).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

async function api(url, opts) {
  const r = await fetch(url, opts);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

// ---------- routing ----------
function route() {
  const [, view = "check", id] = location.hash.split("/");
  $$(".view").forEach((v) => v.classList.remove("show"));
  $$("nav a").forEach((a) => a.classList.toggle("active", a.dataset.nav === view || (view === "report" && a.dataset.nav === "reports")));
  $(`#view-${view}`)?.classList.add("show");
  if (view === "reports") loadReports();
  if (view === "library") loadLibrary();
  if (view === "report") loadReport(id);
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

// ---------- new check ----------
const form = $("#check-form");
const fileInput = $("input[type=file]", form);
const drop = $("#drop");
const showFiles = () => ($("#file-list").textContent = [...fileInput.files].map((f) => f.name).join(", "));
fileInput.addEventListener("change", showFiles);
["dragenter", "dragover"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((e) => drop.addEventListener(e, () => drop.classList.remove("over")));
drop.addEventListener("drop", (ev) => { ev.preventDefault(); fileInput.files = ev.dataTransfer.files; showFiles(); });

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const fd = new FormData(form);
  for (const n of ["check_library", "check_web", "exclude_quotes", "exclude_refs", "save"]) fd.set(n, form.elements[n].checked ? "1" : "0");
  const err = $("#check-error");
  err.hidden = true;
  const btn = $("button[type=submit]", form);
  btn.disabled = true;
  $("#job").hidden = false;
  try {
    const { job } = await api("/api/check", { method: "POST", body: fd });
    let j;
    do {
      await new Promise((r) => setTimeout(r, 700));
      j = await api(`/api/jobs/${job}`);
      $(".bar div").style.width = `${Math.round(j.progress * 100)}%`;
      $("#job-msg").textContent = j.message;
    } while (j.status === "running");
    if (j.status === "error") throw new Error(j.message);
    if (j.errors?.length) alert("Some files were skipped:\n" + j.errors.join("\n"));
    form.reset(); showFiles();
    location.hash = j.reports.length === 1 ? `#/report/${j.reports[0]}` : "#/reports";
  } catch (e) {
    err.textContent = e.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
    $("#job").hidden = true;
    $(".bar div").style.width = "0";
  }
});

// ---------- lists ----------
function filterable(input, table) {
  input.oninput = () => {
    const q = input.value.toLowerCase();
    $$("tbody tr", table).forEach((tr) => (tr.hidden = !tr.textContent.toLowerCase().includes(q)));
  };
}

async function loadReports() {
  const rows = await api("/api/reports");
  const tb = $("#reports-table tbody");
  tb.innerHTML = rows.map((r) => `
    <tr data-href="#/report/${r.id}">
      <td>${esc(r.title)}</td><td>${esc(r.author)}</td><td>${fmtDate(r.created)}</td><td>${r.words}</td>
      <td><span class="pill lvl-${level(r.score)}">${r.score}%</span></td>
      <td>${r.ai_score == null ? '<span class="muted">n/a</span>' : `<span class="muted">${r.ai_score}/100</span>`}</td>
      <td><button class="link" data-del="${r.id}">Delete</button></td>
    </tr>`).join("");
  $("#view-reports .empty").hidden = rows.length > 0;
  filterable($("#report-filter"), $("#reports-table"));
}
$("#reports-table").addEventListener("click", async (ev) => {
  const del = ev.target.closest("[data-del]");
  if (del) {
    if (confirm("Delete this report?")) { await api(`/api/reports/${del.dataset.del}`, { method: "DELETE" }); loadReports(); }
    return;
  }
  const tr = ev.target.closest("tr[data-href]");
  if (tr) location.hash = tr.dataset.href;
});

async function loadLibrary() {
  const rows = await api("/api/library");
  $("#lib-table tbody").innerHTML = rows.map((d) => `
    <tr><td>${esc(d.title)}</td><td>${esc(d.author)}</td><td>${d.kind === "submission" ? "Submission" : "Reference"}</td>
    <td>${fmtDate(d.created)}</td><td>${d.words}</td><td><button class="link" data-del="${d.id}">Remove</button></td></tr>`).join("");
  $("#view-library .empty").hidden = rows.length > 0;
  filterable($("#lib-filter"), $("#lib-table"));
}
$("#lib-table").addEventListener("click", async (ev) => {
  const del = ev.target.closest("[data-del]");
  if (del && confirm("Remove from library? Future checks won't compare against it.")) {
    await api(`/api/library/${del.dataset.del}`, { method: "DELETE" });
    loadLibrary();
  }
});
$("#lib-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  $("#lib-msg").textContent = "Adding…";
  try {
    const r = await api("/api/library", { method: "POST", body: new FormData(f) });
    $("#lib-msg").textContent = `Added ${r.added.length}.` + (r.errors.length ? " Skipped: " + r.errors.join("; ") : "");
    f.reset();
    loadLibrary();
  } catch (e) { $("#lib-msg").textContent = e.message; }
});

// ---------- report ----------
let R = null;

async function loadReport(id) {
  R = await api(`/api/reports/${id}`);
  document.title = `${R.title} · Adobo Write`;
  $("#r-title").textContent = R.title;
  $("#r-meta").textContent = [R.author, fmtDate(R.created), `${R.words} words`, `${R.counted_words} checked`].filter(Boolean).join(" · ");
  const sc = $("#r-score");
  sc.className = `score lvl-${level(R.score)}`;
  sc.innerHTML = `<div>${Math.round(R.score)}%<small>similarity</small></div>`;
  $("#r-warnings").innerHTML = R.warnings.map((w) => `<div class="warn">${esc(w)}</div>`).join("");
  renderText();
  renderSources();
  renderStyle();
  $("#r-detail").hidden = true;
}

function renderText() {
  const t = R.text;
  const marks = [
    ...R.matches.map((m, i) => ({ ...m, type: "m", i })),
    ...R.excluded.map((x) => ({ ...x, type: "x" })),
  ].sort((a, b) => a.start - b.start);
  let html = "", pos = 0;
  for (const m of marks) {
    if (m.start < pos) continue;
    html += esc(t.slice(pos, m.start));
    const body = esc(t.slice(m.start, m.end));
    if (m.type === "m") {
      html += `<mark data-m="${m.i}" data-s="${m.source}" style="--c:${color(m.source)}"><span class="tag">${m.source + 1}</span>${body}</mark>`;
    } else {
      html += `<span class="excl" title="Not checked (${m.reason})">${body}</span>`;
    }
    pos = m.end;
  }
  html += esc(t.slice(pos));
  $("#r-text").innerHTML = html;
}

function renderSources() {
  const ol = $("#r-sources");
  if (!R.sources.length) {
    ol.innerHTML = `<li style="display:block" class="muted">No matching sources found.</li>`;
  } else {
    ol.innerHTML = R.sources.map((s, i) => `
      <li data-s="${i}" style="--c:${color(i)}">
        <span class="num">${i + 1}</span>
        <div class="t"><div title="${esc(s.title)}">${esc(s.title)}</div>
          <div class="kind">${s.kind === "web" ? esc(new URL(s.url).hostname) : "Library"} · ${s.words} words</div></div>
        <span class="pct">${s.pct}%</span>
      </li>`).join("");
  }
  $("#r-checked").textContent = `Checked ${R.library_sources_checked} library and ${R.web_sources_checked} web sources. Shortest match: ${R.options.min_words} words.`;
}

let focused = null;
$("#r-sources").addEventListener("click", (ev) => {
  const li = ev.target.closest("li[data-s]");
  if (!li) return;
  const s = +li.dataset.s;
  focused = focused === s ? null : s;
  $$("#r-sources li").forEach((x) => x.classList.toggle("active", +x.dataset.s === focused));
  $$("#r-text mark").forEach((m) => m.classList.toggle("dim", focused !== null && +m.dataset.s !== focused));
  if (focused !== null) {
    $(`#r-text mark[data-s="${focused}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    const first = R.matches.findIndex((m) => m.source === focused);
    if (first >= 0) showDetail(first);
  }
});

$("#r-text").addEventListener("click", (ev) => {
  const m = ev.target.closest("mark");
  if (m) showDetail(+m.dataset.m);
});

function showDetail(i) {
  const m = R.matches[i];
  const s = R.sources[m.source];
  $$("#r-text mark").forEach((x) => x.classList.toggle("sel", +x.dataset.m === i));
  const same = R.matches.map((x, j) => [x, j]).filter(([x]) => x.source === m.source);
  const k = same.findIndex(([, j]) => j === i);
  const link = s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.url)}</a>` : "From your library";
  const d = $("#r-detail");
  d.hidden = false;
  d.style.setProperty("--c", color(m.source));
  d.innerHTML = `
    <div class="card-head"><h2>Source ${m.source + 1}: match ${k + 1} of ${same.length}</h2>
      <span><button data-go="${same[k - 1]?.[1] ?? ""}" ${k === 0 ? "disabled" : ""}>‹</button>
      <button data-go="${same[k + 1]?.[1] ?? ""}" ${k === same.length - 1 ? "disabled" : ""}>›</button></span></div>
    <div class="small"><strong>${esc(s.title)}</strong><br>${link}</div>
    <div class="compare">
      <h3>This paper (${m.words} words)</h3>
      <blockquote>${esc(R.text.slice(m.start, m.end))}</blockquote>
      <h3>Source</h3>
      <blockquote>…${esc(m.before)}<span class="hl">${esc(m.excerpt)}</span>${esc(m.after)}…</blockquote>
    </div>`;
  $$("[data-go]", d).forEach((b) => b.addEventListener("click", () => {
    const j = +b.dataset.go;
    showDetail(j);
    $(`#r-text mark[data-m="${j}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  }));
}

function renderStyle() {
  const st = R.style;
  const el = $("#r-style");
  if (st.score == null) {
    el.innerHTML = `<h2>Writing signals</h2><p class="muted small">${esc(st.note)}</p>`;
    return;
  }
  const lvlColor = { low: "#3a9a5b", moderate: "#c9a227", high: "#d0453f" }[st.level];
  el.innerHTML = `
    <div class="card-head"><h2>Writing signals <span class="muted small">(experimental)</span></h2>
      <span class="pill" style="background:${lvlColor}">${st.score}/100</span></div>
    <p class="muted small">${esc(st.note)}</p>
    ${st.signals.map((s) => `
      <div class="sig" title="${esc(s.help)}">
        <div class="small"><strong>${esc(s.name)}:</strong> ${s.value}</div>
        <div class="meter" style="--c:${s.risk > 0.6 ? "#d0453f" : s.risk > 0.3 ? "#c9a227" : "#3a9a5b"}"><div style="width:${Math.max(3, s.risk * 100)}%"></div></div>
        ${s.examples?.length ? `<div class="muted small">${s.examples.map(esc).join(", ")}</div>` : ""}
      </div>`).join("")}`;
}

$("#r-show-excl").addEventListener("change", (ev) => $("#r-text").classList.toggle("hide-excl", !ev.target.checked));
$("#r-print").addEventListener("click", () => window.print());

route();
