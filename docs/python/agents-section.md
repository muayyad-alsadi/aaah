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
