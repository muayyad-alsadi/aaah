# Roadmap

## Errors give the next step

An error, warning, or note MUST give the next step that fixes it (see
`AGENTS.md`). These failures do not do this yet.

### `text_replace`: `old`/`new` with text

In `text_replace`, `old` and `new` are file paths. `old_text` and `new_text`
are the text. If an agent puts text in `old`, `aaah` opens the text as a file.

Task:

```json
{"text_replace": {"edits": [{"path": "a.py", "old": "x = 1", "new": "x = 2"}]}}
```

Now:

```
[Errno 2] No such file or directory: 'x = 1'
```

Next:

```
a.py: old is a file path, and 'x = 1' is not a file. For text, use old_text and new_text
```

Where: `_load_edit_bytes` in `aaah/fast.py`. Cut a long value to about 30
characters.

### Ansible builtin modules

Ansible writes the message for its own modules (`file`, `lineinfile`,
`command`, and `copy` when aaah's fast path does not take it). The `agent_md`
callback (`aaah/ansible_callback_plugins/agent_md.py`) prints every failure,
so it can add the next step. Use one short table of message patterns. A
failure that matches no pattern prints as it does now.

| Task | Message now | Next step to add |
|---|---|---|
| `lineinfile` on a missing file | `Destination nope/b.txt does not exist !` | `Create it first, or add "create": true` |
| `file` with `"state": "file"` on a missing file | `file (c.txt) is absent, cannot continue` | `To create it, use "state": "touch"` |
| `file` with no `path` | `missing required arguments: path` | `Add path to the task` |
| `copy` with `contnt` (a typo) | `src (or content) is required` | `Unknown key contnt. Use content or src` |

The last row needs the task's keys, not only the message: the callback has
them.

Example:

```json
{"lineinfile": {"path": "nope/b.txt", "line": "x"}}
```

Now:

```
> rc 257: Destination nope/b.txt does not exist !
```

Next:

```
> Destination nope/b.txt does not exist. Create it first, or add "create": true
```
