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
  `text_replace`, `py_refactor`, `py_restructure`, `go_move`, `go_refactor`,
  `go_restructure`, `normal`).
- `aaah/ansible_callback_plugins/`: compact Markdown callback (`agent_md`).
- `aaah/roles/`: bundled core (`text_replace`), Python (`py_refactor`,
  `py_restructure`), and Go (`go_move`, `go_refactor`, `go_restructure`) roles.
- `docs/templates/<lang>/`: target-project `AGENTS.md` section and
  `docs/agents/ansible.md` guide (bundled into `aaah/templates/<lang>/` at
  wheel build time).

## Safety Rails

- Do NOT publish to PyPI (`just publish`) or push to a remote without explicit
  user consent.
- Keep `aaah` Python-default (core + `rope`) and Go optional (`[golang]`).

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
  - Accepts JSONL (`{...}` per line), named raw blocks (`<<< @name` …
    `>>> @name` bound to any key via `"@key": "name"`), or bare YAML
    (`- ...`) on stdin. Agents SHOULD prefer JSONL (one short task per file;
    use `<<< @name` for multi-line or quote-heavy text).
  - Runs `text_replace`, `copy`, `file`, `py_refactor`, and
    `py_restructure` directly as tasks in-process (`include_role` also works).
    Agents SHOULD prefer `text_replace` over `blockinfile` when comment
    markers are unwanted.
  - Agents SHOULD prefer Python AST tasks over rewriting files: `py_refactor`
    (`op`: `rename`|`move`|`inline`|`signature`|`extract`|`imports`|`use_function`|`local_to_field`|`introduce_factory`;
    `path`, `symbol`?, `to`?, `lines`?, `expr`?, `params`?, `root`?),
    `py_restructure` (`pattern`, `goal`, `paths`?, `root`?), `text_replace`
    (`edits`, `autofix`?, `replace_all`?).
  - Verifies idempotency automatically with `--check` (`--no-verify` to opt
    out). `copy` creates parent dirs and keeps literal `{{ }}`/`${{ }}`
    when no Ansible vars apply; both `copy` and `text_replace` validate
    `.py`/`.go`/`.json`/`.yml`/`.xml`/`.svg`/`.ini` before write
    (`validate: false` to opt out).
  - `py_refactor` (`op: move`) auto-creates missing destination files/folders.
  - Stores retry and undo state outside the repo (`aaah --retry
    [--from-failed]`, `aaah undo`) so `git status` stays clean.
- Most used tasks, one batch:

  ```bash
  aaah <<'JSONL'
  {"copy": {"dest": "docs/note.md", "content": "# Note\n"}}
  {"text_replace": {"edits": [{"path": "pkg/cli.py", "old_text": "    return err\n", "new_text": "    return f\"build: {err}\"\n"}]}}
  {"py_refactor": {"op": "rename", "path": "pkg/cli.py", "symbol": "run_build:out", "to": "out_path", "docs": true}}
  JSONL
  ```
<!-- /aaah -->

## Design Objective

`aaah` replaces ad-hoc inline `python3 <<'PY'` editing scripts inside bash
with **planned, idempotent, pre-validated Ansible YAML task lists**—using the
Ansible syntax frontier models already know.

- **Follow the Bitter Lesson:** Do not teach models how to code, do not teach
  standard Ansible modules, and do not encourage nesting shell commands inside
  Ansible (the agent already has bash). Keep `AGENTS.md` to the tiny `aaah`
  delta models were not trained on.
- **One engine, idempotent by default:** Run real `ansible-core` (warmed by
  `aaah_workarounds.py`) with automatic `--check` verification (`--no-verify` to opt
  out), auto-validation on `copy` and `text_replace`, and auto-unsafe literal
  edits. Never add custom untrained patch syntaxes or divergent YAML engines.
- **Minimal tokens, cheap recovery:** Emit one BPE-friendly summary line
  (`changed N, ok N, skipped 0, failed 0`) on happy runs, expand full logs on
  any issue, commit `text_replace` per file, print closest-window diffs, and
  resume failed batches via external state (`aaah --retry --from-failed`).
