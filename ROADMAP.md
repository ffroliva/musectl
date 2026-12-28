# Roadmap

> Themes, not deadlines. `musectl` drives a product it does not own: a change to muse.ai can
> rearrange the order of everything below. Shipped work is in [CHANGELOG.md](CHANGELOG.md).

The themes follow the gaps in [KNOWN_ISSUES.md](KNOWN_ISSUES.md) and the unmeasured areas. None is
scheduled. Each item names the issue that tracks it, or says that none does.

## Verification

- Measure live sign-in, reads and generation against muse.ai on macOS and Linux, which remain
  unverified. CI wheel install, headless Chromium launch and non-live tests are recorded in
  [docs/FIRST_RUN.md](docs/FIRST_RUN.md), while only Windows has been run against muse.ai
  (no issue).
- Measure plans other than Free (no issue).

## Failure reporting

- Observe what muse.ai shows for a used-up plan quota and for a limited or locked account (no issue).
- Report a dropped attachment, and a browser crash while files attach or the message box is
  filled, as something other than `page-changed` (no issue).

## Input checks

- Measure how muse.ai treats markdown beyond emphasis and backticks (no issue).
