# Traps `aaah` Solves (Transport, Editing, Whitespace, and Naming)

`aaah` separates **transport** (moving literal code from the agent into the
runner without escaping) from **editing semantics** (applying code changes
safely, idempotently, and with zero guessing).

## Traps that Lead to the Current `aider_edit` Design

These traps come from the design and test work of 2026-12-18. The rules are in
[goals/aider_edit_v2/facts.md](../goals/aider_edit_v2/facts.md). **Where** says
if the answer is in the `engine`, or if the `trial` by a human must still check it.

### What the agent reads

| Trap | What goes wrong | Design answer | Where |
| --- | --- | --- | --- |
| **Syntax that the prompt must teach** | Verbs and parameters (`SPAN`, `partial=`, `as=`) cost tokens in each session. An agent does not use what the snippet does not show. | Use marks that agents already write or read: `...`, `path:20-45`. One bullet, one example. | engine |
| **"Models are trained on this"** | We said this about `...` in Aider blocks. It is only a hidden fallback in the parser, not in its docs or prompt. | A human runs a model test ([trial.md](../goals/aider_edit_v2/trial.md)). | trial |
| **An error that only complains** | "There 2 times; it must be there once" gives no line. The agent guesses and tries again. | Each error gives the text to write. Rare rules are in errors, not in the prompt. | engine |
| **An error for a valid edit** | If each unknown mark is an error, an agent cannot write a Python stub. | Error only when text would be lost. Otherwise write it, and print a note. | engine |

### Which text is selected

| Trap | What goes wrong | Design answer | Where |
| --- | --- | --- | --- |
| **Typing long text again** | Cut lines, forgotten lines, and two copies of each moved line. | Skip and capture with `...`, also for the rest of a long line. | engine |
| **Line numbers alone** | The file moved by one line, and the edit changes the wrong lines silently. | The text must match. Numbers only choose between matches. | engine |
| **Common last lines** (`return x`, `}`) | If each later one counts as a match, only 77% of long Python functions and 9% of Go functions have one match. | The chunk ends at the first match. Later ones do not count. | engine |
| **An engine that understands code** | We used indentation to find the end of a function. A comment at column 0 then hid lines, a decorator gave an error, and the rule was different for Go, C, and Markdown. | Compare text only. No functions, no indentation, no language. | engine |
| **Old last line** | It is not where the agent thinks, but further down. The edit takes all lines up to it. | Print the skipped lines and their number. `aaah undo` restores them. | engine |
| **Text that the agent did not read** | The skipped part is not what the agent expects. | Print each skipped range and what happened to it. `aaah undo` restores it. | engine |
| **A search that stops early** | It stops after N matches, does not see the next place, and silently changes the first one. | Find all places. A speed limit is a test, not a cut-off. | engine |
| **An end line that is there two times** | The agent can mean the second one. | The first one is the end. See below. | engine |

#### Where a chunk ends

The agent writes `def a():`, then `...`, then `return self.new()`:

```python
def a():                     # L1
    val = read()
    if not val:
        return self.new()    # L4: the chunk ends here
    try:
        return load(val)
    except BadSignature:
        return self.new()    # L8
```

The chunk is L1-4. A skip ends at the **first match** of the lines after it. It is a
patch, so it sees lines of text. It does not see a function, its end, or indentation.

The other rules are traps:

| Rule | What goes wrong |
| --- | --- |
| **Take the last match** | It goes to the end of the file. |
| **Stop at the end of the function** | The engine must understand code. It did this by indentation, and it was wrong. |
| **An error for a second match** | `}` and `return x` are in each file many times: 91% of 1,621 Go functions gave an error. |

For the end at L8, the agent has two ways:

- Give the range: `s.py:1-8`. The example in `AGENTS.md` shows this.
- Add a line of text: `    except BadSignature:` before the last line.

**The price:** an agent that means L8 and writes only the last line gets L4. This was so
for 3% of 2,901 long Python functions with one last line, 0.4% with two, and 0% of the Go
functions. The result can be valid Python, so no check finds it. The answer is a note, not
an engine that reads code. If the same last line is there again before the next chunk, the
note gives the path: `s.py:2-3: '...' deleted 2 lines. Later end? 'aaah undo', use s.py:1-8`.

#### Listed from head to tail, applied from tail to head

A patch is a set of disjoint chunks: no two of them share a line. The agent
lists them from head to tail, as it reads the file. The engine applies the last one
first. This is a core decision, not one of two correct ways: see lesson 10 in
[`rationale.md`](rationale.md). `test_v2_lesson_10_is_sealed` fails if the engine drifts
from it.

**The trap:** if the first chunk is applied first, it moves the lines below it. In the
example below, a first chunk that adds 3 lines moves `b()` from L5 to L8. Then the line
numbers of the next chunk are wrong, and it can write over other lines. A chunk that is
applied from the tail moves only lines that are finished.

**The second trap is too many errors.** An unnecessary error might cost one more turn,
and it teaches agents to give up on `aaah`. These two functions have the same body:

```python
def a():
    res = do_it()
    return to_json(res)

def b():
    res = do_it()
    return to_json(res)
```

A patch changes both. `return to_json(res)` is in the file two times, but "2 matches" is
a false claim. Matches count only in the **valid range** of a chunk: after the chunks
above it, and before the chunks below it.

| Chunk for `a()` | Chunk for `b()` | Result |
| --- | --- | --- |
| Full function | Full function | Clear |
| First line, `...`, last line | First line, `...`, last line | Clear |
| Only the two body lines | Full function | Clear: the first chunk ends before `b()` |
| Only the two body lines | Only the two body lines | Clear: two chunks, two places, one order |
| Only the two body lines | No chunk | Error: only the agent knows which body it means |

The rule has no special cases. If there is one way to put the chunks in the file from head
to tail with no overlap, the patch works. If there is more than one way, it is an error,
and no file changes.

**The price:** the order of the list has a meaning. If an agent lists two equal chunks in
the wrong order, each one changes the place of the other. Thus `aaah` says which one it
changed and what to do if it is wrong: `chunk #1 changed s.py:2-3. collision with
s.py:6-7. Option: 'aaah undo', edit and go again`. The same is so for a chunk for all of
`a()` and one more chunk for a line in it: the first one ends before the second one starts.

### What a mark means

| Trap | What goes wrong | Design answer | Where |
| --- | --- | --- | --- |
| **The mark is real text** | `...` is valid Python and normal prose. | It is plain text if the file has the same line at the matching place. In `REPLACE`, a mark that nothing captured is plain text. | engine |
| **Unrelated text changes the meaning** | A real `...` at another place in the file changes how a chunk is read. | Only the matching place decides. Other text can only cause an error. | engine |
| **The mark looks like code** | `@body` looks like a decorator (`@cache`). | `...body` | engine |
| **Marks matched by order** | An agent swaps two functions, and each one gets the body of the other. It is valid Python. | Two or more pasted captures need names. | engine |
| **Lazy forms** (`# ... existing code ...`) | No match, or a real comment in place of code. | An error in `SEARCH`, a note in `REPLACE`. | engine |

### Moves

| Trap | What goes wrong | Design answer | Where |
| --- | --- | --- | --- |
| **A delete that finds nothing** | It looks like "already deleted". With a typo, the code is then in both files, and the run passes. | Error, if there is no record of this exact edit. | engine |
| **Cut, but not pasted** | A forgotten paste or a typo in the name deletes the text. | A name that is never pasted is an error. `...deleted` confirms a delete. | engine |
| **Lines around the capture** | A capture has only the skipped lines. The first or last line is lost. | Error that shows the line. | engine |
| **A move that also changes the code** | A rule "keep the same first line" chunks a new name or a new indentation. | A new line in its place is enough. The first captured line goes to the column of the mark, and the other lines move with it. | engine |

### Order and second run

| Trap | What goes wrong | Design answer | Where |
| --- | --- | --- | --- |
| **Chunks that see earlier chunks** | Line numbers move, and a paste before its cut makes the text not unique. | Match each chunk with the file before the task. Apply from the last line to the first. | engine |
| **Chunks that share lines** | They can disagree about a line. | Overlap is an error. Near edits are one chunk. | engine |
| **Equal text at two places, clear only by its neighbors** | The edit is sent again after the file changed, and now it changes the other place. | The record says that the neighbors made it clear. Then equal text is not proof that the edit is open. | engine |
| **"The new text is already there"** | It is not proof. A typo in `SEARCH` passes when the same text is at another place. | Save the exact edit in the undo entry. | engine |
| **An edit that still matches after it is done** | "Add a line, keep the rest" adds the line again in the `--check` pass. | Check if `REPLACE` is already at this place. | engine |
| **One of two equal texts** | The first run deletes one, and the second run deletes the other. | Compare the hash of the file with the last edit. | engine |
| **A record that is too old** | The same batch is sent again after the text was changed back, and it is skipped silently. | Only the newest run that changed the file is proof. | engine |
| **A move inside one file** | Each chunk reports a change, but the final file is the same. The `--check` pass fails. | Compare the final bytes. | engine |
| **The file is written before the record** | After a stop or a partial write, the file is changed, but there is no proof and no undo. | Write the record first, with the hash before and after. In a move, write the file that loses text last. | engine |
| **One record per task** | A batch with 25 tasks removes its own first records, and `aaah undo` restores only the last task. | One record per run. | engine |
| **The newest record knows only the last change** | Task 2 fails, and the batch is sent again. The new record has only task 2, so task 1 looks new. | The new record also keeps the chunks that were already done. | engine |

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
  It passes as already done only when the newest run that changed this file has a
  record of the same edit.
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

## 7. `aaah undo` and Tools That Write the Files Themselves

`rope`, `gopls`, `rf` and the TypeScript service write the files, so there was no
record of them.

**Trap:** `text_replace` changes `a.py`, then `ast_refactor` renames `foo` to
`bar` in `a.py` and `b.py`. `aaah undo` restored only `a.py`, from before the
first batch. `b.py` still had `bar`, so the code was broken. An agent then used
more than half of its calls to repair it.

**What we do:** read the source files before an AST task, compare them after it
(also after an error), and record each file that is different.

**Known gap:** `aaah undo` does not restore `file` (also `state: absent`) or shell
commands. It goes back to the last batch that it recorded, not to the last batch
that ran.

## 8. `rope` Moves That Broke Imports

`rope` 1.16 has no option for these, and its master branch has no fix
(`docs=True` is only for rename and inline). `rope` 0.19 was correct for `__all__`:
PR #374 (0.20) broke it, see
[rope#1033](https://github.com/python-rope/rope/issues/1033). Open PRs #960 and #877
fix a part of the rest: with them and our change, 72 of 187 moves still break the old
file, with `_Move` 5 do. `_Move` in
`rope_refactor.py` corrects the result of `rope` with the functions of `rope`.

| Trap | What we do |
| --- | --- |
| The old file has `__all__`: `rope` imports it into the new file, and then keeps each name in it. The two files import each other. | Keep only `get_used_imports`. |
| `__all__` still has the moved name, so `from old import *` fails. A rename has the same fault. | Remove or rename it in `__all__`. |
| `from old import x as y`: `rope` does not see the uses of `y`. | Import `x as y` from the new file. |
| The two files really need each other: `from old import x` cannot load. | `import old` and `old.x`. If the new file needs `x` to load, stop: `Move x to new.py first`. |
| `from .old import x` stays in other files. `rope` sees only the full name. | Remove it. Keep a re-export (`__init__.py` or `__all__`). |
| `from __future__` lands below another import. | Put it first. |
| A private name that only the moved code uses stays, so the new file imports `_x` from the old one. | Move it too. It stays if other code needs it (also a test), or if its value has `__name__` or `__file__`. |
| The new file has another object with a name that the moved code uses: the code runs, but with the wrong object. | Stop: `Rename one of them first`. |
| `def g(f=f)`: `rope` sees only the parameter and loses `f`. | Stop: `Rename the parameter f first`. |

**Known gap:** `from m import *` can still lose a name.

## 9. Field Traps from the `aider_edit` v2 Run (`py2apk` `goals/ast-passes`, 2026-12-22)

Source: [`aaah-py2apk-report-2026-12-22.md`](../aaah-py2apk-report-2026-12-22.md)
(24 `aaah` calls, 26 files touched, `+1,750 / -412` lines).

All **5 failures** happened in the first 6 calls (calls 1–6: **83% failure rate**).
After the agent learned the real rules from `aaah` errors, calls 7–24 had **0 failures**
(**18/18 = 100%** first-try pass).

### New Traps Created by `aider_edit` v2 and Its `AGENTS.md` Snippet

| Trap | Count / Impact | What goes wrong | Root cause |
| --- | --- | --- | --- |
| **Example-primed `:START-END` on unique chunks** | 3/5 failures (60%): calls #1, #3 (4 chunks), #5 | Agent adds an approximate `:START-END` window (`12-20`, `74-78`) to chunks that are already unique. `aaah` treats `:START-END` as an exact first/last line pin, so it rejects the chunk and writes 0 files. | `AGENTS.md` prose says "if a chunk matches more than once", but its one example shows `pkg/cli.py:20-45` on a unique function. Models copy the example over the prose. Error text (`Write the path as one of: file:15-20`) also keeps reinforcing `:START-END` instead of saying to omit it when there is 1 match. |
| **Named `...name` used for deletion** | 1/5 failures (20%): call #4 | Agent writes `...body1` / `...body2` in `SEARCH` and omits them from `REPLACE` to delete code. `aider_edit` rejects unpasted named captures to prevent accidental data loss. | `AGENTS.md` says *"A `...` in SEARCH that REPLACE does not paste deletes what it skips."* That blurs bare `...` (delete) with `...name` (capture, MUST paste). |
| **`&&` in Ansible `command` instead of `shell`** | 1/5 failures (20%): call #2 | Agent passes `just jasmin-snapshot && just jasmin-diff` to `command`. Ansible `command` runs without `/bin/sh`, so `&&` becomes an argument to `just`. | Agent used `command` instead of `shell` (`shell` works in `aaah`; verified with `{"shell": "echo a && echo b", "changed_when": false}`), and `AGENTS.md` only showed `command`. |
| **Unscoped batching rule vs parallel subagents** | Behavioral (multi-file bias) | Coordinator packs 5–7 files across disjoint modules into one serial `aaah` call instead of delegating to parallel subagents. | `AGENTS.md` says *"MUST put all file changes in one batch"* without scoping it to one agent's own edits. |
| **Heredoc delimiter collision (`JSONL` inside `<<'JSONL'`)** | Post-goal write incident (reverted by `aaah undo`) | Writing docs or reports that contain a `aaah <<'JSONL'` example has a bare `JSONL` line inside the payload. Bash closes the outer heredoc early and runs the example block against the repo. | `AGENTS.md` teaches one fixed heredoc delimiter (`<<'JSONL'`) with no note to pick another delimiter when the payload contains `JSONL`. |
| **Zero adoption of AST ops and `--retry`** | 0 uses of `ast_refactor`, `ast_restructure`, `--retry` | Agent fell back to direct bash after Failure #2 instead of `--retry --from-failed`, and did all refactors with `aider_edit`. | Repeats Section 6 Traps A–C: fixing `last.jsonl` feels heavier than running a command directly, and `aider_edit` has lower schema friction than AST ops. |

### Pattern Summary and Root Cause

- **Front-loaded failure pattern (first-contact tax):** 100% of failures occurred in the first 6 calls, followed by an 18/18 clean streak. Once the agent's mental model matched the engine, atomic preflight, exact line diagnostics, and bare `...` deletions worked without a single failure or partial write.
- **Root cause:** Adding stricter safety rails (`:START-END` exact-span validation, unused `...name` capture rejection) without aligning the **one canonical example** and **short prose** in `AGENTS.md` created a priming mismatch. Models imitate examples before prose, so showing `:20-45` on a unique chunk turned a rare disambiguation syntax into a default habit, while compressed ellipsis wording blurred delete (`...` / `...deleted`) with capture (`...name`).
