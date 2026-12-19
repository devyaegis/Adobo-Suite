// Sarsa: dialogs, the L shortcut, heatmap tooltips, theme, busy states. No dependencies.
(function () {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));

  // ---- dialogs
  const logDialog = $("#log-dialog");
  function openDialog(d) {
    if (d && !d.open) {
      d.showModal();
      const f = $$("input[autofocus], select, input:not([type=hidden])", d).find(x => x.offsetParent !== null);   // the visible panel's
      if (f) f.focus();
    }
  }
  $$("[data-open-log]").forEach(b => b.addEventListener("click", () => openDialog(logDialog)));
  $$("[data-open]").forEach(b => b.addEventListener("click", () => openDialog($(b.dataset.open))));
  $$(".nav a[aria-current], .tabs a[aria-current]").forEach(a => a.scrollIntoView({ block: "nearest", inline: "nearest" }));
  if (/^#[\w-]+$/.test(location.hash)) { const d = $("dialog" + location.hash); if (d) openDialog(d); }   // /skills#new-area
  $$("dialog [data-close]").forEach(b => b.addEventListener("click", () => b.closest("dialog").close()));
  $$("dialog").forEach(d => d.addEventListener("click", e => { if (e.target === d) d.close(); }));
  document.addEventListener("keydown", e => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) || document.activeElement.isContentEditable;
    if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey && (e.key === "l" || e.key === "L") && logDialog) {
      e.preventDefault(); openDialog(logDialog);
    }
  });

  // ---- quick log: Study (time on a skill) or Life (today's habits, numbers and journal lines)
  function logMode(mode) {
    if (!logDialog) return;
    logDialog.dataset.logMode = mode;
    $$("[data-log-panel]", logDialog).forEach(p => (p.hidden = p.dataset.logPanel !== mode));
    $$("[data-log-tab]", logDialog).forEach(t => t.setAttribute("aria-selected", String(t.dataset.logTab === mode)));
  }
  if (logDialog) {
    logMode(logDialog.dataset.logMode || "study");
    $$("[data-log-tab]", logDialog).forEach(t => t.addEventListener("click", () => logMode(t.dataset.logTab)));
  }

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
  $$("[data-theme-toggle]").forEach(btn => btn.addEventListener("click", () => {
    const root = document.documentElement;
    const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = dark ? "light" : "dark";
    try { localStorage.setItem("sarsa-theme", root.dataset.theme); } catch (e) {}
  }));
  // phone "More" menu: close it on a tap elsewhere or Escape
  document.addEventListener("click", e => $$("details.more[open]").forEach(d => { if (!d.contains(e.target)) d.open = false; }));
  document.addEventListener("keydown", e => { if (e.key === "Escape") $$("details.more[open]").forEach(d => (d.open = false)); });

  // ---- focus check-in dial: drag the knob, click a mood, or use the arrow keys
  const dial = $("[data-dial]");
  if (dial) {
    const geo = JSON.parse($("[data-dial-geo]").textContent);
    const input = $("[data-mood-input]"), knob = $("[data-knob]"), name = $("[data-mood-name]");
    const set = m => {
      m = Math.max(1, Math.min(5, m));
      const g = geo[m - 1];
      input.value = m;
      knob.setAttribute("cx", g.kx); knob.setAttribute("cy", g.ky);
      name.textContent = g.name;
      $$("[data-tick]", dial).forEach(t => t.classList.toggle("on", +t.dataset.tick === m));
      dial.setAttribute("aria-valuenow", m); dial.setAttribute("aria-valuetext", g.name);
    };
    const fromPointer = e => {
      const r = dial.getBoundingClientRect();
      const x = e.clientX - (r.left + r.width / 2), y = e.clientY - (r.top + r.height / 2);
      let deg = Math.atan2(x, -y) * 180 / Math.PI;           // 0 = top, clockwise
      deg = Math.max(-120, Math.min(120, deg));
      set(Math.round((deg + 120) / 60) + 1);
    };
    let dragging = false;
    dial.addEventListener("pointerdown", e => { dragging = true; dial.setPointerCapture(e.pointerId); fromPointer(e); });
    dial.addEventListener("pointermove", e => { if (dragging) fromPointer(e); });
    dial.addEventListener("pointerup", () => (dragging = false));
    dial.addEventListener("keydown", e => {
      const m = +input.value;
      if (e.key === "ArrowRight" || e.key === "ArrowUp") { e.preventDefault(); set(m + 1); }
      if (e.key === "ArrowLeft" || e.key === "ArrowDown") { e.preventDefault(); set(m - 1); }
      if (e.key === "Home") { e.preventDefault(); set(1); }
      if (e.key === "End") { e.preventDefault(); set(5); }
    });
  }

  // ---- guided focus session: a ring timer that logs the time (and can tick the lesson) when you finish
  const session = $("#session");
  if (session) {
    const ring = $("[data-s-ring]", session), timeEl = $("[data-s-time]", session), ofEl = $("[data-s-of]", session);
    const toggle = $("[data-s-toggle]", session);
    let target = 25 * 60, startedAt = 0, banked = 0, running = false, tick = null;
    const elapsed = () => banked + (running ? (Date.now() - startedAt) / 1000 : 0);
    const mmss = s => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    function draw() {
      const e = elapsed(), left = target - e;
      timeEl.textContent = left >= 0 ? mmss(left) : "+" + mmss(-left);
      ofEl.textContent = left >= 0 ? `of ${Math.round(target / 60)} min` : "time's up: keep going or finish";
      ring.setAttribute("stroke-dashoffset", String(1000 - Math.min(1, e / target) * 1000));
    }
    function stop() { if (running) { banked = elapsed(); running = false; } clearInterval(tick); }
    function start() { startedAt = Date.now(); running = true; clearInterval(tick); tick = setInterval(draw, 1000); draw(); }
    $$("[data-session]").forEach(b => b.addEventListener("click", () => {
      const d = b.dataset;
      target = Math.max(1, parseFloat(d.minutes || "25")) * 60; banked = 0;
      $("[data-s-skill]", session).textContent = d.skillTitle || "Guided session";
      $("[data-s-title]", session).textContent = d.title || "Focus";
      $("[data-s-skill-input]", session).value = d.skill || "";
      $("[data-s-lesson-input]", session).value = d.lesson || "";
      $("[data-s-done-btn]", session).hidden = !d.lesson;
      session.dataset.state = "run"; toggle.textContent = "Pause";
      session.showModal(); start();
    }));
    toggle.addEventListener("click", () => {
      if (running) { stop(); toggle.textContent = "Resume"; } else { start(); toggle.textContent = "Pause"; }
    });
    $("[data-s-finish]", session).addEventListener("click", () => {
      stop();
      const min = Math.max(1, Math.round(elapsed() / 60));
      $("[data-s-minutes-input]", session).value = min;
      $("[data-s-summary]", session).textContent = `You studied ${min} minute${min === 1 ? "" : "s"}.`;
      session.dataset.state = "done";
    });
    $$("[data-s-cancel]", session).forEach(b => b.addEventListener("click", () => { stop(); session.close(); }));
    session.addEventListener("cancel", e => { if (running) e.preventDefault(); });   // Esc mid-session doesn't lose it
    session.addEventListener("close", stop);
  }

  // ---- tell Sarsa this window is still open (an app-window Sarsa stops a few minutes after the last one closes)
  setInterval(() => { fetch("/alive", { cache: "no-store" }).catch(() => {}); }, 20000);

  // ---- small conveniences
  $$(".tracker-scroll").forEach(el => { el.scrollLeft = el.scrollWidth; });   // phones: open on this week
  $$("[data-edit-toggle]").forEach(b => b.addEventListener("click", () => {
    const scope = b.closest("li") || b.closest(".module");
    const panel = scope && scope.querySelector(":scope > .edit-panel");
    if (!panel) return;
    panel.hidden = !panel.hidden;
    b.setAttribute("aria-expanded", String(!panel.hidden));
    if (!panel.hidden) { const i = panel.querySelector("input:not([type=hidden])"); if (i) { i.focus(); i.select(); } }
  }));
  $$("[data-confirm]").forEach(b => b.addEventListener("click", e => { if (!confirm(b.dataset.confirm)) e.preventDefault(); }));
  $$("[data-autosubmit]").forEach(s => s.addEventListener("change", () => s.form.submit()));
  $$("[data-drop]").forEach(z => {
    const input = $("[data-autoupload]", z);
    input.addEventListener("change", () => { if (input.files.length) { z.classList.add("over"); z.submit(); } });
    ["dragenter", "dragover"].forEach(t => z.addEventListener(t, () => z.classList.add("over")));
    ["dragleave", "drop"].forEach(t => z.addEventListener(t, () => z.classList.remove("over")));
  });
  $$("form[data-busy]").forEach(f => f.addEventListener("submit", () => {
    f.setAttribute("aria-busy", "true");
    const b = $("button[type=submit], button:not([type])", f);
    if (b && !b.classList.contains("iconbtn")) { b.dataset.label = b.textContent; b.textContent = f.dataset.busy; }
  }));
})();
