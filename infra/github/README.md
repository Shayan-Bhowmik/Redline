# GitHub repository settings (P7-12)

`main.tf` manages, with Terraform's GitHub provider (`integrations/github` 6.13.0):
- the **`main` ruleset**: no deletion, no force push, pull request required (0 approvals, a solo owner), and the nine required checks from `ci.yml` and `security.yml`, which must come from GitHub Actions;
- the **`prod_env` environment**: the owner as required reviewer, deploys from `main` only.

Not managed: `prod_env` secrets and variables (their values would be stored in the state) and Vercel's own `production` environment.

## Where the state lives

Local only: `infra/github/terraform.tfstate` on the owner's machine, git-ignored with `.terraform/` and plan files. It holds IDs and settings, no token. If it is lost, nothing on GitHub changes: run `terraform plan` again and the `import` blocks in `main.tf` adopt the live settings. Commit `.terraform.lock.hcl` (provider checksums) after the first `init`.

## Token

A fine-grained personal access token, only for this repository, short expiry (7 days):
- Repository permissions: **Administration: Read and write** (rulesets), **Environments: Read and write**, Metadata: Read (automatic).

Set it for one PowerShell window only; never write it to a file (works in Windows PowerShell 5.1, where `Read-Host -MaskInput` does not exist):
```powershell
$s = Read-Host -AsSecureString "GitHub token"; $env:GITHUB_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)); Remove-Variable s
```
Check without printing it: `$env:GITHUB_TOKEN.StartsWith("github_pat_")` should be `True`.

## Run it

```powershell
cd E:\redline\infra\github
terraform init
terraform plan
```
Expected the first time: `3 to import, 0 to add, 0 to change, 0 to destroy`. If it shows changes, stop: the file and GitHub differ, and the file must be fixed first.

```powershell
terraform apply
terraform plan
```
Expected: the apply imports 3 resources, and the second plan says `No changes. Your infrastructure matches the configuration.`

## Changing protection

Edit `main.tf` on a branch and open a pull request (the ruleset itself requires one, and Redline reviews `.tf` files). After merge, run `terraform plan` and `terraform apply` from `main`. Changes made by hand on GitHub show up as drift in the next `plan`. Renaming a CI job needs the same pull request to change `required_checks`, or merges stay blocked.
