# Efficiency & Reliability Plan for `aaah`

This plan documents the real failure patterns observed across production agent
sessions using `ap.py` (`fs-relay` `macos-server` audit: 30 runs, 1 failed, 10
follow-ups; `fs-relay` `protocol-limits` audit: 18 runs, 1 failed, 74 ops) and
defines **systematic fixes inside `aaah`** rather than adding more `AGENTS.md`
rules.

## Guiding Principles

1. **Validation time is not waste.** Running `gofmt -e` or `py_compile` before
   writing catches syntax errors immediately instead of after unit tests fail.
   Comparing `aaah` against unvalidated builtin `edit_file` is not apples to
   apples.
2. **Marginal startup cost is secondary, but single-file ergonomics matter.**
   14 s across a 10-minute run is marginal. However, agents follow the path of
   least resistance: if single-file edits stay routed to builtin tools, agents
   will split multi-file edits into single-file edits to bypass `aaah`.
3. **Make `aaah` win on single-file edits too.** Fix the root causes in `aaah`
   so single-file and multi-file edits are both faster, cheaper in tokens, and
   safer than builtin tools.

## Observed Failure Patterns

| ID | Pattern | Observed Evidence | Impact |
|---|---|---|---|
| FP-1 | Whole-batch abort on 1 miss | `protocol-limits` Batch 15: 1 trailing-newline miss in `ROADMAP.md` rolled back all 4 files (10 edits + 1 copy) | ~2,500 wasted output tokens re-sending the entire YAML batch |
| FP-2 | `!unsafe` & YAML indent traps | `macos-server` Run #10 failed on `{{ quote(pattern) }}` without `!unsafe`; every edit pays 10–12 spaces of `!unsafe \|2` indent | ~15–20% extra output tokens per edit; frequent indent-shift failures |
| FP-3 | Forgotten `validate:` flag | Agents must remember `validate: 'gofmt -e %s'` or `python3 -m py_compile %s` on every task | Silent loss of pre-write syntax checking |
| FP-4 | Post-edit unused/missing imports | `macos-server` Runs #40→41, #45→46→47, #58→59, #63→64→65 (6 of 10 follow-ups) + `protocol-limits` test files | Extra round trips just to add or remove imports |
| FP-5 | Ad-hoc `awk`/`cp` staging | `macos-server` #19, #39, #45, #58 sliced code with `awk` into scratch files; #70–71 used `cp` to undo a trial edit | Bypasses `aaah` for moves and reversible trials |
| FP-6 | Full Ansible import on simple edits | ~0.8 s per run even for 1-line `text_replace` or `file: absent` | Feels sluggish on rapid single-file edit/test loops |
| FP-7 | Low diff visibility in UI | `t1 text_replace: changed 1` hides what changed unless `--diff` is passed | Harder human review compared to native IDE diff views |

## Systematic Fixes (Implementation Plan)

### Phase 1 — Zero-friction single-file & literal edits (Fixes FP-2, FP-3, FP-6)

1. **Auto-validate by file extension (opt-out with `validate: false`).**
   - `.py`: in-process `compile(source, path, "exec")` (0 ms subprocess cost).
   - `.json`: in-process `json.loads` (0 ms).
   - `.yml` / `.yaml`: in-process `yaml.safe_load` (0 ms).
   - `.go`: `gofmt -e %s` when `gofmt` is on `PATH`.
   - Agents never have to remember or type `validate:` for standard files.
2. **Fast-path dispatcher in `aaah/cli.py` (before importing Ansible).**
   - When stdin YAML contains only `text_replace`, literal `copy`, and `file`
     (`state: absent|directory`) with no Jinja2 expressions, `when`, `register`,
     `include_role`, or `--verify`, run directly in pure Python (~20–30 ms
     instead of ~800 ms) using the same `text_replace` engine and `agent_md`
     output format.
   - Fall through seamlessly to `PlaybookCLI` for full Ansible tasks and roles.
3. **Auto-unsafe for literal fields.**
   - In `aaah`'s YAML loader, treat `old_text` and `new_text` inside
     `text_replace` as raw literal strings automatically—no `!unsafe` tag
     required.
   - Prevents Jinja2 `{{ }}` crashes (FP-2) by construction.
4. **Compact single-file CLI (`aaah edit`, `aaah write`, `aaah rm`).**
   - `aaah edit <path>` reads delimited search/replace blocks from stdin
     (`<<<OLD` / `===` / `>>>`) with **zero YAML indentation tax**,
     auto-validation, and ~20 ms startup.
   - `aaah write <path>` writes stdin atomically with auto-validation.
   - `aaah rm <path>...` refuses `/`, `.`, `..`, and paths outside cwd.
   - Makes `aaah` strictly better than builtin `edit_file` even for a 1-line
     single-file edit.

### Phase 2 — Low-cost failure recovery (Fixes FP-1, FP-7)

5. **Per-file atomic commits + targeted retry diagnostics.**
   - Default `text_replace` mode commits each file atomically as soon as all
     edits to that file pass validation. If file 3 of 4 fails, files 1–2 stay
     applied and `aaah` reports only the failed file and edit index.
   - Add `--atomic-batch` (or `atomic: true`) for cross-file coupled edits that
     must succeed or roll back together.
   - On a 0-match failure, print a 3-line unified diff against the closest
     matching window (`difflib.SequenceMatcher`) alongside `_indent_hint`, so
     trailing-newline or 1-char mismatches are obvious on the first failure.
6. **Compact diff summary (`--diff` / `AAAH_DIFF=1`).**
   - Print a capped unified diff (e.g., max 40 lines per file) on changed files
     so humans reviewing T3 Code / terminal transcripts see exact changes
     without flooding agent context.

### Phase 3 — Eliminate import & trial-edit follow-ups (Fixes FP-4, FP-5)

7. **Optional in-flight import cleanup (`autofix: true` / `--fix-imports`).**
   - Before atomic replace on `.go` files, run `goimports -w` (when installed)
     to add missing imports and drop unused ones in the same turn.
   - On `.py` files, optionally run `ruff check --select F401,I --fix` on the
     temp file when `ruff` is available.
   - Eliminates the #1 source of follow-up runs in `macos-server` (6 of 10).
8. **Lightweight undo ring (`aaah undo`).**
   - Optionally snapshot replaced files into `.aaah/undo/` (gitignored, bounded
     to last 20 ops) so trial edits can be reverted cleanly via `aaah undo`
     instead of `cp` backups or `git stash`.

## Verification Criteria for This Plan

- Single-file `aaah edit` completes in <50 ms with auto-validation on `.py`
  and `.go`.
- Literal `{{ }}` inside `text_replace` succeeds without `!unsafe`.
- A 1-edit miss in a 4-file batch commits the 3 valid files and prints a
  closest-window diff for the 1 failed edit.
- `aaah edit --fix-imports` adds missing and drops unused Go/Python imports in
  one turn.
