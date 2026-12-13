- Agents MUST make all file creates, edits, refactors, and deletes through
  `aaah` (`pip3 install 'aaah[golang]'`). Do not fall back to native file-edit
  or `rm` tools unless `aaah` itself fails to run; if you depart, quote the
  error in your report. See [docs/agents/ansible.md](docs/agents/ansible.md)
  for recipes and run `aaah --roles` for available roles.
  - **Single-file fast edits (~25 ms, zero YAML indent tax):**
    `aaah edit <path> [--fix-imports] [--diff] <<'PATCH'` (`<<<OLD` / `===` /
    `>>>`), `aaah write <path> <<'EOF'`, `aaah rm <path>...`, `aaah undo`.
  - **Auto-validation:** `.go` (`gofmt -e`), `.py`, `.json`, and `.yml`
    validate automatically before atomic write (opt out with `--no-validate`
    or `validate: false`).
  - **Multi-file batches:** `aaah <<'YML'` runs `text_replace`/`copy`/`file`
    on the pure-Python fast path, commits per file atomically (`atomic: true`
    for all-or-nothing), and treats `old_text`/`new_text` as literal without
    `!unsafe`.
  - **Go refactors:** `aaah --verify <<'YML'` with `go_move`, `go_refactor`
    (`rename`, `extract`, `extract_method`, `extract_var`, `extract_const`,
    `inline`, `remove_unused_param`, `invert_if`, `fill_struct`,
    `fill_switch`, `imports`, `modernize`, `fix_all`), and `go_restructure`
    (`gofmt -r` or `rsc.io/rf`).

```bash
# Fast single-file Go edit with goimports/gofmt cleanup
aaah edit cmd/app/main.go --fix-imports <<'PATCH'
<<<OLD
	return err
===
	return fmt.Errorf("open: %w", err)
>>>
PATCH

# Multi-file batch + Go AST refactor
aaah --verify <<'YML'
- include_role: {name: go_move}
  vars: {go_src: internal/local/file.go, go_dest: internal/local/file_linux.go, go_func: copyLoop}
- include_role: {name: go_refactor}
  vars: {op: rename, path: internal/local/file.go, symbol: 'openFile:p', to: path}
- include_role: {name: go_restructure}
  vars: {pattern: !unsafe 'interface{}', goal: any, paths: [internal/local]}
- file: {path: tmp/old.txt, state: absent}
YML
```
