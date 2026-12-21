#!/usr/bin/env bash
# Stop hook: Claude may not call the work finished while this repo's checks fail.
#
# Exit codes Claude Code acts on:
#   0  checks passed (or nothing to check): Claude may stop.
#   2  checks failed: stderr goes back to Claude and it tries again.
# Any other code is read as "the hook is broken" and Claude finishes anyway,
# so this script only ever exits 0 or 2.
set -u

root="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
cd "$root" || exit 0

# Hooks run outside the sandbox, so by default the checks only run in cloud
# sessions. Set STOP_CHECK=1 to run them on your own machine too.
if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ] && [ "${STOP_CHECK:-}" != "1" ]; then
  exit 0
fi

# Nothing differs from the default branch: nothing to check.
base="$(git symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null || echo origin/main)"
if git rev-parse -q --verify "$base" >/dev/null 2>&1 \
  && [ -z "$(git status --porcelain 2>/dev/null)" ] \
  && git diff --quiet "$base" HEAD 2>/dev/null; then
  exit 0
fi

if [ -f scripts/check.sh ]; then
  check="scripts/check.sh"
elif [ -f checks.sh ]; then
  check="checks.sh"
else
  exit 0
fi

# Three tries, then let Claude stop and say so. Without a limit, a check Claude
# cannot fix would keep the session running forever.
max_tries=3
key="$(printf '%s' "$root" | cksum | cut -d' ' -f1)"
tries_file="${TMPDIR:-/tmp}/claude-stop-check.$key.tries"
log_file="${TMPDIR:-/tmp}/claude-stop-check.$key.log"
# A count left behind by an earlier session should not eat this session's tries.
if [ -f "$tries_file" ] && [ -n "$(find "$tries_file" -mmin +60 2>/dev/null)" ]; then
  rm -f "$tries_file"
fi

if bash "$check" >"$log_file" 2>&1; then
  rm -f "$tries_file"
  exit 0
fi

tries=$(( $(cat "$tries_file" 2>/dev/null || echo 0) + 1 ))
echo "$tries" >"$tries_file"

{
  echo "$check failed (try $tries of $max_tries). Last lines of output:"
  tail -n 60 "$log_file"
} >&2

if [ "$tries" -ge "$max_tries" ]; then
  rm -f "$tries_file"
  echo "Still failing after $max_tries tries. Stop here and report the failure plainly; do not claim the work is done." >&2
  exit 0
fi

echo "Fix the failure above, then finish." >&2
exit 2
