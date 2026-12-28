# Disclaimer

## Not affiliated with Meta

`musectl` is an **independent** project. It is **not affiliated with, endorsed by, sponsored by or otherwise connected to Meta Platforms, Inc. or any of its subsidiaries.** Meta, Muse and other names are the property of their respective owners. Their use here is descriptive, to identify the service the tool works with.

## Unofficial surfaces

The tool reaches Muse in two ways, and neither is a public, supported API:

- **Browser transport.** It drives the muse.ai web page in a headless Chromium.
- **Noise transport.** It speaks the private WebSocket protocol that the muse.ai web app uses, reached with the user's own session. Its HTTPS bootstrap and sign-in check requests to `muse.ai` send a fixed Chrome 134 `User-Agent` header (`Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36`), not a `musectl` `User-Agent`: a plain HTTPS request to `muse.ai` carrying `musectl`'s own `User-Agent` was answered with HTTP status 403 ([OKF-006](docs/okf/006-usage-and-token-balance.md)).

Both surfaces are:

- **Undocumented.** No contract for either is published to this project.
- **Unstable.** The page or the protocol may change without notice, and a version that worked yesterday may fail today.
- **Subject to access controls.** Meta may limit, refuse or revoke access for any account.
- **Without a service level.** There is no support recourse when either fails.

`--transport auto|noise|browser`, or `MUSECTL_TRANSPORT`, chooses the surface. With `auto`, the Noise transport is tried first, and the browser is used when the Noise transport fails before anything is sent. With `browser`, only the page is used. An explicit `--transport` never falls back.

## Account responsibility

Anyone using `musectl` must:

1. **Own the Muse account** it signs in to.
2. **Comply with the terms that apply to that account**, including their terms on automated access:
   - the [Muse Supplemental Terms](https://muse.ai/terms)
   - the [Meta Terms of Service](https://www.facebook.com/terms/)
   - the [Meta AI Terms](https://www.facebook.com/legal/ai-terms)
3. **Accept that Meta may suspend the account.** Use of an unofficial surface can lead to limits or suspension.
4. **Bear the cost.** Every generation uses the account's quota or tokens, as it would in the web page.
5. **Use only their own credentials.**

## Usage data

`musectl` stores run history on the machine only. It stores usage counters on the machine and sends their weekly totals once a week only with consent given through `musectl telemetry on`. See the [privacy page](docs/PRIVACY.md) for what is stored and sent, and `musectl telemetry status` and `musectl telemetry off` to inspect or disable the counters.

## Prohibited uses

Do **not** use `musectl` for:

- Bulk or automated account creation.
- Scraping at scale.
- Sharing or reselling access to Muse.
- Circumventing quotas or limits.
- Content that Meta's policies prohibit.

## Takedown policy

If Meta formally asks that `musectl` cease or restrict an unofficial surface, the maintainer will:

1. Acknowledge the request within 7 days.
2. Comply by removing the affected code path.
3. Document the change in the README and the CHANGELOG.

Contact through [GitHub issues](https://github.com/ffroliva/musectl/issues) or the [security advisory form](https://github.com/ffroliva/musectl/security/advisories/new).

## Session data

The saved session in `~/.musectl` (or `MUSECTL_HOME`) holds live cookies. Anyone who reads it can act as the account. Keep it private, and never attach it to an issue.

## No warranty

The software is provided as is, without warranty. The maintainer and contributors are not liable for lost quota, charges, account restrictions or lost data.

## Reporting issues

- **Security defects:** report them privately as described in [SECURITY](docs/SECURITY.md).
- **Other problems:** [open an issue](https://github.com/ffroliva/musectl/issues/new/choose).

Never attach `session.json`, cookies, HAR captures, screenshots of a signed-in page or anything
from the musectl home (`~/.musectl` or `MUSECTL_HOME`).
Before posting a command or its output, remove what
[Reporting a problem](CONTRIBUTING.md#reporting-a-problem) lists.

## Third-party code

Parts are adapted from another project; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

_Last updated: version 0.3.0._
