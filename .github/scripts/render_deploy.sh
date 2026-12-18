#!/usr/bin/env bash
# Deploy one commit of this repository to Render and wait until /health reports it (P7-04, P7-07).
# Usage: render_deploy.sh <full commit SHA>. Needs HOOK (the deploy hook URL, a secret) and
# HEALTH_URL. Render builds that commit from the public repository; if the new version fails its
# health check, Render keeps the old one running and this script times out.
set -euo pipefail

commit="${1:?usage: render_deploy.sh <full commit SHA>}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::not a full commit SHA: $commit"; exit 1; }
[ -n "${HOOK:-}" ] || { echo "::error::RENDER_DEPLOY_HOOK is not set in the prod_env environment"; exit 1; }

code=$(curl -sS -o response.json -w '%{http_code}' -X POST "$HOOK&ref=$commit")
echo "Render answered HTTP $code: $(cat response.json)"
# 200: deploy started; 202: another deploy is running, this one waits behind it.
[ "$code" = 200 ] || [ "$code" = 202 ] || exit 1

for i in $(seq 1 "${CHECKS:-100}"); do
  running=$(curl -sS --max-time 60 "$HEALTH_URL" | jq -r '.commit // empty' 2>/dev/null || true)
  if [ "$running" = "$commit" ]; then
    echo "Render is serving $commit" | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
    exit 0
  fi
  echo "check $i: running ${running:-nothing yet}, waiting for $commit"
  sleep "${INTERVAL:-15}"
done
echo "::error::$commit was not live after the wait; Render keeps the old version when a deploy fails"
exit 1
