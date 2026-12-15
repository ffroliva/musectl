// Sends one prompt to muse.ai in ego-lite and prints a timeline of what the page
// shows until the turn settles. Spends Muse quota: one generation per run.
//
//   { printf 'const CFG = %s;\n' '{"space":10,"prompt":"...","seconds":120}'
//     cat tools/inspect/observe_turn.mjs; } | ego-browser nodejs
//
// CFG: space (ego task space id), prompt, seconds (deadline), files (optional
// absolute paths to attach before sending).

const task = await taskSpace(CFG.space);
const page = task.page("p1");
await page.waitForSelector('textarea[placeholder="Message"]', { timeout: 30000 });
await page.waitForTimeout(3000); // let the history finish rendering

const probe = (known) => {
  const rows = [...document.querySelectorAll("[data-message-id]")];
  const attr = (e, n) => e.getAttribute(n) || "";
  return {
    ids: rows.map((r) => attr(r, "data-message-id")),
    fresh: rows
      .filter((r) => !known.includes(attr(r, "data-message-id")))
      .map((r) => ({
        id: attr(r, "data-message-id").slice(-6),
        role: attr(r, "data-message-role"),
        turn: attr(r, "data-message-turn-id").slice(-6),
        busy: [...r.querySelectorAll("[aria-busy]")].map((e) => e.getAttribute("aria-busy")).join(","),
        testids: [...new Set([...r.querySelectorAll("[data-testid]")].map((e) => e.dataset.testid))],
        media: [...r.querySelectorAll("img,video,audio")].map((e) => ({
          tag: e.tagName,
          src: (e.currentSrc || e.src || "").slice(0, 90),
          w: e.naturalWidth || e.videoWidth || 0,
          h: e.naturalHeight || e.videoHeight || 0,
        })),
        links: [...r.querySelectorAll("a[href]")].map((a) => a.href.slice(0, 90)),
        buttons: [...r.querySelectorAll("button[aria-label]")].map((b) => b.getAttribute("aria-label")),
        text: (r.innerText || "").slice(0, 160),
      })),
    buttons: [...new Set([...document.querySelectorAll("button[aria-label]")].map((b) => b.getAttribute("aria-label")))],
    status: [...document.querySelectorAll('[role="status"],[role="alert"],[role="progressbar"]')]
      .map((e) => (e.getAttribute("role") + ":" + (e.innerText || e.getAttribute("aria-label") || "")).slice(0, 100)),
  };
};

const base = await page.evaluate(probe, []);
console.log("baseline rows", base.ids.length, "buttons", JSON.stringify(base.buttons));

if (CFG.files?.length) {
  await page.setInputFiles("input[type=file]", CFG.files);
  await page.waitForTimeout(4000);
  const withFiles = await page.evaluate(probe, base.ids);
  console.log("after attach: buttons", JSON.stringify(withFiles.buttons), "status", JSON.stringify(withFiles.status));
}

await page.fill('textarea[placeholder="Message"]', CFG.prompt);
await page.press('textarea[placeholder="Message"]', "Enter");
const start = Date.now();
let last = "";
let changedAt = start;
while (Date.now() - start < CFG.seconds * 1000) {
  await page.waitForTimeout(1000);
  const s = await page.evaluate(probe, base.ids);
  const now = JSON.stringify({
    fresh: s.fresh,
    added: s.buttons.filter((b) => !base.buttons.includes(b)),
    removed: base.buttons.filter((b) => !s.buttons.includes(b)),
    status: s.status,
  });
  if (now !== last) {
    console.log(`t=${((Date.now() - start) / 1000).toFixed(1)}s ${now}`);
    last = now;
    changedAt = Date.now();
  }
  // Settled: an assistant row exists, nothing changed for 25 s.
  if (s.fresh.some((r) => r.role === "assistant") && Date.now() - changedAt > 25000) break;
}
console.log("end", ((Date.now() - start) / 1000).toFixed(1), "s");
