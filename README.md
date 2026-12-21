# aaah — AAAH as a Harness

`aaah` (AAAH as a Harness, a recursive acronym) wraps `ansible-core` into a
fast, atomic file-editing, validation, and AST refactoring harness for AI
coding agents — and works just as well directly in your terminal.


## Background

Several teams independently found that giving a coding agent a `bash` shell
beats large custom toolboxes:

- [Freehand: The Bitter Lesson Comes to Agent Harnesses](https://arxiv.org/html/2612.02442v1) (Microsoft Research)
- [Is Bash All You Need?](https://arxiv.org/html/2609.11999v1) (Microsoft & CMU)
- [I deleted 90% of my harness (And It Got Better)](https://www.youtube.com/watch?v=AnUH-wLTizU) (Philipp Schmid, Google DeepMind)

Look closely at what agents do inside a bash-only harness: they keep writing
throwaway `python3 <<'PY'` scripts to edit files. Those ad-hoc scripts are
imperative, non-idempotent, unvalidated before writing, and leave partial edits
on disk when a match fails halfway through.

`aaah` replaces ad-hoc inline scripts with one planned, pre-validated,
idempotent Ansible task batch per chore. It builds on existing Ansible modules
(`copy`, `file`, etc.) that frontier models already know and were trained on,
plus a small set of source-code roles we had to add:

- **`text_replace`**: exact byte-substring edits (with `replace_all`,
  pre-write syntax checks, import autofix, and undo) instead of regex
  `replace`.
- **`aider_edit`**: patch-style multi-line edits using Aider `SEARCH/REPLACE`
  blocks (zero JSON escaping, zero unified-diff indent shift or `@@` count
  traps, CRLF and EOF safe).
- **AST refactoring roles**: unified `ast_refactor` and `ast_restructure`
  roles for deterministic AST refactors (renames—including local variables—moves,
  signature changes, imports, and pattern rewrites) across Python (`rope`), Go
  (`gopls`, `gofmt -r`, `rf`), and JS/TS (`typescript`) — updating every
  reference in scope reliably instead of relying on an LLM to find them.

## Install

Install `aaah` once for Python, Go, and JS/TS support:

```bash
pip3 install aaah
```

### Go Tools

Go AST tasks use `gopls`, `goimports`, and `rf`. When you run `aaah --init`
in a Go repository (or `aaah --init golang`), `aaah` checks for missing tools
and prompts you to install them. If a tool is missing, `aaah` falls back to
`go run ...@version` (~1s extra per call).

### JS/TS Tools

JS/TS validation and `ast_refactor` use `node` and the `typescript` package.
For `autofix: true`, `aaah` runs your project's `format` script from
`package.json` or `justfile` (for example, `prettier --write` or
`biome check --write`). When you run `aaah --init` in a JS/TS repository
(or `aaah --init ts`), `aaah` checks for `node`, `typescript`, and a `format`
script.

## Using `aaah` on the Terminal (Without Agents)

You can pipe JSONL batches directly to `aaah` from bash, run dry runs with
diffs, retry from a failed task, or undo the last batch:

```bash
# Planned one-shot batch: create, multi-line Aider edit, substring edit, AST rename, delete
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
>>> @b
{"copy": {"dest": "docs/note.md", "content": "# Note\n"}}
{"aider_edit": {"@blocks": "b"}}
{"text_replace": {"edits": [{"path": "README.md", "old_text": "v1", "new_text": "v2"}]}}
{"ast_refactor": {"op": "rename", "path": "pkg/cli.py", "symbol": "run_build:out", "to": "out_path", "docs": true}}
{"file": {"path": "tmp/old.txt", "state": "absent"}}
JSONL

# Preview changes without writing
aaah --check --diff <<'JSONL'
{"text_replace": {"edits": [{"path": "README.md", "old_text": "v1", "new_text": "v2"}]}}
JSONL

# Resume a failed batch from the failed task (state is saved outside the repo)
aaah --retry --from-failed

# List or revert the most recent batch
aaah undo --list
aaah undo

# List bundled and project-local roles, or run a standard playbook file
aaah --roles
aaah site-playbook.yml
```

**Failure and commit mechanics:** Both `aider_edit` and `text_replace` default
to `atomic: true` (all-or-nothing preflight: every block or edit is matched and
syntax-checked in memory first, zero files are written if anything fails, and
every failing block or edit is reported in one pass). Pass `"atomic": false` to
opt into per-file commits. `aaah undo` restores all `aider_edit`, `text_replace`,
`copy`, `ast_refactor` and `ast_restructure` changes of one run (not `file` or
shell commands). On any failure, `aaah` saves the batch to
`last.jsonl` outside the repo; you can patch `last.jsonl` with `aaah` itself
(without clearing it) and run `aaah --retry --from-failed` to resume from the
failed task.

## Using `aaah` with Coding Agents

### 1. One-shot prompt (try it without editing your repo)

Point any coding agent at the bundled `agents-section.md` template for your
language:

```markdown
We have installed `aaah` agent tooling into `~/.local/bin/aaah`, use it for the next task

read PATH/TO/AGENTS-SECTION.md
```

Template paths inside this repo (or your installed package):
- Python: [docs/templates/python/agents-section.md](docs/templates/python/agents-section.md)
- Go: [docs/templates/golang/agents-section.md](docs/templates/golang/agents-section.md)
- JS/TS: [docs/templates/typescript/agents-section.md](docs/templates/typescript/agents-section.md)

Then you can ask your agent

> Audit this session from its start, and report if `aaah` agent tooling
> was a net positive or a net negative
> compared to typical harness tooling (like edit files).

### 2. Wire it permanently into a project (`aaah --init`)

Run `aaah --init` in the root of your repository. It updates `AGENTS.md` and
creates `docs/agents/ansible.md` idempotently using `aaah` itself:

```bash
# Auto-detects languages by source file count (ordered by importance)
aaah --init

# Or select one or more languages explicitly
aaah --init python
aaah --init golang
aaah --init typescript
aaah --init python,ts
aaah --init go,ts

# Leave out the AST tasks (`ast_refactor`, `ast_restructure`)
aaah --init no-ast
aaah --init python,no-ast
```

Then start or refresh your agent session with one short message:

```text
we have installed updated `aaah` agent tooling, read AGENTS.md and respond with understood
```

## Why Not `ansible-playbook /dev/stdin`?

Running stock `ansible-playbook /dev/stdin` looks simple on paper, but hits
several immediate traps for coding agents:

| Trap in `ansible-playbook /dev/stdin` | What `aaah` adds |
| --- | --- |
| **`playbook_dir` becomes `/dev`.** Relative paths, local roles, and file lookups break because Ansible resolves relative to `/dev/stdin`. | Materializes stdin outside the repo while keeping `cwd` as the working directory. |
| **Verbose ASCII output burns tokens.** Stock Ansible prints multi-screen play banners and per-task JSON on every call. | `agent_md` callback emits one BPE-friendly line (`changed N, ok N, skipped 0, failed 0`) on clean runs; full logs appear only on errors, skips, diffs, or warnings. |
| **High retry cost.** When `/dev/stdin` fails on task 4 of 6, stdin is gone and the agent must re-emit thousands of output tokens. | Saves the batch in external state (`$XDG_STATE_HOME/aaah`) so `aaah --retry --from-failed` resumes cheaply, and records an external `aaah undo` ring (keeping `git status` clean). |
| **YAML header and escaping traps.** Needs `- hosts: localhost`, `connection: local`, `!unsafe`, `|2`, and unquoted `: ` / `{{ }}` workarounds. | Accepts concise JSONL + `<<< @name` raw blocks (`"@key": "name"`), wraps literal `{{ }}`/`${{ }}` automatically, and never requires a play header. |
| **Slow cold startup and subprocess per edit.** Forking Python modules for every small edit adds seconds per batch. | Runs `copy`, `aider_edit`, `text_replace`, and AST roles in-process, caches Ansible startup work (`aaah_workarounds.py`), and uses a warm local daemon with `inotify` auto-exit. |
| **No automatic idempotency or syntax gate.** Broken code reaches disk and is caught minutes later in tests or CI. | Auto-validates `.py`, `.go`, `.js`, `.ts`, `.tsx`, `.jsx`, `.json`, `.yml`, `.xml`, `.svg`, and `.ini` before atomic write, then runs an in-process `--check` verification pass (`exit 2` on drift). |

## Why Custom Roles Instead of Stock `replace` or `patch`?

Stock Ansible text modules were designed for config files, not source code:

- **`ansible.builtin.replace`** uses regexes (code characters like `()`, `[]`,
  `{}`, `.`, `*`, `\`, `$` break or expand `\1` backreferences), exits `ok`
  silently on a 0-match typo, and rewrites every match without warning.
- **`lineinfile` / `blockinfile`** are single-line regex or inject
  `# BEGIN ANSIBLE MANAGED BLOCK` comments into source files.
- **`ansible.posix.patch`** requires a separate `.patch` file (`src:`), fails
  frequently on LLM `@@ -a,b +c,d @@` line-count arithmetic, drops
  `.orig`/`.rej` clutter on failure, bypasses pre-write syntax checks and
  `aaah undo`, and unified diffs add a leading ` ` prefix that shifts
  Python/YAML/Go indentation.
- **No name collisions, one obvious way:** Rather than overriding `patch`
  (which collides with agents' `ansible.posix.patch` training) or overloading
  one task with conflicting flags (`replace_all` vs multi-line blocks), `aaah`
  provides two orthogonal literal-edit tasks plus language AST roles:
  - **`aider_edit`** (`@blocks`, `autofix`?): full-line Aider
    `SEARCH/REPLACE` blocks with the file path above each block. Zero JSON
    escaping, zero leading-space shift, empty `SEARCH` creates a file, empty
    `REPLACE` deletes lines, and CRLF + EOF line endings are preserved.
    `...name` skips and captures long text, so an agent can keep, move, or
    delete it without typing it again. A skip ends at the first match of the next
    line; `path:START-END` gives another place. It is a patch: it compares text,
    and it does not look at functions or indentation. The chunks of a file are
    disjoint, listed from head to tail and applied from tail to head. Each one
    is matched with the file before the task, so an edit never moves the lines
    of another chunk. Matches are counted between the chunk above and the chunk
    below, not in the file.
  - **`text_replace`** (`edits: [{path, old_text, new_text, replace_all?}]`,
    `autofix`?): exact byte-substring edits for short inline replacements,
    `replace_all: true`, or files containing literal conflict markers.
    As in `aider_edit`, each edit is matched with the file before the task, and
    the edits are applied from tail to head. Their order in the list is free.
  - **AST refactoring roles**: unified `ast_refactor` and `ast_restructure`
    roles for Python (`rope`), Go (`gopls`, `gofmt -r`, `rsc.io/rf`), and
    JS/TS (`typescript`) perform deterministic AST refactors (renames—including
    local variables—moves, signature updates, and pattern rewrites) so every
    reference and import in scope updates cleanly, instead of giving the LLM a
    second way to do edits like `extract` that `aider_edit` handles better.

See [docs/traps.md](docs/traps.md) for the full breakdown.

## Real-world evaluation

### adding `urlopen` to `Py2Apk`

Auding the session that produce this [PR](https://github.com/muayyad-alsadi/py2apk/pull/7)
which was about [this goal](https://github.com/muayyad-alsadi/py2apk/blob/ef39679f99494a0c23ddfb46b5ae5c6c7f26f897/goals/urlopen/goal.md)

Using the prompt:

```markdown
audit this session since the start of the goal for the use of `aaah` agent tooling and ripwire graph tooling.
Was it a net positive or a net negative compared to typical harness tooling like file edit tool?
```

**Verdict: Clear net positive** (fewer turns, atomic multi-file writes, and better failure diagnostics that prevented a silent layout bug).

- Used in **10 commands** across **15 files** (zero built-in `edit_file` / `write_file` calls).
- **8/10 succeeded** on the first try; **2/10 failed atomically** (steps 116 and 125) and rolled back with zero partial writes.
- **What beat typical `edit_file` / `write_file` tools:**
  - **Turn count:** Bundled multi-file phases into single atomic calls (5 compiler files in 1 call; 2 edits + 2 new files in 1 call; 3-file quality refactor in 1 call), saving ~15–20 tool round-trips.
  - **Fail-fast safety (step 116):** `aider_edit`'s whole-line rule rejected a lazy mid-line `SEARCH` in `docs/covered.md`. A typical substring `edit_file` would have silently spliced the new paragraph onto the same line as `` `islice(source, stop)` yields `stop` values ``.
  - **Self-healing diagnostics (steps 116 & 125):** On both failures, `aaah` printed the closest-match diff and exact line on disk (and advised `text_replace` for the mid-line prose edit on line 81). The agent fixed both on the next turn without re-reading the files.
  - **Pre-write validation:** Checked `.py` and `.json` syntax before writing to disk.
- **Remaining small gaps:**
  - `AGENTS.md` does not explicitly state that `aider_edit` requires whole-line boundaries; adding one sentence would help agents pick `text_replace` up front for mid-line prose edits.
  - Heredoc JSONL is slightly more verbose to write than native tool JSON.
  - AST ops (`ast_refactor`, `ast_restructure`) were not needed in this goal because the work added new code rather than renaming or moving symbols.

| Metric / Dimension | `aaah` in this goal | Typical harness (`edit_file` / `write_file`) | Net effect |
| --- | --- | --- | --- |
| Total edit turns | 10 (8 ok, 2 atomic retries) | ~25–30 separate calls | **Strong positive** |
| Multi-file atomicity | All-or-nothing per batch | Per-file; partial state on failure | **Positive** |
| Lazy mid-line edit (step 116) | Rejected atomically; prevented broken paragraph splice | Would silently corrupt `docs/covered.md` layout | **Strong positive** |
| Stale-memory `\n` slip (step 125) | Caught slip and printed closest-match line (0 extra reads) | Bare "not found"; requires extra file read | **Positive** |
| Pre-write validation | Automatic `.py` / `.json` parse check | None until lint or test runs | **Positive** |
| Authoring overhead | Slightly heavier JSONL heredoc; whole-line rule not explicit in `AGENTS.md` | Simpler single-call JSON | **Minor negative** |
| AST refactor value | Unused (no renames/moves in scope) | N/A | **Neutral** |

### Adding `async/await` to `Py2Apk`

Adding [async/await to Py2Apk](https://github.com/muayyad-alsadi/py2apk/pull/8) was:

- ~6k lines edits accross 89 files.
- +500 tool calls of which only 78 was `aaah` calls.

| Metric | `aaah` observed | Builtin edit estimate | Difference |
| --- | ---: | ---: | ---: |
| Edit-related calls | 78 shell calls | 361 minimum; 415 realistic | +283 minimum (+363%); +337 realistic (+432%) |
| Authoring tasks / replacement operations | 121 tasks | 361 edits | +240 minimum (+198%) |
| Share of total tool calls used for editing | 78 / 515 = **15.1%** | 361 / 798 = **45.2%** to 415 / 852 = **48.7%** | **+30.1 to +33.6 percentage points** |
| Estimated total tool calls | 515 | 798–852 | **+55.0% to +65.4%** |
| Estimated tool round trips | 303 | About 330–425 likely | **+9% to +40%**, depending on parallel edit batching |
| Edit batch failures | 4 / 78 batches = **5.1%** | No multi-file transaction; failures happen per call | `aaah` rolled back atomically in 3 observed cases |
| Correction signals during goals | 4 batch failures + 12 nonzero `just` runs + 3 failed test runs = **19** | Similar check/test failures remain; plus per-call edit retries | **Same semantic failure rate; more partial-state cleanup risk** |

| Aspect | Observation | Impact |
| --- | --- | --- |
| Edit discipline | All edits went through `aaah`; no ad-hoc shell writes or direct edit-tool changes. | Positive: consistent, reviewable workflow. |
| Atomic batches | Multi-file edits committed together; failed batches rolled back without partial writes. | Positive: prevented inconsistent trees. |
| Validation | `py_compile`, `just check`, and `just lint` ran after edits; failures were corrected before commits. | Positive: caught typing, syntax, and lint issues early. |
| Large refactors | Moving large generator/async-await blocks required long raw payloads and repeated pastes. | Negative: slow and error-prone to author. |
| Errors | A few batches failed from malformed block separators, mismatched search text, or idempotency checks; all were retried safely. | Mixed: atomic rollback avoided corruption, but added rework. |
| Readability | Heredocs are harder to review and compose than ordinary edit calls. | Negative: higher interaction cost. |


## Synthetic Evaluation Results

We evaluated `aaah` (Arm A) against inline bash/`python3 <<'PY'` scripts
(Arm B) and built-in `write_file`/`edit_file` tools (Arm C) on real-world,
multi-file feature chores in two existing applications, using low-effort
models. Chores are outcome goals (accounts + ZIP validation + sessions, tags
+ search, profiles + password change, comments + permissions) with
deterministic SQLite-schema, HTTP-flow, permission, and test-suite checks.
All runs finished within the 5-minute budget.

### Go (`emarifer/go-htmx-demo`, chores G1–G2 — [docs/eval-go.md](docs/eval-go.md))

| Model | Metric | `aaah` (Arm A) | `bash-python` (Arm B) | `builtin-tools` (Arm C) |
| --- | --- | ---: | ---: | ---: |
| `deepseek-v4.1-flash` (low) | Pass | 2/2 | 2/2 | 2/2 |
| `deepseek-v4.1-flash` (low) | Edit calls | **5** | 7 | 34 |
| `deepseek-v4.1-flash` (low) | Total tools | 15 | 14 | 45 |
| `deepseek-v4.1-flash` (low) | Turns | 15 | 15 | 24 |
| `deepseek-v4.1-flash` (low) | Wall (s) | 410.9 | 266.1 | 282.8 |

### Python (`pallets/flask` 3.1.3 tutorial, chores P1–P2 — [docs/eval-py.md](docs/eval-py.md))

| Model | Metric | `aaah` (Arm A) | `bash-python` (Arm B) | `builtin-tools` (Arm C) |
| --- | --- | ---: | ---: | ---: |
| `deepseek-v4.1-flash` (low) | Pass | 2/2 | 2/2 | 2/2 |
| `deepseek-v4.1-flash` (low) | Edit calls | **4** | 5 | 24 |
| `deepseek-v4.1-flash` (low) | Total tools | 15 | **11** | 59 |
| `deepseek-v4.1-flash` (low) | Turns | 16 | **11** | 20 |
| `deepseek-v4.1-flash` (low) | Wall (s) | 221.8 | 103.3 | 154.2 |

Across the four feature chores, `aaah` used **9 edit batches vs 58** for
builtin-tools and **30 total tool calls vs 104**, with all three arms passing
4/4. Against bash-python, `aaah` used fewer edit calls (9 vs 12) but more
tools/turns/wall on these 2-minute-to-4-minute features; all `aaah` runs
stayed under 5 minutes (max 260.5 s). Go `aaah` had zero failed batches;
Python `aaah` had three malformed/atomic-retry batches, all recovered with
fresh batches and **zero partial writes** (the atomic preflight reported
`0 files written`). No unauthorized tool departures or stray files remained.
The full per-chore scorecards, trap notes, and frozen baseline protocol are in
[docs/eval-go.md](docs/eval-go.md) and [docs/eval-py.md](docs/eval-py.md).

## Design Philosophy: One Obvious Way

`aaah` keeps backward-compatible flags and YAML playbook support under the
hood, but its `AGENTS.md` templates intentionally advertise **one obvious way**
per operation:

- JSONL + `<<< @name` blocks on stdin (not bare YAML).
- Direct in-process task names (not `include_role` or `blockinfile`).
- `aider_edit` for multi-line full-line blocks (path always in the body) and
  `text_replace` for exact substring edits (`replace_all` lives only here).
- `ast_refactor` and `ast_restructure` for deterministic AST refactors
  (`rename`—including single-file variable renames—`move`, `signature`, pattern
  rewrites) where the AST tool updates every reference in scope—not as an
  alternate way to do edits like `extract` that `aider_edit` handles better.
- Automatic `--check` and pre-write validation without advertising bypass flags
  (`--no-verify`, `validate: false`) that tempt agents to skip checks on error.

## FAQ

### Do I need to learn how to write Ansible playbooks?

No. `aaah` is built for coding agents, not for you to hand-write playbooks.
Frontier models already know Ansible tasks, so your agent writes the JSONL
batches automatically while you review normal git diffs.

### Do I need root access or `sudo` to run `pip install aaah`?

No. User-level installation works cleanly without `sudo`. Outside a virtual
environment, `pip` auto-detects `--user`; inside one, it installs into your
active environment.

### What does `pip install aaah` change on my system?

It installs the `aaah` CLI into your user `PATH` (typically
`~/.local/bin/aaah`) alongside its Python package. It adds no agent skill
bloat, installs no hooks, and never runs the CLI automatically.

### What happens when I run `aaah --init` in my repository?

It adds one isolated `aaah` section to your `AGENTS.md` (and creates
`docs/agents/ansible.md` for reference). If only one of `AGENTS.md` and
`CLAUDE.md` exists, the other becomes a symlink to it. If your file already
mentions RFC 2119 before the section, the section leaves that line out.
Nothing is committed automatically — review the changes with `git diff` and
commit them when ready.

### What happens if I run `aaah --init` twice in the same repository?

`aaah --init` is idempotent. Running it again updates the existing `aaah`
section in `AGENTS.md` in place to the latest template. The section will never
appear twice, and the rest of your `AGENTS.md` stays untouched.

### How do I update `aaah` to the latest version?

Run `pip install --upgrade --no-cache-dir aaah`, then re-run `aaah --init` in
your repository to update the `AGENTS.md` section to the latest template.

## Docs & References

- [docs/rationale.md](docs/rationale.md): problem statement, research
  backstory, and lessons learned from production sessions and experiments.
- [docs/traps.md](docs/traps.md): detailed trap analysis for `ansible-playbook`,
  stock modules, unified diffs, whitespace, and JSONL + `<<< @name`.
- [docs/eval-go.md](docs/eval-go.md) & [docs/eval-py.md](docs/eval-py.md):
  reproducible benchmark specifications and scorecards.
- [PLAN.md](PLAN.md): observed failure patterns and architecture decisions.
- Target templates:
  [python/agents-section.md](docs/templates/python/agents-section.md),
  [python/ansible.md](docs/templates/python/ansible.md),
  [golang/agents-section.md](docs/templates/golang/agents-section.md),
  [golang/ansible.md](docs/templates/golang/ansible.md),
  [typescript/agents-section.md](docs/templates/typescript/agents-section.md),
  [typescript/ansible.md](docs/templates/typescript/ansible.md).
