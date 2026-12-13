<!-- Drop this section into the target Python project's AGENTS.md -->

- Agents MUST make all file creates, edits, refactors, and deletes through
  `aaah <<'YML'` (`pip3 install aaah`). Do not fall back to native file-edit
  or `rm` tools unless `aaah` itself fails to run; if you depart, quote the
  error in your report. See [docs/agents/ansible.md](docs/agents/ansible.md)
  for details and run `aaah --roles` for available roles.
  - **One round trip:** put all related edits, deletes, and validations in
    one batch.
  - **Safe deletes:** MUST use `file: {path: P, state: absent}`, never
    `rm -rf`.
  - **Literal edits (fast, in-process):** use the `- text_replace:` action
    directly (`old_text`/`new_text` with `!unsafe` for short, unindented
    edits; `new_text: ""` deletes a block; `old`/`new` files +
    `--cleanup "$d"` for large or indented multi-line blocks). Note that YAML
    `!unsafe |2` strips 2 spaces past the parent key, so add leading code
    spaces on top of that—or use `old`/`new` files instead of counting spaces.
    `text_replace` runs in-process, fails loudly on 0 or 2+ matches (printing
    an indent-shift hint when only indentation differs), and supports
    `validate: 'python3 -m py_compile %s'` before atomic write.
  - **Python refactors:** use `py_refactor` (`rename`, `move`, `signature`,
    `extract`, `inline`, `imports`, `use_function`, `local_to_field`,
    `introduce_factory`) and `py_restructure` (`pattern` -> `goal`).
  - **Validate vs `--verify`:** always pass
    `validate: 'python3 -m py_compile %s'` on `.py` `copy` and `text_replace`
    tasks (catches syntax errors before tests). Pass `--verify` when a batch
    includes `lineinfile`, `blockinfile`, `replace`, or AST refactors
    (`py_refactor`, `py_restructure`); plain `aaah <<'YML'` is enough for
    pure `copy`/`text_replace`/`file` batches. During `--verify` pass 2,
    `aaah` automatically skips `assert` and read-only (`changed_when: false`)
    `command`/`shell` tasks so they run only once.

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
