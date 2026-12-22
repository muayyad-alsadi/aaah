# AGENTS.md

Rules for agents that work in this repo (`aaah`).

The key words MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY are used as in
RFC 2119 and RFC 8174.

## Agent Language

Write in ASD-STE100 Simplified Technical English. Use short sentences. Write
clearly for readers who use English as a second language.

## Commands

Use `just` for all project workflows:

```bash
just check        # ty check --error-on-warning
just lint         # ruff check
just test         # run CLI/role Python unit tests and Ansible role tests
just roles        # list bundled roles and their vars
just build        # build sdist and wheel + twine check
just publish      # build, check, and upload to PyPI (requires consent)
```

## Package Layout

- `aaah/cli.py`: CLI entry point (`aaah`), single Ansible engine, JSONL + named
  raw blocks (`<<< @name`), automatic `--check` verification (`--no-verify`),
  external-state retry (`--retry`), `--init`, `--roles`, and `undo`.
- `aaah/fast.py`: in-process `text_replace` engine (`replace_all`, autofix,
  auto-validation) and closest-window diffs.
- `aaah/aider.py`: in-process `aider_edit` engine (parse, capture, paste, errors).
- `aaah/match.py`: finds the one place of a `SEARCH` chunk with `...` marks (text only).
- `aaah/records.py`: run records (undo ring, write order, proof of a done edit).
- `aaah/aaah_workarounds.py`: Ansible import/startup cache.
- `aaah/action_plugins/`: in-process Ansible action plugins (`copy`,
  `aider_edit`, `text_replace`, `ast_refactor`, `ast_restructure`, `normal`).
- `aaah/ansible_callback_plugins/`: compact Markdown callback (`agent_md`).
- `aaah/roles/`: bundled core (`aider_edit`, `text_replace`) and unified AST
  (`ast_refactor`, `ast_restructure`) roles for Python, Go, and JS/TS.
- `docs/templates/`: composable `core/` and per-language (`python/`,
  `golang/`, `typescript/`) templates (bundled into `aaah/templates/` at
  wheel build time).

## Safety Rails

- Do NOT publish to PyPI (`just publish`) or push to a remote without explicit
  user consent.
- Agents MUST NOT start a model eval on their own, with any model, and MUST NOT
  offer to. Only a human invokes an eval (`docs/eval-*.md`), with a direct
  prompt. A goal or a plan does not give permission.
- Lesson 10 in `docs/rationale.md` is sealed: a patch is a set of disjoint
  chunks, listed from head to tail and applied from tail to head, and matches
  are counted in the valid range. `aider_edit` processes text, not code: do NOT
  add functions, indentation, or a language to the matching. Call the parts of
  a patch chunks, not blocks. If another goal conflicts with this rule, the rule
  wins: change the messages or the docs, or ask the user. Do NOT change or
  skip the `test_v2_lesson_10_*` tests, without explicit user consent.
- **Fully constrained input MUST be accepted (Lesson 12 in `docs/rationale.md`).**
  When an agent's plan points to one unique target and one unambiguous result,
  `aaah` MUST act (and emit a short note with `aaah undo` if anything might
  surprise the agent). Rejecting a fully constrained input (such as a drifted
  `:START-END` on a unique match, chunk-local `...name` reuse, or a no-op edge
  `...name`) is a bug. Error ONLY when the spec is genuinely under-constrained
  (missing, ambiguous, or would silently lose text), and ask for the missing
  piece in the error message.
- An error message is a call to action, not an opportunity to cry over spilled
  milk. When `aaah` exits with non-zero, for any task and any reason, the message
  MUST give the next step that fixes it. Do not whine about the past: say what
  went wrong only as far as it helps the agent to act. A message with no next
  step is a bug. Keep it short: a machine reads it, so it is not an essay. The
  same rule applies to warnings and notes. Examples:
  - Milk. Whining: "the milk is spilled". Call to action: "wipe the floor, then
    fill the glass again from the bottle in the fridge".
  - Edit. Whining: "ambiguous target". Call to action: "2 matches. Write the path
    as one of: `file.py:12-20`, `file.py:45-53`".
  - Database user. Whining: "access denied". Call to action: "cannot log in as
    `postgres`. Set `login_password`, then send the task again".
- Keep `aaah` Python-default (core + `rope`) with Go and JS/TS AST support
  using external project tools (`gopls`/`goimports`/`rf`, `node`/`typescript`).

## Agent Tooling (aaah)

Setup: `pip3 install aaah`.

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
  - Go AST: `ast_refactor` (`op`:
    `rename`|`move`|`extract`|`imports`|`modernize`; `path`, `symbol`?, `to`?,
    `lines`?). Same code pattern in many places: MUST use `ast_restructure`
    (`pattern`+`goal` or `script`; `paths`?).
  - JS/TS AST: `ast_refactor` (`op`:
    `rename`|`move`|`move_file`|`extract`|`imports`; `path`, `symbol`?, `to`?,
    `lines`?).
  - If an AST task still fails after the step in its message, or its result is
    wrong, MUST use `aider_edit`. MUST NOT use `sed` or your own script.
- Other edits: `aider_edit` (`@blocks`, `autofix`?).
- One short string: `text_replace`
  (`edits: [{path, old_text, new_text, replace_all?}]`, `autofix`?).
- New file: `copy`. Delete: `file` with `"state": "absent"`.
- `autofix: true` fixes the imports (Python, Go) or formats the file (JS/TS).

**`aider_edit`** (compact replacement for unified diff, disjoint chunks, optional skip or skip-and-capture)

- Header: `path` above each chunk (`path:START-END` when ambiguous).
- Lines: SEARCH lines MUST be whole (or one unique `prefix...`).
- Skip/capture (SHOULD NOT retype >5 existing lines):
  - `...name` in SEARCH -> capture; MUST paste `...name` in REPLACE (chunk-local,
    or cross-chunk move).
  - `...` or `...deleted` in SEARCH -> delete skipped lines (omit in REPLACE).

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
{"ast_refactor": {"op": "rename", "path": "internal/local/file.go", "symbol": "Tree.WriteAt", "to": "writeAt"}}
{"ast_restructure": {"pattern": "interface{}", "goal": "any", "paths": ["internal/local"]}}
{"ast_refactor": {"op": "rename", "path": "src/app.ts", "symbol": "buildConfig", "to": "loadConfig"}}
JSONL
```
<!-- /aaah -->

## Design Objective

`aaah` replaces ad-hoc inline `python3 <<'PY'` editing scripts inside bash
with **planned, idempotent, pre-validated Ansible JSONL task lists**—using the
Ansible task schema frontier models already know.

- **Follow the Bitter Lesson:** Do not teach models how to code, do not teach
  standard Ansible modules, and do not encourage nesting shell commands inside
  Ansible (the agent already has bash). Keep `AGENTS.md` to the tiny `aaah`
  delta models were not trained on.
- **One engine, idempotent by default:** Run real `ansible-core` (warmed by
  `aaah_workarounds.py`) with automatic `--check` verification (`--no-verify` to opt
  out), auto-validation on `copy` and `text_replace`, and auto-unsafe literal
  edits. Never add custom untrained patch syntaxes or divergent task engines.
- **Minimal tokens, cheap recovery:** Emit one BPE-friendly summary line
  (`changed N, ok N, skipped 0, failed 0`) on happy runs, expand full logs on
  any issue, commit `text_replace` per file, print closest-window diffs, and
  resume failed batches via external state (`aaah --retry --from-failed`).
