- Agents MUST author file creates, edits, refactors, and deletes through
  `aaah <<'JSONL'` (one JSON task per line; `pip3 install aaah`) in one
  planned, idempotent Ansible task list. Agents MUST NOT use ad-hoc inline
  scripts, shell redirection, or built-in edit tools for those changes.
- Agents MUST put every file change of the chore in one task list. A task list
  can create, edit, move, and delete files, so agents MUST NOT split the chore
  into several batches. Follow-ups after that are left to the agent's best
  judgment.
- Agents MUST inspect related files with one shell command, and MUST NOT issue
  one read call per file.
- Agents MUST NOT write text before the first tool call or between tool calls.
  Agents MUST finish the work and its verification, then send one final
  summary.
- Agents MUST NOT run `aaah --help`, `aaah --roles`, or `aaah --version`; this
  section is complete.
- Agents SHOULD log any failure departure in `docs/agents/failure-acks.md`.
- **How `aaah` differs from `ansible-playbook`:**
  - Accepts JSONL (`{...}` per line), named raw blocks (`<<< @name` …
    `>>> @name` bound to any key via `"@key": "name"`), or bare YAML
    (`- ...`) on stdin. Agents SHOULD prefer JSONL (one short task per file;
    use `<<< @name` for multi-line or quote-heavy text).
  - Runs `text_replace`, `copy`, `file`, `py_refactor`, and
    `py_restructure` directly as tasks in-process (`include_role` also works).
    Agents SHOULD prefer `text_replace` over `blockinfile` when comment
    markers are unwanted.
  - Agents SHOULD prefer Python AST tasks over rewriting files: `py_refactor`
    (`op`: `rename`|`move`|`inline`|`signature`|`extract`|`imports`|`use_function`|`local_to_field`|`introduce_factory`;
    `path`, `symbol`?, `to`?, `lines`?, `expr`?, `params`?, `root`?),
    `py_restructure` (`pattern`, `goal`, `paths`?, `root`?), `text_replace`
    (`edits`, `autofix`?, `replace_all`?).
  - Verifies idempotency automatically with `--check` (`--no-verify` to opt
    out). `copy` creates parent dirs and keeps literal `{{ }}`/`${{ }}`
    when no Ansible vars apply; both `copy` and `text_replace` validate
    `.py`/`.go`/`.json`/`.yml`/`.xml`/`.svg`/`.ini` before write
    (`validate: false` to opt out).
  - `py_refactor` (`op: move`) auto-creates missing destination files/folders.
  - Stores retry and undo state outside the repo (`aaah --retry
    [--from-failed]`, `aaah undo`) so `git status` stays clean.
- Most used tasks, one batch:

  ```bash
  aaah <<'JSONL'
  {"copy": {"dest": "docs/note.md", "content": "# Note\n"}}
  {"text_replace": {"edits": [{"path": "pkg/cli.py", "old_text": "    return err\n", "new_text": "    return f\"build: {err}\"\n"}]}}
  {"py_refactor": {"op": "rename", "path": "pkg/cli.py", "symbol": "run_build:out", "to": "out_path", "docs": true}}
  JSONL
  ```
