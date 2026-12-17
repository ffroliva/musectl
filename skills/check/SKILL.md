---
name: check
description: Use before every commit, to run the musectl quality gates.
---

# check

```bash
uv run ruff check --fix src tests scripts
uv run ruff format src tests scripts
uv run pyright
uv run pytest --cov -n 4
uv run zizmor .
uv run pip-audit --skip-editable
uv run python scripts/ci/check_commit_trailers.py
```

- Run the test suite in the background where the harness supports it.
- Coverage stays at 90 % or above.
- A time-budget warning means the run passed three minutes: stop other work and use `optimize`.
- Never pipe a gate into `tail` or `head` without `set -o pipefail`.
- A generated skill pointer out of date: `uv run python scripts/ci/generate_skill_wrappers.py`.

Report each gate with its result. A skipped gate is reported as skipped.
