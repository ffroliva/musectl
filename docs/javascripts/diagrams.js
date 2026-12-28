// Draws the Mermaid diagrams with the site's own copy of the library, fetched only on a page that
// has one. Without it the reader sees the diagram's source.
const library = new URL("vendor/mermaid.min.js", document.currentScript.src).href;
let loading;
const load = () => (loading ??= new Promise((done, failed) => {
  const script = Object.assign(document.createElement("script"), { src: library, onload: done, onerror: () => { loading = undefined; failed(new Error("mermaid.min.js did not load")); } });
  document.head.append(script);
}).then(() => mermaid.initialize({ startOnLoad: false, theme: "neutral" })));

window.document$?.subscribe(async () => {
  const nodes = [...document.querySelectorAll("pre.diagram:not([data-processed])")];
  if (!nodes.length) return;
  for (const node of nodes) {
    node.textContent = node.textContent; // drops the inner <code>
    node.tabIndex = 0; // a wide diagram scrolls, also by keyboard
  }
  await load();
  await mermaid.run({ nodes });
});
