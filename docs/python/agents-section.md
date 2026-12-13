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
