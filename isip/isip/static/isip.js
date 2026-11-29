// Isip: dialogs, the L shortcut, heatmap tooltips, theme, busy states. No dependencies.
(function () {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));

  // ---- dialogs
  const logDialog = $("#log-dialog");
  function openDialog(d) { if (d && !d.open) { d.showModal(); const f = $("input[autofocus], select, input", d); if (f) f.focus(); } }
  $$("[data-open-log]").forEach(b => b.addEventListener("click", () => openDialog(logDialog)));
  $$("[data-open]").forEach(b => b.addEventListener("click", () => openDialog($(b.dataset.open))));
  $$("dialog [data-close]").forEach(b => b.addEventListener("click", () => b.closest("dialog").close()));
  $$("dialog").forEach(d => d.addEventListener("click", e => { if (e.target === d) d.close(); }));
  document.addEventListener("keydown", e => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) || document.activeElement.isContentEditable;
    if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey && (e.key === "l" || e.key === "L") && logDialog) {
      e.preventDefault(); openDialog(logDialog);
    }
  });

  // ---- log form: lessons follow the chosen skill; "other" minutes replaces the chips
  const data = $("#lessons-data");
  const lessons = data ? JSON.parse(data.textContent || "{}") : {};
  const skillSel = $("[data-skill-select]"), lessonSel = $("[data-lesson-select]");
  function fillLessons() {
    if (!skillSel || !lessonSel) return;
    lessonSel.replaceChildren(new Option("None", ""));
    let group = null, last = "";
    (lessons[skillSel.value] || []).forEach(l => {
      if (l.module !== last) { group = document.createElement("optgroup"); group.label = l.module; lessonSel.append(group); last = l.module; }
      group.append(new Option(l.title, l.id));
    });
  }
  if (skillSel) { skillSel.addEventListener("change", fillLessons); fillLessons(); }
  const other = $("[data-minutes-other]");
  if (other) {
    other.addEventListener("input", () => { if (other.value) $$("input[name=minutes]").forEach(r => (r.checked = false)); });
    $$("input[name=minutes]").forEach(r => r.addEventListener("change", () => (other.value = "")));
  }

  // ---- tooltips for heatmap days and week bars
  const tip = $("#tip");
  const fmt = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });
  function text(el) {
    const d = new Date(el.dataset.d + "T12:00:00"), v = parseFloat(el.dataset.v || "0");
    if (el.dataset.week) return `${v ? v.toFixed(1) : "No"} points · week of ${fmt.format(d)}`;
    const c = parseInt(el.dataset.c || "0", 10);
    return c ? `${c} contribution${c === 1 ? "" : "s"} · ${v.toFixed(1)} pts on ${fmt.format(d)}` : `No contributions on ${fmt.format(d)}`;
  }
  function show(el) {
    tip.textContent = text(el); tip.hidden = false;
    const r = el.getBoundingClientRect(), t = tip.getBoundingClientRect();
    tip.style.left = Math.max(8, Math.min(innerWidth - t.width - 8, r.left + r.width / 2 - t.width / 2)) + "px";
    tip.style.top = Math.max(8, r.top - t.height - 8) + "px";
  }
  $$("rect[data-d]").forEach(el => {
    el.addEventListener("mouseenter", () => show(el));
    el.addEventListener("mouseleave", () => (tip.hidden = true));
    const a = el.closest("a");
    if (a) { a.setAttribute("aria-label", text(el)); a.addEventListener("focus", () => show(el)); a.addEventListener("blur", () => (tip.hidden = true)); }
  });

  // ---- theme: follows the system until you pick one
  const btn = $("[data-theme-toggle]");
  if (btn) btn.addEventListener("click", () => {
    const root = document.documentElement;
    const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = dark ? "light" : "dark";
    try { localStorage.setItem("isip-theme", root.dataset.theme); } catch (e) {}
  });

  // ---- small conveniences
  $$("[data-autosubmit]").forEach(s => s.addEventListener("change", () => s.form.submit()));
  $$("form[data-busy]").forEach(f => f.addEventListener("submit", () => {
    f.setAttribute("aria-busy", "true");
    const b = $("button[type=submit], button:not([type])", f);
    if (b) { b.dataset.label = b.textContent; b.textContent = f.dataset.busy; }
  }));
})();
