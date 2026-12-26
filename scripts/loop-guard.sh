#!/usr/bin/env bash
# Reads changed file paths on stdin, one per line. Prints every path that
# belongs to the files the improvement loop is graded by, and exits 1 if there
# is at least one. A loop PR that touches these is held for a person to merge.
#
# .github/workflows/loop-automerge.yml runs the copy of this script on the
# default branch, so a loop PR cannot loosen the list for itself.
set -u

protected='^(\.github/|\.claude/|\.agents/|scripts/check\.sh$|scripts/benchmark\.py$|scripts/loop-guard\.sh$)'

hits="$(grep -E "$protected" || true)"
if [ -n "$hits" ]; then
  printf '%s\n' "$hits"
  exit 1
fi
exit 0
