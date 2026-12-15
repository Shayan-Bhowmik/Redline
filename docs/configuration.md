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

## Dashboard settings (Phase 4)

Settings saved in the dashboard use the same schema and validation (`redline.config.validate`). When both exist, a key set in `.redline.yml` wins over the dashboard (owner decision 2026-12-14), so configuration in the repository stays reviewable in pull requests.
