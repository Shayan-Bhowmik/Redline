# ADR-003: Version 1 rule catalog and severity model

- **Status:** Accepted
- **Date:** 2026-12-14

## Context

PRD section 7 proposed 24 rules. Redline's value depends on precision: the PRD targets 90 percent or better overall, and every false alarm on a pull request costs trust. Before the analyzers are built (P2-05 to P2-09), each rule needs a fixed ID, severity, file type and a reason to exist. The owner reviewed the proposal on 2026-12-14. Provider facts that changed the proposal were checked in official docs that day (sources below).

## Decision

### Severity model

| Severity | Meaning | Typical response |
|---|---|---|
| critical | A credential in a known exact format, or a change that is exploitable as soon as it merges. | Do not merge. Rotate the credential if one leaked. |
| high | Likely exploitable, or a large privilege or exposure, or a secret inferred from a name. | Fix before merging. |
| medium | Weakens a defense; exploitable only together with another mistake. | Fix soon. |
| low | Hygiene with an indirect security or cost effect. | Fix when convenient. |
| info | A convention, no direct security effect. | Optional. |

Each rule has one fixed severity, so "minimum severity" in the repo settings (P2-10) behaves predictably. Deduplication (P2-04) keeps one finding per issue: the same rule twice on one line is one issue, and the secret rules (SEC001 to SEC004, TF004, DKR004) on one line are one issue, so for example SEC001 and TF004 on one hardcoded AWS key report only SEC001, the higher severity (a tie keeps the rule listed first below). Different non-secret rules on one line are separate problems and are all reported (clarified 2026-12-14 with the owner).

Secrets follow one principle: a value matching an exact documented format is **critical**. A value guessed from a variable or argument name is **high**, because it may be a placeholder.

### File types

| File type | Matched paths |
|---|---|
| any | every changed text file that has a patch |
| workflow | `.github/workflows/*.yml` and `*.yaml` |
| Terraform | `*.tf` |
| Dockerfile | `Dockerfile`, `Dockerfile.*`, `*.Dockerfile` |
| Python | `*.py` |

### Final rule table (25 rules)

| Rule | Severity | File type | Detects | Rationale |
|---|---|---|---|---|
| SEC001 | critical | any | AWS access key IDs (`AKIA` long-term, `ASIA` temporary) | Exact documented format; a leaked key gives direct cloud access. |
| SEC002 | critical | any | Private key blocks (`-----BEGIN ... PRIVATE KEY-----`), including those inside cloud service-account JSON files | Exact format; a private key is a full credential on its own. |
| SEC003 | critical | any | GitHub tokens: `ghp_`, `github_pat_`, `gho_`, `ghu_`, `ghs_`, `ghr_` | Exact documented prefixes; tokens act as a user or app. |
| SEC004 | high | any | High-entropy value assigned to a secret-like name (`password`, `secret`, `token`, `api_key`, ...) | Name and entropy together suggest a real secret, but it can be a placeholder, so it stays below critical. |
| GHA001 | medium | workflow | Third-party action not pinned to a full commit SHA (`actions/*` and `github/*` exempt) | A moved tag can run new code with the job's secrets; exploiting it needs a compromised upstream. |
| GHA002 | high | workflow | `permissions: write-all`, or write access to `contents`, `actions`, `packages` or `id-token` at workflow level | Every job gets broad write access, so any injected step can push code or publish. |
| GHA003 | critical | workflow | `pull_request_target` together with a checkout of the pull request's head | Runs untrusted fork code with secrets and a write token: exploitable by any outside contributor. |
| GHA004 | high | workflow | Untrusted event data (`github.event.*.title`, `body`, `head_ref`, comment text, ...) expanded inside a `run:` script | Script injection: an attacker controls text that becomes shell code. |
| GHA005 | medium | workflow | Long-lived cloud keys (for example `AWS_ACCESS_KEY_ID` secrets) used where the cloud's OIDC login works | Static keys leak and never expire; OIDC removes them. Needs another mistake to be exploited. |
| GHA006 | low | workflow | Job without `timeout-minutes` | A hung job runs for the 6-hour default and burns minutes. |
| GHA007 | low | workflow | Workflow with no `permissions` block at all | The token falls back to the repository or organization default, which is read-only for new organizations but read-write in many older repositories. |
| TF001 | critical | Terraform | Security group ingress from `0.0.0.0/0` or `::/0` on SSH, RDP or database ports | Directly exposes remote access or data stores to the whole internet. |
| TF002 | high | Terraform | IAM policy statement with `Action` `*` or `Resource` `*` | Grants far more than needed; one compromised identity reaches everything. |
| TF003 | high | Terraform | Publicly accessible storage (S3 public ACL, S3 public access block turned off, RDS `publicly_accessible = true`) or unencrypted RDS or EBS storage | Public data stores are a leading cause of breaches. S3 encryption is not checked: S3 encrypts every new upload by default. |
| TF004 | high | Terraform | Literal value in a sensitive argument (`password`, `secret_key`, ...) or a sensitive variable's default | Secrets in Terraform end up in git and state, but name-based detection can hit placeholders. |
| TF005 | low | Terraform | Provider or module without a version constraint | An upstream release can change infrastructure unexpectedly. |
| TF006 | info | Terraform | Resource missing a tag that the repository configuration requires. **Off unless the config lists required tags.** | Tags are an organization convention; there is no universal required set. |
| DKR001 | medium | Dockerfile | Final stage has no `USER`, or sets `USER root` | Root in the container makes an escape or a write to mounted volumes more damaging. |
| DKR002 | low | Dockerfile | Base image with `:latest` or no tag | Builds are not reproducible and can pull a changed image silently. |
| DKR003 | medium | Dockerfile | `ADD` from a URL, or `curl` or `wget` piped into a shell | Runs unverified remote content at build time. |
| DKR004 | high | Dockerfile | Secret-like name with a literal value in `ENV` or `ARG` | Values are stored in image layers and history, visible to anyone who pulls the image. |
| PY001 | high | Python | `eval` or `exec` called with anything other than a constant | Arbitrary code execution if the input is ever attacker-controlled. |
| PY002 | high | Python | `subprocess` call with `shell=True` | Shell injection when the command includes outside input. |
| PY003 | high | Python | `yaml.load` without a safe loader, `pickle.load` or `pickle.loads` | Deserializing untrusted data runs code. |
| PY004 | medium | Python | `verify=False` in requests or httpx calls, or an unverified SSL context | Allows man-in-the-middle attacks; needs network position to exploit. |

Counts: 5 critical, 10 high, 5 medium, 4 low, 1 info (enabled by configuration only).

### Changes from the PRD proposal

1. **GHA002 split.** GHA002 now covers only broad write access (high). New **GHA007** covers a missing `permissions` block (low), because GitHub defaults new organizations to a read-only token, so a missing block is often harmless.
2. **TF003 narrowed.** No check for missing S3 encryption, because AWS encrypts all new S3 uploads by default since 5 January 2023. The rule keeps public access and unencrypted RDS or EBS.
3. **TF004 lowered** from critical to high, to match the secrets principle above (name-based, not an exact format).
4. **TF006 off by default.** It runs only when the repository configuration (P2-10) lists required tags.
5. **SEC001 scoped** to AWS key IDs. Cloud service-account JSON keys are caught by SEC002 through their private key block.

No other rules were added: scope stays at what the analyzer tickets estimate.

## Consequences

- P2-06 implements GHA001 to GHA007 (one more rule than the ticket lists). The rule is a single check for a missing top-level `permissions` key.
- P2-07 does not check S3 encryption; P2-10's schema needs a `required_tags` list for TF006.
- Every rule needs a good and a bad fixture before it ships (PRD section 7). P2-11 measures precision per rule. A rule that cannot reach the precision target is lowered in severity or disabled by default, and this ADR is updated.
- Strictness presets (FR-23) map to these severities in P2-10.

## Sources (read 2026-12-14)

- AWS S3 default encryption FAQ: "Starting January 5, 2023, all new object uploads to Amazon S3 are automatically encrypted". https://docs.aws.amazon.com/AmazonS3/latest/userguide/default-encryption-faq.html
- AWS IAM identifiers, unique ID prefixes (`AKIA` access key, `ASIA` temporary STS key). https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_identifiers.html
- GitHub, "About authentication to GitHub", token prefixes table (`ghp_`, `github_pat_`, `gho_`, `ghu_`, `ghs_`, `ghr_`; `ghs_` tokens rolling out in a longer stateless format from 27 April 2026). https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github
- GitHub organization Actions settings: a new organization's `GITHUB_TOKEN` has read access only by default. https://docs.github.com/en/organizations/managing-organization-settings/disabling-or-limiting-github-actions-for-your-organization
