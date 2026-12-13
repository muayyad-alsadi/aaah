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
just lint         # ruff check
just test         # run role Python unit tests and Ansible role tests
just roles        # list bundled roles and their vars
just build        # build sdist and wheel + twine check
just publish      # build, check, and upload to PyPI (requires consent)
```

## File Edits

Make all file creates, edits, refactors, and deletes through `aaah <<'YML'`
(or `python3 -m aaah.cli <<'YML'` inside this repo). Validate every `.py` file
with `validate: 'python3 -m py_compile %s'`. Use `file: {path: P, state: absent}`
for deletes, never `rm -rf`.

## Package Layout

- `aaah/cli.py`: CLI entry point (`aaah`), env bootstrap, `--verify`, `--roles`.
- `aaah/ap_hack.py`: Ansible import/startup cache.
- `aaah/action_plugins/`: in-process Ansible action plugins (`text_replace`).
- `aaah/ansible_callback_plugins/`: compact Markdown callback (`agent_md`).
- `aaah/roles/`: bundled core (`text_replace`), Python (`py_refactor`,
  `py_restructure`), and Go (`go_move`, `go_refactor`, `go_restructure`) roles.
- `docs/<lang>/`: target-project `AGENTS.md` snippet and `ansible.md` guide.

## Safety Rails

- Do NOT publish to PyPI (`just publish`) or push to a remote without explicit
  user consent.
- Keep `aaah` Python-default (core + `rope`) and Go optional (`[golang]`).
