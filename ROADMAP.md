# Roadmap

> Themes, not deadlines. `musectl` drives a product it does not own: a change to muse.ai can
> rearrange the order of everything below. Shipped work is in [CHANGELOG.md](CHANGELOG.md).

The themes follow the gaps in [KNOWN_ISSUES.md](KNOWN_ISSUES.md) and the unmeasured areas. None is
scheduled.

## Verification

- Measure sign-in and generation on macOS and Linux. Only Windows has been run against muse.ai.
- Measure plans other than Free.

## Failure reporting

- Observe what muse.ai shows for a refused prompt and for an exhausted quota, and give each a
  precise problem type.
- Report a dropped attachment, and a browser crash while files attach or the message box is
  filled, as something other than `page-changed`.

## Input checks

- Refuse a speaker turn that holds punctuation only.
- Measure how muse.ai treats markdown beyond emphasis and backticks.
