# Rationale: Problem Statement, Backstory, and Lessons Learned

This document states the problem `aaah` addresses, the research behind it,
and the lessons learned from real agent sessions and our own experiments.
It intentionally omits implementation details and solutions.

## Problem Statement

Coding agents today edit files in one of two ways, and both break down on
real engineering work:

1. **Dedicated file-edit toolboxes.** Built-in edit and write tools apply
   raw text to disk without syntax checks, idempotency guarantees, or
   AST-aware refactors. Each tool call costs a full LLM round trip. Agents
   burn turns making small, blind single-file edits, only to discover
   syntax errors, broken imports, or half-applied changes minutes later in
   unit tests or CI.
2. **Ad-hoc inline scripts in bash.** When given a shell, strong models
   bypass slow toolboxes by writing inline scripts (`python3 <<'PY'`) to
   edit several files in one turn. That cuts round trips, but each script
   is written from scratch under pressure: imperative, non-idempotent,
   unvalidated before writing, and prone to silent partial corruption when
   a match fails halfway through.

The open question is simple: **an agent with bash already writes inline
scripts to author code edits—what is better than crafting ad-hoc
imperative code on the fly?**

## Backstory: What the Research Shows

Three independent results converged on the same lesson for agent harness
design:

- **Freehand: The Bitter Lesson Comes to Agent Harnesses** (Microsoft
  Research et al., [arXiv:2612.02442](https://arxiv.org/html/2612.02442v1)).
  Applying Richard Sutton's Bitter Lesson, the authors stripped heavy
  system prompts, large tool suites, and rigid compaction down to a single
  bash shell, accessible transcript memory, and a ~200-word prompt. Across
  five domains and three frontier model families, this minimal harness
  beat first-party harnesses while cutting cost by 45–49%. Hand-crafted
  scaffolding helps weak models, but becomes a cage for frontier models.
- **Is Bash All You Need?** (Microsoft & CMU,
  [arXiv:2609.11999](https://arxiv.org/html/2609.11999v1)). Across
  enterprise benchmarks (*TheAgentCompany* and *APEX-Agents*), a plain
  bash interface beat typed tool catalogs by up to 24.5 percentage points
  while using 19–72% fewer tokens. Adding typed tools or agent-synthesized
  tools on top of bash produced no measurable gain. Frontier models are
  heavily trained on Unix and terminal workflows and compose primitives
  better than rigid tool schemas.
- **I deleted 90% of my harness (And It Got Better)** (Philipp Schmid,
  Google DeepMind, [talk](https://www.youtube.com/watch?v=AnUH-wLTizU)).
  Removing 16–20 dedicated tools and a rule-heavy prompt in favor of bash
  and a ~574-token prompt matched task accuracy across ~350 tasks at
  nearly half the cost and much higher cache hit rates. The motto: *give
  your model a computer, not a toolbox.*

Look closely at what happens inside those bash-only harnesses when a model
authors code: it repeatedly writes throwaway `python3 <<'PY'` scripts in
bash to modify files. The research proves that models thrive on
well-trained, composable primitives and minimal prompts—not large custom
tool catalogs.

## Why Turns (Round Trips) Matter

A tool-using agent loop is a series of round trips between the model server and
the client:

1. The client sends the prompt, the chat history, and the list of available
   tools with their parameter schemas.
2. The model returns a request to call one or more tools.
3. The client runs the tools. It appends the tool output to the chat history
   and resends the entire history.
4. The model reads the new history and returns its next response.

Each round trip has a cost that does not depend on the size of the edit:

- **Input ingestion.** The server reads the prompt, history, system
  instructions, and every tool schema again. More history means more input
  tokens and more time to first token.
- **Cache uncertainty.** Providers try to reuse computed prompt state (prompt
  cache). A cache hit needs the same prefix to reach the same routing or shard.
  Routing rules are not under the client's control, so a round trip may miss
  cache and pay full prefill cost. More turns give more chances to miss.
- **Output and network latency.** Every turn adds model time, transport
  latency, and client work. A small edit in the 15th turn costs the same
  network round trip as a large edit in the 1st.
- **Decision overhead.** Each turn is a new decision point. A model can stall,
  repeat work, or drift from the plan in any turn.

This is why a harness should reduce the number of turns, not only the tokens in
one turn:

- **Plan many file changes in one tool call.** An Ansible task list carries
  creates, edits, moves, and deletes together. A shell heredoc with inline
  Python does the same when the agent chooses that path. Both stop serial
  single-file edits from becoming one turn each.
- **Validate before write.** A syntax error caught before disk saves the
  review-and-retry round trip, not just a test run.
- **Be idempotent and print a small summary.** A compact `changed N, ok N,
  skipped 0, failed 0` line lets the model stop after one verification. A long
  log adds history tokens to every later turn.
- **Keep prompts and tool schemas small.** Tool schemas and instructions are
  sent on every round trip. Long `AGENTS.md` text and unused tool definitions
  cost input tokens on every turn of the session.
- **Avoid forced discovery turns.** When the instructions already list the
  roles and their vars, the agent does not need a `--roles` or `--help` round
  trip to learn them.

Fewer turns also reduce the chance of cache misses and of repeated work. Turn
count (model round trips, measured as tool-call batches plus the final
response) is therefore a primary metric in the evaluation, next to pass rate,
tool calls, and wall time.

## Why Real-World Chores and Multi-Minute Sessions

A real TypeScript feature chore in the payload demo took almost two hours and
223 tool calls, including 232 file operations (creates, fixes, and test-driven
repairs) across 54 files. Old `aaah` handled those edits in 74 invocations (64
shell calls) and 37-byte clean summaries, with 20 failed invocations showing
where YAML parsing and per-file mismatch retries still cost turns. That is the
kind of work the harness exists for—not a 30-second synthetic `add file X` task.

In a multi-million-token, multi-minute session, a small per-call token or wall
overhead is noise. What matters is keeping edit calls reliable and compact,
batching related multi-file changes, and avoiding partial-write/retry loops.
The real-world evaluation chores therefore use multi-file feature goals on
working applications, deterministic behavior/schema checks, and at least one
multi-minute transcript target per language; speed and token metrics are
recorded but never allowed to justify synthetic micro-edit wins.

## Lessons from Production Agent Sessions

Audits of real multi-file coding sessions (`fs-relay` `macos-server`: 30
runs, 1 failure, 10 follow-ups; `fs-relay` `protocol-limits`: 18 runs, 1
failure, 74 operations) revealed where agents actually lose tokens and
turns:

- **Validation time is not waste.** Comparing validated writes against
  blind raw-text writes is not apples to apples. Catching a syntax error
  before touching disk saves entire test and CI cycles.
- **Whole-batch aborts are expensive.** In `protocol-limits`, a single
  trailing-newline miss in one file aborted a 4-file batch (10 edits plus
  1 file creation) and forced ~2,500 wasted output tokens just to resend
  the batch.
- **Import cleanup drives most follow-up turns.** In `macos-server`, 6 of
  10 follow-up runs existed only to add missing imports or remove unused
  ones after an otherwise valid edit.
- **Escaping, indentation, and forgotten checks cause more friction than
  startup time.** Across a 10-minute session, sub-second tool startup is
  minor. Repeated failures came instead from forgotten validation flags,
  template-brace collisions (`{{ }}`), indentation-counting mistakes, and
  ad-hoc `awk`/`cp` workarounds for moving code or backing up trial edits.

## Lessons from Our Own Experiments

Building and iterating on `aaah` exposed several wrong instincts. Recording
them prevents repeating the same mistakes:

1. **Do not invent custom syntax that models were not trained on.**
   Introducing a bespoke delimited patch syntax (`<<<OLD === >>>`) and
   single-file helper subcommands fought model pretraining. Worse, it
   created a path of least resistance that pulled agents back into
   single-file round trips—undoing the whole point of planned multi-file
   batches.
2. **Do not run two divergent engines behind one interface.** Routing
   "simple" batches through a separate pure-Python subset while sending
   complex batches to the real engine created subtle behavior drift and
   extra maintenance risk for a startup saving that rarely mattered in
   practice.
3. **Do not compromise code-authoring invariants for shell commands.** An
   agent already has bash. There is no reason to nest one-shot shell
   commands inside a code-editing harness, and no reason to weaken
   idempotency defaults just so non-idempotent shell commands can pass
   unchecked.
4. **Do not teach frontier models how to code or list what they already
   know.** Long `AGENTS.md` sections that lecture models on basic syntax,
   standard modules, or shell task patterns waste context tokens on every
   turn and rebuild the exact harness cage that Freehand and Schmid warned
   against. Instructions should cover only what is outside the model's
   pretraining and the few real traps.
5. **Output format and tokenization both matter.**
   - Printing every task line on a clean run fills context with noise;
     full logs only help when something fails, skips, warns, or diffs.
   - Hiding a zero change count removes the exact idempotency signal an
     agent needs to confirm that a re-run did nothing.
   - Even punctuation has a BPE token cost: spaces merge with adjacent
     words and numbers, while `=` signs spend extra tokens on every field.
6. **Naive text checks silently hide real bugs.**
   - Checking whether the new text is present before checking whether the
     old text is gone silently skips shrinking edits (where the new text
     is already a substring of the old text).
   - Comparing candidate failure windows by exact line equality misses
     single-line typos; character-level comparison finds the intended line
     immediately.
7. **One obvious way beats flexible options.**
   - Advertising two ways to do the same job in `AGENTS.md` (JSONL or bare
     YAML, direct tasks or `include_role`, `path` in JSON or in the block body,
     `replace_all` on an overloaded task) wastes prompt tokens and creates
     precedence and scope traps.
   - Advertising escape hatches (`--no-verify`, `validate: false`) tempts
     agents to bypass safety rails on error instead of fixing the edit.
   - Keep `AGENTS.md` to one canonical path per operation while letting the
     engine stay forgiving on minor formatting details (CRLF vs LF, EOF without
     trailing newline, flat single-edit `text_replace`).
8. **Respect pre-trained names and formats.**
   - Naming a custom action `patch` collides with agents' `ansible.posix.patch`
     training (`src:`/`strip:`). Naming it `aider_edit` activates Aider
     `SEARCH/REPLACE` pretraining immediately with zero prose.
   - Unlike bespoke untrained delimiters (Lesson 1), Aider `SEARCH/REPLACE` is
     heavily trained across frontier models and avoids unified diff's leading
     space indent shift and `@@` line-count arithmetic.
9. **Use AST tools for deterministic refactors, not as a second text editor.**
   - The core value of `ast_refactor` and `ast_restructure` is deterministic
     AST refactoring: letting `rope`, `gopls`, or `typescript` update every
     reference, import, and call site in scope (`rename`—including single-file
     variable renames—`move`, `signature`, pattern rewrites) instead of relying
     on a non-deterministic LLM to find every occurrence by hand.
   - Edits such as `extract` do not need a separate AST path when `aider_edit`
     handles them more directly. Promoting only deterministic AST ops in
     `AGENTS.md` keeps one clear way to do each job.
10. **A patch is a set of disjoint chunks, listed from head to tail and applied
    from tail to head.**
    - This is a core decision, not an implementation detail. It is sealed: a test
      checks it on thousands of files. We made it after we fell into the traps
      below. Applying the head first is not a second correct way.
    - **It processes text, not code.** `aider_edit` is a unified patch, optimized
      for agents. It knows where a chunk begins, where it ends, and which lines
      match. It does not know functions, indentation, or any language. Do not add
      this, also not as a small heuristic.
    - **The head first moves the tail.** A first chunk that adds 3 lines moves
      all lines below it. The line numbers that the agent read are then wrong
      for each chunk that follows.
    - **The head first does not know where its range ends.** A later chunk owns
      its lines, so an earlier chunk must end before it. The later chunk must
      have its place first.
    - **The rule:** count matches in the valid range of a chunk, not in the file.
      The range starts after the chunks above it and ends before the chunks below
      it. If there is only one way to put the chunks in the file, the patch must
      not fail. If there is more than one way, it must fail and change nothing,
      because only the agent knows the answer.
    - **Where a chunk ends:** a skip (`...`) ends at the first match of the next
      lines. This is the rule, not a guess. For a later end, the agent adds one
      more line before it, or gives `path:START-END`.
    - **When goals conflict:** the points above are written in stone. What `aaah`
      prints is negotiable. For example, a chunk can end too early and still be
      valid Python. The answer is a note that gives the later end. It is never an
      engine that reads Python.
    - This is so for every chunk: full text, or only its first and last line. For
      example, a patch for both of these functions:

      ```python
      def a():
          res = do_it()
          return to_json(res)

      def b():
          res = do_it()
          return to_json(res)
      ```

      `return to_json(res)` is in the file two times, but "2 matches" is a false
      claim. In the range of `b()` there is one. In the range that remains for
      `a()` there is also one. This patch must not fail.
    - An unnecessary error is also a failure. It might cost one more turn, and it
      teaches agents to give up and go back to `sed` (or anything other than
      `aaah`).
11. **`text_replace` follows the same rule: all edits see the file before the
    task, and they are applied from tail to head.**
    - The line numbers in an error are the ones that the agent read.
    - The order of the edits in the list is free, because an edit of a short text
      has no range. So two matches are an error, if no other edit changes one of
      them.
    - The cost: an edit cannot change the new text of another edit. The error
      says `Join them, or move this edit to a later task`.
    - `replace_all` also changes the new text of an edit that has one of its
      places. If not, a rename would miss one line.
12. **If a plan is fully constrained, `aaah` MUST act. If it is not, `aaah` asks
    for clarification in the error message.**
    - An agent sends a plan. When the input points to one unique target and one
      unambiguous result, rejecting it is a bug, not a safety rail.
    - Every unnecessary error costs a full LLM round trip, forces re-emission of
      large multi-file batches, and teaches agents to abandon `aaah`.
    - Examples that are fully constrained and MUST be accepted (with a note and
      `aaah undo` if surprising):
      - A drifted `:START-END` range on a chunk whose `SEARCH` has only one
        match in the file (or one match in its valid range).
      - A `:START-END` limiting window that contains one unique match.
      - The same `...name` reused locally in independent chunks (captured and
        pasted inside the same chunk).
      - Identical leading or trailing no-op `...` / `...name` marks at the same
        edge of `SEARCH` and `REPLACE` when used nowhere else.
      - A uniform indentation shift, a cut long line prefix, an outer Markdown
        code fence, or a trailing `:` on `path:START-END:`.
    - Error ONLY when the input is genuinely under-constrained or would silently
      lose text: 0 matches, 2+ matches in the valid range, ambiguous cross-chunk
      capture names, unpasted named captures, or unframed deletes/moves.

