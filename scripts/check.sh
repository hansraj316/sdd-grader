#!/usr/bin/env bash
# The one definition of "passing" for this repo. CI, the Stop hook and the
# improvement loop's gate all run this file, so they cannot drift apart.
set -euo pipefail
cd "$(dirname "$0")/.."

uv run pytest -q
uv run python scripts/benchmark.py
