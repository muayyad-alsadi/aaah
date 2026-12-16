# AGENTS.md

Rules for agents that work in this repo (`aaah` — Ansible as a Harness).

The key words MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY are used as in
RFC 2119 and RFC 8174.

## Agent Language

Write in ASD-STE100 Simplified Technical English. Use short sentences. Write
clearly for readers who use English as a second language.

## Commands

Use `just` for all project workflows:

```bash
just check        # ty check --error-on-warning
just lint         # ruff check
just test         # run CLI/role Python unit tests and Ansible role tests
just roles        # list bundled roles and their vars
just build        # build sdist and wheel + twine check
just publish      # build, check, and upload to PyPI (requires consent)
```

## Package Layout

- `aaah/cli.py`: CLI entry point (`aaah`), single Ansible engine, JSONL + named
  raw blocks (`<<< @name`), automatic `--check` verification (`--no-verify`),
  external-state retry (`--retry`), `--init`, `--roles`, and `undo`.
- `aaah/fast.py`: in-process `text_replace` engine (`replace_all`, autofix,
  auto-validation), closest-window diffs, and external undo ring.
- `aaah/aaah_workarounds.py`: Ansible import/startup cache.
- `aaah/action_plugins/`: in-process Ansible action plugins (`copy`,
  `aider_edit`, `text_replace`, `ast_refactor`, `ast_restructure`, `normal`).
- `aaah/ansible_callback_plugins/`: compact Markdown callback (`agent_md`).
- `aaah/roles/`: bundled core (`aider_edit`, `text_replace`) and unified AST
  (`ast_refactor`, `ast_restructure`) roles for Python, Go, and JS/TS.
- `docs/templates/`: composable `core/` and per-language (`python/`,
  `golang/`, `typescript/`) templates (bundled into `aaah/templates/` at
  wheel build time).

## Safety Rails

- Do NOT publish to PyPI (`just publish`) or push to a remote without explicit
  user consent.
- Keep `aaah` Python-default (core + `rope`) with Go and JS/TS AST support
  using external project tools (`gopls`/`goimports`/`rf`, `node`/`typescript`).

## Agent Tooling (aaah)

- Agents MUST author file creates, edits, refactors, and deletes through
  `aaah <<'JSONL'` (one JSON task per line; `pip3 install aaah`) in one
  planned, idempotent Ansible task list. Agents MUST NOT use ad-hoc inline
  scripts, shell redirection, or built-in edit tools for those changes.
- Agents MUST put every file change of the chore in one task list. A task list
  can create, edit, move, and delete files, so agents MUST NOT split the chore
  into several batches. Follow-ups after that are left to the agent's best
  judgment.
- Agents MUST inspect related files with one shell command, and MUST NOT issue
  one read call per file.
- Agents MUST NOT write text before the first tool call or between tool calls.
  Agents MUST finish the work and its verification, then send one final
  summary.
- Agents MUST NOT run `aaah --help`, `aaah --roles`, or `aaah --version`; this
  section is complete.
- Agents SHOULD log any failure departure in `docs/agents/failure-acks.md`.
- **How `aaah` differs from `ansible-playbook`:**
  - Pipe JSONL (`{...}` per line) with named raw blocks (`<<< @name` …
    `>>> @name` bound via `"@key": "name"`) on stdin.
  - Ansible task-level keywords such as `register`, `when`, and `changed_when` are supported beside the action key.
  - Runs `aider_edit`, `text_replace`, `copy`, `file`, `ast_refactor`, and `ast_restructure` directly in-process. Action params are shown below and in the examples.
  - Agents SHOULD NOT do deterministic AST edits using `aider_edit` or
    `text_replace`, and SHOULD use AST tasks so every reference in scope
    updates cleanly:
    - Python AST: `ast_refactor` (`op`:
      `rename`|`move`|`move_file`|`signature`|`inline`|`imports`; `path`,
      `symbol`?, `to`?, `params`?), `ast_restructure` (`pattern`, `goal`,
      `paths`?).
    - Go AST: `ast_refactor` (`op`: `rename`|`move`|`imports`|`modernize`;
      `path`, `symbol`?, `to`?), `ast_restructure` (`pattern`+`goal` or
      `script`; `paths`?).
    - JS/TS AST: `ast_refactor` (`op`: `rename`|`move`|`move_file`|`imports`;
      `path`, `symbol`?, `to`?).
  - For literal edits: `aider_edit` (`@blocks`, `autofix`?) for multi-line
    Aider `SEARCH/REPLACE` blocks (file path above each block);
    `text_replace` (`edits: [{path, old_text, new_text, replace_all?}]`,
    `autofix`?) for exact substring edits.
  - Auto-verifies idempotency (`--check`), creates parent dirs on `copy`,
    keeps `{{ }}`/`${{ }}` literal when no vars apply, and validates
    `.py`/`.go`/`.js`/`.ts`/`.tsx`/`.jsx`/`.json`/`.yml`/`.xml`/`.svg`/`.ini`
    before write.
  - `ast_refactor` (`op: move`) auto-creates missing destination files/folders.
  - Stores retry and undo state outside the repo (`aaah --retry
    [--from-failed]`, `aaah undo`) so `git status` stays clean.

One-batch example:

```bash
aaah <<'JSONL'
<<< @b
pkg/cli.py
<<<<<<< SEARCH
    return err
=======
    return f"build: {err}"
>>>>>>> REPLACE
>>> @b
<<< @content
# Note
>>> @content
{"copy": {"dest": "docs/note.md", "@content": "content"}}
{"aider_edit": {"@blocks": "b", "autofix": true}, "register": "ed"}
{"command": "just lint", "when": "ed.changed", "changed_when": false}
{"text_replace": {"edits": [{"path": "README.md", "old_text": "v1", "new_text": "v2"}]}}
{"ast_refactor": {"op": "rename", "path": "pkg/cli.py", "symbol": "run_build:out", "to": "out_path", "docs": true}}
{"ast_refactor": {"op": "signature", "path": "pkg/cli.py", "symbol": "run_build", "params": {"add": [{"name": "dry_run", "default": "False"}]}}}
{"ast_restructure": {"pattern": "old_call(${a}, ${b})", "goal": "new_call(${b}, ${a})", "paths": ["pkg/"]}}
{"ast_refactor": {"op": "rename", "path": "internal/local/file.go", "symbol": "Tree.WriteAt", "to": "writeAt"}}
{"ast_refactor": {"op": "rename", "path": "src/app.ts", "symbol": "buildConfig", "to": "loadConfig"}}
JSONL
```
<!-- /aaah -->

## Design Objective

`aaah` replaces ad-hoc inline `python3 <<'PY'` editing scripts inside bash
with **planned, idempotent, pre-validated Ansible JSONL task lists**—using the
Ansible task schema frontier models already know.

- **Follow the Bitter Lesson:** Do not teach models how to code, do not teach
  standard Ansible modules, and do not encourage nesting shell commands inside
  Ansible (the agent already has bash). Keep `AGENTS.md` to the tiny `aaah`
  delta models were not trained on.
- **One engine, idempotent by default:** Run real `ansible-core` (warmed by
  `aaah_workarounds.py`) with automatic `--check` verification (`--no-verify` to opt
  out), auto-validation on `copy` and `text_replace`, and auto-unsafe literal
  edits. Never add custom untrained patch syntaxes or divergent task engines.
- **Minimal tokens, cheap recovery:** Emit one BPE-friendly summary line
  (`changed N, ok N, skipped 0, failed 0`) on happy runs, expand full logs on
  any issue, commit `text_replace` per file, print closest-window diffs, and
  resume failed batches via external state (`aaah --retry --from-failed`).
