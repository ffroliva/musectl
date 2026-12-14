/* musectl 404 page: safe path readout, Did you mean matcher, and Break the 404.
 * Visitor path text enters the DOM via textContent only. No sound or external requests.
 */
(function () {
  "use strict";

  const root = document.querySelector("[data-nb-404]");
  if (!root) return;
  const $ = (sel) => root.querySelector(sel);
  document.body.classList.add("nb-is-404");
  root.classList.add("nb-404--ready");

  const decodeSafe = (s) => {
    try { return decodeURIComponent(s); } catch (_) { return s; }
  };
  const normSlug = (s) =>
    decodeSafe(String(s || "")).toLowerCase().replace(/_/g, "-").replace(/\.(html|md)$/i, "").replace(/^\/+|\/+$/g, "");

  function editDist(a, b) {
    const m = a.length, n = b.length;
    const d = Array.from({ length: m + 1 }, (_, i) => [i]);
    for (let j = 1; j <= n; j++) d[0][j] = j;
    for (let i = 1; i <= m; i++) {
      for (let j = 1; j <= n; j++) {
        let v = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
        if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) v = Math.min(v, d[i - 2][j - 2] + 1);
        d[i][j] = v;
      }
    }
    return d[m][n];
  }

  function stripBase(pathname, basePath) {
    const p = pathname.startsWith("/") ? pathname : "/" + pathname;
    return basePath && basePath !== "/" && p.toLowerCase().startsWith(basePath.toLowerCase()) ? p.slice(basePath.length) : p;
  }

  function findClosestPage(pathname, basePath) {
    const rel = normSlug(stripBase(pathname, basePath));
    if (!rel) return null;
    const segs = rel.split("/").filter(Boolean);
    const queries = segs.length > 1 ? [rel, segs[segs.length - 1]] : [rel];
    let best = null, bestScore = Infinity;

    for (const a of document.querySelectorAll(".md-nav--primary a.md-nav__link[href]")) {
      const rawHref = a.getAttribute("href");
      if (!rawHref || rawHref.startsWith("#")) continue;
      let targetPath;
      try { targetPath = new URL(rawHref, window.location.origin).pathname; } catch (_) { continue; }
      const slug = normSlug(stripBase(targetPath, basePath));
      if (!slug) continue;
      const title = (a.textContent || "").trim().replace(/\s+/g, " ");
      const titleSlug = normSlug(title.replace(/\s+/g, "-"));
      const targets = titleSlug && titleSlug !== slug ? [slug, titleSlug] : [slug];
      for (const q of queries) {
        if (q.length < 3) continue;
        for (const t of targets) {
          let score = q === t ? 0 : q.length >= 4 && t.startsWith(q) ? 0.2 : editDist(q, t) / Math.max(q.length, t.length);
          if (score > 0.2 && editDist(q, t) > Math.max(2, Math.floor(Math.max(q.length, t.length) * 0.4))) score = 1;
          if (score < bestScore) { bestScore = score; best = { title: title || slug, href: targetPath }; }
        }
      }
    }
    return bestScore <= 0.42 ? best : null;
  }

  // Render untrusted requested path via textContent only.
  const basePath = new URL(root.dataset.baseUrl || "/", window.location.origin).pathname;
  const shownPath = decodeSafe(window.location.pathname);
  const pathRow = $("[data-nb-404-path-row]");
  const pathEl = $("[data-nb-404-path]");
  if (pathRow && pathEl && shownPath) { pathEl.textContent = shownPath; pathRow.hidden = false; }

  const match = findClosestPage(window.location.pathname, basePath);
  if (match && $("[data-nb-404-guess-wrap]")) {
    $("[data-nb-404-guess]").setAttribute("href", match.href);
    $("[data-nb-404-guess-title]").textContent = match.title;
    $("[data-nb-404-guess-wrap]").hidden = false;
  }

  const searchBtn = $("[data-nb-404-search]");
  if (searchBtn) {
    searchBtn.addEventListener("click", () => {
      const toggle = document.getElementById("__search");
      if (toggle && !toggle.checked) toggle.click();
      const input = document.querySelector(".md-search__input");
      if (input) input.focus();
    });
  }

  // --- Break the 404 game ---
  const canvas = $("[data-nb-404-canvas]");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");
  const bricksEl = $("[data-nb-404-bricks]");
  const ballsEl = $("[data-nb-404-balls]");
  const statusEl = $("[data-nb-404-status]");
  const actionBtn = $("[data-nb-404-action]");

  const MAP = ["L..L..OOOO..W..W", "L..L..O..O..W..W", "LLLL..O..O..WWWW", "...L..O..O.....W", "...L..OOOO.....W"];
  const COLORS = { L: "#B7F34B", O: "#FF8A3D", W: "#FFFFFF" };
  const WIDE = { w: 640, h: 360, mx: 32, top: 34, gap: 4, rg: 5, bh: 24, pw: 104, ph: 14, py: 322, br: 8, sp: 440, vx: 105, vy: -305, by: 228, fs: 14 };
  const TALL = { w: 380, h: 400, mx: 10, top: 28, gap: 3, rg: 6, bh: 28, pw: 96, ph: 18, py: 356, br: 10, sp: 340, vx: 92, vy: -295, by: 248, fs: 13 };
  const reducedMotion = () => Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const isDark = () => document.body.getAttribute("data-md-color-scheme") === "slate";

  let cfg = WIDE, W = cfg.w, H = cfg.h;
  let bricks = [], particles = [], status = "idle", balls = 3, shake = 0, rafId = 0, lastTs = 0;
  const keys = { left: false, right: false };
  const paddle = { x: (W - cfg.pw) / 2, y: cfg.py, w: cfg.pw, h: cfg.ph, speed: cfg.sp };
  const ball = { x: W / 2, y: cfg.py - cfg.br - 2, r: cfg.br, vx: 0, vy: 0 };

  function buildBricks(aliveMap) {
    const out = [], cols = MAP[0].length, bw = (W - cfg.mx * 2 - cfg.gap * (cols - 1)) / cols;
    for (let r = 0, idx = 0; r < MAP.length; r++) {
      for (let c = 0; c < cols; c++) {
        const color = COLORS[MAP[r][c]];
        if (color) out.push({ x: cfg.mx + c * (bw + cfg.gap), y: cfg.top + r * (cfg.bh + cfg.rg), w: bw, h: cfg.bh, color, alive: aliveMap ? aliveMap[idx++] : true });
      }
    }
    return out;
  }

  function syncLayout(rect) {
    const next = rect.width > 0 && rect.height / rect.width >= 0.85 ? TALL : WIDE;
    if (next === cfg && bricks.length) return;
    const prevW = W, prevH = H, ratio = prevW ? (paddle.x + paddle.w / 2) / prevW : 0.5;
    cfg = next; W = cfg.w; H = cfg.h;
    paddle.w = cfg.pw; paddle.h = cfg.ph; paddle.y = cfg.py; paddle.speed = cfg.sp;
    paddle.x = Math.max(8, Math.min(W - paddle.w - 8, ratio * W - paddle.w / 2));
    ball.r = cfg.br;
    if (status === "idle") parkBall();
    else { ball.x = Math.max(ball.r + 4, Math.min(W - ball.r - 4, (ball.x / prevW) * W)); ball.y = Math.max(ball.r + 4, Math.min(H - ball.r - 4, (ball.y / prevH) * H)); }
    if (bricks.length) bricks = buildBricks(bricks.map((b) => b.alive));
  }

  const bricksLeft = () => bricks.reduce((n, b) => n + (b.alive ? 1 : 0), 0);
  const parkBall = () => { ball.x = paddle.x + paddle.w / 2; ball.y = paddle.y - ball.r - 2; ball.vx = 0; ball.vy = 0; };
  const stopLoop = () => { if (rafId) { cancelAnimationFrame(rafId); rafId = 0; } lastTs = 0; };
  const startLoop = () => { if (!rafId) rafId = requestAnimationFrame(loop); };

  function updateHud(msg) {
    const left = bricksLeft();
    if (bricksEl) bricksEl.textContent = left + (left === 1 ? " brick left" : " bricks left");
    if (ballsEl) ballsEl.textContent = balls + (balls === 1 ? " ball" : " balls");
    if (statusEl) { if (msg !== undefined) statusEl.textContent = msg; statusEl.classList.toggle("is-win", status === "won"); }
    if (actionBtn) actionBtn.textContent = status === "playing" ? "Pause" : status === "paused" ? "Resume" : status === "idle" ? "Serve ball" : "Play again";
  }

  function resetGame() {
    stopLoop(); syncLayout(canvas.getBoundingClientRect());
    bricks = buildBricks(); particles = []; balls = 3; shake = 0; status = "idle";
    paddle.x = (W - paddle.w) / 2; parkBall(); updateHud("Ready when you are."); draw();
  }

  function serve() {
    if (status === "won" || status === "lost") resetGame();
    if (status === "idle") { ball.vx = cfg.vx; ball.vy = cfg.vy; status = "playing"; updateHud("Break every brick."); startLoop(); }
    else if (status === "paused") { status = "playing"; updateHud("Back in play."); startLoop(); }
    draw();
  }

  function pauseGame(msg) {
    if (status !== "playing") return;
    status = "paused"; stopLoop(); updateHud(msg || "Paused — Space or tap to resume."); draw();
  }

  function spawnParticles(b) {
    if (reducedMotion()) return;
    shake = 0.08;
    for (let i = 0; i < 5; i++) {
      const a = (Math.PI * 2 * i) / 5 + 0.4;
      particles.push({ x: b.x + b.w / 2, y: b.y + b.h / 2, vx: Math.cos(a) * 110, vy: Math.sin(a) * 110, color: b.color, life: 0.28 });
    }
  }

  function step(rawDt) {
    const dt = Math.min(Math.max(Number(rawDt) || 0, 0), 0.05);
    if (keys.left) paddle.x -= paddle.speed * dt;
    if (keys.right) paddle.x += paddle.speed * dt;
    paddle.x = Math.max(8, Math.min(W - paddle.w - 8, paddle.x));
    if (shake > 0) shake = Math.max(0, shake - dt);
    particles = particles.filter((p) => { p.x += p.vx * dt; p.y += p.vy * dt; p.life -= dt; return p.life > 0; });

    if (status === "idle") { parkBall(); draw(); return; }
    if (status !== "playing") { draw(); return; }

    ball.x += ball.vx * dt;
    ball.y += ball.vy * dt;
    if (ball.x - ball.r < 4) { ball.x = ball.r + 4; ball.vx = Math.abs(ball.vx); }
    if (ball.x + ball.r > W - 4) { ball.x = W - ball.r - 4; ball.vx = -Math.abs(ball.vx); }
    if (ball.y - ball.r < 4) { ball.y = ball.r + 4; ball.vy = Math.abs(ball.vy); }

    if (ball.vy > 0 && ball.y + ball.r >= paddle.y && ball.y - ball.r <= paddle.y + paddle.h && ball.x >= paddle.x - ball.r && ball.x <= paddle.x + paddle.w + ball.r) {
      const hit = Math.max(-1, Math.min(1, (ball.x - (paddle.x + paddle.w / 2)) / (paddle.w / 2)));
      const speed = Math.hypot(ball.vx, ball.vy);
      ball.vx = hit * 270;
      ball.vy = -Math.sqrt(Math.max(200 * 200, speed * speed - ball.vx * ball.vx));
      ball.y = paddle.y - ball.r - 1;
    }

    for (const b of bricks) {
      if (!b.alive) continue;
      const dx = ball.x - Math.max(b.x, Math.min(ball.x, b.x + b.w));
      const dy = ball.y - Math.max(b.y, Math.min(ball.y, b.y + b.h));
      if (dx * dx + dy * dy <= ball.r * ball.r) {
        b.alive = false;
        if (Math.abs(dx) > Math.abs(dy)) ball.vx = -ball.vx; else ball.vy = -ball.vy;
        spawnParticles(b);
        if (bricksLeft() === 0) { status = "won"; stopLoop(); updateHud("All bricks cleared. Ready for the real pages?"); }
        else updateHud();
        break;
      }
    }

    if (ball.y - ball.r > H) {
      balls -= 1;
      stopLoop();
      if (balls <= 0) { status = "lost"; updateHud("Out of balls. Play again or head back to the docs."); }
      else { status = "idle"; parkBall(); updateHud(balls + (balls === 1 ? " ball left" : " balls left") + " — Space or tap to serve."); }
    }
    draw();
  }

  function loop(ts) {
    rafId = 0; const dt = lastTs ? (ts - lastTs) / 1000 : 1 / 60; lastTs = ts; step(dt);
    if (status === "playing" || particles.length > 0 || shake > 0) startLoop();
  }

  function drawBox(x, y, w, h, fill, off) {
    ctx.fillStyle = "#000000"; ctx.fillRect(x + off, y + off, w, h);
    ctx.fillStyle = fill; ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = "#000000"; ctx.lineWidth = 3; ctx.strokeRect(x + 1.5, y + 1.5, w - 3, h - 3);
  }

  function draw() {
    const dark = isDark(), dpr = Math.min(window.devicePixelRatio || 1, 3);
    const rect = canvas.getBoundingClientRect();
    syncLayout(rect);
    const tw = Math.max(1, Math.round(rect.width * dpr)), th = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== tw || canvas.height !== th) { canvas.width = tw; canvas.height = th; }
    ctx.setTransform(tw / W, 0, 0, th / H, 0, 0);
    ctx.fillStyle = dark ? "#1E2128" : "#F4F4EE";
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = dark ? "rgba(239,239,232,0.12)" : "rgba(0,0,0,0.10)";
    for (let x = 16; x < W; x += 24) for (let y = 16; y < H; y += 24) ctx.fillRect(x, y, 2, 2);

    ctx.save();
    if (shake > 0 && !reducedMotion()) ctx.translate((Math.sin(shake * 90) * 2) | 0, 1);
    for (const b of bricks) if (b.alive) drawBox(b.x, b.y, b.w, b.h, b.color, 3);
    for (const p of particles) { ctx.fillStyle = p.color; ctx.fillRect(p.x - 4, p.y - 4, 8, 8); ctx.strokeStyle = "#000000"; ctx.lineWidth = 2; ctx.strokeRect(p.x - 4, p.y - 4, 8, 8); }
    drawBox(paddle.x, paddle.y, paddle.w, paddle.h, "#B7F34B", 3);
    ctx.beginPath(); ctx.arc(ball.x, ball.y, ball.r, 0, Math.PI * 2);
    ctx.fillStyle = "#FF8A3D"; ctx.fill(); ctx.lineWidth = 3; ctx.strokeStyle = "#000000"; ctx.stroke();

    if (status !== "playing") {
      const label = status === "won" ? "404 CLEARED! TAP OR SPACE" : status === "lost" ? "OUT OF BALLS — TAP OR SPACE" : status === "paused" ? "PAUSED — TAP OR SPACE" : "TAP OR PRESS SPACE TO SERVE";
      ctx.font = "800 " + cfg.fs + "px ui-monospace, Consolas, monospace";
      const mw = Math.min(W - 16, ctx.measureText(label).width + 24), bx = (W - mw) / 2, by = cfg.by;
      drawBox(bx, by, mw, 34, status === "won" ? "#B7F34B" : "#FFFFFF", 4);
      ctx.fillStyle = "#000000"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(label, W / 2, by + 17);
    }
    ctx.restore();
  }

  function movePaddle(clientX) {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width) return;
    paddle.x = Math.max(8, Math.min(W - paddle.w - 8, ((clientX - rect.left) / rect.width) * W - paddle.w / 2));
    if (status === "idle") parkBall();
    draw();
  }

  canvas.addEventListener("pointermove", (e) => movePaddle(e.clientX));
  canvas.addEventListener("pointerdown", (e) => { canvas.focus({ preventScroll: true }); movePaddle(e.clientX); if (status !== "playing") serve(); });
  canvas.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") { e.preventDefault(); keys.left = true; if (status === "idle") step(1 / 60); }
    else if (e.key === "ArrowRight") { e.preventDefault(); keys.right = true; if (status === "idle") step(1 / 60); }
    else if (e.key === " " || e.code === "Space") { e.preventDefault(); if (status !== "playing") serve(); }
  });
  canvas.addEventListener("keyup", (e) => { if (e.key === "ArrowLeft") keys.left = false; else if (e.key === "ArrowRight") keys.right = false; });
  canvas.addEventListener("blur", () => { keys.left = false; keys.right = false; });
  if (actionBtn) actionBtn.addEventListener("click", () => { canvas.focus({ preventScroll: true }); if (status === "playing") pauseGame(); else serve(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden) pauseGame("Paused while tab was hidden — Space or tap to resume."); });
  if (typeof ResizeObserver === "function") new ResizeObserver(draw).observe(canvas); else window.addEventListener("resize", draw);
  new MutationObserver(draw).observe(document.body, { attributes: true, attributeFilter: ["data-md-color-scheme"] });

  window.__musectl404 = { step, serve, reset: resetGame, state: () => {
    const sy = canvas.getBoundingClientRect().height / H;
    return { status, balls, bricksLeft: bricksLeft(), particles: particles.length, shake, ballCssRadius: ball.r * sy, paddleCssHeight: paddle.h * sy, brickCssHeight: cfg.bh * sy };
  } };
  resetGame();
})();
