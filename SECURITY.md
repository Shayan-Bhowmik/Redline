# Security policy

Redline reviews other people's code for security problems, so a weakness in Redline itself matters. Thank you for reporting it privately.

## How to report a vulnerability

**Do not open a public issue, pull request or discussion for a security problem.**

1. Open this repository's **Security** tab.
2. Click **Report a vulnerability**.
3. Fill in the form. Only the maintainer can see it.

Please include:

- **What is affected:** the component (webhook endpoint, job queue, dashboard API, sign-in, a rule or analyzer, CI workflow, Docker image) and the file and line if you know them.
- **The commit or release** you tested (`git rev-parse --short HEAD`, or a tag such as `v1.0.0`).
- **Steps to reproduce:** numbered, from a clean checkout or a named page, with the exact requests or input files.
- **What happens and why it matters:** the impact, for example reading another tenant's data, forging a webhook, or making Redline run analyzed code.
- **A proof of concept** if you have one, kept to the minimum needed to show the problem.
- **Your suggested fix**, if you have one.

Use fake values only. Never include a real secret, token or private key, yours or anyone else's.

## What to expect

This is a one-person student project, so responses are best effort:

- an acknowledgement, usually within 7 days;
- an assessment of whether it is a vulnerability and how severe it is;
- a fix in a private fork through a GitHub security advisory, then a public advisory once the fix is released, crediting you unless you prefer not to be named.

Please give a reasonable time to fix the problem before you share details publicly.

## Supported versions

Only the latest release and the `main` branch get security fixes.

## Scope

**In scope:** the code in this repository, its CI and release workflows, the published container image, and the hosted Redline service (API and dashboard).

**Out of scope:**

- A rule that misses a problem or flags safe code. That is a rule bug: open a normal issue as described in the [README's Contributing section](README.md#contributing).
- Copies of Redline that other people host themselves.
- Problems in GitHub, Render, Supabase or Vercel themselves; report those to the provider.
- Denial of service by flooding the free-tier hosting, social engineering, and physical attacks.

## Testing rules

- Test against your own copy (see [Run your own copy](README.md#can-i-install-redline-on-my-repositories)), not the hosted service.
- Never access, change or delete data that is not yours, and stop as soon as you have shown the problem.
- Do not run load tests or automated scanners against the hosted service.

Research done in good faith within these rules is welcome, and will not be treated as an attack.
