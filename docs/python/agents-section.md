- Agents SHOULD author file creates, edits, refactors, and deletes through
  `aaah <<'YML'` (`pip3 install aaah`) in one planned, idempotent Ansible task
  list instead of ad-hoc inline scripts or single-file edit tools. Log any
  failure departure in `docs/agents/failure-acks.md`.
- **How `aaah` differs from `ansible-playbook`:**
  - Accepts a bare YAML task list on stdin (no `hosts:`/`tasks:` wrapper).
  - Verifies idempotency automatically with a `--check` pass (`--no-verify`
    to opt out) and auto-validates `.py`/`.go`/`.json`/`.yml` before write on
    `copy` and `text_replace` (`validate: false` to opt out).
  - Saves failed batches to `.aaah/last.yml` (`aaah --retry [--from-failed]`);
    `aaah undo` reverts the last `text_replace` batch.
- **Custom action & roles** (`aaah --roles`, [docs/agents/ansible.md](docs/agents/ansible.md)):
  - `text_replace`: literal byte-for-byte edits (`edits: [{path, old_text,
    new_text}]`, auto-unsafe, `autofix: true` for imports, `atomic: true`, or
    `old`/`new` files + `--cleanup "$d"`).
  - `py_refactor` (`rename`, `move`, `signature`, `extract`, `inline`,
    `imports`, ...) and `py_restructure` (`pattern`/`goal`).
- **YAML/Jinja2 traps:** `!unsafe |2` strips 2 spaces past its key
  (`key_col + 2 + code_indent`); wrap literal `{{ }}` in `!unsafe` or
  `{% raw %}`.
