- Agents MUST author file creates, edits, refactors, and deletes through
  `aaah <<'JSONL'` (one JSON task per line; `pip3 install 'aaah[golang]'`) in
  one planned, idempotent Ansible task list. Agents MUST NOT use ad-hoc inline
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
  - Runs `text_replace`, `copy`, `file`, `go_move`, `go_refactor`, and
    `go_restructure` directly as tasks in-process (`include_role` also works).
    Agents SHOULD prefer `text_replace` over `blockinfile` when comment
    markers are unwanted.
  - Agents SHOULD prefer Go AST tasks over rewriting files: `go_move` (`go_src`, `go_dest`,
    `go_func`), `go_refactor` (`op`: `rename`|`extract`|`imports`|`modernize`;
    `path`, `symbol`?, `to`?, `lines`?, `expr`?, `root`?), `go_restructure`
    (`gofmt -r` `pattern`+`goal`, or `rf` `script`; `paths`?, `root`?),
    `text_replace` (`edits`, `autofix`?, `replace_all`?).
  - Verifies idempotency automatically with `--check` (`--no-verify` to opt
    out). `copy` creates parent dirs and keeps literal `{{ }}`/`${{ }}`
    when no Ansible vars apply; both `copy` and `text_replace` validate
    `.go`/`.py`/`.json`/`.yml`/`.xml`/`.svg`/`.ini` before write
    (`validate: false` to opt out).
  - `go_move` auto-creates missing `go_dest` with the source package and
    updates imports cleanly.
  - Stores retry and undo state outside the repo (`aaah --retry
    [--from-failed]`, `aaah undo`) so `git status` stays clean.
- Most used tasks, one batch:

  ```bash
  aaah <<'JSONL'
  {"copy": {"dest": "docs/note.md", "content": "# Note\n"}}
  {"text_replace": {"edits": [{"path": "cmd/app/main.go", "old_text": "\treturn err\n", "new_text": "\treturn fmt.Errorf(\"open: %w\", err)\n"}]}}
  {"go_refactor": {"op": "rename", "path": "internal/local/file.go", "symbol": "Tree.WriteAt", "to": "writeAt"}}
  JSONL
  ```
