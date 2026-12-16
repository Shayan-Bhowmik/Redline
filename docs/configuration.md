# Repository configuration

Each repository can hold a `.redline.yml` file in its root. Redline reads it from the pull request's **base** commit (the branch the pull request merges into), so a pull request cannot switch off the rules that would flag it; a change to the file takes effect once it is merged. Without a file, the defaults apply.

```yaml
# .redline.yml: every key is optional
preset: balanced          # relaxed | balanced | strict
min_severity: low         # critical | high | medium | low | info; overrides the preset
rules:                    # switch single rules on or off (rule IDs from ADR-003)
  GHA006: false
ignore:                   # paths Redline skips, gitignore-like
  - generated/
  - "**/*.lock"
required_tags: [Owner, Environment]   # turns on TF006 (info level)
```

## Presets (FR-23)

| Preset | Shows | Use |
|---|---|---|
| relaxed | medium and above | A noisy repository: only problems that matter now |
| balanced (default) | low and above | Every rule that is on by default |
| strict | everything, including info | Also TF006 missing tags, when `required_tags` is set |

`min_severity` overrides the preset's level. `rules` switches a single rule on or off on top of that; a rule still needs its severity to pass the minimum. TF006 is off unless `required_tags` lists tags, and it is info level, so it shows only with `preset: strict` or `min_severity: info`.

## Ignored paths

`*` and `?` match inside one folder, `**` matches across folders, a trailing `/` means everything below. A pattern with a slash at the start or in the middle is anchored to the repository root; otherwise it matches at any depth (`generated/` skips `infra/generated/...` too; `/generated/` only the root folder). Skipped files are listed in the review summary.

## Invalid files (FR-22)

If the file is not valid YAML, is larger than 64 KB, or holds an unknown setting, preset, severity or rule ID, or a value of the wrong type, Redline ignores the **whole file** and reviews with the defaults (a half-applied file would be surprising). The review summary says so and lists the problems; messages name keys and positions but never quote the file's values. Every summary ends with a collapsed **Settings used** section: where the settings came from, the preset and minimum severity, and any rule changes, ignored paths and required tags.

## Guardrails (FR-12, FR-17)

These are built in, not settings; every skipped file is listed with its reason in the summary's **Skipped files** section.

- **Lockfiles** (`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `poetry.lock`, `uv.lock`, `Cargo.lock`, `go.sum`, `.terraform.lock.hcl` and similar), **generated files** (`node_modules/`, `vendor/`, `__generated__/`, `*.min.js`, `*.min.css`, `*.map`, protobuf output, `*.generated.*`) and **binary files** (images, archives, executables, fonts, media) are skipped. `dist/` and `build/` are still reviewed because they can hold real configuration.
- A file with more than **2,000** changed lines is skipped as too large, and so is a file GitHub sends no diff for.
- At most **10,000** changed lines are analyzed per review, in GitHub's file order; later files are skipped with "review size limit reached".
- At most **50** findings are shown per review, most severe first; the summary counts the rest and still lists every rule triggered.
- At most **30** reviews per repository per day (24 hours); later pushes that day are not reviewed (logged by the webhook).

## Stored review history (FR-33)

Each posted review is saved with all its findings (messages are redacted by the analyzers, FR-19) and added to the installation's daily usage counters. A review of the same commit is saved only once, so a retried job never counts twice.

At startup, reviews older than `REVIEW_RETENTION_DAYS` (server setting, default **90** days, at least 1) are deleted together with their findings, to stay inside the free database's 500 MB. Daily usage counters are kept: one small row per installation per day.

## Review history and reruns (P4-05)

- `GET /repos/{id}/reviews?limit=20&cursor=…&pr=…&status=posted|pending|failed`: newest first, `limit` 1 to 100. The cursor is the last row's time and ID, so reviews stored while someone pages never repeat or skip a row. `next_cursor` is null on the last page.
- `GET /reviews/{id}`: the review and its findings.
- `POST /reviews/{id}/rerun` (repository admins, repository switched on, counts toward the daily cap of 20 per repository): reviews the same commit again. The new record (the next `run` number, `pending`) and its job are created in one transaction, and it answers 202 with that record. The worker posts the review and marks the record `posted`, or `failed` if it cannot (all retries used, or the repository was switched off meanwhile). A rerun skips the one-review-per-commit check on purpose.

- `GET /reviews?limit=20&cursor=…&repo_id=…&status=…&severity=…` (P5-06): the same list over every repository the signed-in user can see, with the same cursor. Filters combine; `severity` keeps reviews with at least one stored finding of exactly that severity (`critical`, `high`, `medium`, `low`, `info`).

- `GET /reviews/{id}` (P5-07 adds `summary`): the Markdown summary posted to GitHub, stored with the review since P5-07; `null` for older reviews and for pending or failed ones.
- `GET /reviews/{id}/context` (P5-07): for each finding with a line, `start_line` and up to 7 lines around it, read from GitHub with the installation token at the reviewed commit on every request and never stored. Lines pass through `mask_secrets` (analyzers/secrets.py): values the secrets rules would flag, other long high-entropy values with letters and digits (commit SHAs and digests too) and whole base64 lines are shown as `abcd… (N characters)`. Findings whose file is gone (404) or too large have no entry. A GitHub failure answers 424, not 502-504, which the dashboard would retry as a cold start.

All of them answer 404 for repositories the signed-in user cannot see. `GET /reviews` gives an empty page instead when `repo_id` is someone else's, as for a repository with no reviews.

## Usage analytics (P4-06)

`GET /usage?range=7d|30d` (default `7d`): posted reviews and their findings per UTC day, by severity and by rule, with every day in the range listed (zeros included) and totals. The range ends today and is inclusive. Only the signed-in user's repositories count; pending and failed reviews do not. It is counted from stored reviews and findings, which are kept for 90 days by default, longer than the largest range.

## Dashboard settings (P4-04)

Settings saved in the dashboard (`PUT /repos/{id}/settings`) use the same keys and validation as the file (`redline.config.validate`); invalid settings are refused with every problem listed (422), and the body is limited to 64 KB. Only GitHub admins of the repository can change them; anyone who can see the repository can read them.

- **Merging:** the dashboard settings are the base, and every key set in `.redline.yml` wins over the dashboard's (owner decision 2026-12-14), so configuration in the repository stays reviewable in pull requests. The summary's **Settings used** says which applied: built-in defaults, dashboard settings, the file, or the file over dashboard settings.
- **On/off (FR-20):** a repository switched off in the dashboard is not reviewed; the worker logs `review skipped: turned off in the dashboard`. Repositories are on by default.
- **Takes effect** at the next review (the next push), with no restart.
- **Rule list:** `GET /rules` (signed in) returns the rule catalog in ADR-003 order: ID, short title, severity, file type and whether the rule is on by default. The dashboard's settings form is built from it, so it always matches the analyzers.
