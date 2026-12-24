# Security policy

## Supported versions

Security fixes are made in the latest release on
[PyPI](https://pypi.org/project/musectl/). Earlier releases receive none.

## Reporting a vulnerability

Report a security defect privately through
[GitHub's advisory form](https://github.com/ffroliva/musectl/security/advisories/new), not in a
public issue.

## What never to attach

Never attach `session.json`, cookies, HAR captures, screenshots of a signed-in page or anything
from the musectl home (`~/.musectl` or `MUSECTL_HOME`).
Before posting a command or its output, remove conversation and media links, account
emails and balances, private prompt text, local paths (they carry the OS user name), Muse's
reply text, and conversation titles and IDs.

The saved session gives access to the account. What to do after exposing it, and the threat
model, are in [docs/SECURITY.md](docs/SECURITY.md).
