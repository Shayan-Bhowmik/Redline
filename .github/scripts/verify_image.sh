#!/usr/bin/env bash
# Image signature gate (P7-10): ghcr.io/<owner>/redline-api:<commit> must carry a keyless cosign
# signature made by this repository's ci.yml on main, in the run for that same commit. Render
# builds the commit from Git (P7-04), so this proves CI built, scanned and signed that commit
# before it may be deployed. Needs cosign on PATH, GITHUB_REPOSITORY and GITHUB_REPOSITORY_OWNER.
set -euo pipefail

commit=${1:-}
[[ "$commit" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::expected a full 40-character commit SHA"; exit 1; }
image="ghcr.io/${GITHUB_REPOSITORY_OWNER,,}/redline-api:$commit"

if ! cosign verify "$image" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity "https://github.com/$GITHUB_REPOSITORY/.github/workflows/ci.yml@refs/heads/main" \
  --certificate-github-workflow-sha "$commit" >/dev/null; then
  echo "::error::$image has no valid signature from ci.yml on main: not deploying"
  exit 1
fi
echo "Signature verified: \`$image\` was signed by ci.yml on main for this commit" | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
