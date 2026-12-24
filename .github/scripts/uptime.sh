#!/usr/bin/env bash
# Uptime check (P6-09). Each argument is a URL that must answer 2xx. Retries cover the free
# backend's cold start. All up: close the open outage issue, if any. Any down: open one (only
# one at a time) and fail, so the run is red. Needs GH_TOKEN with issues: write, and GH_REPO.
set -uo pipefail

TITLE="Uptime: Redline is down"
down=()
for url in "$@"; do
  # Every 15 s for up to 5 minutes: while a sleeping Render service wakes, it can answer 502 at
  # once instead of holding the request, so a few quick tries are not enough.
  if curl -fsS -o /dev/null --max-time 60 --retry 20 --retry-delay 15 --retry-max-time 300 --retry-all-errors "$url"; then
    echo "up: $url"
  else
    echo "DOWN: $url"
    down+=("$url")
  fi
done

open_issue=$(gh issue list --state open --limit 100 --json number,title \
  --jq ".[] | select(.title == \"$TITLE\") | .number" | head -n 1) \
  || { echo "could not list issues"; exit 2; }
now=$(date -u +"%Y-%m-%d %H:%M UTC")

if [ ${#down[@]} -eq 0 ]; then
  if [ -n "$open_issue" ]; then
    gh issue close "$open_issue" --comment "Recovered: every check passed at $now."
    echo "closed issue #$open_issue"
  fi
  exit 0
fi

if [ -z "$open_issue" ]; then
  body="Failed at $now after retries:"$'\n'"$(printf -- '- %s\n' "${down[@]}")"$'\n'"Run: ${RUN_URL:-unknown}"$'\n\n'"This issue closes itself when a later check passes."
  gh issue create --title "$TITLE" --body "$body"
else
  echo "issue #$open_issue is already open"
fi
exit 1
