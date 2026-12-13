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

- `aaah/cli.py`: CLI entry point (`aaah`), single Ansible engine, automatic
  `--check` verification (`--no-verify`), `.aaah/last.yml` retry (`--retry`),
  `--init`, `--roles`, and `undo`.
- `aaah/fast.py`: in-process `text_replace` engine, auto-validation, autofix,
  closest-window diffs, and `.aaah/undo/` ring.
- `aaah/ap_hack.py`: Ansible import/startup cache.
- `aaah/action_plugins/`: in-process Ansible action plugins (`text_replace`).
- `aaah/ansible_callback_plugins/`: compact Markdown callback (`agent_md`).
- `aaah/roles/`: bundled core (`text_replace`), Python (`py_refactor`,
  `py_restructure`), and Go (`go_move`, `go_refactor`, `go_restructure`) roles.
- `aaah/templates/<lang>/` & `docs/<lang>/`: target-project `AGENTS.md`
  section and `docs/agents/ansible.md` guide (kept in sync by `test_cli_init.py`).

## Safety Rails

- Do NOT publish to PyPI (`just publish`) or push to a remote without explicit
  user consent.
- Keep `aaah` Python-default (core + `rope`) and Go optional (`[golang]`).
## Agent Tooling (aaah)

- Agents SHOULD author file creates, edits, refactors, and deletes through
  `aaah <<'YML'` (`pip3 install aaah`) in one planned, idempotent Ansible task
  list instead of ad-hoc inline scripts or single-file edit tools. Log any
  failure departure in `docs/agents/failure-acks.md`.
- **How `aaah` differs from `ansible-playbook`:**
  - Accepts a bare YAML task list on stdin (no `hosts:`/`tasks:` wrapper).
  - Verifies idempotency automatically with a `--check` pass (`--no-verify`
    to opt out) and auto-validates `.py`/`.go`/`.json`/`.yml` before write on
    `copy` and `text_replace` (`validate: false` to opt out).
  - Saves failed batches to `.aaah/last.yml` (`aaah --retry [--from-failed]`);
    `aaah undo` reverts the last `text_replace` batch.
- **Custom action & roles** (`aaah --roles`, [docs/agents/ansible.md](docs/agents/ansible.md)):
  - `text_replace`: literal byte-for-byte edits (`edits: [{path, old_text,
    new_text}]`, auto-unsafe, `autofix: true` for imports, `atomic: true`, or
    `old`/`new` files + `--cleanup "$d"`).
  - `py_refactor` (`rename`, `move`, `signature`, `extract`, `inline`,
    `imports`, ...) and `py_restructure` (`pattern`/`goal`).
- **YAML/Jinja2 traps:** `!unsafe |2` strips 2 spaces past its key
  (`key_col + 2 + code_indent`); wrap literal `{{ }}` in `!unsafe` or
  `{% raw %}`.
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
  `ap_hack.py`) with automatic `--check` verification (`--no-verify` to opt
  out), auto-validation on `copy` and `text_replace`, and auto-unsafe literal
  edits. Never add custom untrained patch syntaxes or divergent YAML engines.
- **Minimal tokens, cheap recovery:** Emit one BPE-friendly summary line
  (`changed N, ok N, skipped 0, failed 0`) on happy runs, expand full logs on
  any issue, commit `text_replace` per file, print closest-window diffs, and
  resume failed batches via `.aaah/last.yml` (`aaah --retry --from-failed`).
