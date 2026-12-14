# Disclaimer

## Not affiliated with Meta

`musectl` is an **independent** project. It is **not affiliated with, endorsed by, sponsored by or otherwise connected to Meta Platforms, Inc. or any of its subsidiaries.** Meta, Muse and other names are the property of their respective owners. Their use here is descriptive, to identify the service the tool works with.

## Browser-automated surface

The tool drives the muse.ai web page in a headless Chromium. That surface is:

- **Not a public API.** No contract for it is published to this project.
- **Unstable.** The page may change without notice, and a version that worked yesterday may fail today.
- **Subject to access controls.** Meta may limit, restrict or revoke access for any account.
- **Without a service level.** There is no support recourse when it fails.

## Account responsibility

Anyone using `musectl` must:

1. **Own the Muse account** it signs in to.
2. **Comply with Meta's terms** that apply to that account and to muse.ai, including any terms on automated access.
3. **Bear the cost.** Every generation uses the account's quota or tokens, as it would in the web page.
4. **Use only their own credentials**, and not use the tool to get around per-account limits.

## Session data

The saved session in `~/.musectl` (or `MUSECTL_HOME`) holds live cookies. Anyone who reads it can act as the account. Keep it private, and never attach it to an issue.

## No warranty

The software is provided as is, without warranty. The maintainer and contributors are not liable for lost quota, charges, account restrictions or lost data.

## Third-party code

Parts are adapted from another project; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
