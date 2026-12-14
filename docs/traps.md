# Why `aaah` Uses JSONL + `<<< @name` and `text_replace`

`aaah` separates **transport** (getting literal code from the agent into the
runner) from **editing semantics** (applying code changes safely).

## 1. Why `text_replace` over `ansible.builtin.replace`, `lineinfile`, and `blockinfile`

Named raw blocks (`<<< @name`) only solve transport. They do not fix the
builtin Ansible module traps for source-code editing:

| Trap in Ansible builtins | What happens on source code | What `text_replace` does instead |
| --- | --- | --- |
| **`replace` is regex, not literal** | `()`, `[]`, `{}`, `.`, `*`, `+`, `?`, `\`, and `$` in code break or mis-match; `replace:` also interprets `\1` and `\\` backreferences. | Literal byte-for-byte match. |
| **Silent 0-match no-op** | A 1-space typo in `replace` exits `ok=1, changed=0` with no error. | Fails loudly with closest-window diff and uniform indent-shift repair. |
| **Silent multi-match** | `replace` rewrites every occurrence without warning. | Fails loudly on 2+ matches unless `replace_all: true` is explicit. |
| **No auto-validation, autofix, or undo** | `replace` needs a manual `validate:` shell command and has no undo ring or import autofix. | Auto-validates `.py`, `.go`, `.json`, `.yml`, `.xml`, `.svg`, and `.ini` before write, supports `autofix`, and records `aaah undo`. |
| **Speed and batching** | Builtins run one task/module per edit. | Runs in-process and applies all edits to a file in memory before one atomic write. |
| **`lineinfile` and `blockinfile` shapes** | `lineinfile` is single-line regex; `blockinfile` injects `# BEGIN ANSIBLE MANAGED BLOCK` markers into source files. | Multi-line literal edits with zero comment markers. |

## 2. Why JSONL + `<<< @name` over YAML

`<<< @name` … `>>> @name` (bound to any key via `"@key": "name"`) removes both
the indented YAML block trap (`|2` / `!unsafe`) and the giant escaped JSONL
line trap. For the remaining short task lines, JSONL still beats YAML:

1. **`@key` is illegal unquoted in YAML.** `@` is a reserved YAML indicator, so
   `@content: shim` is a YAML syntax error unless quoted (`"@content": shim`).
   JSON keys are always quoted.
2. **No YAML scalar traps.** Unquoted `: `, `yes`/`no`/`on`/`off` booleans, and
   nested indent drift under `edits:` cannot occur in JSONL.
3. **Exact error locality and fewer tokens.** Each JSONL line is short (~80–120
   chars of metadata and `@key` refs) and reports exact line, column, and
   `near:` context on parse errors.

## Summary

- `<<< @name` … `>>> @name` + `"@key": "name"` solves **transport** (zero
  nested escaping, short JSONL headers, works with `--verify` and `--retry`).
- `text_replace` solves **editing semantics** (literal match, fail-loudly on 0
  or 2+ matches, indent repair, pre-write validation, autofix, and undo).
