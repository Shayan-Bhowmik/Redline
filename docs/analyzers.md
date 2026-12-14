# Writing an analyzer

Analyzers are plugins: each one receives a changed file and returns findings. The interface lives in `apps/backend/src/redline/analysis.py`; the rule catalog in `apps/backend/src/redline/rules.py` mirrors [ADR-003](adr/ADR-003-rule-catalog.md).

## The contract

```python
class Analyzer(Protocol):
    name: str                # unique, for logs
    rules: frozenset[str]    # every rule ID it may report
    def analyze(self, file: SourceFile) -> list[Finding]: ...
```

Input, `SourceFile`:

| Field | Meaning |
|---|---|
| `path` | Repository path, for example `infra/main.tf`. |
| `patch` | GitHub's unified diff for the file, or `None` for binary and oversized files. |
| `content` | The whole file after the change, when it was fetched; otherwise `None`. Analyzers that need to parse the full file (YAML, HCL, Python) return no findings when it is `None`. |

Output, `Finding`: `path`, `line` (in the new version of the file), `rule_id`, `severity`, `message`, `suggestion`. Build it with `Finding.of(rule_id, path, line, message, suggestion)`, which takes the severity from the catalog, so an analyzer cannot disagree with ADR-003.

## Rules for analyzers

1. **Never execute the code you inspect.** Parse it (`ast`, `yaml.safe_load`, the HCL parser) or match text. File content is untrusted input.
2. **Never put a full secret in a message or suggestion.** Show a redacted form, for example the first 4 characters.
3. **Raising is safe but not silent.** If `analyze` raises, the registry logs the analyzer name, file path and exception type (never the message, which may quote file content) and continues with the other analyzers. Still, handle expected problems such as invalid syntax yourself and return no findings.
4. **Declare every rule you report.** A finding with a rule ID missing from `rules` is dropped and logged.
5. **One file type per analyzer.** All of an analyzer's rules must share the file type given in the catalog (`any`, `workflow`, `terraform`, `dockerfile`, `python`).
6. **Report everything; the registry filters.** Do not read repository settings. The registry runs an analyzer only for matching file types with at least one of its rules switched on, and drops findings for rules that are off or below the minimum severity. Filtering to changed lines and deduplication happen later: `changed_line_findings` keeps findings on added or changed lines only (never context, deleted or untouched lines), collapses the same rule on one line and any secret rules on one line to the most severe, and sorts by severity.

## Registering

```python
registry = Registry()
registry.register(SecretsAnalyzer())
findings = registry.run(SourceFile(path, patch, content), settings)
```

`register` refuses an analyzer whose rules are unknown, span several file types, or overlap an analyzer already registered, so mistakes fail at startup rather than during a review.

## Adding a new rule

1. Add a row to ADR-003 (ID, severity, file type, detection, rationale).
2. Add the same entry to `RULES` in `rules.py`. `test_catalog_matches_adr_003` fails until both agree.
3. Implement it in the analyzer for that file type, with a good and a bad fixture (PRD section 7).

## Repository settings

`RuleSettings` holds per-rule overrides (on or off) and a minimum severity. A rule is on when its override says so, or, without an override, when it is on by default (every rule except TF006). P2-10 builds these settings from the repository's configuration file.

## Built-in: secrets (SEC001-SEC004)

`redline/analyzers/secrets.py` scans **added lines only** (from the patch), in any text file.

| Rule | Matches |
|---|---|
| SEC001 | `AKIA` or `ASIA` followed by exactly 16 uppercase letters or digits |
| SEC002 | `-----BEGIN ... PRIVATE KEY-----` headers (RSA, EC, OPENSSH, ENCRYPTED, PGP ... BLOCK), including inside JSON strings |
| SEC003 | `ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_` followed by 30+ token characters (covers the longer stateless `ghs_` format), and `github_pat_` |
| SEC004 | A name containing password, passwd, pwd, secret, token, api key, access key, private key or credential, assigned (`=`, `:`, `:=`, `=>`) a value of 16+ characters with at least 3.5 bits of entropy per character |

Not reported (allow-list):

- A line containing `redline:allow-secret`, for example `FAKE = "..."  # redline:allow-secret` in tests.
- Placeholder values containing `example`, `placeholder`, `changeme`, `dummy`, `redacted`, `xxxx`, `your_`, `your-`, `***`, `<`, `${`, `{{` or `$(`, or made of two or fewer distinct characters. This covers AWS's documented example key.
- For SEC004: values with spaces (prose), URLs and paths, and unquoted values that are code: calls, indexes, `$VAR` or `%VAR%`, and references such as `var.db_password` or `secrets.TOKEN`.

Messages show only the first 4 characters and the length of a value, for example `ghp_… (40 characters)`. A path-based allow-list (for example `tests/fixtures/**`) comes with repository settings in P2-10.

Fixtures in `tests/test_secrets.py` assemble realistic keys and tokens at runtime from a seeded generator, so no complete fake secret is stored in the repository: GitHub push protection could otherwise block the push.

## Full file contents

Analyzers that parse a whole file (workflows, Terraform, Dockerfiles, Python) get `SourceFile.content`, fetched by `fetch_contents` in `redline/pr_files.py` from `GET /repos/{owner}/{repo}/contents/{path}?ref=<head sha>` (needs only the app's existing Contents: read permission). It fetches only those file types, skips removed files, and leaves `content` as `None` for anything binary (NUL bytes or invalid UTF-8), larger than 512 KB, or not a regular file. GitHub inlines base64 content only up to 1 MB, so the cap is below that limit.

## Built-in: GitHub Actions workflows (GHA001-GHA007)

`redline/analyzers/workflows.py` parses `.github/workflows/*.yml|yaml` with `yaml.compose` (a node tree with line numbers; no Python objects are built from the file). It needs the full file; without it, or for invalid YAML, it reports nothing.

| Rule | Reported on | Detects |
|---|---|---|
| GHA001 | the `uses:` line | Step or reusable-workflow reference not pinned to a 40-character SHA; `actions/*`, `github/*`, local `./` actions and `docker://` images are exempt |
| GHA002 | the `permissions` line | `write-all` at workflow or job level; `contents`, `actions`, `packages` or `id-token: write` at workflow level |
| GHA003 | the line that checks out the head | `pull_request_target` plus `actions/checkout` with a head `ref` or `repository`, or a script using `gh pr checkout` or `refs/pull/` |
| GHA004 | the script line with the expression | `${{ }}` with attacker-controlled context (issue, pull request, discussion title or body, comment and review bodies, commit messages and authors, head ref and label, `github.head_ref`, `workflow_run.head_branch`) inside `run:` or `actions/github-script` `script:` |
| GHA005 | the first key of the block | Cloud keys from secrets: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AZURE_CREDENTIALS`, `ARM_CLIENT_SECRET`, `GOOGLE_CREDENTIALS` in `env`, or the `aws-access-key-id`, `aws-secret-access-key`, `credentials_json`, `creds` inputs |
| GHA006 | the job's key line | Job without `timeout-minutes` (jobs that call a reusable workflow are skipped: GitHub does not allow the key there) |
| GHA007 | the first top-level key | No top-level `permissions`, unless every job sets its own |

Since findings are kept only on changed lines (P2-04), whole-file rules (GHA006, GHA007) appear when the reported line is part of the change, for example in a new workflow.

Sources (read 2026-12-14): GitHub's "Secure use reference" (pin to a full-length SHA; pass untrusted input through an intermediate environment variable), GitHub Security Lab's "Untrusted input" list, the workflow syntax reference (`timeout-minutes` default 360) and "Reusing workflow configurations" (keywords allowed on a job that calls a reusable workflow).
