---
type: Observation
title: "OKF-006: Usage and Token Balance"
description: "Observed muse.ai Settings network calls for weekly plan usage, reset time and additional token balance read by musectl credits."
tags: [usage, settings]
verified:
  - { by: "process:live-observation", at: 2026-12-11 }
---

# OKF-006: Usage and Token Balance

**Status:** Verified
**Date:** 2026-12-11
**Method:** Captured the Settings page's network calls in a logged-in browser,
then read the same data headlessly with `musectl credits`.

## Where Muse shows it

Settings → General → Usage. Two rows:

| Row | Example | Meaning |
|---|---|---|
| Free plan | `1% used`, "Weekly limit resets on Jun 1" | Weekly allowance of the plan |
| Additional tokens | `0% used (1B tokens left)`, "Never expires" | Top-up balance from purchases and invite rewards |

## Where the data comes from

A Next.js server action: `POST /` with headers `accept: text/x-component`,
`next-action: <id>`, `next-router-state-tree`, `x-deployment-id`, and body
`[{"includeAgreement":true}]`. The response is React Server Components text, one
`<id>:<json>` record per line. The record with `success: true` carries
`subscription` (synthetic figures below):

```json
{
  "tier": {"name": "Muse Free", "tierCode": "HATCH_FREE", "isPaid": false},
  "usage": {"state": "METERED", "percentUsed": 1,
            "resetsAt": 1780272000, "quotaStatus": "SUFFICIENT"},
  "statusSubtitle": "Weekly limit resets on Jun 1",
  "topupBalance": 5000000,
  "topupTotal": 5000000,
  "topupRowValueLabel": "0% used (1B tokens left)"
}
```

The `next-action` id and `x-deployment-id` change with every Muse deployment, so
the action is not called directly. `musectl credits` opens Settings headlessly
and takes the first `text/x-component` response whose body contains
`"subscription"`.

On 2026-12-20 the `next-action` id was in neither `/` nor the scripts that page lists, and a
replay of the captured request over plain HTTPS, with its action headers, the cookies and
musectl's own `User-Agent`, answered status 403. The cause was not measured. The decision is in [Read transport](../ARCHITECTURE.md#read-transport).

## Units

`topupBalance` (for example `5,000,000`) and the label (for example `"1B tokens left"`)
use different units. The conversion is not documented, so the label is the figure
reported to users; the raw numbers are kept in `--json` output.

## Implementation

- Parser: `src/musectl/domain/usage.py` (`parse_usage`), tested against a
  sample payload in `tests/domain/test_usage.py`.
- Reader: `src/musectl/adapters/browser/settings.py` (`read_usage`), tested against the
  local fake page.
- Command: `musectl credits [--json]`. Failures are RFC 9457 problem details with the
  exit codes in [problems.md](../problems.md).
