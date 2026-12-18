# Sandbox

Sample Terraform, IAM, GitHub Actions workflow and Dockerfile changes used to demo Redline's rules on pull requests. They are added with the analyzers (Phase 2) and the dogfooding work (P7-08).

Files here are deliberately insecure examples. Never deploy them, and any keys in them must be fake, well-known example values. Workflows here sit outside the root `.github/workflows`, so GitHub never runs them.

## Demo pull requests (P7-08)

Each folder in `demos/` is one pull request for the `redline-sandbox` repository: copy the folder's contents to the sandbox repository's root, on a new branch. Never merge them.

| Folder | Change | Rules it should trigger |
|---|---|---|
| `demos/terraform-network` | Bastion security group, public reports bucket, database | TF001 (SSH open to the world), TF003 (public-read bucket), TF004 / SEC004 (literal database password), TF005 (provider without version) |
| `demos/iam-policy` | Role for a deploy pipeline | TF002 (`Action` and `Resource` `*`) |
| `demos/workflow` | `.github/workflows/pr-preview.yml` | GHA001 (unpinned actions), GHA002 (`write-all`), GHA003 (`pull_request_target` checking out the head), GHA004 (pull request title in a script), GHA005 (AWS keys from secrets), GHA006 (no timeout) |
| `demos/dockerfile` | `app/Dockerfile` for a worker | DKR001 (runs as root), DKR002 (`:latest`), DKR003 (`curl` piped to `sh`), DKR004 / SEC004 (token in `ENV`) |

The workflow demo only uses `pull_request_target`, which runs the workflow from the base branch, so the pull request's own copy never runs. Checked locally with Redline's analyzers (2026-12-19): every listed rule fires at the path the file has in the sandbox repository. The secrets are fake; gitleaks skips `sandbox/` (`.gitleaks.toml`) and Redline's own review of this repository skips it too (`.redline.yml`).
