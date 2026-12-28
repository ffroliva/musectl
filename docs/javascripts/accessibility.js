// The theme adds both after this event: a wide table must scroll by keyboard, and each code
// block's toolbar needs its own name.
window.document$?.subscribe(() => setTimeout(() => {
  for (const table of document.querySelectorAll(".md-typeset__scrollwrap")) table.tabIndex = 0;
  document.querySelectorAll(".md-code__nav").forEach((bar, i) => bar.setAttribute("aria-label", `Code block ${i + 1}`));
}, 0));
