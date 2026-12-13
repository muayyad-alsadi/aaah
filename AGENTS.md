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

- Agents MUST make all file creates, edits, refactors, and deletes through
  `aaah <<'YML'` (`pip3 install aaah`). You already know Ansible YAML: write
  a planned, idempotent Ansible task list directly in **one round trip**
  instead of a sequence of single-file edits. Do not fall back to native
  file-edit or `rm` tools unless `aaah` itself fails to run; if you depart,
  quote the error in your report. See
  [docs/agents/ansible.md](docs/agents/ansible.md) for recipes and run
  `aaah --roles` for available roles.
  - **Bare task list on stdin:** `aaah <<'YML'` wraps a bare YAML task list
    in a localhost play automatically. Pure `text_replace`/`copy`/`file`
    batches run on an in-process Python fast path (~25 ms); all other tasks
    and roles run through `ansible-core`.
  - **Safe deletes:** MUST use `file: {path: P, state: absent}`, never
    `rm -rf`.
  - **Custom `text_replace` action (in-process):** replaces exact literal
    bytes (`old_text`/`new_text`, `new_text: ""` to delete, or `old`/`new`
    files + `--cleanup "$d"` for large blocks). Auto-validates `.py`
    (in-process `compile`), `.json`, `.yml`, and `.go` (`gofmt -e`) before
    atomic write (`validate: false` to opt out), treats `old_text`/`new_text`
    as literal without needing `!unsafe`, commits each file atomically (so a
    failed edit does not discard earlier files; pass `atomic: true` for
    all-or-nothing), prints indent-shift + closest-window diff on 0-match,
    and supports `autofix: true` (runs `ruff` unused/sorted imports).
  - **Custom Python AST roles:** `py_refactor` (`rename`, `move`, `signature`,
    `extract`, `inline`, `imports`, `use_function`, `local_to_field`,
    `introduce_factory`) and `py_restructure` (`pattern` -> `goal`).
  - **Validate vs `--verify`:** plain `aaah <<'YML'` is enough for pure
    `copy`/`text_replace`/`file` batches. Pass `--verify` when a batch
    includes `lineinfile`, `blockinfile`, `replace`, or AST refactors
    (`--verify` reruns `--check` in the same process, auto-skipping `assert`
    and unregistered read-only `changed_when: false` `command`/`shell` tasks).
  - **Traps to avoid (YAML indentation & Jinja2):**
    - `!unsafe |2` strips 2 spaces past the parent key (`old_text:` or
      `content:`), so add leading code spaces on top of that
      (`key_col + 2 + code_indent`), or use `old`/`new` files + `--cleanup "$d"`.
    - Pure literal code in `copy`, `lineinfile`, or `blockinfile` that holds
      `{{ }}`: tag with `!unsafe '...'` or `!unsafe |2`.
    - Mixing Ansible vars with literal `{{ }}`: never use `!unsafe`; wrap the
      literal part in `{% raw %}...{% endraw %}`.
    - `replace` with literal text: use `{{ old | regex_escape }}` and double
      backslashes in `replace:`.

```bash
# Planned one-round-trip batch (pure text_replace/copy/file runs on ~25 ms fast path)
aaah <<'YML'
- copy:
    dest: pkg/notes.py
    force: false
    content: !unsafe |2
      """Notes helper."""
      PORT = 8080
- text_replace:
    autofix: true
    edits:
      - path: pkg/cli.py
        old_text: !unsafe |2
            return err
        new_text: !unsafe |2
            return f"build: {err}"
      - path: README.md
        old_text: !unsafe "## Draft\n"
        new_text: ""
- file: {path: tmp/old.txt, state: absent}
YML

# Stateful batch (lineinfile, blockinfile, AST refactors, assert): use --verify
aaah --verify <<'YML'
- lineinfile: {path: .env, regexp: '^PORT=', line: 'PORT=8080', create: true}
- include_role: {name: py_refactor}
  vars: {op: rename, path: pkg/cli.py, symbol: 'run_build:out', to: out_path}
- include_role: {name: py_restructure}
  vars: {pattern: 'legacy_add(${a}, ${b})', goal: '(${a} + ${b})'}
- assert:
    that:
      - "'PORT=8080' in lookup('file', '.env')"
    fail_msg: batch result mismatch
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
