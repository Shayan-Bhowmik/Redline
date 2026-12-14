# Rule-precision corpus

Labeled sample files for measuring Redline's rules (P2-11). Run from `apps/backend`:

```bash
uv run python scripts/evaluate.py            # print the table and save docs/evaluation/rule-precision.md
uv run python scripts/evaluate.py --no-save  # print only
```

- `labels.yml`: every file, the path the pipeline sees it at (`as`), its source, and the hand-written labels (`RULE@line`), with the labeling policy at the top.
- `own/`: examples written for Redline, including near-misses that must stay clean. Written by the same person as the rules, so their scores are optimistic; the table reports own and public files separately.
- `public/`: unmodified files from the repositories below, at the listed commits.

Many files here are insecure **on purpose**. They are data, never run: ruff excludes this folder, and nothing imports or executes it.

## Attribution

| Folder | Source | Commit | License | Files |
|---|---|---|---|---|
| `public/PyCQA_bandit/` | [PyCQA/bandit](https://github.com/PyCQA/bandit) | `ed5626eb6027` | Apache-2.0 ([LICENSE](public/PyCQA_bandit/LICENSE)) | 9 from `examples/` |
| `public/bridgecrewio_terragoat/` | [bridgecrewio/terragoat](https://github.com/bridgecrewio/terragoat) | `729f8da62c6a` | Apache-2.0 ([LICENSE](public/bridgecrewio_terragoat/LICENSE)) | 8 from `terraform/aws/` |
| `public/actions_starter-workflows/` | [actions/starter-workflows](https://github.com/actions/starter-workflows) | `e3c451d60f11` | MIT, Copyright (c) 2020 GitHub ([LICENSE](public/actions_starter-workflows/LICENSE)) | 10 from `ci/` and `deployments/` |
| `public/docker_awesome-compose/` | [docker/awesome-compose](https://github.com/docker/awesome-compose) | `2fee7d3e736c` | CC0-1.0 ([LICENSE](public/docker_awesome-compose/LICENSE)) | 10 Dockerfiles |

The files are copied unchanged with their original paths; each source's license is stored next to them. None of the sources has a NOTICE file. Full commit SHAs are in `labels.yml`.

terragoat contains AWS's documented example access keys (`AKIAIOSFODNN7EXAMPLE` and variants) as deliberate "hardcoded credential" bugs; they are not real credentials. The own files hold no key-shaped values at all: `{{fake:...}}` markers are replaced with generated fakes when the harness runs.
