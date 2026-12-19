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

`RuleSettings` holds per-rule overrides (on or off) and a minimum severity. A rule is on when its override says so, or, without an override, when it is on by default (every rule except TF006). `RepoConfig.rule_settings()` builds them from the repository's `.redline.yml` (see [configuration.md](configuration.md)), and `redline.review.analyze_pull_request` runs every analyzer with them, skips ignored paths and keeps findings on changed lines.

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
| GHA001 | the `uses:` line | Step or reusable-workflow reference not pinned to a 40-character SHA; `actions/*`, `github/*`, local `./` actions and `docker://` images are exempt, and so are `slsa-framework/slsa-github-generator` reusable workflows at a `vX.Y.Z` tag, which SLSA requires (P8-01) |
| GHA002 | the `permissions` line (`write-all`), or the line of the scoped write | `write-all` at workflow or job level; `contents`, `actions`, `packages` or `id-token: write` at workflow level |
| GHA003 | the line that checks out the head | `pull_request_target` plus `actions/checkout` with a head `ref` or `repository`, or a script using `gh pr checkout` or `refs/pull/` |
| GHA004 | the script line with the expression | `${{ }}` with attacker-controlled context (issue, pull request, discussion title or body, comment and review bodies, commit messages and authors, head ref and label, `github.head_ref`, `workflow_run.head_branch`) inside `run:` or `actions/github-script` `script:` |
| GHA005 | the first key of the block | Cloud keys from secrets: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AZURE_CREDENTIALS`, `ARM_CLIENT_SECRET`, `GOOGLE_CREDENTIALS` in `env`, or the `aws-access-key-id`, `aws-secret-access-key`, `credentials_json`, `creds` inputs |
| GHA006 | the job's key line | Job without `timeout-minutes` (jobs that call a reusable workflow are skipped: GitHub does not allow the key there) |
| GHA007 | the first top-level key | No top-level `permissions`, unless every job sets its own |

Since findings are kept only on changed lines (P2-04), whole-file rules (GHA006, GHA007) appear when the reported line is part of the change, for example in a new workflow.

Sources (read 2026-12-14): GitHub's "Secure use reference" (pin to a full-length SHA; pass untrusted input through an intermediate environment variable), GitHub Security Lab's "Untrusted input" list, the workflow syntax reference (`timeout-minutes` default 360) and "Reusing workflow configurations" (keywords allowed on a job that calls a reusable workflow).

## Built-in: Terraform (TF001-TF006)

`redline/analyzers/terraform.py` parses `*.tf` files with python-hcl2 (pure Python, Lark grammar) into a small tree of blocks and attributes with line numbers. Only literal values are judged: anything computed (`var.x`, `local.x`, function calls, `${...}` interpolation, `dynamic` blocks) is unknown and never reported. Invalid HCL, a missing full text, or any parser failure gives no findings; it never fails the review.

| Rule | Reported on | Detects |
|---|---|---|
| TF001 | the CIDR line | Ingress from `0.0.0.0/0` or `::/0` that opens SSH, RDP, a database port (MySQL, PostgreSQL, SQL Server, Oracle, MongoDB, Redis, Elasticsearch, etcd) or all ports (`-1`, or 0-65535). Covers `aws_security_group` ingress blocks, `aws_security_group_rule` (type ingress) and `aws_vpc_security_group_ingress_rule` |
| TF002 | the `actions`/`resources` line, or the policy line with the key | Allow statement with `Action` `*` or `service:*`, or `Resource` `*`, in `aws_iam_policy_document` data blocks and in `policy` of IAM policy resources (`jsonencode(...)` and heredoc JSON). Deny statements are skipped |
| TF003 | the offending attribute, or the resource line when encryption is unset | S3 `acl` public-read or public-read-write; a public access block setting `false`; RDS `publicly_accessible = true`; RDS `storage_encrypted` false or unset (replicas, restores from snapshot and Aurora Serverless v1 inherit or force encryption and are skipped); EBS `encrypted = false` in volumes, instances and launch templates. S3 encryption is not checked (ADR-003) |
| TF004 | the attribute line | Literal string in an argument named like `password`, `secret`, `token`, `secret_key`, `access_key`, `private_key`, `api_key`, or a default of a variable with such a name or `sensitive = true`. Skipped: names ending in `_arn`, `_id`, `_name`, `_version` and similar, ARN values, placeholders (shared with the secrets analyzer). The value is redacted in the message |
| TF005 | the provider line or the module's source/block line | `required_providers` entry without `version`; registry module without `version`; git module without `?ref=`. Local modules are skipped |
| TF006 | the `tags` line, or the resource line | Off unless the repository configuration lists required tags (P2-10). Taggable AWS resources missing a required tag, counting provider `default_tags`. `merge()` of literal maps is read (P8-01); tags with any computed part (`var.tags`, `merge(local.tags, {...})`) are skipped |

`TerraformAnalyzer(required_tags=...)` takes the required tags; the default is empty, so TF006 never fires until P2-10 passes the repository setting.

## Built-in: Dockerfiles (DKR001-DKR004)

`redline/analyzers/dockerfile.py` reads `Dockerfile`, `Dockerfile.*` and `*.Dockerfile` with a small line parser (no dependency): it joins lines ending in the escape character (`\`, or `` ` `` after a `# escape=` directive), drops comment and blank lines inside a continued instruction, and keeps BuildKit heredoc bodies of `RUN` as script. Each finding is reported on the physical line of the problem. It needs the full file; without it, it reports nothing.

| Rule | Reported on | Detects |
|---|---|---|
| DKR001 | the final `FROM`, or the `USER` line | The final stage has no `USER` (also not in a stage it builds on with `FROM <stage>`), or its last `USER` is `root` or `0`. Images named `nonroot` or `rootless` (for example distroless `:nonroot`) are trusted to set a user |
| DKR002 | the `FROM` line | Base image with `:latest` or no tag. Skipped: `scratch`, a digest (`@sha256:`), a build argument (`$BASE`), an earlier stage |
| DKR003 | the `ADD` line, or the line where `curl`/`wget` starts | `ADD` from an `http(s)://` URL without `--checksum`; `curl` or `wget` piped into `sh`, `bash`, `zsh`, `dash` or `ksh` (also through `sudo`), or into `python`, `perl`, `ruby` or `node` reading the script from stdin (bare or `-`, P8-01), `bash <(curl ...)`, `sh -c "$(curl ...)"` |
| DKR004 | the line with the name | `ENV` or `ARG` with a secret-like name (the secrets analyzer's name pattern) and a literal value; both `ENV A=b` and the legacy `ENV A b` forms. Skipped: names ending in `_FILE`, `_PATH`, `_DIR`, `_NAME`, `_ID`, `_LENGTH`, `_ENABLED`; `$VAR` references; booleans, numbers, values under 4 characters and placeholders. The value is redacted |

## Built-in: Python (PY001-PY004)

`redline/analyzers/python.py` reads `*.py` files with `ast.parse` only: the file becomes a syntax tree and is never compiled to code, imported or run (tests prove this with a fixture that would write a file and exit the process, and by checking the analyzer's own source). Calls are matched by qualified name after resolving the file's imports (`import subprocess as sp`, `from yaml import load`). Code that is not valid Python 3, or a missing full text, gives no findings.

| Rule | Reported on | Detects |
|---|---|---|
| PY001 | the call | `eval`, `exec` (or `builtins.eval`/`exec`) whose first argument is not a literal string |
| PY002 | the `shell=` keyword | `subprocess.run`, `call`, `check_call`, `check_output`, `Popen` with a literal true `shell`: `True`, a non-zero number, a non-empty string, list, tuple, set or dict (P8-01); `shell=flag` is unknown and not reported |
| PY003 | the `Loader` argument, or the call | `yaml.load`/`load_all` without `SafeLoader`, `CSafeLoader`, `BaseLoader` or `CBaseLoader`; `yaml.unsafe_load`; `pickle.load`/`loads`/`Unpickler` (P8-01) |
| PY004 | the `verify=` keyword, or the line | `verify=False` on `requests`/`httpx` functions and clients, or on `get`/`post`/... of a session or client; `ssl._create_unverified_context`; `check_hostname = False`; `ssl.CERT_NONE` assigned or passed as `cert_reqs` |

Known limits: a name rebound in the file (a local function called `eval`) still counts as the builtin; `os.system` and `asyncio` subprocesses are outside ADR-003's PY002.
