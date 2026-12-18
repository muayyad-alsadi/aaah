# Evidence: `aider_edit` v2

Verdict: PASS

All results are from 2026-12-18, on the commits at the end of this file. "Old
engine" is `c4a2f90`.

## Tests that needed the old behavior

| Test | Why it changed | New check |
|---|---|---|
| `test_error_cases_and_atomic_validation_rollback` | T3 and T5 have a new text | `SEARCH is a part of L2`, and `0 files written. Correct the chunks` |
| `test_delete_with_missing_text_fails_loudly` | T2 has a new text | `SEARCH not found`. The check for `text_replace` is the same as before. |
| `test_typo_fails_when_new_text_is_elsewhere` | T2 has a new text | The same |
| `test_symlink_preserved_and_undo_ring` | `record_undo` was replaced by `TaskRecords` | It writes the same entries through the new function |

No test needed the old chunk order, or an insert that is done with no record.

## Rule map

Each rule, error, and note has one named test. "Old engine" is the result at
`c4a2f90`. It must be a failure, or have a reason.

### Done rules (`facts.md` 3.4)

| ID | Test | New engine | Old engine |
|---|---|---|---|
| R1 | `test_v2_r1_step_hash_is_done` | pass | fail |
| R2 | `test_v2_r2_later_step_applies` | pass | fail |
| R3 | `test_v2_r3_check_pass_after_later_task` | pass | fail |
| R4 | `test_v2_r4_old_numbers_error` | pass | fail |
| R5 | `test_v2_r5_replace_is_there` | pass | fail |
| R6 | `test_v2_r6_deleted_text_is_gone` | pass | fail |
| R7 | `test_v2_r7_replace_missing_error` | pass | fail |
| R8 | `test_v2_r8_text_is_back_applies` | pass | fail |
| R9 | `test_v2_r9_no_record_is_never_done` | pass | fail |
| R10 | `test_v2_r10_paste_after_capture_done` | pass | fail |

### Proof and write order (`facts.md` 3.2 and 3.3)

| ID | Test | New engine | Old engine |
|---|---|---|---|
| P1 | `test_v2_p1_stop_after_record_before_write` | pass | fail |
| P2 | `test_v2_p2_stop_after_each_file_of_a_move` | pass | fail |
| P3 | `test_v2_p3_partial_write_atomic_false` | pass | fail |
| P4 | `test_v2_p4_ring_removed_the_run` | pass | fail |
| P5 | `test_v2_p5_one_run_with_25_tasks` | pass | fail |
| P6 | `test_v2_p6_other_hash_one_match` | pass | fail |
| P7 | `test_v2_p7_other_hash_two_matches` | pass | fail |
| P8 | `test_v2_p8_no_undo_env` | pass | fail |
| P9 | `test_v2_p9_check_in_a_new_process` | pass | fail |
| P10 | `test_v2_p10_retry_after_task_2_failed` | pass | fail |
| P11 | `test_v2_p11_same_batch_with_one_more_task` | pass | fail |

### Errors (`facts.md` 4.1)

| ID | Test | New engine | Old engine |
|---|---|---|---|
| E1 | `test_v2_e1_wrong_first_line` | pass | fail |
| E2 | `test_v2_e2_wrong_last_line` | pass | fail |
| E3 | `test_v2_e3_comment_mark` | pass | fail |
| E4 | `test_v2_e4_no_line_around_mark` | pass | fail |
| E5 | `test_v2_e5_many_places` | pass | fail |
| E6 | `test_v2_e6_numbers_do_not_fit` | pass | fail |
| 1.5.2 | `test_v2_skip_ends_at_the_first_match` | pass | fail |
| E8 | `test_v2_e8_new_file_with_numbers` | pass | fail |
| E9 | `test_v2_e9_two_bare_marks` | pass | fail |
| E10 | `test_v2_e10_bare_pasted_twice` | pass | fail |
| E11 | `test_v2_e11_bare_move` | pass | fail |
| E12 | `test_v2_e12_name_not_pasted` | pass | fail |
| E13 | `test_v2_e13_name_captured_twice` | pass | fail |
| E14 | `test_v2_e14_wrong_paste_kind` | pass | fail |
| E15 | `test_v2_e15_skip_over_real_mark` | pass | fail |
| E16 | `test_v2_e16_line_lost_named` | pass | fail |
| E17 | `test_v2_e17_line_lost_bare` | pass | fail |
| E18 | `test_v2_e18_overlap` | pass | fail |
| E19 | `test_v2_e19_quotes_earlier_chunk` | pass | fail |
| E20 | `test_v2_e20_already_applied` | pass | fail |
| E21 | `test_v2_e21_replace_already_there` | pass | fail |
| E22 | `test_v2_e22_moved_text_missing` | pass | fail |
| E23 | `test_v2_e23_tabs_and_spaces` | pass | fail |
| 1.5.2 | `test_v2_middle_line_is_the_first_match` | pass | fail |
| E25, E26 | `test_v2_e25_name_not_captured` | pass | fail |
| E27 | `test_v2_e18_overlap` | pass | fail |
| E28 | `test_v2_r9_no_record_is_never_done` | pass | fail |

### Notes and changed errors (`facts.md` 4.1 and 4.2)

| ID | Test | New engine | Old engine |
|---|---|---|---|
| N1 | `test_v2_n1_note_uncaptured_mark` | pass | fail |
| N2 | `test_v2_n2_note_skipped_range` | pass | fail |
| N3 | `test_v2_n3_note_indentation` | pass | fail |
| T1 | `test_v2_t1_many_places_old_text` | pass | fail |
| T2 | `test_v2_t2_not_found_keeps_diff` | pass | fail |
| T3 | `test_v2_t3_part_of_a_line` | pass | fail |
| T4 | `test_v2_t4_file_exists` | pass | pass: this text did not change |
| T5 | `test_v2_t5_one_last_line` | pass | fail |

### Other contract tests

| Section | Test | New engine | Old engine |
|---|---|---|---|
| 1.2 | `test_v2_examples` (reads the examples from `facts.md`) | pass | fail |
| 1.3 | `test_v2_collision_with_unrelated_text` | pass | fail |
| 1.5 | `test_v2_end_line_two_times` | pass | fail |
| 1.5, 1.9 | `test_v2_disjoint_chunks` | pass | fail |
| 1.5, 1.9 | `test_v2_lesson_10_example` | pass | fail |
| 1.5, 1.9 | `test_v2_lesson_10_is_sealed` (3,000 synthetic files) | pass | fail |
| 1.5, 1.9 | `test_v2_lesson_10_on_real_files` (Python, Markdown, Go, JavaScript, YAML) | pass | fail |
| 1.5, 1.9 | `test_v2_shapes_of_real_text` | pass | fail |
| 1.5, 1.9 | `test_v2_matches_are_counted_in_the_range` | pass | fail |
| 1.5, 1.9 | `test_v2_chunk_inside_the_range` | pass | fail |
| 3.4 | `test_v2_range_edit_is_not_made_two_times` | pass | fail |
| N4 | `test_v2_range_note_is_a_call_to_action` | pass | fail |
| 1.9 | `test_v2_tail_is_applied_first` | pass | fail |
| Role | `test_v2_role_keeps_code_verbatim` | pass | fail: the role got the text `{{ blocks }}` |
| 1.7.8 | `test_v2_indentation_exact_bytes` | pass | fail |
| 1.9 | `test_v2_match_before_task` | pass | fail |
| 2.1 | `test_v2_works` (one case per row) | pass | fail |
| 2.2 | `test_v2_errors_write_nothing` (one case per row) | pass | fail |
| 2.1 | `test_v2_works_many_tasks` | pass | pass: batch X, Y, X was correct before |
| 2.3 | `test_v2_speed_limit` | pass | fail |
| Phase 4 | `test_v2_line_endings` | pass | fail |
| Phase 4 | `test_v2_no_final_newline` | pass | fail |
| Phase 4 | `test_v2_bytes_that_are_not_utf8` | pass | fail |
| Phase 4 | `test_v2_autofix_second_run` | pass | fail |
| Phase 5 | `test_init_bullet_is_the_same` | pass | fail |

## Rules changed or added

The safe option was used in each case, and `facts.md` has the new text.

| Where | Change | Reason |
|---|---|---|
| 1.1 | The example has a range, `pkg/cli.py:20-45` | Haiku did not use `...` in a first run, and an end line that is there two times always needs a range or one more line |
| 1.5 | The engine compares text only. E7, E24, and the rule for the end of a function are gone. | The owner: `aider_edit` is a patch. It processes text, not code |
| 1.5.4 | Matches are counted in the valid range, between the chunks above and below | The owner sealed this rule as lesson 10. A first version used only a later chunk with the same last line: 944 of the 3,000 files failed |
| E25 to E27 | New errors: name not captured, `...deleted` pasted, one new file in two chunks | Text was lost, or the mark was written as text |
| E28 | R9 also has a text for `text_replace` | An agent must know what to write |

- The speed test found an error: `itertools.islice(lines, n, None)` reads the file
  again for each match. 80,000 lines needed 4.7 s. It is fixed.
- Phase 1 to Phase 4 are in one commit. The record and the order rules use the new
  engine, so one part does not work without the other. The tests were written after
  the engine. The run on the old engine shows that they can fail.
- `--retry` has a test in P10. For the other cases, `--retry` is the same as the
  second run: the same batch with a new run ID.
- No model was run. The trial ([trial.md](trial.md)) is open, so no result here
  says that agents use the syntax correctly.

## Commands

| Check | Result |
|---|---|
| `just lint` | `All checks passed!` |
| `just check` | `All checks passed!` |
| `just test` | 12 of 12 files `ok` |
| Measurement of `facts.md` 2.3 on the engine | Same rates as the table in 2.3. Silent wrong: 0 in all 6 rows. `aaah` has 162 functions now: 90.7% and 96.9%, with numbers 100%. |
| Cases of 2.1 and 2.2 on the engine: same bytes as the checker | 72 cases, 0 different |
| Reference answers of the trial (14 tasks, 27 repairs) on the engine | 41 answers, 0 different. The first error line is also the same. |

Speed: 20,000 lines and 4,000 equal methods need 0.07 s, and 80,000 lines need
0.26 s (4 times the lines, 3.9 times as long).

## Real CLI

Each case ran with `python3 -m aaah.cli` in an empty folder with its own state
folder. All exit codes were 0, and the bytes were correct after each run.

| Case | First run | Second run |
|---|---|---|
| Long replace | `a.py: ... = L5-204, 200 lines, deleted` | `changed 0` |
| Add a line, keep `...body` | `...body = L13-13, 1 lines, kept` | `changed 0` |
| Move to another file | `...body = L13-13, 1 lines, moved` | `changed 0` |
| Move a function into a class, in one file | `...body, indent 4 -> 8`, `1 lines, moved` | `changed 0` |
| Swap two functions with `...a` and `...b` | `...a = L3-5, 3 lines, kept`, `...b = L9-9, 1 lines, kept` | `changed 0` |
| Long Markdown lines, only the start | `... = L2, 12 characters, deleted`, and 2 more | `changed 0` |
| Real `...` line replaced | `changed 1`, no note | `changed 0` |
| One of two equal functions, with `path:START-END` | `... = L2-2, 1 lines, deleted` | `changed 0` |
| The same, then a second task for this file | `changed 2` | `changed 0` |
| Batch X, batch Y back, then batch X again | `changed 1` three times | `changed 0` |
| Batch with two tasks, then `aaah undo` | `changed 2` | `undo: restored a.py`, both tasks are undone |
| Python rename and move in one batch, then `aaah undo` | `changed 2` | 3 files restored, the same bytes as before the batch |
| Move `parse_amount`, which alone uses `_AMOUNT` | `changed 1`, `_AMOUNT` is in the new file too | both files load |
| Move, through the daemon | `1 lines, moved` | `changed 0` |
| The examples of the Python, Go, and TypeScript `AGENTS.md` | `failed 0`, `just lint` ran | - |

## Ansible versions

The test files and the role tests pass on `ansible-core` 2.16.20 (Python 3.10),
2.17.14, 2.18.20, 2.19.15, 2.20.12, 2.21.7 (3.12), and 2.22.1 (3.13). Before,
`aaah` did not start on 2.16 to 2.18, and `when` in JSONL failed on 2.19 to 2.22.

JSONL also fills in `{{ name }}` from `loop`, `vars`, `register`, `set_fact`,
and `-e`. Code, raw blocks, and other names stay literal
(`test_jsonl_variables`). Each stored `AGENTS.md` section is the rendered template
(`test_stored_docs_are_the_rendered_templates`).

## Commits

- All work is squashed into one commit. The short hashes in `facts.md` and
  `retrospective.json` are from before the squash.
- Lesson 10 is sealed. On 2026-12-19,
  `test_v2_lesson_10_is_sealed` failed for each of 5 changes that break the rule: no
  limit below, no limit above, head applied first, first match, count in the file.
