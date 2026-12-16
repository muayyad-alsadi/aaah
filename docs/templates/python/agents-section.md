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
  - Pipe JSONL (`{...}` per line) with named raw blocks (`<<< @name` …
    `>>> @name` bound via `"@key": "name"`) on stdin.
  - Ansible task-level keywords such as `register`, `when`, and `changed_when` are supported beside the action key.
  - Runs `aider_edit`, `text_replace`, `copy`, `file`, `ast_refactor`, and `ast_restructure` directly in-process. Action params are shown below and in the examples.
  - Agents SHOULD NOT do deterministic AST edits using `aider_edit` or
    `text_replace`, and SHOULD use AST tasks so every reference in scope
    updates cleanly:
    - Python AST: `ast_refactor` (`op`:
      `rename`|`move`|`move_file`|`signature`|`inline`|`imports`; `path`,
      `symbol`?, `to`?, `params`?), `ast_restructure` (`pattern`, `goal`,
      `paths`?).
  - For literal edits: `aider_edit` (`@blocks`, `autofix`?) for multi-line
    Aider `SEARCH/REPLACE` blocks (file path above each block);
    `text_replace` (`edits: [{path, old_text, new_text, replace_all?}]`,
    `autofix`?) for exact substring edits.
  - Auto-verifies idempotency (`--check`), creates parent dirs on `copy`,
    keeps `{{ }}`/`${{ }}` literal when no vars apply, and validates
    `.py`/`.go`/`.js`/`.ts`/`.tsx`/`.jsx`/`.json`/`.yml`/`.xml`/`.svg`/`.ini`
    before write.
  - `ast_refactor` (`op: move`) auto-creates missing destination files/folders.
  - Stores retry and undo state outside the repo (`aaah --retry
    [--from-failed]`, `aaah undo`) so `git status` stays clean.

One-batch example:

```bash
aaah <<'JSONL'
<<< @b
pkg/cli.py
<<<<<<< SEARCH
    return err
=======
    return f"build: {err}"
>>>>>>> REPLACE
>>> @b
<<< @content
# Note
>>> @content
{"copy": {"dest": "docs/note.md", "@content": "content"}}
{"aider_edit": {"@blocks": "b", "autofix": true}, "register": "ed"}
{"command": "just lint", "when": "ed.changed", "changed_when": false}
{"text_replace": {"edits": [{"path": "README.md", "old_text": "v1", "new_text": "v2"}]}}
{"ast_refactor": {"op": "rename", "path": "pkg/cli.py", "symbol": "run_build:out", "to": "out_path", "docs": true}}
{"ast_refactor": {"op": "signature", "path": "pkg/cli.py", "symbol": "run_build", "params": {"add": [{"name": "dry_run", "default": "False"}]}}}
{"ast_restructure": {"pattern": "old_call(${a}, ${b})", "goal": "new_call(${b}, ${a})", "paths": ["pkg/"]}}
JSONL
```
