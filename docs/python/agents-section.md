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
