<!-- Drop this section into the target Python project's AGENTS.md -->

- Agents MUST make all file creates, edits, refactors, and deletes through
  `aaah` (`pip3 install aaah`). Do not fall back to native file-edit or `rm`
  tools unless `aaah` itself fails to run; if you depart, quote the error in
  your report. See [docs/agents/ansible.md](docs/agents/ansible.md) for
  details and run `aaah --roles` for available roles.
  - **Single-file fast edits (~25 ms, zero YAML indent tax):** use
    `aaah edit <path> [--fix-imports] [--diff] <<'PATCH'` with
    `<<<OLD` / `===` / `>>>` blocks, `aaah write <path> <<'EOF'`,
    `aaah rm <path>...`, and `aaah undo`.
  - **Auto-validation:** `.py` (in-process `compile`), `.json`, `.yml`, and
    `.go` (`gofmt -e`) are validated automatically before atomic write
    (opt out with `--no-validate` or `validate: false`).
  - **Multi-file batches:** use `aaah <<'YML'` (runs on the pure-Python fast
    path when using `text_replace`/`copy`/`file`, commits per file atomically,
    and treats `old_text`/`new_text` as literal without needing `!unsafe`).
  - **Python refactors:** use `aaah --verify <<'YML'` with `py_refactor`
    (`rename`, `move`, `signature`, `extract`, `inline`, `imports`,
    `use_function`, `local_to_field`, `introduce_factory`) and
    `py_restructure` (`pattern` -> `goal`).

```bash
# Fast literal Python edit + delete (in-process text_replace + per-edit py_compile)
aaah <<'YML'
- text_replace:
    edits:
      - path: pkg/cli.py
        validate: 'python3 -m py_compile %s'
        old_text: !unsafe 'return err'
        new_text: !unsafe 'return f"build: {err}"'
      - path: README.md
        old_text: !unsafe "## Draft\n"
        new_text: ""
YML

# Stateful batch (lineinfile, blockinfile, refactors): use --verify
aaah --verify <<'YML'
- copy:
    dest: pkg/notes.py
    force: false
    validate: 'python3 -m py_compile %s'
    content: !unsafe |2
      """Notes helper."""
      PORT = 8080
  register: created
- include_role: {name: py_refactor}
  vars: {op: rename, path: pkg/cli.py, symbol: 'run_build:out', to: out_path}
- include_role: {name: py_restructure}
  vars: {pattern: 'legacy_add(${a}, ${b})', goal: '(${a} + ${b})'}
- file: {path: tmp/old.txt, state: absent}
YML
```
