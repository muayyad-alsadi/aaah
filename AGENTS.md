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

- `aaah/cli.py`: CLI entry point (`aaah`), fast subcommands (`edit`, `write`,
  `rm`, `undo`), `--init`, `--verify`, `--roles`.
- `aaah/fast.py`: pure-Python edit engine, auto-validation, autofix, diffs,
  and `.aaah/undo/` ring.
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

- Agents SHOULD make all file creates, edits, refactors, and deletes through
  `aaah <<'YML'` (`pip3 install aaah`) in one planned, idempotent batch, and
  SHOULD NOT fall back to native file-edit tools unless `aaah` fails. Record
  any departure and its error in `docs/agents/failure-acks.md`.
- **Bare task list:** pass a bare YAML task list to `aaah <<'YML'` (no
  `hosts:`/`tasks:` wrapper). Read [docs/agents/ansible.md](docs/agents/ansible.md)
  or run `aaah --roles` only when you need edge-case recipes or role vars.
- **Builtins & flow:** standard Ansible works in one idempotent batch (a
  second run reports `Changed 0`): `copy` with `content` to create files,
  `file: state: absent` to delete, `lineinfile`, `blockinfile`, `replace`,
  `slurp`, `uri`, `unarchive`, `debug`, `assert`, `from_json`/`to_nice_json`,
  `community.general.{xml,ini_file}`, plus `when`, `register`, `loop`,
  `changed_when`, `failed_when`.
- **Custom `text_replace` action:** literal byte-for-byte edits
  (`edits: [{path, old_text, new_text}]`, `new_text: ""` deletes, or
  `old`/`new` files + `--cleanup "$d"`). Validates `.py`/`.go`/`.json`/`.yml`
  before write (`validate: false` to opt out), treats `old_text`/`new_text`
  as literal without `!unsafe`, commits per file (`atomic: true` for
  all-or-nothing), and supports `autofix: true` (Python imports).
- **Custom Python AST roles:** `py_refactor` (`rename`, `move`, `signature`,
  `extract`, `inline`, `imports`, `use_function`, `local_to_field`,
  `introduce_factory`) and `py_restructure` (`pattern` -> `goal`).
- **`--verify`:** pass `--verify` for `lineinfile`, `blockinfile`, `replace`,
  or AST roles (reruns `--check`; skips `assert` and unregistered
  `changed_when: false` commands).
- **YAML & Jinja2 traps:**
  - `!unsafe |2` strips 2 spaces past its key; add code indent on top
    (`key_col + 2 + code_indent`), or use `old`/`new` files + `--cleanup "$d"`.
  - Literal `{{ }}` in `copy`/`lineinfile`/`blockinfile`: wrap with `!unsafe`
    (pure literal) or `{% raw %}...{% endraw %}` (with Ansible vars).
  - Literal `replace`: `{{ old | regex_escape }}` and doubled backslashes.

```bash
aaah --verify <<'YML'
- copy:
    dest: pkg/notes.py
    force: false
    content: !unsafe |2
      PORT = 8080
- text_replace:
    autofix: true
    edits:
      - path: pkg/cli.py
        old_text: !unsafe |2
            return err
        new_text: !unsafe |2
            return f"build: {err}"
- include_role: {name: py_refactor}
  vars: {op: rename, path: pkg/cli.py, symbol: 'run_build:out', to: out_path}
- assert:
    that: ["'PORT = 8080' in lookup('file', 'pkg/notes.py')"]
    fail_msg: batch mismatch
YML
```
<!-- /aaah -->

## Design Objective

`aaah` exists so coding agents write **planned, idempotent Ansible YAML task
lists in one round trip**, using the Ansible syntax models are already trained
on—never a brand-new custom patch syntax that pushes agents back into
single-file round trips.

- **Leverage pretraining:** Do not teach basic Ansible syntax in `AGENTS.md`.
  Document only what models were not trained on (`aaah <<'YML'` bare task
  lists, `text_replace`, custom AST roles, `--verify`, `--cleanup`) and the
  real YAML/Jinja2 traps (`!unsafe |2` indentation counting, `{{ }}` escaping,
  `regex_escape`).
- **Keep the Ansible way fast and recoverable:** Speed up standard Ansible
  YAML transparently (in-process fast path for pure `text_replace`/`copy`/
  `file`, auto-validation by extension, in-flight `autofix` imports) and keep
  failures cheap to retry (per-file atomic commits, closest-window diffs, and
  retry-failed support) instead of rewriting the whole playbook.
