# Traps `aaah` Solves (Transport, Editing, Whitespace, and Naming)

`aaah` separates **transport** (moving literal code from the agent into the
runner without escaping) from **editing semantics** (applying code changes
safely, idempotently, and with zero guessing).

## 1. Why Not `ansible-playbook /dev/stdin`?

| Trap in `ansible-playbook /dev/stdin` | Failure mode | How `aaah` fixes it |
| --- | --- | --- |
| **`playbook_dir` is `/dev`** | Relative paths, local roles, and lookups resolve against `/dev`. | Stages stdin outside the repo while keeping `cwd` intact. |
| **Verbose output** | Multi-screen ASCII banners waste hundreds of context tokens per call. | `agent_md` emits one line (`changed N, ok N, skipped 0, failed 0`) on clean runs. |
| **Lost stdin on failure** | One missed edit forces the agent to re-emit the whole multi-file batch. | Saves failed batches in `$XDG_STATE_HOME/aaah` for `aaah --retry --from-failed`. |
| **No undo or pre-write validation** | Partial writes pollute `git status`; syntax errors surface only in CI. | Validates `.py`/`.go`/`.json`/`.yml`/`.xml`/`.svg`/`.ini` before atomic write and records an external `aaah undo` ring. |
| **Cold startup per call** | Importing Ansible and forking a module per edit adds seconds per batch. | In-process action plugins, startup cache (`aaah_workarounds.py`), and a warm local daemon with `inotify` auto-exit. |

## 2. Why `aider_edit` and `text_replace` over Stock `replace`, `lineinfile`, `blockinfile`, and `ansible.posix.patch`

Named raw blocks (`<<< @name`) only solve transport. They do not fix stock
Ansible module traps for source-code editing:

| Trap in stock Ansible modules | What happens on source code | What `aaah` does instead |
| --- | --- | --- |
| **`replace` is regex, not literal** | `()`, `[]`, `{}`, `.`, `*`, `+`, `?`, `\`, and `$` break or mis-match; `replace:` expands `\1` and `\\`. | `text_replace` matches exact literal bytes. |
| **Silent 0-match no-op** | A 1-space typo in `replace` exits `ok=1, changed=0` silently. | Fails loudly with closest-window diff and uniform indent-shift repair. |
| **Silent multi-match** | `replace` rewrites every occurrence without warning. | Fails loudly on 2+ matches unless `replace_all: true` is explicit on `text_replace`. |
| **`lineinfile` / `blockinfile`** | Single-line regex or injects `# BEGIN ANSIBLE MANAGED BLOCK` markers into source files. | Multi-line literal edits with zero comment markers. |
| **`ansible.posix.patch` traps** | Requires a `.patch` file (`src:`), breaks on LLM `@@ -a,b +c,d @@` line-count math, leaves `.orig`/`.rej` files, and bypasses syntax checks and `aaah undo`. | `aider_edit` runs in-process with exact context matching, pre-write validation, and `aaah undo`. |
| **Unified-diff leading-space shift** | Adding ` ` before every context line turns 4-space Python into 5-space and Go `\t` into ` \t`, and Markdown `---`/`@@` lines collide with diff headers. | `aider_edit` uses verbatim Aider `SEARCH/REPLACE` blocks (zero prefix shift, zero `@@`/`---` headers). |
| **Pre-trained module name collision** | Overriding `patch` triggers agents' `ansible.posix.patch` training (`src:`/`strip:`). | Leaves `patch` untouched; names the task `aider_edit` to trigger Aider `SEARCH/REPLACE` pretraining cleanly. |

## 3. Why Two Orthogonal Tasks (`aider_edit` vs `text_replace`) Instead of One Overloaded Task

Cramming both `edits` and `@blocks` into `text_replace` created option-scope
traps (`does replace_all apply to blocks?`, `does JSON path override block
paths?`, `can both be passed at once?`). Splitting them follows "one obvious
way":

- **`aider_edit` (`@blocks`, `autofix`?)**: multi-line, full-line Aider
  `SEARCH/REPLACE` blocks with the file path always on the line above each
  block. Never accepts `replace_all` or a second `path` parameter. Empty
  `SEARCH` creates a missing file idempotently; empty `REPLACE` deletes exact
  lines with no stray blank line.
- **`text_replace` (`edits: [{path, old_text, new_text, replace_all?}]`, `autofix`?)**:
  exact byte-substring edits for mid-line tokens, `replace_all: true`, or files
  that contain literal `=======` conflict markers.

## 4. Whitespace and Line-Ending Traps Handled in the Engine

Rather than adding fragile warnings to `AGENTS.md`, `_apply_one` absorbs
harmless whitespace differences while staying strict on ambiguity:

- **CRLF (`\r\n`) preservation:** When a file uses CRLF and the edit uses LF,
  `aaah` matches on LF and writes back in the file's original CRLF.
- **No trailing newline at EOF:** Full-line `SEARCH` blocks match the final
  line cleanly even when the target file omits a trailing `\n`, preserving the
  file's EOF style.
- **Uniform indentation shifts:** `_repair_indent` fixes uniform tab/space or
  indent-level drift when stripped lines match uniquely.
- **Balanced conflict markers:** `aider_edit` rejects unbalanced `<<<<<<<`,
  `=======`, or `>>>>>>>` lines with a clear pointer to `text_replace`.

## 5. Why JSONL + `<<< @name` over YAML (and Why `AGENTS.md` Omits YAML)

`<<< @name` … `>>> @name` (bound via `"@key": "name"`) removes both the
indented YAML block trap (`|2` / `!unsafe`) and giant escaped JSON strings:

1. **`@key` is illegal unquoted in YAML.** `@` is a reserved YAML indicator, so
   `@content: shim` fails unless quoted. JSON keys are always quoted.
2. **No YAML scalar traps.** Unquoted `: `, `yes`/`no`/`on`/`off` booleans, and
   nested indent drift under `edits:` cannot occur in JSONL.
3. **Exact error locality and fewer tokens.** Each JSONL line is short and
   reports exact line, column, and `near:` context on parse errors.
4. **One obvious way in `AGENTS.md`.** `aaah` keeps YAML support internally for
   compatibility, but `AGENTS.md` advertises only JSONL + `<<< @name` so agents
   never waste tokens choosing or trip on YAML quoting.
