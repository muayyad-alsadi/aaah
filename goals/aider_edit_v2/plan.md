# Plan: `aider_edit` v2

Contract: [facts.md](facts.md). Proof: [evidence.md](evidence.md).

Each task here is for the agent. No task waits for the user. If a test shows that a
rule in `facts.md` is wrong, correct the rule, write the reason in `evidence.md`,
and continue. Make one local commit for each phase. Do not push.

The trial with models is not a part of this goal. See [trial.md](trial.md).

## Phase 1 — Proof and order

Do this before the new syntax. It is a separate commit. Write the failing test
first for each step. Work in `aaah/fast.py` and `aaah/cli.py`.

- [x] Make one undo entry per run, with the old text and the steps of each file
  (`facts.md` 3.2). Step 0 keeps the blocks that were already done. The ring keeps
  20 runs, and never removes the current one. `text_replace` and `copy` use the
  same entry.
- [x] Use the write order of 3.3: record first, then the files. A partial write with
  `atomic: false` must have a record.
- [x] Give the run ID to the `--check` pass, and read the saved record there.
- [x] Add rules R1 to R10 (3.4).
- [x] With `AAAH_NO_UNDO=1`, save the record without the old text, and make
  `aaah undo` stop with an error.
- [x] Match every block with the file before the task (1.9). Make it an error when
  two blocks in one file share a line. Apply the blocks from the last line to the
  first.
- [x] **Update** the tests that need the old block order, or an insert that is done
  with no record. List each one in `evidence.md` with the reason. Do not delete a
  test only because it fails.
- [x] Add the proof tests P1 to P11 of `evidence.md`. To test a stop, make the write
  function fail at each point, then run a new process.

## Phase 2 — Engine: skip, capture, paste

- [x] Read the marks at the matching place (1.3).
- [x] Parse the path line with numbers (1.6), after the path clean-up of today.
- [x] Find the matches, for whole lines and for line starts, and choose the place
  with the block rule and the numbers (1.5). Never stop the search early.
- [x] Build each `REPLACE`: paste, delete, and the exact indentation rule (1.7, 1.8).
  Compare exact bytes in the tests.
- [x] Print the notes N1 to N3 in the apply pass only. A clean plain batch still
  prints one line.
- [x] Run the measurement of `facts.md` section 2.3 on the engine. "Silent wrong"
  must be 0.

## Phase 3 — Errors that say what to write

- [x] Add E1 to E23, in one report with the other block errors.
- [x] Change T1 to T5.
- [x] Test each error text. Apply the text that it suggests, and check that the
  edit then works.
- [x] Test that no error text is longer than 200 characters, without the diff.

## Phase 4 — Edge cases

- [x] Run each case of `facts.md` section 2.1: `--check` pass, second run, after a
  later edit, with `--retry`, after `aaah undo`, and after `git checkout`.
- [x] Collision tests for 1.3: add unrelated text with `...` lines, with the same
  first line, and with the same block in a docstring. The result must be the same
  bytes as before, or an error.
- [x] CRLF source with LF destination, and the reverse. Use the line endings of
  the destination file.
- [x] Files with no newline at the end, for cut, paste, and a long last line.
- [x] `autofix` changes the pasted text. The second run must be `changed 0`.
- [x] Text that is not UTF-8. Skip and paste must keep the bytes.
- [x] The speed limit of `facts.md` 2.3, as a test.

## Phase 5 — Docs

- [x] Put "skip and capture with `...<name>?`" and the example (`facts.md`, 1.1) in
  `AGENTS.md`, and in each `docs/templates/*/agents-section.md` and
  `aider-example.md`. Add no other text. Each language keeps its own example code.
- [x] Do not change `docs/rationale.md` or the "Design Objective" in `AGENTS.md`.
- [x] Add a test to `tests/test_cli_init.py`: the words are the same in `AGENTS.md`
  and in all templates, the output of `aaah --init` has it, and each template
  example works on the engine.
- [x] In the `aider_edit` line of `docs/agents/ansible.md` and its templates, and
  in `README.md`, say: `...name` and `path:START-END` work, blocks must not
  overlap, and each block is matched with the file before the task.
- [x] In `docs/traps.md`, change `goal` to `engine` in the "Where" column of the
  first section, and correct the numbers if the engine gives other results.

## Phase 6 — Verify

- [x] Run all cases of 2.1 and 2.2, and the reference answers of `../aider_edit_v2_trial`
  (14 tasks and 27 repair cases), on the final engine. Compare the bytes and the
  error texts with the checker. If one is different, find the reason. No model is
  necessary for this.
- [x] Run `just lint`, `just check`, and `just test`.
- [x] Run the new tests against the engine at `c4a2f90`. Each test of new behavior
  must fail there. List the tests that pass there, with the reason.
- [x] Run each real CLI case in `evidence.md` two times.
- [x] Fill in each row of `evidence.md`, and set the verdict.
- [x] Commit. Do not push or release.
