/* musectl home page — interactive card stack and command builder.
 *
 * Security invariants:
 * - Visitor text enters the DOM via textContent only.
 * - Commands are built strictly from docs/javascripts/commands.json.
 * - Prompts starting with "-" show a short warning instead of a command.
 */

(function () {
  "use strict";

  // Instant navigation runs this file again on each return home: one instance only.
  if (window.nbHomeLoaded) return;
  window.nbHomeLoaded = true;

  const CARD_ORDER = ["overview", "speech", "image", "video"];
  const SAFE_TOKEN = /^[A-Za-z0-9._/:=+]+$/;
  const PWSH_SINGLE_QUOTES = /['\u2018\u2019\u201a\u201b]/g;
  const SPEAKER_NAME_RE = /^[\p{L}\p{N}_ .'-]+$/u;
  const SPEAKER_VOICE_RE = /^[\p{L}\p{N}_ .':-]+$/u;
  const ENTITY_RE = /&(?:(?:#\d+|#[xX][0-9a-fA-F]+);|([a-zA-Z][a-zA-Z0-9]*;))/g;
  const SPEAKER_LABEL_RE = /^[^\S\n]*(\p{L}(?:(?![\d_])[\p{L}\p{N} ]){0,20}):\s/gmu;
  const EMOJI_RANGES = [
    [0x1f000, 0x1faff],
    [0x2600, 0x27bf],
    [0x231a, 0x231b],
    [0x25fd, 0x25fe],
    [0x23e9, 0x23fa],
    [0x2b05, 0x2b07],
    [0x2b1b, 0x2b1c],
    [0x2b50, 0x2b55],
    [0xfe0f, 0xfe0f],
  ];
  const entityParser = typeof DOMParser === "function" ? new DOMParser() : null;

  let cachedConfig = null;
  let activeCleanup = null;

  const ENTRANCE_PIECES =
  ".nb-band-header, .nb-band-main, .nb-spec-list, .nb-section-head, .nb-step, .nb-faq-item, .nb-refusal-grid > li, .nb-disclaimer-head, .nb-history-grid";

function reducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function quoteArg(value, shell, forceQuote) {
    const str = String(value);
    if (
      !forceQuote &&
      str.length > 0 &&
      SAFE_TOKEN.test(str) &&
      !str.startsWith("-") &&
      !str.startsWith("@")
    ) {
      return str;
    }
    if (shell === "pwsh") {
      return "'" + str.replace(PWSH_SINGLE_QUOTES, "$&$&") + "'";
    }
    return "'" + str.replace(/'/g, "'\\''") + "'";
  }

  function checkShellSafety(argv, activeShell) {
    if (activeShell !== "pwsh") {
      return null;
    }
    for (const item of argv) {
      if (!item.raw && String(item.value).includes('"')) {
        return (
          'Windows PowerShell 5.1 mangles double quotes (") passed to native programs, which can split the prompt and spend quota. Remove double quotes, use --text-file, or switch to bash.'
        );
      }
    }
    return null;
  }

  function allowedSpeechToken(value, pattern) {
    return Boolean(
      value && pattern.test(value) && !value.startsWith("-") && !value.includes(" --")
    );
  }

  function parseSpeakerLine(line) {
    const idx = line.indexOf(":");
    if (idx < 0) {
      return null;
    }
    const name = line.slice(0, idx).trim();
    const words = line.slice(idx + 1);
    if (!words || !/^\s/.test(words) || !words.trim() || !SPEAKER_NAME_RE.test(name)) {
      return null;
    }
    return { name, words };
  }

  function hasEmoji(text) {
    for (const ch of text) {
      const cp = ch.codePointAt(0);
      for (const [low, high] of EMOJI_RANGES) {
        if (cp >= low && cp <= high) {
          return true;
        }
      }
    }
    return false;
  }

  // pathlib's suffix as of Python 3.14: a leading dot does not count, a trailing one does.
  function pathSuffix(path) {
    const name = path.split(/[\\/]/).filter((part) => part && part !== ".").pop() || "";
    const dot = name.lastIndexOf(".");
    return dot > 0 ? name.slice(dot).toLowerCase() : "";
  }

  // The CLI refuses these in image and video prompts.
  function checkPromptMarkup(prompt) {
    if (/\[[^\[\]]*\]\(/.test(prompt) || hasHtmlEntity(prompt)) {
      return "Prompt has a markdown link or an HTML entity: write it as plain text.";
    }
    return null;
  }

  function setSelected(button, on) {
    button.classList.toggle("is-selected", on);
    button.setAttribute("aria-pressed", String(on));
  }

  function hasHtmlEntity(text) {
    ENTITY_RE.lastIndex = 0;
    let m;
    while ((m = ENTITY_RE.exec(text)) !== null) {
      if (!m[1]) {
        return true;
      }
      if (entityParser) {
        const decoded = entityParser.parseFromString("<p>" + m[0] + "</p>", "text/html").body.textContent;
        if (decoded !== m[0]) {
          return true;
        }
      }
    }
    return false;
  }

  function isCapsWord(token) {
    const matches = token.match(/\p{L}+/gu);
    const letters = matches ? matches.join("") : "";
    return (
      letters.length >= 2 &&
      letters === letters.toUpperCase() &&
      letters !== letters.toLowerCase()
    );
  }

  function hasShouting(text) {
    const trimmed = text.trim();
    const tokens = trimmed ? trimmed.split(/\s+/) : [];
    let prev = false;
    for (const tok of tokens) {
      const cur = isCapsWord(tok);
      if (prev && cur) {
        return true;
      }
      prev = cur;
    }
    return false;
  }

  function hasSingleVoiceSpeakerLabel(text) {
    SPEAKER_LABEL_RE.lastIndex = 0;
    let m;
    while ((m = SPEAKER_LABEL_RE.exec(text)) !== null) {
      const first = Array.from(m[1])[0] || "";
      if (first === first.toUpperCase() && first !== first.toLowerCase()) {
        return true;
      }
    }
    return false;
  }

  function formatCommand(argv, shell) {
    return argv
      .map((item) => {
        if (item.raw) {
          return String(item.value);
        }
        return quoteArg(item.value, shell, Boolean(item.forceQuote));
      })
      .join(" ");
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(() => fallbackCopy(text));
    }
    return Promise.resolve(fallbackCopy(text));
  }

  function fallbackCopy(text) {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try {
      document.execCommand("copy");
    } finally {
      document.body.removeChild(area);
    }
  }

  function loadConfig(url) {
    if (cachedConfig) {
      return Promise.resolve(cachedConfig);
    }
    return fetch(url)
      .then((res) => {
        if (!res.ok) {
          throw new Error("Failed to load commands.json: " + res.status);
        }
        return res.json();
      })
      .then((data) => {
        cachedConfig = data;
        return data;
      });
  }

  function updateVoiceSummary(detailsEl, voice) {
    const summaryText = detailsEl.querySelector("[data-voice-summary-text]");
    if (!summaryText || !voice) {
      return;
    }
    while (summaryText.firstChild) {
      summaryText.removeChild(summaryText.firstChild);
    }
    const aliasSpan = document.createElement("span");
    aliasSpan.className = "nb-voice-summary-alias";
    aliasSpan.textContent = voice.alias;
    const sepSpan = document.createElement("span");
    sepSpan.className = "nb-voice-summary-sep";
    sepSpan.textContent = ", ";
    const styleSpan = document.createElement("span");
    styleSpan.className = "nb-voice-summary-style";
    styleSpan.textContent = voice.style;
    summaryText.appendChild(aliasSpan);
    summaryText.appendChild(sepSpan);
    summaryText.appendChild(styleSpan);
  }

  function populateVoicePicker(detailsEl, voices, selectedAlias) {
    const listEl = detailsEl.querySelector("[data-voice-list]");
    if (!listEl) {
      return;
    }
    const radioName = detailsEl.dataset.voiceRadioName || detailsEl.id + "-radio";
    while (listEl.firstChild) {
      listEl.removeChild(listEl.firstChild);
    }
    let activeVoice = voices[0] || null;
    for (const voice of voices) {
      const opt = document.createElement("label");
      opt.className = "nb-voice-opt";

      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = radioName;
      radio.value = voice.alias;
      if (voice.alias === selectedAlias) {
        radio.checked = true;
        activeVoice = voice;
      }

      const row = document.createElement("span");
      row.className = "nb-voice-opt-row";

      const aliasSpan = document.createElement("span");
      aliasSpan.className = "nb-voice-opt-alias";
      aliasSpan.textContent = voice.alias;

      const styleSpan = document.createElement("span");
      styleSpan.className = "nb-voice-opt-style";
      styleSpan.textContent = voice.style;

      row.appendChild(aliasSpan);
      row.appendChild(styleSpan);
      opt.appendChild(radio);
      opt.appendChild(row);
      listEl.appendChild(opt);
    }
    if (activeVoice) {
      const checkedRadio = listEl.querySelector('input[type="radio"]:checked');
      if (!checkedRadio) {
        const firstRadio = listEl.querySelector('input[type="radio"]');
        if (firstRadio) {
          firstRadio.checked = true;
        }
      }
      updateVoiceSummary(detailsEl, activeVoice);
    }
  }

  function mountHome() {
    if (activeCleanup) {
      activeCleanup();
      activeCleanup = null;
    }

    const root = document.querySelector("[data-nb-home]");
    if (!root) {
      return;
    }

    const ac = new AbortController();
    const { signal } = ac;
    if (document.readyState === "complete") showPosters();
    else window.addEventListener("load", showPosters, { once: true, signal });
    const observers = [];
    const animations = [];
    const timers = new Set();

    function trackAnim(anim) {
      if (anim) {
        animations.push(anim);
      }
      return anim;
    }

    function setTrackedTimeout(fn, ms) {
      const id = window.setTimeout(() => {
        timers.delete(id);
        fn();
      }, ms);
      timers.add(id);
      return id;
    }

    root.classList.add("nb-js-ready");

    const liveRegion = root.querySelector("[data-nb-live]");
    function announce(message) {
      if (!liveRegion) {
        return;
      }
      liveRegion.textContent = "";
      setTrackedTimeout(() => {
        liveRegion.textContent = message;
      }, 20);
    }

    // Theme toggle wired to Material's palette inputs
    const themeBtn = root.querySelector("[data-nb-theme-toggle]");
    if (themeBtn) {
      themeBtn.addEventListener(
        "click",
        () => {
          const current = document.body.getAttribute("data-md-color-scheme") || "default";
          const targetScheme = current === "slate" ? "default" : "slate";
          const targetInput = document.querySelector(
            '[data-md-component="palette"] input[data-md-color-scheme="' + targetScheme + '"]'
          );
          if (targetInput) {
            targetInput.checked = true;
            targetInput.dispatchEvent(new Event("change", { bubbles: true }));
          }
          document.body.setAttribute("data-md-color-scheme", targetScheme);
          if (typeof window.__md_set === "function") {
            const media =
              targetScheme === "slate"
                ? "(prefers-color-scheme: dark)"
                : "(prefers-color-scheme: light)";
            try {
              window.__md_set("__palette", {
                index: targetScheme === "slate" ? 1 : 0,
                color: {
                  media,
                  scheme: targetScheme,
                  primary: "indigo",
                  accent: "indigo",
                },
              });
            } catch (_err) {
              // Ignore storage quota errors
            }
          }
          announce(targetScheme === "slate" ? "Dark scheme enabled" : "Light scheme enabled");
        },
        { signal }
      );
    }

    // State
    let config = null;
    let activeCard = "overview";
    let shell = "bash";
    let exampleIdx = 0;

    const state = {
      speech: {
        voiceMode: "single",
        source: "inline",
        text: "The harbour lights came on one after another.",
        textFile: "script.txt",
        voice: "Helio",
        sp1Name: "Marcus",
        sp1Voice: "Helio",
        sp2Name: "Elena",
        sp2Voice: "Calming Shawl",
        outMode: "file",
        outVal: "lights.mp3",
        json: false,
      },
      image: {
        mode: "image.t2i",
        prompt: "A stone bridge over a quiet river at dawn",
        refs: ["photo.png"],
        aspect: "16:9",
        outMode: "default",
        outVal: "bridge.webp",
        json: false,
      },
      video: {
        mode: "video.t2v",
        source: "photo.png",
        prompt: "Waves rolling onto a pebble beach at sunset",
        refs: ["lighthouse.png", "colour.png"],
        aspect: "16:9",
        outMode: "default",
        outVal: "waves.mp4",
        json: false,
      },
    };

    const lastBuilt = { speech: "", image: "", video: "" };

    // Card deck switching
    const tabs = Array.from(root.querySelectorAll("[data-nb-tab]"));
    const panels = new Map();
    for (const panel of root.querySelectorAll("[data-nb-panel]")) {
      panels.set(panel.dataset.nbPanel, panel);
    }

    function activateCard(name, options) {
      if (!panels.has(name)) {
        return;
      }
      const opts = options || {};
      const prevIdx = CARD_ORDER.indexOf(activeCard);
      const nextIdx = CARD_ORDER.indexOf(name);
      const direction = opts.direction || (nextIdx >= prevIdx ? 1 : -1);
      activeCard = name;

      for (const tab of tabs) {
        const selected = tab.dataset.nbTab === name;
        tab.setAttribute("aria-selected", selected ? "true" : "false");
        tab.tabIndex = selected ? 0 : -1;
        if (selected && opts.focusTab) {
          tab.focus();
        }
      }

      for (const [panelName, panelEl] of panels.entries()) {
        const isTarget = panelName === name;
        panelEl.classList.toggle("is-active", isTarget);
        if (isTarget) {
          panelEl.removeAttribute("hidden");
          if (opts.animate !== false && !reducedMotion() && panelEl.animate) {
            trackAnim(
              panelEl.animate(
                [
                  {
                    transform:
                      "translate(" +
                      direction * 42 +
                      "px, 16px) rotate(" +
                      direction * 2.2 +
                      "deg) scale(0.96)",
                    opacity: 0.45,
                  },
                  {
                    transform: "translate(0, 0) rotate(0deg) scale(1)",
                    opacity: 1,
                  },
                ],
                { duration: 360, easing: "cubic-bezier(0.16, 1, 0.3, 1)" }
              )
            );
            const sheets = Array.from(root.querySelectorAll(".nb-sheet"));
            sheets.forEach((sheet, idx) => {
              if (sheet.animate) {
                trackAnim(
                  sheet.animate(
                    [
                      { transform: "translate(" + direction * (idx + 1) * -4 + "px, 3px)" },
                      { transform: "translate(0, 0)" },
                    ],
                    { duration: 320, easing: "cubic-bezier(0.16, 1, 0.3, 1)" }
                  )
                );
              }
            });
          }
        } else {
          panelEl.setAttribute("hidden", "");
        }
      }

      for (const picker of root.querySelectorAll(".nb-voice-picker[open]")) {
        picker.open = false;
      }
      if (opts.scrollToDeck) {
        const deck = root.querySelector("[data-nb-deck]");
        if (deck) {
          deck.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
        }
      }
      if (name === "overview") {
        replayAllOverviewIcons(opts.animate !== false);
      } else if (name === "speech") {
        ensureVoicePickersPopulated();
      }
      syncVideoPlayback();
    }

    // Tab clicks & keyboard arrow navigation
    for (const tab of tabs) {
      tab.addEventListener(
        "click",
        () => activateCard(tab.dataset.nbTab, { animate: true }),
        { signal }
      );
      tab.addEventListener(
        "keydown",
        (ev) => {
          const idx = CARD_ORDER.indexOf(tab.dataset.nbTab);
          let next = null;
          if (ev.key === "ArrowRight") {
            next = (idx + 1) % CARD_ORDER.length;
          } else if (ev.key === "ArrowLeft") {
            next = (idx - 1 + CARD_ORDER.length) % CARD_ORDER.length;
          } else if (ev.key === "Home") {
            next = 0;
          } else if (ev.key === "End") {
            next = CARD_ORDER.length - 1;
          }
          if (next !== null) {
            ev.preventDefault();
            activateCard(CARD_ORDER[next], { focusTab: true, animate: true });
          }
        },
        { signal }
      );
    }

    // Step buttons and back-sheet click
    for (const stepBtn of root.querySelectorAll("[data-nb-step]")) {
      stepBtn.addEventListener(
        "click",
        () => {
          const delta = Number(stepBtn.dataset.nbStep) || 1;
          const idx = CARD_ORDER.indexOf(activeCard);
          const next = (idx + delta + CARD_ORDER.length) % CARD_ORDER.length;
          activateCard(CARD_ORDER[next], { direction: delta, animate: true });
        },
        { signal }
      );
    }

    // Overview medium rows + below-the-fold jump buttons
    const overviewMediaRows = Array.from(root.querySelectorAll(".nb-media-row"));

    function replayRowIcon(row) {
      if (!row || reducedMotion()) {
        return;
      }
      row.classList.remove("is-ico-play");
      void row.offsetWidth;
      row.classList.add("is-ico-play");
    }

    function replayAllOverviewIcons(forceRestart) {
      if (reducedMotion()) {
        return;
      }
      if (!forceRestart) {
        for (const row of overviewMediaRows) {
          row.classList.add("is-ico-play");
        }
        return;
      }
      for (const row of overviewMediaRows) {
        row.classList.remove("is-ico-play");
      }
      if (overviewMediaRows.length > 0) {
        void overviewMediaRows[0].offsetWidth;
      }
      for (const row of overviewMediaRows) {
        row.classList.add("is-ico-play");
      }
    }

    for (const row of overviewMediaRows) {
      row.addEventListener("mouseenter", () => replayRowIcon(row), { signal });
      row.addEventListener("focus", () => replayRowIcon(row), { signal });
    }

    for (const btn of root.querySelectorAll("[data-nb-open-card]")) {
      btn.addEventListener(
        "click",
        () => activateCard(btn.dataset.nbOpenCard, { animate: true }),
        { signal }
      );
    }
    for (const btn of root.querySelectorAll("[data-nb-jump-card]")) {
      btn.addEventListener(
        "click",
        () => activateCard(btn.dataset.nbJumpCard, { animate: true, scrollToDeck: true }),
        { signal }
      );
    }

    // Pointer drag & touch swipe on the active card
    const stage = root.querySelector("[data-nb-stage]");
    if (stage) {
      let drag = null;
      const IGNORE_DRAG = "input, textarea, button, a, label, details, summary, video, code, pre";

      stage.addEventListener(
        "pointerdown",
        (ev) => {
          if (ev.button !== 0 && ev.pointerType === "mouse") {
            return;
          }
          if (ev.target && ev.target.closest(IGNORE_DRAG)) {
            return;
          }
          const cardEl = panels.get(activeCard);
          if (!cardEl || !cardEl.contains(ev.target)) {
            return;
          }
          drag = {
            pointerId: ev.pointerId,
            startX: ev.clientX,
            startY: ev.clientY,
            dx: 0,
            locked: null,
            cardEl,
          };
        },
        { signal }
      );

      stage.addEventListener(
        "pointermove",
        (ev) => {
          if (!drag || ev.pointerId !== drag.pointerId) {
            return;
          }
          const dx = ev.clientX - drag.startX;
          const dy = ev.clientY - drag.startY;
          if (drag.locked === null) {
            if (Math.abs(dx) < 10 && Math.abs(dy) < 10) {
              return;
            }
            drag.locked = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
            if (drag.locked === "x") {
              drag.cardEl.classList.add("is-dragging");
              if (stage.setPointerCapture) {
                try {
                  stage.setPointerCapture(ev.pointerId);
                } catch (_err) {
                  // Ignore synthetic pointer events without active capture
                }
              }
            }
          }
          if (drag.locked !== "x") {
            return;
          }
          drag.dx = dx;
          if (!reducedMotion()) {
            const clamped = Math.max(-180, Math.min(180, dx));
            const rot = (clamped / 180) * 3.5;
            drag.cardEl.style.transform = "translateX(" + clamped + "px) rotate(" + rot + "deg)";
          }
        },
        { signal }
      );

      function finishDrag(ev) {
        if (!drag || ev.pointerId !== drag.pointerId) {
          return;
        }
        const { dx, locked, cardEl } = drag;
        drag = null;
        cardEl.classList.remove("is-dragging");
        cardEl.style.transform = "";

        if (locked === "x" && Math.abs(dx) >= 72) {
          const delta = dx < 0 ? 1 : -1;
          const idx = CARD_ORDER.indexOf(activeCard);
          const next = (idx + delta + CARD_ORDER.length) % CARD_ORDER.length;
          activateCard(CARD_ORDER[next], { direction: delta, animate: true });
        }
      }

      stage.addEventListener("pointerup", finishDrag, { signal });
      stage.addEventListener("pointercancel", finishDrag, { signal });
    }

    const searchButton = root.querySelector(".nb-topbar [data-nb-search]");
    if (searchButton) {
      searchButton.addEventListener(
        "click",
        () => {
          const toggle = document.getElementById("__search");
          if (toggle && !toggle.checked) {
            toggle.click();
          }
          const input = document.querySelector(".md-search__input");
          if (input) {
            input.focus();
          }
        },
        { signal }
      );
    }

    // Shell switch synced across all cards
    const shellButtons = Array.from(root.querySelectorAll("[data-nb-shell]"));
    function setShell(nextShell) {
      shell = nextShell;
      for (const btn of shellButtons) {
        setSelected(btn, btn.dataset.nbShell === shell);
      }
      renderAllCommands(false);
    }
    for (const btn of shellButtons) {
      btn.addEventListener("click", () => setShell(btn.dataset.nbShell), { signal });
    }

    // Run history: one sample at a time
    const historyTabs = root.querySelectorAll("[data-nb-history-tab]");
    const showHistory = (name) => {
      for (const tab of historyTabs) {
        const on = tab.dataset.nbHistoryTab === name;
        setSelected(tab, on);
      }
      for (const panel of root.querySelectorAll("[data-nb-history-panel]")) {
        panel.hidden = panel.dataset.nbHistoryPanel !== name;
      }
    };
    for (const tab of historyTabs) {
      tab.addEventListener("click", () => showHistory(tab.dataset.nbHistoryTab), { signal });
    }
    if (historyTabs.length) showHistory("all");

    // Static Copy buttons (install tray & quick start steps)
    for (const btn of root.querySelectorAll("[data-nb-copy-static]")) {
      const original = btn.textContent;
      btn.addEventListener(
        "click",
        () => {
          const text = btn.dataset.nbCopyStatic || "";
          copyText(text).then(() => {
            btn.textContent = "Copied!";
            announce("Command copied to clipboard");
            setTrackedTimeout(() => {
              btn.textContent = original;
            }, 1400);
          });
        },
        { signal }
      );
    }

    // Dynamic builder Copy buttons
    for (const btn of root.querySelectorAll("[data-nb-copy-card]")) {
      const cardName = btn.dataset.nbCopyCard;
      const original = btn.textContent;
      btn.addEventListener(
        "click",
        () => {
          const cmd = lastBuilt[cardName];
          if (!cmd) {
            return;
          }
          copyText(cmd).then(() => {
            btn.textContent = "Copied!";
            announce("Command copied to clipboard");
            setTrackedTimeout(() => {
              btn.textContent = original;
            }, 1400);
          });
        },
        { signal }
      );
    }

    // Command building from commands.json
    function checkLeadingDash(value, label) {
      if (value.trimStart().startsWith("-")) {
        return (
          label +
          " starting with - looks like an option to musectl. Start with a word instead."
        );
      }
      return null;
    }

    function checkSpeechScript(text, multiSpeaker) {
      const checks = config && config.scriptChecks;
      const normalized = text.replace(/^\ufeff/, "").split(/\r?\n/).join("\n");
      if (checks && typeof checks.maxChars === "number" && normalized.length > checks.maxChars) {
        return checks.tooLongMessage || "Spoken text is too long.";
      }
      const spoken = multiSpeaker
        ? normalized
            .split("\n")
            .map((line) => {
              const lbl = parseSpeakerLine(line);
              return lbl ? "x:" + lbl.words : line;
            })
            .join("\n")
        : normalized;
      if (checks && Array.isArray(checks.rules)) {
        for (const rule of checks.rules) {
          if (new RegExp(rule.pattern, rule.flags || "").test(spoken)) {
            return rule.message;
          }
        }
      }
      if (hasEmoji(spoken)) {
        return "Spoken text contains emoji: they are skipped or read out as names.";
      }
      if (hasHtmlEntity(spoken)) {
        return "Spoken text contains an HTML entity: write the character itself.";
      }
      if (hasShouting(spoken)) {
        return "Spoken text contains consecutive words in capitals: a voice may spell them out.";
      }
      if (!multiSpeaker && hasSingleVoiceSpeakerLabel(spoken)) {
        return "Spoken text contains speaker labels like 'Lan:': labels are read aloud in a single-voice clip.";
      }
      return null;
    }

    function checkDialogueLines(text, names) {
      const declared = new Set(names);
      const spoken = new Set();
      const lines = text.replace(/^\ufeff/, "").split(/\r?\n/);
      for (let i = 0; i < lines.length; i += 1) {
        const line = lines[i];
        if (!line.trim()) {
          continue;
        }
        const lbl = parseSpeakerLine(line);
        if (!lbl) {
          return "Every non-blank line must be Name: words.";
        }
        if (!declared.has(lbl.name)) {
          return "Undeclared speaker: " + lbl.name + ".";
        }
        if (!/[\p{L}\p{N}]/u.test(lbl.words)) {
          return "Line " + (i + 1) + ": speaker turn has no spoken words.";
        }
        spoken.add(lbl.name);
      }
      for (const name of names) {
        if (!spoken.has(name)) {
          return "Speaker does not speak in the script: " + name + ".";
        }
      }
      return null;
    }

    function appendOutputArgs(argv, spec, outMode, outVal, suffix) {
      const trimmed = outVal.trim();
      if (!trimmed) {
        return null;
      }
      if (outMode === "file") {
        const warn = checkLeadingDash(trimmed, "An output file");
        if (warn) {
          return warn;
        }
        const typed = pathSuffix(trimmed);
        if (typed && typed !== suffix) {
          return "--out-file must end in " + suffix + ".";
        }
        argv.push({ value: spec.outFileFlag, raw: true }, { value: trimmed });
      } else if (outMode === "dir") {
        const warn = checkLeadingDash(trimmed, "An output folder");
        if (warn) {
          return warn;
        }
        const media = [".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mp3"];
        if (media.includes(pathSuffix(trimmed)) || /(^|[\\/])\.png[\\/]*$/.test(trimmed)) {
          return "--out-dir must name a directory.";
        }
        argv.push({ value: spec.outDirFlag, raw: true }, { value: trimmed });
      }
      return null;
    }

    function finalizeCommand(argv) {
      const shellWarn = checkShellSafety(argv, shell);
      if (shellWarn) {
        return { warning: shellWarn };
      }
      return { command: formatCommand(argv, shell) };
    }

    function buildSpeechResult() {
      const spec = config.modes["voice.tts"];
      const s = state.speech;
      const argv = [
        { value: config.program, raw: true },
        { value: spec.group, raw: true },
        { value: spec.subcommand, raw: true },
      ];

      if (s.source === "file") {
        const file = s.textFile.trim();
        if (!file) {
          return { warning: "Enter a UTF-8 script file name for --text-file." };
        }
        const warn = checkLeadingDash(file, "A file name");
        if (warn) {
          return { warning: warn };
        }
        argv.push({ value: spec.textFileFlag, raw: true }, { value: file });
      }

      let speakerNames = null;
      if (s.voiceMode === "single") {
        if (s.voice) {
          if (!allowedSpeechToken(s.voice, SPEAKER_VOICE_RE)) {
            return { warning: "Voice alias has invalid characters." };
          }
          argv.push({ value: spec.voiceFlag, raw: true }, { value: s.voice });
        }
      } else {
        const sp1 = s.sp1Name.trim();
        const sp2 = s.sp2Name.trim();
        if (!sp1 || !sp2) {
          return { warning: "Name both speakers for two-speaker mode." };
        }
        if (
          !allowedSpeechToken(sp1, SPEAKER_NAME_RE) ||
          !allowedSpeechToken(sp2, SPEAKER_NAME_RE)
        ) {
          return { warning: "Speaker name has invalid characters." };
        }
        if (sp1 === sp2) {
          return { warning: "Speaker names must be distinct." };
        }
        if (
          !allowedSpeechToken(s.sp1Voice, SPEAKER_VOICE_RE) ||
          !allowedSpeechToken(s.sp2Voice, SPEAKER_VOICE_RE)
        ) {
          return { warning: "Speaker voice has invalid characters." };
        }
        speakerNames = [sp1, sp2];
        argv.push(
          { value: spec.speakerFlag, raw: true },
          { value: sp1 + "=" + s.sp1Voice, forceQuote: true },
          { value: spec.speakerFlag, raw: true },
          { value: sp2 + "=" + s.sp2Voice, forceQuote: true }
        );
      }

      const outWarn = appendOutputArgs(argv, spec, s.outMode, s.outVal, ".mp3");
      if (outWarn) {
        return { warning: outWarn };
      }

      if (s.json) {
        argv.push({ value: spec.jsonFlag, raw: true });
      }

      if (s.source === "inline") {
        const text = s.text.trim();
        if (!text) {
          return { warning: "Enter spoken text or switch to --text-file." };
        }
        const warn = checkLeadingDash(text, "Spoken text");
        if (warn) {
          return { warning: warn };
        }
        if (speakerNames) {
          const lineWarn = checkDialogueLines(text, speakerNames);
          if (lineWarn) {
            return { warning: lineWarn };
          }
        }
        const scriptWarn = checkSpeechScript(text, Boolean(speakerNames));
        if (scriptWarn) {
          return { warning: scriptWarn };
        }
        argv.push({ value: text, forceQuote: true });
      }

      return finalizeCommand(argv);
    }

    function buildImageResult() {
      const s = state.image;
      const spec = config.modes[s.mode];
      const argv = [
        { value: config.program, raw: true },
        { value: spec.group, raw: true },
        { value: spec.subcommand, raw: true },
      ];

      if (spec.refFlag) {
        const refs = s.refs.map((r) => r.trim()).filter(Boolean);
        if (refs.length === 0) {
          return { warning: "image i2i requires at least one --ref image file." };
        }
        for (const ref of refs) {
          const refWarn = checkLeadingDash(ref, "A reference file");
          if (refWarn) {
            return { warning: refWarn };
          }
          argv.push({ value: spec.refFlag, raw: true }, { value: ref });
        }
      }

      if (s.aspect && spec.aspects.includes(s.aspect)) {
        argv.push({ value: "--aspect", raw: true }, { value: s.aspect });
      }

      const outWarn = appendOutputArgs(argv, spec, s.outMode, s.outVal, ".webp");
      if (outWarn) {
        return { warning: outWarn };
      }

      if (s.json) {
        argv.push({ value: spec.jsonFlag, raw: true });
      }

      const prompt = s.prompt.trim();
      if (!prompt) {
        return { warning: "Enter an image prompt." };
      }
      const warn = checkLeadingDash(prompt, "A prompt") || checkPromptMarkup(prompt);
      if (warn) {
        return { warning: warn };
      }
      argv.push({ value: prompt, forceQuote: true });

      return finalizeCommand(argv);
    }

    function buildVideoResult() {
      const s = state.video;
      const spec = config.modes[s.mode];
      const argv = [
        { value: config.program, raw: true },
        { value: spec.group, raw: true },
        { value: spec.subcommand, raw: true },
      ];

      if (spec.refFlag) {
        const refs = s.refs.map((r) => r.trim()).filter(Boolean);
        if (refs.length === 0) {
          return { warning: "video r2v requires at least one --ref image file." };
        }
        for (const ref of refs) {
          const refWarn = checkLeadingDash(ref, "A reference file");
          if (refWarn) {
            return { warning: refWarn };
          }
          argv.push({ value: spec.refFlag, raw: true }, { value: ref });
        }
      }

      if (s.aspect && spec.aspects.includes(s.aspect)) {
        argv.push({ value: "--aspect", raw: true }, { value: s.aspect });
      }

      const outWarn = appendOutputArgs(argv, spec, s.outMode, s.outVal, ".mp4");
      if (outWarn) {
        return { warning: outWarn };
      }

      if (s.json) {
        argv.push({ value: spec.jsonFlag, raw: true });
      }

      if (spec.positionals.includes("image")) {
        const src = s.source.trim();
        if (!src) {
          return { warning: "video i2v requires a source IMAGE file." };
        }
        const srcWarn = checkLeadingDash(src, "An image file");
        if (srcWarn) {
          return { warning: srcWarn };
        }
        argv.push({ value: src });
      }

      const prompt = s.prompt.trim();
      if (!prompt) {
        return { warning: "Enter a video prompt." };
      }
      const warn = checkLeadingDash(prompt, "A prompt") || checkPromptMarkup(prompt);
      if (warn) {
        return { warning: warn };
      }
      argv.push({ value: prompt, forceQuote: true });

      return finalizeCommand(argv);
    }

    function applyCommandOutput(cardName, result, shouldFlash) {
      const codeEl = root.querySelector('[data-nb-cmd-output="' + cardName + '"]');
      const warnEl = root.querySelector('[data-nb-cmd-warn="' + cardName + '"]');
      const copyBtn = root.querySelector('[data-nb-copy-card="' + cardName + '"]');
      if (!codeEl || !warnEl || !copyBtn) {
        return;
      }

      if (result.warning) {
        lastBuilt[cardName] = "";
        codeEl.hidden = true;
        codeEl.textContent = "";
        warnEl.hidden = false;
        warnEl.textContent = result.warning;
        copyBtn.disabled = true;
        return;
      }

      const changed = lastBuilt[cardName] !== "" && lastBuilt[cardName] !== result.command;
      lastBuilt[cardName] = result.command;
      warnEl.hidden = true;
      warnEl.textContent = "";
      codeEl.hidden = false;
      codeEl.textContent = result.command;
      copyBtn.disabled = false;

      if (shouldFlash && changed && !reducedMotion() && codeEl.animate) {
        trackAnim(
          codeEl.animate(
            [
              { opacity: 0.45, transform: "translateY(-2px)" },
              { opacity: 1, transform: "translateY(0)" },
            ],
            { duration: 180, easing: "ease-out" }
          )
        );
      }
    }

    function renderAllCommands(shouldFlash) {
      if (!config) {
        return;
      }
      applyCommandOutput("speech", buildSpeechResult(), shouldFlash);
      applyCommandOutput("image", buildImageResult(), shouldFlash);
      applyCommandOutput("video", buildVideoResult(), shouldFlash);
    }

    // ---------- SPEECH CONTROLS ----------
    const speechVoiceBtns = Array.from(root.querySelectorAll("[data-speech-voice-mode]"));
    const speechSourceBtns = Array.from(root.querySelectorAll("[data-speech-source]"));
    const speechTextEl = root.querySelector("[data-speech-text]");
    const speechFileEl = root.querySelector("[data-speech-file]");
    const speechInlineWrap = root.querySelector("[data-speech-inline-wrap]");
    const speechFileWrap = root.querySelector("[data-speech-file-wrap]");
    const speechSingleWrap = root.querySelector("[data-speech-single-wrap]");
    const speechDialogueWrap = root.querySelector("[data-speech-dialogue-wrap]");
    const speechVoiceEl = root.querySelector("[data-speech-voice]");
    const speechSp1NameEl = root.querySelector("[data-speech-sp1-name]");
    const speechSp1VoiceEl = root.querySelector("[data-speech-sp1-voice]");
    const speechSp2NameEl = root.querySelector("[data-speech-sp2-name]");
    const speechSp2VoiceEl = root.querySelector("[data-speech-sp2-voice]");
    const speechOutModeRadios = Array.from(root.querySelectorAll('input[data-speech-out-mode]'));
    const speechOutValWrap = root.querySelector("[data-speech-out-val-wrap]");
    const speechOutValEl = root.querySelector("[data-speech-out-val]");
    const speechJsonEl = root.querySelector("[data-speech-json]");
    const speechHintEl = root.querySelector("[data-speech-hint]");

    function syncSpeechUI() {
      const s = state.speech;
      for (const btn of speechVoiceBtns) {
        setSelected(btn, btn.dataset.speechVoiceMode === s.voiceMode);
      }
      for (const btn of speechSourceBtns) {
        setSelected(btn, btn.dataset.speechSource === s.source);
      }
      for (const radio of speechOutModeRadios) {
        radio.checked = radio.value === s.outMode;
      }
      if (speechInlineWrap) {
        speechInlineWrap.hidden = s.source !== "inline";
      }
      if (speechFileWrap) {
        speechFileWrap.hidden = s.source !== "file";
      }
      if (speechSingleWrap) {
        speechSingleWrap.hidden = s.voiceMode !== "single";
      }
      if (speechDialogueWrap) {
        speechDialogueWrap.hidden = s.voiceMode !== "dialogue";
      }
      if (speechOutValWrap) {
        speechOutValWrap.hidden = s.outMode === "default";
      }
      if (speechHintEl) {
        speechHintEl.textContent =
          "Plain spoken words only (no digits, currency symbols, brackets or over 4000 characters).";
      }
    }

    for (const btn of speechVoiceBtns) {
      btn.addEventListener(
        "click",
        () => {
          state.speech.voiceMode = btn.dataset.speechVoiceMode;
          if (
            state.speech.voiceMode === "dialogue" &&
            state.speech.text === "The harbour lights came on one after another."
          ) {
            state.speech.text = "Marcus: The harbour lights are on.\nElena: Right on time.";
            if (speechTextEl) {
              speechTextEl.value = state.speech.text;
            }
          }
          syncSpeechUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    for (const btn of speechSourceBtns) {
      btn.addEventListener(
        "click",
        () => {
          state.speech.source = btn.dataset.speechSource;
          syncSpeechUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (speechTextEl) {
      speechTextEl.addEventListener(
        "input",
        () => {
          state.speech.text = speechTextEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }
    if (speechFileEl) {
      speechFileEl.addEventListener(
        "input",
        () => {
          state.speech.textFile = speechFileEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }
    const voicePickers = [];

    function findVoiceByAlias(alias) {
      if (!config || !Array.isArray(config.voices)) {
        return null;
      }
      return config.voices.find((v) => v.alias === alias) || null;
    }

    function wireVoicePicker(detailsEl, onSelect) {
      if (!detailsEl) {
        return;
      }
      voicePickers.push(detailsEl);
      const summaryEl = detailsEl.querySelector(":scope > summary");
      const listEl = detailsEl.querySelector("[data-voice-list]");

      function getRadios() {
        return listEl ? Array.from(listEl.querySelectorAll('input[type="radio"]')) : [];
      }

      function applyChoice(radio, shouldScroll) {
        if (!radio) {
          return;
        }
        radio.checked = true;
        const voice = findVoiceByAlias(radio.value);
        if (voice) {
          updateVoiceSummary(detailsEl, voice);
        }
        if (shouldScroll) {
          const optLabel = radio.closest(".nb-voice-opt");
          if (optLabel && optLabel.scrollIntoView) {
            optLabel.scrollIntoView({ block: "nearest" });
          }
        }
        onSelect(radio.value);
      }

      function closePicker(restoreFocus) {
        if (detailsEl.open) {
          detailsEl.open = false;
        }
        if (restoreFocus && summaryEl) {
          summaryEl.focus();
        }
      }

      detailsEl.addEventListener(
        "toggle",
        () => {
          if (!detailsEl.open) {
            return;
          }
          for (const other of voicePickers) {
            if (other !== detailsEl && other.open) {
              other.open = false;
            }
          }
          const checked =
            listEl &&
            (listEl.querySelector('input[type="radio"]:checked') ||
              listEl.querySelector('input[type="radio"]'));
          if (checked) {
            const optLabel = checked.closest(".nb-voice-opt");
            if (optLabel && optLabel.scrollIntoView) {
              optLabel.scrollIntoView({ block: "nearest" });
            }
            if (document.activeElement === summaryEl || !detailsEl.contains(document.activeElement)) {
              checked.focus({ preventScroll: true });
            }
          }
        },
        { signal }
      );

      if (listEl) {
        listEl.addEventListener(
          "change",
          (ev) => {
            const radio = ev.target && ev.target.closest('input[type="radio"]');
            if (!radio) {
              return;
            }
            applyChoice(radio, false);
          },
          { signal }
        );

        listEl.addEventListener(
          "click",
          (ev) => {
            const radio = ev.target && ev.target.closest('input[type="radio"]');
            if (!radio) {
              return;
            }
            applyChoice(radio, false);
            closePicker(true);
          },
          { signal }
        );
      }

      detailsEl.addEventListener(
        "keydown",
        (ev) => {
          if (ev.key === "Escape" && detailsEl.open) {
            ev.preventDefault();
            ev.stopPropagation();
            closePicker(true);
            return;
          }

          if (ev.key === "Enter" && detailsEl.open && document.activeElement !== summaryEl) {
            const activeRadio =
              document.activeElement &&
              document.activeElement.matches &&
              document.activeElement.matches('input[type="radio"]')
                ? document.activeElement
                : null;
            if (activeRadio) {
              ev.preventDefault();
              applyChoice(activeRadio, false);
              closePicker(true);
            }
            return;
          }

          const isMoveKey =
            ev.key === "ArrowDown" ||
            ev.key === "ArrowUp" ||
            ev.key === "ArrowRight" ||
            ev.key === "ArrowLeft" ||
            ev.key === "Home" ||
            ev.key === "End";
          if (!isMoveKey) {
            return;
          }

          if (!detailsEl.open) {
            if (ev.key !== "ArrowDown" && ev.key !== "ArrowUp") {
              return;
            }
            ev.preventDefault();
            detailsEl.open = true;
          } else {
            ev.preventDefault();
          }

          const radios = getRadios();
          if (radios.length === 0) {
            return;
          }
          let idx = radios.findIndex((r) => r.checked);
          if (idx < 0) {
            idx = 0;
          }
          if (ev.key === "ArrowDown" || ev.key === "ArrowRight") {
            idx = (idx + 1) % radios.length;
          } else if (ev.key === "ArrowUp" || ev.key === "ArrowLeft") {
            idx = (idx - 1 + radios.length) % radios.length;
          } else if (ev.key === "Home") {
            idx = 0;
          } else if (ev.key === "End") {
            idx = radios.length - 1;
          }
          const next = radios[idx];
          applyChoice(next, true);
          next.focus({ preventScroll: true });
        },
        { signal }
      );
    }

    document.addEventListener(
      "pointerdown",
      (ev) => {
        for (const picker of voicePickers) {
          if (picker.open && !picker.contains(ev.target)) {
            picker.open = false;
          }
        }
      },
      { signal }
    );

    wireVoicePicker(speechVoiceEl, (alias) => {
      state.speech.voice = alias;
      renderAllCommands(true);
    });
    if (speechSp1NameEl) {
      speechSp1NameEl.addEventListener(
        "input",
        () => {
          state.speech.sp1Name = speechSp1NameEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }
    wireVoicePicker(speechSp1VoiceEl, (alias) => {
      state.speech.sp1Voice = alias;
      renderAllCommands(true);
    });
    if (speechSp2NameEl) {
      speechSp2NameEl.addEventListener(
        "input",
        () => {
          state.speech.sp2Name = speechSp2NameEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }
    wireVoicePicker(speechSp2VoiceEl, (alias) => {
      state.speech.sp2Voice = alias;
      renderAllCommands(true);
    });
    for (const radio of speechOutModeRadios) {
      radio.addEventListener(
        "change",
        () => {
          if (!radio.checked) {
            return;
          }
          state.speech.outMode = radio.value;
          if (state.speech.outMode === "dir" && state.speech.outVal.endsWith(".mp3")) {
            state.speech.outVal = "audio";
            if (speechOutValEl) {
              speechOutValEl.value = state.speech.outVal;
            }
          } else if (state.speech.outMode === "file" && !state.speech.outVal.endsWith(".mp3")) {
            state.speech.outVal = "lights.mp3";
            if (speechOutValEl) {
              speechOutValEl.value = state.speech.outVal;
            }
          }
          syncSpeechUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }
    if (speechOutValEl) {
      speechOutValEl.addEventListener(
        "input",
        () => {
          state.speech.outVal = speechOutValEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }
    if (speechJsonEl) {
      speechJsonEl.addEventListener(
        "change",
        () => {
          state.speech.json = speechJsonEl.checked;
          renderAllCommands(true);
        },
        { signal }
      );
    }

    // ---------- SHARED REF LIST RENDERER ----------
    function renderRefList(container, refs, onChange) {
      while (container.firstChild) {
        container.removeChild(container.firstChild);
      }
      refs.forEach((value, idx) => {
        const row = document.createElement("div");
        row.className = "nb-ref-item";

        const input = document.createElement("input");
        input.type = "text";
        input.className = "nb-input";
        input.value = value;
        input.setAttribute("aria-label", "Reference image file " + (idx + 1));
        input.addEventListener(
          "input",
          () => {
            refs[idx] = input.value;
            onChange();
          },
          { signal }
        );
        row.appendChild(input);

        if (refs.length > 1) {
          const del = document.createElement("button");
          del.type = "button";
          del.className = "nb-ref-remove";
          del.textContent = "\u00d7";
          del.setAttribute("aria-label", "Remove reference " + (idx + 1));
          del.addEventListener(
            "click",
            () => {
              refs.splice(idx, 1);
              renderRefList(container, refs, onChange);
              onChange();
              const rows = container.children;
              const next = rows[Math.min(idx, rows.length - 1)];
              (next.querySelector(".nb-ref-remove") || next.querySelector("input")).focus();
            },
            { signal }
          );
          row.appendChild(del);
        }

        container.appendChild(row);
      });
    }

    // ---------- IMAGE CONTROLS ----------
    const imageModeBtns = Array.from(root.querySelectorAll("[data-image-mode]"));
    const imagePromptEl = root.querySelector("[data-image-prompt]");
    const imageRefsWrap = root.querySelector("[data-image-refs-wrap]");
    const imageRefsList = root.querySelector("[data-image-refs-list]");
    const imageAddRefBtn = root.querySelector("[data-image-add-ref]");
    const imageAspectBtns = Array.from(root.querySelectorAll("[data-image-aspect]"));
    const imageFrameEl = root.querySelector("[data-image-frame]");
    const imageFrameMetaEl = root.querySelector("[data-image-frame-meta]");
    const imageOutModeRadios = Array.from(root.querySelectorAll('input[data-image-out-mode]'));
    const imageOutValWrap = root.querySelector("[data-image-out-val-wrap]");
    const imageOutValEl = root.querySelector("[data-image-out-val]");
    const imageJsonEl = root.querySelector("[data-image-json]");

    function updateAspectFrame(frameEl, metaEl, aspect, kind) {
      if (!frameEl || !metaEl) {
        return;
      }
      frameEl.classList.remove("nb-ratio-16-9", "nb-ratio-9-16", "nb-ratio-1-1", "nb-ratio-auto");
      const ratioClass = aspect ? "nb-ratio-" + aspect.replace(":", "-") : "nb-ratio-auto";
      frameEl.classList.add(ratioClass);
      const dims =
        config && config.aspectDimensions && config.aspectDimensions[kind]
          ? config.aspectDimensions[kind][aspect]
          : "";
      if (aspect) {
        const suffix = kind === "video" ? " \u00b7 usually 10 s" : "";
        metaEl.textContent = aspect + (dims ? " \u00b7 " + dims : "") + suffix;
      } else {
        metaEl.textContent = kind === "video" ? "Auto \u00b7 usually 10 s" : "Auto (Muse chooses)";
      }
    }

    function syncImageUI() {
      const s = state.image;
      for (const btn of imageModeBtns) {
        setSelected(btn, btn.dataset.imageMode === s.mode);
      }
      for (const btn of imageAspectBtns) {
        setSelected(btn, btn.dataset.imageAspect === s.aspect);
      }
      for (const radio of imageOutModeRadios) {
        radio.checked = radio.value === s.outMode;
      }
      if (imagePromptEl && imagePromptEl.value !== s.prompt) {
        imagePromptEl.value = s.prompt;
      }
      if (imageRefsWrap) {
        imageRefsWrap.hidden = s.mode !== "image.i2i";
      }
      if (imageRefsList && s.mode === "image.i2i") {
        renderRefList(imageRefsList, s.refs, () => renderAllCommands(true));
      }
      if (imageOutValWrap) {
        imageOutValWrap.hidden = s.outMode === "default";
      }
      updateAspectFrame(imageFrameEl, imageFrameMetaEl, s.aspect, "image");
    }

    for (const btn of imageModeBtns) {
      btn.addEventListener(
        "click",
        () => {
          state.image.mode = btn.dataset.imageMode;
          if (state.image.mode === "image.i2i" && state.image.refs.length === 0) {
            state.image.refs = ["photo.png"];
          }
          syncImageUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (imagePromptEl) {
      imagePromptEl.addEventListener(
        "input",
        () => {
          state.image.prompt = imagePromptEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (imageAddRefBtn) {
      imageAddRefBtn.addEventListener(
        "click",
        () => {
          state.image.refs.push("ref-" + (state.image.refs.length + 1) + ".png");
          syncImageUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    for (const btn of imageAspectBtns) {
      btn.addEventListener(
        "click",
        () => {
          state.image.aspect = btn.dataset.imageAspect;
          syncImageUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    for (const radio of imageOutModeRadios) {
      radio.addEventListener(
        "change",
        () => {
          if (!radio.checked) {
            return;
          }
          state.image.outMode = radio.value;
          if (state.image.outMode === "dir" && state.image.outVal.endsWith(".webp")) {
            state.image.outVal = "pictures";
            if (imageOutValEl) {
              imageOutValEl.value = state.image.outVal;
            }
          } else if (state.image.outMode === "file" && !state.image.outVal.endsWith(".webp")) {
            state.image.outVal = "bridge.webp";
            if (imageOutValEl) {
              imageOutValEl.value = state.image.outVal;
            }
          }
          syncImageUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (imageOutValEl) {
      imageOutValEl.addEventListener(
        "input",
        () => {
          state.image.outVal = imageOutValEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (imageJsonEl) {
      imageJsonEl.addEventListener(
        "change",
        () => {
          state.image.json = imageJsonEl.checked;
          renderAllCommands(true);
        },
        { signal }
      );
    }

    // ---------- VIDEO CONTROLS ----------
    const videoModeBtns = Array.from(root.querySelectorAll("[data-video-mode]"));
    const videoSourceWrap = root.querySelector("[data-video-source-wrap]");
    const videoSourceEl = root.querySelector("[data-video-source]");
    const videoPromptEl = root.querySelector("[data-video-prompt]");
    const videoRefsWrap = root.querySelector("[data-video-refs-wrap]");
    const videoRefsList = root.querySelector("[data-video-refs-list]");
    const videoAddRefBtn = root.querySelector("[data-video-add-ref]");
    const videoAspectGroup = root.querySelector("[data-video-aspect-group]");
    const videoAspectBtns = Array.from(root.querySelectorAll("[data-video-aspect]"));
    const videoI2vNote = root.querySelector("[data-video-i2v-note]");
    const videoClipBox = root.querySelector("[data-video-clip-box]");
    const videoClipLayout = root.querySelector("[data-video-clip-layout]");
    const videoClipVideos = Array.from(root.querySelectorAll("[data-video-clip]"));
    const videoClipCmdEl = root.querySelector("[data-video-clip-cmd]");
    const videoClipLoadBtn = root.querySelector("[data-video-clip-load]");
    const videoR2vStage = root.querySelector("[data-video-r2v-stage]");
    const videoFrameEl = root.querySelector("[data-video-frame]");
    const videoFrameMetaEl = root.querySelector("[data-video-frame-meta]");
    const videoOutModeRadios = Array.from(root.querySelectorAll('input[data-video-out-mode]'));
    const videoOutValWrap = root.querySelector("[data-video-out-val-wrap]");
    const videoOutValEl = root.querySelector("[data-video-out-val]");
    const videoJsonEl = root.querySelector("[data-video-json]");
    const exVideoEl = root.querySelector("[data-nb-ex-video]");

    const pausedByPage = new WeakSet();
    const pausedByVisitor = new WeakSet();
    for (const vid of [exVideoEl, ...videoClipVideos]) {
      if (!vid) {
        continue;
      }
      vid.addEventListener(
        "pause",
        () => {
          // A hidden tab may pause media by itself.
          if (!pausedByPage.delete(vid) && document.visibilityState === "visible") {
            pausedByVisitor.add(vid);
          }
        },
        { signal }
      );
      vid.addEventListener("play", () => pausedByVisitor.delete(vid), { signal });
    }

    function setVideoPlaying(videoEl, shouldPlay) {
      if (!videoEl) {
        return;
      }
      if (shouldPlay) {
        if (pausedByVisitor.has(videoEl)) {
          return;
        }
        const res = videoEl.play();
        if (res && typeof res.catch === "function") {
          res.catch(() => {});
        }
      } else if (!videoEl.paused) {
        pausedByPage.add(videoEl);
        videoEl.pause();
      }
    }

    function syncVideoPlayback() {
      const canAutoplay = document.visibilityState === "visible" && !reducedMotion();
      setVideoPlaying(exVideoEl, canAutoplay && activeCard === "overview" && exampleIdx === 2);
      const isT2vFront = activeCard === "video" && state.video.mode === "video.t2v";
      for (const vid of videoClipVideos) {
        const match = vid.dataset.videoClip === state.video.aspect;
        setVideoPlaying(vid, canAutoplay && isT2vFront && match);
      }
    }

    document.addEventListener("visibilitychange", syncVideoPlayback, { signal });

    function activeVideoClipSpec() {
      if (!config || !config.videoClips) {
        return null;
      }
      return config.videoClips[state.video.aspect] || config.videoClips[""] || null;
    }

    function syncVideoUI() {
      const s = state.video;
      const isT2v = s.mode === "video.t2v";
      const isI2v = s.mode === "video.i2v";
      const isR2v = s.mode === "video.r2v";

      for (const btn of videoModeBtns) {
        setSelected(btn, btn.dataset.videoMode === s.mode);
      }
      for (const btn of videoAspectBtns) {
        setSelected(btn, btn.dataset.videoAspect === s.aspect);
      }
      for (const radio of videoOutModeRadios) {
        radio.checked = radio.value === s.outMode;
      }
      if (videoPromptEl && videoPromptEl.value !== s.prompt) {
        videoPromptEl.value = s.prompt;
      }
      if (videoSourceWrap) {
        videoSourceWrap.hidden = !isI2v;
      }
      if (videoRefsWrap) {
        videoRefsWrap.hidden = !isR2v;
      }
      if (videoRefsList && isR2v) {
        renderRefList(videoRefsList, s.refs, () => renderAllCommands(true));
      }
      if (videoAspectGroup) {
        videoAspectGroup.hidden = isI2v;
      }
      if (videoI2vNote) {
        videoI2vNote.hidden = !isI2v;
      }
      if (videoClipBox) {
        videoClipBox.hidden = !isT2v;
      }
      if (videoR2vStage) {
        videoR2vStage.hidden = !isR2v;
      }
      if (videoOutValWrap) {
        videoOutValWrap.hidden = s.outMode === "default";
      }
      if (isT2v) {
        for (const vid of videoClipVideos) {
          vid.classList.toggle("is-shown", vid.dataset.videoClip === s.aspect);
        }
        if (videoClipLayout) {
          videoClipLayout.dataset.orientation = s.aspect === "9:16" ? "portrait" : "landscape";
        }
        const clip = activeVideoClipSpec();
        if (clip && videoClipCmdEl) {
          videoClipCmdEl.textContent = clip.command;
        }
      } else if (isR2v) {
        updateAspectFrame(videoFrameEl, videoFrameMetaEl, s.aspect, "video");
      }
      syncVideoPlayback();
    }

    if (videoClipLoadBtn) {
      const loadLabel = videoClipLoadBtn.textContent;
      videoClipLoadBtn.addEventListener(
        "click",
        () => {
          const clip = activeVideoClipSpec();
          if (!clip) {
            return;
          }
          state.video.mode = clip.mode;
          state.video.prompt = clip.prompt;
          state.video.aspect = clip.aspect;
          syncVideoUI();
          renderAllCommands(true);
          // The builder often holds this prompt already, so the click has to show itself.
          videoClipLoadBtn.textContent = "Loaded!";
          announce("Prompt loaded into the builder");
          setTrackedTimeout(() => {
            videoClipLoadBtn.textContent = loadLabel;
          }, 1400);
          if (videoPromptEl) {
            videoPromptEl.classList.remove("nb-flash");
            void videoPromptEl.offsetWidth; // restart the flash on a second click
            videoPromptEl.classList.add("nb-flash");
            videoPromptEl.scrollIntoView({
              block: "nearest",
              behavior: reducedMotion() ? "auto" : "smooth",
            });
          }
        },
        { signal }
      );
    }

    for (const btn of videoModeBtns) {
      btn.addEventListener(
        "click",
        () => {
          state.video.mode = btn.dataset.videoMode;
          if (state.video.mode === "video.r2v" && state.video.refs.length === 0) {
            state.video.refs = ["lighthouse.png", "colour.png"];
          }
          syncVideoUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (videoSourceEl) {
      videoSourceEl.addEventListener(
        "input",
        () => {
          state.video.source = videoSourceEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (videoPromptEl) {
      videoPromptEl.addEventListener(
        "input",
        () => {
          state.video.prompt = videoPromptEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (videoAddRefBtn) {
      videoAddRefBtn.addEventListener(
        "click",
        () => {
          state.video.refs.push("ref-" + (state.video.refs.length + 1) + ".png");
          syncVideoUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    for (const btn of videoAspectBtns) {
      btn.addEventListener(
        "click",
        () => {
          state.video.aspect = btn.dataset.videoAspect;
          syncVideoUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    for (const radio of videoOutModeRadios) {
      radio.addEventListener(
        "change",
        () => {
          if (!radio.checked) {
            return;
          }
          state.video.outMode = radio.value;
          if (state.video.outMode === "dir" && state.video.outVal.endsWith(".mp4")) {
            state.video.outVal = "clips";
            if (videoOutValEl) {
              videoOutValEl.value = state.video.outVal;
            }
          } else if (state.video.outMode === "file" && !state.video.outVal.endsWith(".mp4")) {
            state.video.outVal = "waves.mp4";
            if (videoOutValEl) {
              videoOutValEl.value = state.video.outVal;
            }
          }
          syncVideoUI();
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (videoOutValEl) {
      videoOutValEl.addEventListener(
        "input",
        () => {
          state.video.outVal = videoOutValEl.value;
          renderAllCommands(true);
        },
        { signal }
      );
    }

    if (videoJsonEl) {
      videoJsonEl.addEventListener(
        "change",
        () => {
          state.video.json = videoJsonEl.checked;
          renderAllCommands(true);
        },
        { signal }
      );
    }

    // ---------- OVERVIEW EXAMPLE FLIPPER ----------
    const exLayout = root.querySelector("[data-nb-ex-layout]");
    const exPills = Array.from(root.querySelectorAll("[data-nb-example-idx]"));
    const exSlides = Array.from(root.querySelectorAll("[data-nb-ex-slide]"));
    const exBadge = root.querySelector("[data-nb-ex-badge]");
    const exCmd = root.querySelector("[data-nb-ex-cmd]");
    const exAction = root.querySelector("[data-nb-ex-action]");

    function showExample(idx) {
      const total = exSlides.length || 3;
      exampleIdx = ((idx % total) + total) % total;
      for (const pill of exPills) {
        setSelected(pill, Number(pill.dataset.nbExampleIdx) === exampleIdx);
      }
      for (const slide of exSlides) {
        slide.classList.toggle("is-shown", Number(slide.dataset.nbExSlide) === exampleIdx);
      }
      if (exLayout) {
        exLayout.dataset.orientation = exampleIdx === 1 ? "portrait" : "landscape";
      }
      if (config && config.examples && config.examples[exampleIdx]) {
        const ex = config.examples[exampleIdx];
        if (exLayout && ex.orientation) {
          exLayout.dataset.orientation = ex.orientation;
        }
        if (exBadge) {
          exBadge.textContent = ex.badge;
        }
        if (exCmd) {
          exCmd.textContent = ex.command;
        }
        if (exAction) {
          exAction.textContent = ex.actionLabel;
        }
      }
      syncVideoPlayback();
    }

    for (const pill of exPills) {
      pill.addEventListener(
        "click",
        () => showExample(Number(pill.dataset.nbExampleIdx)),
        { signal }
      );
    }
    for (const loader of root.querySelectorAll("[data-nb-example-load]")) {
      loader.addEventListener(
        "click",
        () => {
          if (!config || !config.examples || !config.examples[exampleIdx]) {
            return;
          }
          const ex = config.examples[exampleIdx];
          if (ex.card === "image") {
            state.image.mode = ex.mode;
            state.image.prompt = ex.prompt;
            state.image.aspect = ex.aspect || "16:9";
            if (ex.refs && ex.refs.length > 0) {
              state.image.refs = ex.refs.slice();
            }
            syncImageUI();
            renderAllCommands(true);
            activateCard("image", { animate: true });
          } else if (ex.card === "video") {
            state.video.mode = ex.mode;
            state.video.prompt = ex.prompt;
            state.video.aspect = ex.aspect || "16:9";
            if (ex.refs && ex.refs.length > 0) {
              state.video.refs = ex.refs.slice();
            }
            syncVideoUI();
            renderAllCommands(true);
            activateCard("video", { animate: true });
          }
        },
        { signal }
      );
    }

    // ---------- SCROLL REVEAL ----------
    // No load animation: the page is already painted when this script arrives.
    if (!reducedMotion()) {
      // Entrances: only what starts below the fold is hidden, so nothing on screen jumps,
      // and each piece plays to the end rather than stopping halfway with the scroll.
      if ("IntersectionObserver" in window) {
        const io = new IntersectionObserver(
          (entries) => {
            let next = 0;
            for (const { isIntersecting, target } of entries) {
              if (!isIntersecting) continue;
              target.style.animationDelay = `${next++ * 90}ms`;
              target.classList.replace("nb-wait", "nb-enter");
              io.unobserve(target);
            }
          },
          { rootMargin: "0px 0px -8% 0px" }
        );
        const viewportHeight = window.innerHeight;
        const belowFold = Array.from(root.querySelectorAll(ENTRANCE_PIECES)).filter(
          (el) => el.getBoundingClientRect().top > viewportHeight
        );
        for (const el of belowFold) {
          el.classList.add("nb-wait");
          io.observe(el);
        }
        observers.push(io);
      }
    }

    let voicePickersPopulated = false;
    function ensureVoicePickersPopulated() {
      if (voicePickersPopulated || !config) {
        return;
      }
      voicePickersPopulated = true;
      if (speechVoiceEl) {
        populateVoicePicker(speechVoiceEl, config.voices, state.speech.voice);
      }
      if (speechSp1VoiceEl) {
        populateVoicePicker(speechSp1VoiceEl, config.voices, state.speech.sp1Voice);
      }
      if (speechSp2VoiceEl) {
        populateVoicePicker(speechSp2VoiceEl, config.voices, state.speech.sp2Voice);
      }
    }

    // Initialize default panel state immediately
    activateCard("overview", { animate: false });

    // Load commands.json and hydrate all pickers & commands
    const commandsUrl = root.dataset.commandsUrl || "javascripts/commands.json";
    loadConfig(commandsUrl)
      .then((data) => {
        if (signal.aborted) {
          return;
        }
        config = data;
        if (activeCard === "speech") {
          ensureVoicePickersPopulated();
        }
        syncSpeechUI();
        syncImageUI();
        syncVideoUI();
        showExample(exampleIdx);
        renderAllCommands(false);
      })
      .catch(() => {
        // Static pre-rendered example commands remain visible if fetch fails.
      });

    activeCleanup = function cleanup() {
      ac.abort();
      setVideoPlaying(exVideoEl, false);
      for (const vid of videoClipVideos) {
        setVideoPlaying(vid, false);
      }
      for (const obs of observers) {
        obs.disconnect();
      }
      for (const anim of animations) {
        try {
          anim.cancel();
        } catch (_err) {
          // Ignore already finished animations
        }
      }
      for (const id of timers) {
        window.clearTimeout(id);
      }
      timers.clear();
    };
  }

  // The previews wait for the page: on a phone they would delay its main picture.
  function showPosters() {
    for (const video of document.querySelectorAll("video[data-poster]")) {
      video.poster = video.dataset.poster;
    }
  }

  // On a direct load this file runs before Material's bundle, which defines document$.
  function start() {
    if (window.document$) window.document$.subscribe(mountHome);
    else mountHome();
  }
  // Not readyState: it reads "interactive" after DOMContentLoaded too, until load.
  if (window.document$) start();
  else document.addEventListener("DOMContentLoaded", start);
})();
