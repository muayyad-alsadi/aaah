- Agents SHOULD make all file creates, edits, refactors, and deletes through
  `aaah <<'YML'` (`pip3 install 'aaah[golang]'`) in one planned, idempotent
  batch, and SHOULD NOT fall back to native file-edit tools unless `aaah`
  fails. Record any departure and its error in `docs/agents/failure-acks.md`.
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
  `old`/`new` files + `--cleanup "$d"`). Validates `.go`/`.py`/`.json`/`.yml`
  before write (`validate: false` to opt out), treats `old_text`/`new_text`
  as literal without `!unsafe`, commits per file (`atomic: true` for
  all-or-nothing), and supports `autofix: true` (`goimports`/`gofmt`).
- **Custom Go AST roles:** `go_move` (`go_src`, `go_dest`, `go_func`),
  `go_refactor` (`rename`, `extract`, `extract_method`, `extract_var`,
  `extract_const`, `inline`, `remove_unused_param`, `invert_if`,
  `fill_struct`, `fill_switch`, `imports`, `modernize`, `fix_all`), and
  `go_restructure` (`pattern`/`goal` or `script`).
- **`--verify`:** pass `--verify` for `lineinfile`, `blockinfile`, `replace`,
  or AST roles (reruns `--check`; skips `assert` and unregistered
  `changed_when: false` commands).
- **YAML & Jinja2 traps:**
  - `!unsafe |2` strips 2 spaces past its key; add code indent on top
    (`key_col + 2 + code_indent`), or use `old`/`new` files + `--cleanup "$d"`.
  - Go single braces (`interface{}`) are safe in `!unsafe`. Literal `{{ .Host }}`
    in `copy`/`lineinfile`/`blockinfile`: wrap with `!unsafe` (pure literal)
    or `{% raw %}...{% endraw %}` (with Ansible vars).
  - Literal `replace`: `{{ old | regex_escape }}` and doubled backslashes.

```bash
aaah --verify <<'YML'
- copy:
    dest: internal/local/notes.go
    force: false
    content: !unsafe |2
      package local

      const defaultPort = 8080
- text_replace:
    autofix: true
    edits:
      - path: cmd/app/main.go
        old_text: !unsafe "\treturn err\n"
        new_text: !unsafe "\treturn fmt.Errorf(\"open: %w\", err)\n"
- include_role: {name: go_move}
  vars: {go_src: internal/local/file.go, go_dest: internal/local/file_linux.go, go_func: copyLoop}
- include_role: {name: go_refactor}
  vars: {op: rename, path: internal/local/file.go, symbol: 'openFile:p', to: path}
- assert:
    that: ["'defaultPort = 8080' in lookup('file', 'internal/local/notes.go')"]
    fail_msg: batch mismatch
YML
```
