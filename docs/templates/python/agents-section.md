MUST, MUST NOT, SHOULD, SHOULD NOT: RFC 2119. Setup: `pip3 install aaah`.

`aaah` reads bare Ansible tasks as JSONL from stdin. One batch is one planned,
idempotent task list: validated before each write, checked by a second run,
and undone with `aaah undo`. `sed` and scripts do none of this.

**Workflow**

- MUST create, edit, move, and delete files with `aaah <<'JSONL'`. MUST NOT use
  built-in edit tools, inline scripts, `sed -i`, or `>` for this.
- MUST put all of this agent's file changes in one batch (this does not block
  parallel subagents for disjoint scopes). MUST NOT send another batch unless a
  task failed or a result gave new facts.
- MUST read related files with one shell command. MUST NOT send one read call
  per file.
- MUST NOT write text before the first tool call or between tool calls. MUST
  send one summary at the end.
- MUST NOT run `aaah --help`, `--roles`, `--version`, or `--check`. For actions
  that are not here, MUST read `docs/agents/ansible.md`.
- If you break a rule here, MUST tell the user in the summary or append it to
  `docs/agents/failure-acks.md`.

**Which action**

- If an `op` below does the change to existing code (rename, move, …): MUST use
  `ast_refactor`. AST tasks are deterministic: the same input gives the same
  result, and all references change. Text that you type is not.
  - Python AST: `ast_refactor` (`op`:
    `rename`|`move`|`move_file`|`signature`|`extract`|`inline`|`imports`;
    `path`, `symbol`?, `to`?, `lines`?, `params`?). Same code pattern in many
    places: MUST use `ast_restructure` (`pattern`, `goal`, `paths`?).
  - If an AST task still fails after the step in its message, or its result is
    wrong, MUST use `aider_edit`. MUST NOT use `sed` or your own script.
- Other edits: `aider_edit` (`@blocks`, `autofix`?).
- One short string: `text_replace`
  (`edits: [{path, old_text, new_text, replace_all?}]`, `autofix`?).
- New file: `copy`. Delete: `file` with `"state": "absent"`.
- `autofix: true` fixes the imports (Python, Go) or formats the file (JS/TS).

**`aider_edit`**

- MUST write the file path above each chunk. If a chunk matches more than once,
  add a limiting range `path:START-END` that contains one match (or its exact
  first and last line).
- SEARCH line MUST be whole, unless it's the chunk's one unique prefix ending
  with `...`.
- SHOULD NOT type more than 5 lines that exist already. Use `...name` in SEARCH
  to capture and paste `...name` in REPLACE (omitting a named capture is an
  error). Use bare `...` or `...deleted` in SEARCH to delete skipped lines.

**JSONL**

- One JSON task per line. Long text: `<<< @name` … `>>> @name`, bound with
  `"@key": "name"`. Use another heredoc delimiter (e.g. `<<'AAAH_EOF'`) if the
  text contains a `JSONL` line.
- Ansible task keywords go beside the action: `register`, `when`,
  `changed_when`, `loop`, `vars`.
- `{{ name }}` is filled in if `name` comes from `loop`, `vars`, `register`,
  `set_fact`, or `-e`. Other `{{ }}` and raw blocks stay literal.

**After an error**

- MUST do the step that the message gives. MUST NOT send tasks again that show
  `changed`.
- `aaah undo` restores the last batch, but not `file`, `command`, or `shell`.

One-batch example:

```bash
aaah <<'JSONL'
<<< @b
pkg/cli.py
<<<<<<< SEARCH
def run_build(args):
...body
    return err
=======
def run_build(args):
...body
    return f"build: {err}"
>>>>>>> REPLACE

pkg/util.py:80-110
<<<<<<< SEARCH
    return None
=======
    return err
>>>>>>> REPLACE
>>> @b
<<< @content
# Note
>>> @content
{"copy": {"dest": "docs/note.md", "@content": "content"}}
{"file": {"path": "old.txt", "state": "absent"}}
{"aider_edit": {"@blocks": "b", "autofix": true}, "register": "ed"}
{"shell": "just lint && just test", "when": "ed.changed", "changed_when": false}
{"text_replace": {"edits": [{"path": "README.md", "old_text": "v1", "new_text": "v2"}]}}
{"ast_refactor": {"op": "rename", "path": "pkg/cli.py", "symbol": "run_build:out", "to": "out_path", "docs": true}}
{"ast_refactor": {"op": "signature", "path": "pkg/cli.py", "symbol": "run_build", "params": {"add": [{"name": "dry_run", "default": "False"}]}}}
{"ast_restructure": {"pattern": "old_call(${a}, ${b})", "goal": "new_call(${b}, ${a})", "paths": ["pkg/"]}}
JSONL
```
