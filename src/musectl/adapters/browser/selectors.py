"""What the muse.ai page is read with: selectors, in-page scripts and reply patterns."""

from __future__ import annotations

import re

from musectl.domain.media import MediaKind

COMPOSER = 'textarea[data-hatch-composer-prehydration-input="true"]'
HISTORY_DONE = '[role="log"][data-initial-history-motion="complete"]'
WORKING = '[data-pel-click="chat_stop_response"], [data-pel-click="status_activity_stop_click"]'
FILE_INPUT = 'input[type="file"]'
_REMOVE = '[data-pel-click="chat_remove_attachment_click"]'
_SEND = (
    f':is(form:has({COMPOSER}) button[type="submit"], button[data-pel-click="chat_send_message"])'
    ':not([data-testid="hatch-inline-approval-card"] *, [role="log"] *)'
)
# Send stays disabled (either form) until every attachment has uploaded.
_SEND_READY_JS = """selector => {
  const buttons = [...document.querySelectorAll(selector)].filter(b => b.checkVisibility());
  const [b] = buttons;
  return buttons.length === 1 && !b.disabled && b.getAttribute('aria-disabled') !== 'true';
}"""
# What makes a result card of each kind ready to open: audio has Play from the
# start; image and video cards are lazy and show their opener once in view.
_OPENER = {
    MediaKind.AUDIO: 'button:has(+ [role="slider"])',
    MediaKind.IMAGE: "button[data-hatch-thread-media]",
    MediaKind.VIDEO: '[role="button"][data-hatch-thread-media]',
}
PLACEHOLDER = '[data-testid="chat-video-placeholder"]'
_ANY_MEDIA = '[data-testid^="hatch-chat-attachment-presentation-"]'
VIEWER = "[data-hatch-media-lightbox]"  # not any dialog: others can come first
_CLOSE = 'button[data-pel-click="media_close"]'
# The notice of a reached media limit (OKF-011): a presentation row that begins with these
# words, after its hidden speaker label. Muse can quote the words in an ordinary answer.
_NOTICE = '[data-message-has-presentation="true"]'
_LIMIT = re.compile(
    r"(?:\A|\0)(?:[^\n:]{1,40}:\s*\n\s*)?You['’]ve reached your ([a-z ]{1,40} limit)\b",
    re.IGNORECASE,
)
THUMB_WIDTH = 498  # the viewer's gallery thumbnails; the opened image is wider

# The redacted turn has a separate, copy-excluded speaker label and a single
# prompt paragraph. Never infer a label from the prompt's language or punctuation.
_LOCATE = r"""(base, prompt, kind) => {
  const rows = [...document.querySelectorAll('[data-message-id], [data-message-role="user"]')];
  let start = rows.length;
  while (start > 0 && !base.has(rows[start - 1].dataset.messageId)) start--;
  if (start === 0 && base.size) return null;
  const lf = text => text.replace(/\r\n?/g, '\n');
  const matches = rows.slice(start).filter(r => {
    if (r.dataset.messageRole !== 'user') return false;
    const boxes = r.querySelectorAll('[aria-busy]');
    if (boxes.length !== 1 || !prompt) return false;
    const nodes = [...boxes[0].childNodes];
    if (nodes[0]?.matches?.('span[data-copy-exclude="true"]')) nodes.shift();
    const [body, ...attachments] = nodes;
    return body?.matches?.('p[dir="auto"]') && !body.childElementCount &&
      lf(body.textContent) === lf(prompt) && attachments.every(node => node.nodeName === 'IMG');
  });
  if (matches.length !== 1 || !matches[0].dataset.messageId) return null;
  const [mine] = matches;
  const followers = [];
  for (const r of rows.slice(rows.indexOf(mine) + 1)) {
    if (r.dataset.messageRole === 'user') break;
    if (r.dataset.messageRole === 'assistant') followers.push(r);
  }
  const sel = kind ? `[data-testid="hatch-chat-attachment-presentation-${kind}"]` : null;
  const card = sel ? followers.flatMap(r => [...r.querySelectorAll(sel)]).at(-1) : undefined;
  return {mine, followers, card};
}"""

_WORKING_JS = f"""() => [...document.querySelectorAll('{WORKING}')]
  .some(b => b.checkVisibility())"""

# A handle keeps node identity across polls without exposing state on the page.
_TRACK_JS = f"""([baseline, prompt, kind, opener]) => {{
  const base = new Set(baseline);
  const locate = () => ({_LOCATE})(base, prompt, kind);
  const busy = r => !!r.querySelector('[aria-busy="true"]');
  let accepted, selected;
  return {{
    snapshot() {{
      const {{mine, followers = [], card}} = locate() || {{}};
      if (accepted && accepted !== mine) {{
        // A new chat is redrawn when it gets its address: the row is gone for a
        // moment, then back as a new node with the same message id.
        const id = accepted.dataset.messageId;
        if (!mine && ![...document.querySelectorAll('[data-message-id]')]
            .some(r => r.dataset.messageId === id)) return {{gone: true}};
        if (mine?.dataset.messageId !== id) return {{conflict: true}};
      }}
      // Once accepted, follow a redrawn node even while it is busy.
      if (mine && (accepted || !busy(mine))) accepted = mine;
      selected = card;
      if (card) card.scrollIntoView({{block: 'center'}});
      const textRows = followers
        .filter(r => !r.querySelector('{_ANY_MEDIA}'))
        .map(r => r.innerText.trim())
        .filter(Boolean);
      return {{
        accepted: !!accepted,
        idle: !!mine && !busy(mine) && !followers.some(busy) && !({_WORKING_JS})(),
        card: !!card,
        ready: !!card && !!card.querySelector(opener)
          && !card.querySelector('{PLACEHOLDER}'),
        media: followers.some(r => !!r.querySelector('{_ANY_MEDIA}')),
        text: textRows.join(kind ? '\\n' : '\\n\\n'),
        notice: followers.filter(r => r.matches('{_NOTICE}')).map(r => r.innerText.trim()).join('\\0'),
      }};
    }},
    capture(read, tries, limit) {{
      const current = () => {{
        const turn = locate();
        return turn?.mine === accepted && turn?.card === selected;
      }};
      return read(selected, opener, kind, current, tries, limit);
    }},
  }};
}}"""

# A reply can quote links, with or without a scheme; a detail never carries one.
# Read one whitespace-free token at a time with anchored, possessive patterns,
# so a long run of text is never backtracked over.
_TOKEN = re.compile(r"\S+")
_WWW = re.compile(r"\bwww\.\S")
_HOST_PATH = re.compile(r"(?<![\w.-])[\w.-]++/")  # a dotted run up to a slash
_WORD = re.compile(r"\w")


def _link_start(token: str) -> int | None:
    """Where the first link in ``token`` starts; a link runs to its end."""
    if "://" in token[1:-1]:
        return 0
    starts = [m.start() for m in [_WWW.search(token)] if m]
    for run in _HOST_PATH.finditer(token):
        # A host starts at the first word after the run's last "..", has a dot
        # and does not end with one.
        host = run.group()[:-1].rsplit("..", 1)[-1]
        word = _WORD.search(host)
        if word and "." in host[word.start() :] and not host.endswith("."):
            starts.append(run.end() - 1 - len(host) + word.start())
            break
    return min(starts, default=None)


def _unlink_token(match: re.Match[str]) -> str:
    token = match.group()
    at = _link_start(token)
    return token if at is None else token[:at] + "[link]"


def _unlink(text: str) -> str:
    """``text`` with each link, and the rest of its token, as ``[link]``."""
    return _TOKEN.sub(_unlink_token, text)


_B64 = r"""async ([src, limit]) => {
  let url;
  try { url = new URL(src); } catch { return '!refused:invalid source'; }
  // A blob URL carries the origin that made it; data: and file: sources never match.
  if (url.origin !== location.origin) return '!refused:foreign source';
  const blob = await (await fetch(src)).blob();
  if (blob.size > limit) return '!refused:larger than limit';
  const u = new Uint8Array(await blob.arrayBuffer());
  let s = '';
  for (let i = 0; i < u.length; i += 0x8000)
    s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
  return btoa(s);
}"""

# Play-capture, adapted from dtthaison/muse-mcp internal/musepage/page.go (MIT):
# a card has no <audio> until Play is pressed; Play loads a blob: URL into a
# page-wide player, which is paused and read from inside the page.
_CAPTURE_JS = f"""async (card, opener, kind, current, tries, limit) => {{
  const audio = kind === 'audio';
  const srcOf = a => a.currentSrc || a.src || '';
  const players = () => [...document.querySelectorAll('audio')];
  const before = new Set(audio ? players().map(srcOf) : []);
  const viewer = () => document.querySelector('{VIEWER}');
  if (audio ? players().some(a => !a.paused) : viewer()) return '!ambiguous';
  const lost = Promise.withResolvers();
  let chosen, src, gallery, conflict = false;
  const candidates = () => {{
    if (audio) return players().filter(a => srcOf(a).startsWith('blob:') &&
      (a === chosen || !before.has(srcOf(a)) || !a.paused));
    // The image gallery also shows thumbnails of earlier results.
    if (kind === 'video') return document.querySelectorAll('{VIEWER} video');
    // The first opening shows a full-size preview outside the slide, then drops it.
    const images = [...document.querySelectorAll('{VIEWER} [role="group"] img')];
    // Existing lazy thumbnails can stay unloaded. A new unmeasured source
    // during the read could be another full image.
    if (!chosen) gallery = new Map(images.map(image => [image, image.src]));
    return images.filter(image => image.naturalWidth > {THUMB_WIDTH} ||
      (!image.naturalWidth && gallery.get(image) !== image.src));
  }};
  const check = () => {{
    const sources = candidates();
    if (!current() || sources.length > 1 ||
        (chosen && (sources[0] !== chosen || srcOf(chosen) !== src))) {{
      conflict = true;
      lost.resolve('!ambiguous');
    }}
    if (!chosen && !conflict && sources[0] && srcOf(sources[0])) {{
      chosen = sources[0];
      src = srcOf(chosen);
      if (audio) chosen.pause();
    }}
  }};
  if (!current()) return '!ambiguous';
  const open = card.querySelector(opener);
  if (!open) return '';
  const observer = new MutationObserver(check);
  observer.observe(document, {{subtree: true, childList: true, characterData: true,
    attributeFilter: ['data-message-id', 'data-message-role', 'data-testid', 'dir',
      'aria-busy', 'data-copy-exclude', 'src', 'data-hatch-media-lightbox']}});
  try {{
    open.click();
    for (let i = 0; i < tries && !src && !conflict; i++) {{
      await new Promise(r => setTimeout(r, 100));
      check();
    }}
    if (conflict) return '!ambiguous';
    if (!src) return '';
    const data = await Promise.race([({_B64})([src, limit]), lost.promise]);
    check();
    return conflict ? '!ambiguous' : data;
  }} catch (error) {{
    check();
    if (conflict) return '!ambiguous';
    throw error;
  }} finally {{
    observer.disconnect();
    if (!audio) viewer()?.querySelector('{_CLOSE}')?.click();
  }}
}}"""


# What one Settings section shows. Returned only for the controls the section needs:
# General also holds plan data.
_SECTION_JS = """(dialog, section) => {
  const all = s => [...dialog.querySelectorAll(s)];
  const named = e => document.getElementById(e.getAttribute('aria-labelledby'));
  const text = e => e.getAttribute('aria-label') || (named(e) ?? e).textContent.trim();
  const switches = () => all('[role="switch"]').map(
    e => [text(e), e.getAttribute('aria-checked')]);
  const radios = () => all('input[type="radio"]');
  switch (section) {
    case 'General':
      return {checked: radios().filter(e => e.checked).map(e => text(e) || e.value)};
    case 'Browser': return {buttons: all('button').map(text)};
    case 'Permissions': return {radios: radios()
      .filter(e => ['auto_allow', 'always_ask'].includes(e.value))
      .map(e => [all('h2').filter(h => h.compareDocumentPosition(e)
        & Node.DOCUMENT_POSITION_FOLLOWING).pop()?.textContent.trim(), e.value, e.checked])};
    case 'Data controls': return {switches: switches()};
    default: return {switches: switches(),
      lines: dialog.innerText.split('\\n').map(l => l.trim()).filter(Boolean)};
  }
}"""
