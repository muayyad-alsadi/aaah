# Efficiency & Reliability Plan for `aaah`

This plan records the failure patterns observed across production agent runs
(`fs-relay` `macos-server`: 30 runs, 1 failed, 10 follow-ups; `protocol-limits`:
18 runs, 1 failed, 74 ops) and the v0.3.0 first-principles architecture that
solves them inside `aaah`.

## Guiding Principles

1. **Validation time is not waste.** Pre-write syntax checks (`py_compile`,
   `gofmt -e`, JSON, YAML) catch errors immediately instead of after test runs.
2. **Authoring code edits, not replacing bash.** Agents already have bash for
   shell commands. `aaah` replaces ad-hoc inline `python3 <<'PY'` edit scripts
   with declarative, idempotent, pre-validated Ansible YAML.
3. **Bitter Lesson minimalism.** Frontier models already know Ansible. Keep
   `AGENTS.md` to ~170 words covering only the `aaah` delta, never coding
   tutorials, standard module lists, or custom untrained patch syntaxes.
4. **One real Ansible engine, idempotent by default.** Avoid dual YAML
   executors that diverge subtly. Run `ansible-core` (accelerated by
   `ap_hack.py`) with automatic `--check` verification (`--no-verify` to opt
   out).

## Observed Failure Patterns & v0.3.0 Fixes

| ID | Pattern | v0.3.0 Fix |
|---|---|---|
| FP-1 | Whole-batch abort on 1 miss | Per-file atomic commits in `text_replace`, closest-window diff on 0-match, and automatic `.aaah/last.yml` save with `aaah --retry [--from-failed]` |
| FP-2 | `!unsafe` & YAML indent traps | Auto-unsafe on `text_replace` (`old_text`/`new_text`), indent-shift hint, and `old`/`new` file mode with `--cleanup` |
| FP-3 | Forgotten `validate:` flag | Automatic extension validation on both `copy` and `text_replace` (`.py`, `.go`, `.json`, `.yml`; `validate: false` to opt out) |
| FP-4 | Post-edit unused/missing imports | `autofix: true` runs `ruff` (Python) or `goimports`/`gofmt` (Go) before atomic swap |
| FP-5 | Ad-hoc `cp` trial backups | Bounded `.aaah/undo/` ring (`aaah undo [--list]`) |
| FP-6 | Noisy output on clean runs | One BPE-friendly line (`changed N, ok N, skipped 0, failed 0`) on happy runs; full task log only on errors, skips, warnings, `debug`, `--check`, or `--diff` |
| FP-7 | Non-idempotent batches slipping through | Automatic in-process `--check` verify pass on every run (exit 2 on drift) |

## Rejected Directions (Recorded So We Do Not Repeat Them)

- **Custom patch subcommands (`aaah edit <<<OLD === >>>`, `write`, `rm`):**
  Untrained syntax that pushes agents back into single-file round trips.
  Removed in v0.3.0.
- **Dual pure-Python YAML executor bypassing Ansible:** Creates subtle
  behavior drift vs `ansible-core`. Removed in v0.3.0 in favor of a single
  warm Ansible engine (`aaah_workarounds.py`).
- **`=` signs in summary counters (`changed=0`):** Wastes BPE tokens compared
  to space-separated `changed 0, ok 4, skipped 0, failed 0`.
