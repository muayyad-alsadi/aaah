# Goal: `aider_edit` v2 — edit long text without retyping it

## Chain of Custody (Isnad)
- **Registered By**: Pending Registration
- **Spec Audited By**: Pending Spec Audit
- **Implemented By**: Pending Implementation
- **Mystery Audited By**: @mystery-auditor | Report: `receipt_aider_edit_v2_1797621955`
## Goal Description

Today `SEARCH` must hold every line that the edit replaces. A move sends the
text two times. This costs tokens and causes copy errors.

Let the agent skip and capture text with `...name`, or skip it with `...`:

- In `SEARCH`, `...name` skips middle lines, or the rest of a long line, and
  captures them. In any `REPLACE`, `...name` pastes them.
- In `SEARCH`, a bare `...` skips text to delete it.
- In `REPLACE`, a mark that nothing captured is plain text, and not an error.
- `pkg/cli.py:20-45` as the path line chooses the place when the text matches
  two or more places.
- Blocks in one file do not overlap, and each one is matched with the file before
  the task.

`SEARCH` text that is in the file verbatim is plain text, as today.

The goal also corrects the records behind "already done": one record per run,
written before the files. Without this, the new syntax is not safe.

**The main constraint is the prompt.** An agent sees only the `AGENTS.md`
snippet. The new text is "skip and capture with `...<name>?`", and the example.
All other facts come from the error text, which tells the agent what to write next.

Read these files before you start:

- [facts.md](facts.md): the syntax contract, the errors, and the prototype results.
- [plan.md](plan.md): the ordered tasks. Check each task when it is done.
- [evidence.md](evidence.md): the proof to fill in. Its verdict is PENDING now.
- The first section of [docs/traps.md](../../docs/traps.md): the traps that led
  to this design.

## Dependencies & Execution Order

- **Mode**: Independent
- **Depends On**: none
- **Shape**: ship

The engine must have commit `c4a2f90`, which records applied edits.

## Rules

- This goal MUST NOT wait for the user. All decisions are in these files. If a
  fact is missing, choose the safe option, write it in `evidence.md`, and continue.
- Agents MUST NOT run any model eval. The trial ([trial.md](trial.md)) is not a
  part of this goal.
- Do not add a parameter to the `SEARCH` or `REPLACE` marker line.
- Do not add a second syntax for the same job (see "Rejected options").
- Do not make the prompt text longer. Put other facts in an error.
- An edit that could lose text MUST be an error or print a note. A note does not
  make a wrong result correct.
- Do not weaken the rule that an edit is done only when there is proof.
- Do not change `docs/rationale.md` or the "Design Objective" in `AGENTS.md`.
- The `ast_*` actions are not part of this goal. Keep them as they are.
- Do not push, tag, or publish without user consent.

## Done Condition

1. All cases of `facts.md` 2.1 and 2.2, and the reference answers of the trial
   folder, give the same bytes on the engine as on the checker.
2. Every row of the "Rule map" in `evidence.md` has a test with a result, for the
   new engine and for the engine at `c4a2f90`.
3. `just lint`, `just check`, and `just test` pass.
4. A long replace and a move work through the real CLI, and the same batch run
   again reports `changed 0`.
5. `AGENTS.md` and all templates have "skip and capture with `...<name>?`". The
   example of each one uses `...body`.
6. `evidence.md` has the results and a line `Verdict: PASS`.
