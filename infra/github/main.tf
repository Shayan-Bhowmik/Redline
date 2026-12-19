# Redline's GitHub repository settings as code (P7-12): the `main` ruleset (branch protection and
# required checks) and the approval-gated `prod_env` environment. The owner runs Terraform
# locally; state stays on the owner's machine (see README.md). Environment secrets and variables
# are not managed here: their values would land in the state.

terraform {
  required_version = ">= 1.17.0"
  required_providers {
    github = {
      source  = "integrations/github"
      version = "6.13.0"
    }
  }
}

provider "github" {
  owner = "Shayan-Bhowmik" # token from the GITHUB_TOKEN environment variable
}

locals {
  repository     = "Redline"
  github_actions = 15368 # GitHub App ID of GitHub Actions: checks must come from workflows
  # Job names from ci.yml and security.yml. Renaming a job without changing it here blocks merges.
  required_checks = [
    "Backend (ruff, mypy, pytest)",
    "Image (hadolint, build, vulnerability scan, SBOM)",
    "API client (OpenAPI spec, generated types, tsc)",
    "Dashboard (lint, types, tests, static build)",
    "CodeQL (python)",
    "CodeQL (javascript-typescript)",
    "CodeQL (actions)",
    "Secrets (gitleaks)",
    "Dependencies (pip-audit, npm audit)",
  ]
}

resource "github_repository_ruleset" "main" {
  repository  = local.repository
  name        = "main"
  target      = "branch"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["~DEFAULT_BRANCH"]
      exclude = []
    }
  }

  rules {
    deletion         = true
    non_fast_forward = true

    # Every change reaches main through a pull request; a solo owner cannot approve their own.
    pull_request {
      required_approving_review_count = 0
      allowed_merge_methods           = ["merge", "squash", "rebase"]
    }

    required_status_checks {
      dynamic "required_check" {
        for_each = local.required_checks
        content {
          context        = required_check.value
          integration_id = local.github_actions
        }
      }
    }
  }
}

data "github_user" "owner" {
  username = "Shayan-Bhowmik"
}

# Production deploys (P7-04, P7-05, P7-07) wait for the owner's approval, from main only.
resource "github_repository_environment" "prod_env" {
  repository  = local.repository
  environment = "prod_env"

  reviewers {
    users = [data.github_user.owner.id]
  }

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }
}

resource "github_repository_environment_deployment_policy" "prod_env_main" {
  repository     = local.repository
  environment    = github_repository_environment.prod_env.environment
  branch_pattern = "main"
}

# The settings were made by hand first; these adopt them without recreating anything.
import {
  to = github_repository_ruleset.main
  id = "Redline:29481924"
}

import {
  to = github_repository_environment.prod_env
  id = "Redline:prod_env"
}

import {
  to = github_repository_environment_deployment_policy.prod_env_main
  id = "Redline:prod_env:71588494"
}
