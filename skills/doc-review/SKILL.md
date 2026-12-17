---
name: doc-review
description: Use before a release or when documentation may have drifted from the code.
---

# doc-review

1. `uv run pytest tests/docs tests/test_release_versions.py -q`.
2. **Code against pages:** `git diff <last tag>...HEAD -- src`; for each user-visible change,
   find the page that states the behaviour (`docs/INDEX.md` lists them), `README.md`,
   `llms.txt`, `docs/llms.txt` and `website/`.
3. **Claims:** every statement about muse.ai rests on a test, a live record or `docs/okf/`.
   Otherwise it says unknown.
4. **Release files:** `CHANGELOG.md` section and links, `KNOWN_ISSUES.md`, the live record.
5. **Public-tree rule:** formal prose, no local paths, account details, plans or working notes.

Report each mismatch with both locations, then fix those in scope.
