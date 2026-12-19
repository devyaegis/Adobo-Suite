// Sarsa graph: a small force layout on a canvas (no libraries). Skills are big coloured nodes, pages small ones,
// [[wikilinks]] and skill membership are the lines. Drag nodes, drag the background to pan, scroll to zoom.
(function () {
  const canvas = document.querySelector("[data-graph]");
  if (!canvas) return;
  const data = JSON.parse(document.getElementById("graph-data").textContent);
  const tip = document.querySelector("[data-graph-tip]");
  const search = document.querySelector("[data-graph-search]");
  const ctx = canvas.getContext("2d");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const byId = new Map();
  const nodes = data.nodes.map((n, i) => {
    const o = Object.assign({}, n, { x: 0, y: 0, vx: 0, vy: 0, fixed: false, nb: new Set() });
    o.r = n.kind === "skill" ? 9 + Math.sqrt(n.degree) * 2.2 : 3.2 + Math.sqrt(n.degree) * 1.1;
    byId.set(n.id, o);
    return o;
  });
  const links = data.links.map(l => ({ a: byId.get(l.source), b: byId.get(l.target) })).filter(l => l.a && l.b);
  links.forEach(l => { l.a.nb.add(l.b); l.b.nb.add(l.a); });

  // starting layout: skills on a circle, their pages around them, loose pages scattered
  const skills = nodes.filter(n => n.kind === "skill");
  const R = 120 + skills.length * 14;
  skills.forEach((s, i) => { const a = (i / Math.max(1, skills.length)) * Math.PI * 2; s.x = Math.cos(a) * R; s.y = Math.sin(a) * R; });
  nodes.forEach(n => {
    if (n.kind === "skill") return;
    const home = [...n.nb].find(m => m.kind === "skill");
    const cx = home ? home.x : 0, cy = home ? home.y : 0, a = Math.random() * Math.PI * 2, d = 30 + Math.random() * 60;
    n.x = cx + Math.cos(a) * d; n.y = cy + Math.sin(a) * d;
  });
  if (data.scope) { const s = byId.get("skill:" + data.scope); if (s) { s.x = 0; s.y = 0; } }

  // physics
  let alpha = 1;
  function tick() {
    const k = alpha;
    for (let i = 0; i < nodes.length; i++) {                       // repulsion
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j];
        let dx = b.x - a.x, dy = b.y - a.y, d2 = dx * dx + dy * dy;
        if (d2 < 0.01) { dx = Math.random() - .5; dy = Math.random() - .5; d2 = .5; }
        if (d2 > 250000) continue;
        const f = (a.kind === "skill" && b.kind === "skill" ? 5200 : a.kind === "skill" || b.kind === "skill" ? 2600 : 900) / d2 * k;
        const d = Math.sqrt(d2), fx = dx / d * f, fy = dy / d * f;
        a.vx -= fx; a.vy -= fy; b.vx += fx; b.vy += fy;
      }
    }
    for (const l of links) {                                         // springs
      const want = l.a.kind === "skill" || l.b.kind === "skill" ? 85 : 55;
      const dx = l.b.x - l.a.x, dy = l.b.y - l.a.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = (d - want) * 0.04 * k, fx = dx / d * f, fy = dy / d * f;
      l.a.vx += fx; l.a.vy += fy; l.b.vx -= fx; l.b.vy -= fy;
    }
    for (const n of nodes) {                                         // gentle pull to the middle, damping
      n.vx -= n.x * 0.004 * k; n.vy -= n.y * 0.004 * k;
      if (n.fixed) { n.vx = n.vy = 0; continue; }
      n.vx *= 0.82; n.vy *= 0.82;
      n.x += Math.max(-30, Math.min(30, n.vx)); n.y += Math.max(-30, Math.min(30, n.vy));
    }
    alpha = Math.max(0, alpha * 0.985 - 0.0005);
  }
  if (reduce) for (let i = 0; i < 400; i++) tick();

  // view
  let W = 0, H = 0, scale = 1, ox = 0, oy = 0, hover = null, query = "";
  const dpr = () => window.devicePixelRatio || 1;
  function resize() {
    const r = canvas.getBoundingClientRect();
    W = r.width; H = r.height;
    canvas.width = W * dpr(); canvas.height = H * dpr();
    if (!ox && !oy) { ox = W / 2; oy = H / 2; }
    fit(); draw();
  }
  new ResizeObserver(resize).observe(canvas);
  const toScreen = (x, y) => [x * scale + ox, y * scale + oy];
  const toWorld = (x, y) => [(x - ox) / scale, (y - oy) / scale];

  function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function draw() {
    const P = dpr();
    ctx.setTransform(P, 0, 0, P, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const line = css("--line-2"), ink = css("--ink"), muted = css("--muted"), indigo = css("--indigo"),
          card = css("--card"), page = css("--heat-2");
    const focus = hover ? new Set([hover, ...hover.nb]) : null;
    const match = query ? new Set(nodes.filter(n => n.label.toLowerCase().includes(query))) : null;
    ctx.lineWidth = 1;
    for (const l of links) {
      const on = focus && focus.has(l.a) && focus.has(l.b) && (l.a === hover || l.b === hover);
      ctx.globalAlpha = focus ? (on ? 0.9 : 0.06) : 0.5;
      ctx.strokeStyle = on ? indigo : line;
      ctx.lineWidth = on ? 1.6 : 1;
      const [x1, y1] = toScreen(l.a.x, l.a.y), [x2, y2] = toScreen(l.b.x, l.b.y);
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
    }
    for (const n of nodes) {
      const [x, y] = toScreen(n.x, n.y);
      if (x < -40 || y < -40 || x > W + 40 || y > H + 40) continue;
      const r = n.r * Math.max(0.6, Math.min(1.6, scale));
      const dim = (focus && !focus.has(n)) || (match && !match.has(n));
      ctx.globalAlpha = dim ? 0.15 : 1;
      ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = n.kind === "skill" ? n.color : (n.color || page);
      if (n.kind !== "skill" && !n.color) ctx.fillStyle = page;
      ctx.fill();
      if (n.kind === "skill") { ctx.lineWidth = 3; ctx.strokeStyle = card; ctx.stroke(); }
      else if (n.kind === "note") { ctx.lineWidth = 1.5; ctx.strokeStyle = indigo; ctx.stroke(); }
      else if (n.kind === "writing") { ctx.lineWidth = 1.5; ctx.strokeStyle = card; ctx.stroke(); }
      if (match && match.has(n)) { ctx.lineWidth = 2.5; ctx.strokeStyle = indigo; ctx.beginPath(); ctx.arc(x, y, r + 4, 0, Math.PI * 2); ctx.stroke(); }
      const label = n.kind === "skill" || scale > 1.35 || (focus && focus.has(n)) || (match && match.has(n));
      if (label && !dim) {
        ctx.globalAlpha = 1;
        ctx.font = `${n.kind === "skill" ? 700 : 500} ${n.kind === "skill" ? 13 : 11}px Manrope, system-ui, sans-serif`;
        ctx.fillStyle = n.kind === "skill" ? ink : muted;
        ctx.textAlign = "center";
        ctx.fillText(n.label.length > 34 ? n.label.slice(0, 32) + "…" : n.label, x, y + r + 13);
      }
    }
    ctx.globalAlpha = 1;
  }

  // zoom to fit everything, until you take over the view
  let touched = false, ticks = 0;
  function fit() {
    if (touched || !nodes.length || !W) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const n of nodes) { x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y); x1 = Math.max(x1, n.x); y1 = Math.max(y1, n.y); }
    const pad = 70;
    scale = Math.max(0.2, Math.min(1.6, (W - pad * 2) / Math.max(1, x1 - x0), (H - pad * 2) / Math.max(1, y1 - y0)));
    ox = W / 2 - (x0 + x1) / 2 * scale; oy = H / 2 - (y0 + y1) / 2 * scale;
  }
  function loop() {
    if (alpha > 0.002) { tick(); ticks++; if (ticks % 30 === 0) fit(); draw(); }
    else if (ticks && !touched) { fit(); draw(); ticks = 0; }
    requestAnimationFrame(loop);
  }
  if (!reduce) requestAnimationFrame(loop);

  // interaction
  function nodeAt(px, py) {
    let best = null, bd = Infinity;
    for (const n of nodes) {
      const [x, y] = toScreen(n.x, n.y), r = n.r * Math.max(0.6, Math.min(1.6, scale)) + 5;
      const d = (x - px) ** 2 + (y - py) ** 2;
      if (d < r * r && d < bd) { best = n; bd = d; }
    }
    return best;
  }
  let drag = null, pan = null, moved = false;
  const pos = e => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  canvas.addEventListener("pointerdown", e => {
    const [px, py] = pos(e); moved = false;
    canvas.setPointerCapture(e.pointerId);
    const n = nodeAt(px, py);
    touched = true;
    if (n) { drag = n; n.fixed = true; alpha = Math.max(alpha, 0.3); }
    else pan = [px - ox, py - oy];
  });
  canvas.addEventListener("pointermove", e => {
    const [px, py] = pos(e);
    if (drag) { moved = true; [drag.x, drag.y] = toWorld(px, py); if (reduce) draw(); return; }
    if (pan) { moved = true; ox = px - pan[0]; oy = py - pan[1]; draw(); return; }
    const n = nodeAt(px, py);
    if (n !== hover) {
      hover = n; canvas.style.cursor = n ? "pointer" : "grab"; draw();
      if (n) {
        tip.textContent = `${n.label} · ${n.kind} · ${n.degree} link${n.degree === 1 ? "" : "s"}`;
        tip.hidden = false;
      } else tip.hidden = true;
    }
    if (hover) { tip.style.left = px + 14 + "px"; tip.style.top = py + 10 + "px"; }
  });
  canvas.addEventListener("pointerup", e => {
    if (drag) { drag.fixed = false; if (!moved) window.location.href = drag.url; }
    drag = null; pan = null;
  });
  canvas.addEventListener("pointerleave", () => { hover = null; tip.hidden = true; draw(); });
  canvas.addEventListener("wheel", e => {
    e.preventDefault(); touched = true;
    const [px, py] = pos(e), [wx, wy] = toWorld(px, py);
    scale = Math.max(0.2, Math.min(4, scale * Math.exp(-e.deltaY * 0.0015)));
    ox = px - wx * scale; oy = py - wy * scale; draw();
  }, { passive: false });
  canvas.addEventListener("keydown", e => {                         // keyboard: +/- zoom, arrows pan
    const step = 40;
    if (e.key === "+" || e.key === "=") scale = Math.min(4, scale * 1.2);
    else if (e.key === "-") scale = Math.max(0.2, scale / 1.2);
    else if (e.key === "ArrowLeft") ox += step; else if (e.key === "ArrowRight") ox -= step;
    else if (e.key === "ArrowUp") oy += step; else if (e.key === "ArrowDown") oy -= step;
    else return;
    e.preventDefault(); draw();
  });
  if (search) {
    search.addEventListener("input", () => { query = search.value.trim().toLowerCase(); draw(); });
    search.addEventListener("keydown", e => {
      if (e.key !== "Enter") return;
      const n = nodes.find(m => query && m.label.toLowerCase().includes(query));
      if (n) { scale = Math.max(scale, 1.6); ox = W / 2 - n.x * scale; oy = H / 2 - n.y * scale; hover = n; draw(); }
    });
  }
  new MutationObserver(draw).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", draw);
})();
