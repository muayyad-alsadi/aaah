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
  `aaah` (`pip3 install aaah`). Do not fall back to native file-edit or `rm`
  tools unless `aaah` itself fails to run; if you depart, quote the error in
  your report. See [docs/agents/ansible.md](docs/agents/ansible.md) for
  recipes and run `aaah --roles` for available roles.
  - **Single-file fast edits (~25 ms, zero YAML indent tax):**
    `aaah edit <path> [--fix-imports] [--diff] <<'PATCH'` (`<<<OLD` / `===` /
    `>>>`), `aaah write <path> <<'EOF'`, `aaah rm <path>...`, `aaah undo`.
  - **Auto-validation:** `.py` (in-process `compile`), `.json`, `.yml`, and
    `.go` (`gofmt -e`) validate automatically before atomic write (opt out
    with `--no-validate` or `validate: false`).
  - **Multi-file batches:** `aaah <<'YML'` runs `text_replace`/`copy`/`file`
    on the pure-Python fast path, commits per file atomically (`atomic: true`
    for all-or-nothing), and treats `old_text`/`new_text` as literal without
    `!unsafe`.
  - **Python refactors:** `aaah --verify <<'YML'` with `py_refactor`
    (`rename`, `move`, `signature`, `extract`, `inline`, `imports`,
    `use_function`, `local_to_field`, `introduce_factory`) and
    `py_restructure` (`pattern` -> `goal`).

```bash
# Fast single-file edit with import cleanup
aaah edit pkg/cli.py --fix-imports <<'PATCH'
<<<OLD
return err
===
return f"build: {err}"
>>>
PATCH

# Multi-file batch + Python AST refactor
aaah --verify <<'YML'
- text_replace:
    edits:
      - path: pkg/cli.py
        old_text: 'return err'
        new_text: 'return f"build: {err}"'
- include_role: {name: py_refactor}
  vars: {op: rename, path: pkg/cli.py, symbol: 'run_build:out', to: out_path}
- file: {path: tmp/old.txt, state: absent}
YML
```
<!-- /aaah -->
