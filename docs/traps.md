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
- **`SEARCH` text with a typo or stale lines:** When the old text is missing,
  the edit fails loudly, even if the new text is already somewhere in the file.
  It passes as already done only when the undo history has a record of the same
  edit, or in the `--check` pass.
- **Moves inside one file:** The result is `changed 0` when the final bytes
  equal the original bytes, so a finished move passes the `--check` pass.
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

## 6. Field Traps from Multi-Agent Compiler Runs (`py2apk` Audit)

Raw session telemetry is in `py2apk.jsonl` (not in this repo; 25 lines: 1
session summary + 24 `aaah` invocations).

### Context

A ~9-minute multi-agent run in `py2apk` (a Python-to-Jasmin/Android compiler)
orchestrated **10 agents**: 1 parent coordinator, 5 goal-review subagents, and
4 isolated worktree implementation delegates across 5 compiler/stdlib goals
(`byte-slice`, `bytes-text`, `gzip-decompress`, `print-call`, `function-import`,
190 tests passing).

- **24 `aaah` calls** executed **73 file operations (89 hunks/creates)** with
  **0** built-in `edit_file`/`write_file` calls (**22/24 = 91.7%** first-try
  pass).
- Across a 9-minute multi-agent compiler run, a few extra wrapper tokens on a
  small edit are noise. The real costs show up in **multi-file batch recovery**
  and **unused AST operations**.

### Trap A: Partial-Commit Mid-Batch Failure and Unused `aaah --retry`

**What happened (`py2apk.jsonl` rows 2–4, `parent`):**
The coordinator sent one 7-file `aider_edit` batch (`docs/covered.md`,
`docs/not-covered.md`, and 5 `goals/*/plan.md` files).

1. `docs/covered.md` matched and was **committed to disk**.
2. Block #2 on `docs/not-covered.md` failed (`exit 2`) because `aider_edit` is
   full-line and the target sentence lived inside one long wrapped line
   (`choose. A tuple value is rejected. ... A set literal`).
3. `aaah` printed `(already committed: docs/covered.md; retry only the failed
   block)` and saved `last.yml` for `aaah --retry`.
4. The agent did **not** run `aaah --retry` (**0** `--retry` calls in the whole
   session). It re-sent a new 6-file `aider_edit` batch, which then hit block #4
   in `docs/not-covered.md` on the exact same wrapped-line trap — a second
   failed turn before succeeding on turn 3.

**Why agents skip `aaah --retry` on `SEARCH` mismatches:**

- `aaah --retry` replays the saved `last.yml` unchanged. It helps after a
  transient error or external fix, not when a `SEARCH` block itself is wrong.
- Fixing `last.yml` directly requires editing a file outside the repo, which
  conflicts with `AGENTS.md` rules forbidding ad-hoc scripts and built-in edit
  tools. So re-sending a fresh `aaah <<'JSONL'` batch is the only sanctioned
  path.
- Stopping on the first failing block inside `aider_edit` hides later failing
  blocks in the same batch (block #4 was invisible until block #2 was fixed),
  turning one multi-file mismatch into N serial retries.

**Proposed fixes:**

1. **Engine — Preflight all blocks in `aider_edit` before writing any file:**
   Match every `SEARCH` block in `@blocks` against current file contents first.
   If any block fails, write **nothing** (zero partial-commit state) and report
   **every** failing block with its closest-match diff in one response. That
   collapses N serial retries into 1 and lets the agent fix and resend cleanly.
2. **Engine — Mid-line substring hint:** When a 1-line `SEARCH` block fails
   full-line matching but appears verbatim as a substring of one line (common in
   Markdown prose), print an explicit hint (`found as mid-line substring on
   L81; include full line or use text_replace`).
3. **`AGENTS.md` wording:** State clearly that `aaah --retry` is for transient
   or environment failures; for a bad `SEARCH` block, fix the block and re-send
   (or use `text_replace` for mid-line prose edits).

### Trap B: Zero Adoption of `ast_refactor` / `ast_restructure` Despite `SHOULD`

**What happened (`py2apk.jsonl` summary):**
Across 10 agents and 50 task invocations (`copy: 30`, `aider_edit: 20`),
`ast_refactor` and `ast_restructure` were used **0 times**. Even
`impl:bytes-text+print-call` — which extracted 3 helper functions out of
`_bytes_decode_mode`, `_builtin_call_body`, and `_builtin_result_body` to cut
cyclomatic complexity (`21->7`, `24->8`, `31->4`) — used `aider_edit` instead
of `ast_refactor(op="extract")`.

**Why agents defaulted to `aider_edit` and `copy`:**

1. **Task mix:** Most operations were Markdown plans/docs, new files, or small
   feature additions (dict rows, set elements, new methods) where `rename`,
   `move`, `inline`, and `extract` do not apply.
2. **Coupled feature + refactor passes:** When `impl:bytes-text+print-call`
   extracted helpers, it also added new `print` lowering and UTF-8 alias logic
   in the same file. `aider_edit` applied both in one atomic batch. Using
   `ast_refactor(op="extract")` would require splitting into two passes because
   line numbers (`lines`) shift when mixed with other edits in the same file.
3. **Schema uncertainty under the `no --help` rule:** See Trap C below.

**Proposed fixes:**

1. **`AGENTS.md` wording:** Scope the `SHOULD` rule to **pure mechanical
   refactors** (cross-file `rename`, `move` symbol/file, `signature`, or
   `extract` on an untouched block) rather than coupled feature+refactor edits.
2. **Engine + `AGENTS.md` schema:** Pair with the Trap C fixes below.

### Trap C: Schema Uncertainty Under the `no --help` Rule

**What happened:**
`AGENTS.md` forbids discovery commands (`Agents MUST NOT run aaah --help,
aaah --roles, or aaah --version; this section is complete`), yet lists optional
parameters without their exact JSON types or examples:

- `ast_refactor` lists `lines?` and `params?`, but does not show whether
  `lines` is `[10, 20]` or `"10-20"` (or 1-based inclusive), nor the shape of
  `params` for `signature` or `to` for `extract`.
- `ast_restructure` lists `pattern`, `goal`, `paths?` with no example of
  `pattern` / `goal` syntax.
- `AGENTS.md` shows only one AST example (`op: "rename"`).

**Generalization:**
When a prompt forbids `--help` and claims its summary is complete, any op or
parameter whose exact JSON shape is not shown by example becomes a **dead
feature**. A rational agent will not gamble a failed call on an unverified
schema when `aider_edit` has 100% certain syntax.

**Proposed fixes:**

1. **`AGENTS.md` contract:** Treat the `AGENTS.md` snippet as the complete
   schema contract. Include exact JSON types or a one-line example for every
   advertised op (`extract` with `lines`, `signature` with `params`,
   `ast_restructure` with `pattern`/`goal`). Drop any op from the `AGENTS.md`
   list that is not shown by example.
2. **Engine — Forgiving input shapes + self-documenting errors:** Accept
   common shapes (`"10-20"` and `[10, 20]` for `lines`; list or comma-string
   for `params`), and on schema error print a 1-line valid JSON example for
   that op.
