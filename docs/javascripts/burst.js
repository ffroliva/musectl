// Copy buttons celebrate: confetti for the install command, emoji for the rest.
(() => {
  const COPY =
    '[data-nb-copy-static], [data-nb-copy-card], .md-code__button[data-md-type="copy"], .md-clipboard';
  const INSTALL = '[data-nb-copy-static="uv tool install musectl"]';
  const EMOJI = [
    ["\u{1F496}", "\u{1F49C}", "\u{1F499}", "\u{1F9E1}"], // hearts
    ["⭐", "✨", "\u{1F31F}", "\u{1F4AB}"], // stars
    ["\u{1F389}", "\u{1F973}", "\u{1F388}", "\u{1F38A}"], // party
    ["\u{1F3B5}", "\u{1F3AC}", "\u{1F3A8}", "\u{1F3A4}"], // speech, video, pictures
  ];
  let turn = 0;

  function burst(button, set) {
    const { left, top, width, height } = button.getBoundingClientRect();
    const count = set ? 14 : 40;
    for (let i = 0; i < count; i++) {
      const piece = document.createElement("span");
      piece.className = set ? "nb-burst" : `nb-burst nb-confetti nb-confetti-${i % 4}`;
      if (set) piece.textContent = set[i % set.length];
      piece.setAttribute("aria-hidden", "true");
      piece.style.left = `${left + width / 2}px`;
      piece.style.top = `${top + height / 2}px`;
      document.body.append(piece);

      // Two unrelated irrational steps scatter the pieces over an upward fan without randomness.
      const step = (i * 0.618) % 1;
      const angle = Math.PI * (1.1 + 0.8 * step);
      const reach = (set ? 50 : 70) + 110 * ((i * 0.755) % 1);
      const x = Math.cos(angle) * reach;
      const y = Math.sin(angle) * reach;
      const spin = (i % 2 ? 1 : -1) * (set ? 30 : 360 + 47 * (i % 9));
      const at = (dx, dy) => `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px))`;
      // emoji drift on up like a cloud, confetti falls
      const drift = set ? -40 : 130;
      piece
        .animate(
          [
            { transform: `${at(0, 0)} scale(0.4)`, easing: "cubic-bezier(0.2, 0.8, 0.3, 1)" },
            { transform: `${at(x, y)} rotate(${spin / 2}deg)`, offset: 0.45, easing: "ease-in" },
            { transform: `${at(x * 1.25, y + drift)} rotate(${spin}deg)` },
          ],
          1200 + 500 * step
        )
        .finished.then(() => piece.remove());
      piece.animate([{ opacity: 1, offset: 0.7 }, { opacity: 0 }], 1200 + 500 * step);
    }
  }

  // Capture phase: the theme's own copy handler cannot swallow the click first.
  document.addEventListener(
    "click",
    (event) => {
      const button = event.target.closest(COPY);
      if (!button || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      burst(button, button.matches(INSTALL) ? null : EMOJI[turn++ % EMOJI.length]);
    },
    true
  );
})();
