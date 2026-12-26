---
name: run-sddgrade
description: Run the installed sddgrade command on real specs and check its scores, exit codes and reports. Use to run or verify the CLI after a change to a lint check, the scoring, a report or the packaging, or to reproduce a bug. Free, with no network and no API key.
---

# Run sddgrade

The unit tests call the engine. This runs the command the way a user does.

## Start and check it

```bash
uv venv --python 3.11 && uv pip install -e ".[dev]"   # first time only
uv run python scripts/smoke.py                         # about 3 seconds
```

Pass is `SMOKE PASS` and exit code 0.

## Look at a change yourself

Work on a copy, because `review` writes its history next to the specs it grades:

```bash
work="$(mktemp -d)" && cp -r tests/fixtures/speckit_bad tests/fixtures/speckit_good "$work"
uv run sddgrade review --rules "$work/speckit_bad"     # should show your new finding
uv run sddgrade review --rules "$work/speckit_good"    # must stay clean
uv run sddgrade review --rules "$work/speckit_bad" --html "$work/report.html"
```

Keep `--rules`. Without it a review can use an AI judge, so scores move between runs.

Say what you ran and paste the score and finding you saw. If the smoke test does not cover
your change, add a check for it to `scripts/smoke.py`.

## Things that go wrong

- **The benchmark edits a tracked file.** `scripts/benchmark.py` rewrites
  `reports/benchmarks/latest.json` every time. Leave that change out of a pull request unless
  the benchmark result is the point of it.
- **A bad spec exits 1 only with `--fail-under`.** Without it, exit 0 means the review ran,
  not that the spec is good.

## Before a pull request

```bash
uv run pytest -q                      # about 15 seconds
uv run python scripts/benchmark.py    # under a second
```

If a step here is out of date, fix this file in the same pull request.
