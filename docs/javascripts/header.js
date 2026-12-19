/* Instant navigation from the home page adds the theme stylesheets after extra.css, which turns
   the header black. They are moved in front of it: extra.css itself is never detached, because a
   detached stylesheet stops applying until it loads again. */
window.document$?.subscribe(() => {
  const head = document.head;
  // A <noscript> added by instant navigation holds stylesheet links that apply.
  for (const fallback of head.querySelectorAll(":scope > noscript")) fallback.remove();
  const extra = head.querySelector(':scope > link[href$="stylesheets/extra.css"]');
  if (!extra) return;
  for (const link of head.querySelectorAll(':scope > link[href*="assets/stylesheets/"]')) {
    if (extra.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING) extra.before(link);
  }
});
