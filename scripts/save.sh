#!/usr/bin/env bash
# Commit what a workflow changed and push it. Another workflow may push at the same moment,
# so take in its changes and try again a few times.
set -euo pipefail

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

git add -A links.csv data
if git diff --cached --quiet; then
  echo "Nothing changed."
  exit 0
fi
git commit --quiet -m "$1"

for attempt in 1 2 3 4 5; do
  if git pull --quiet --rebase && git push --quiet; then
    echo "Saved."
    exit 0
  fi
  git rebase --abort 2>/dev/null || true
  sleep $((attempt * 3))
done
echo "Could not save the changes." >&2
exit 1
