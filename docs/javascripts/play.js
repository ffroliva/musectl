// Voice samples: one plays at a time, and its button shows which.
(() => {
  const audio = new Audio();
  let current = null;

  const show = (button, playing) => {
    button.setAttribute("aria-pressed", String(playing));
    button.textContent = playing ? "Stop" : "Play";
  };
  const stop = () => {
    audio.pause();
    if (current) show(current, false);
    current = null;
  };

  audio.addEventListener("ended", stop);
  document.addEventListener("click", (event) => {
    const button = event.target.closest(".nb-play");
    if (!button) return;
    const playing = button === current;
    stop();
    if (playing) return;
    current = button;
    audio.src = button.dataset.src;
    show(button, true);
    // A rejection can arrive after another sample has taken over.
    audio.play().catch(() => {
      if (current === button) stop();
    });
  });
  // Instant navigation swaps the page: a sample must not outlive its button.
  if (window.document$) window.document$.subscribe(stop);
})();
