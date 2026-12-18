# Trial: do models write `aider_edit` v2 correctly?

This is not a part of the goal. The user can do it at any time after the goal, and
SHOULD do it before a release. **Only the user runs the models.** The agent prepares
and grades. The files are ready in `../aider_edit_v2_trial`.

## 1. Checker and tasks

- Make a small checker outside the repo, with the rules of `facts.md`. It must
  pass all cases of sections 2.1 and 2.2, and the examples of 1.1 and 1.2. It is
  only for the trial. The results that count are from the engine.
- Write the tasks on real files:
  - K1 Long replace.
  - K2 Long delete.
  - K3 Change the first line of a long function, keep the body.
  - K4 Change one line in the middle of a long function.
  - K5 Swap two long functions.
  - K6 Move a function to another file.
  - K7 Move a function into a class, with new indentation.
  - K8 Delete Markdown table rows with very long lines.
  - K9 Change one of two methods with the same text, with line numbers shown.
  - K10 The same as K9, with no line numbers shown.
  - K11 Two edits in one file, where the second is near the first.
  - K12 **Literal `...`:** replace a real `...` line in `story.md`, add one, and
    write a Python stub. Count false notes (N1).
  - K13 **Keep-lines bait:** the prompt shows the full old text of a long function
    and asks for a small change. Count a full `SEARCH` with `...` only in
    `REPLACE`.
  - K14 **Control:** a short edit that needs no mark.
- Write one prompt file per task and arm, ready to paste. Each has only the
  `AGENTS.md` snippet, the files, and the task. Do not name the syntax in the
  task. The arms are:
  - `today`: the snippet of today.
  - `named`: the text and the example of `facts.md` 1.1, with `...body`.
  - `bare` (pilot only): the same, but the example shows `...` on both sides.

## 2. Pilot

- Give the user 5 tasks (K3, K6, K8, K12, K14), in all arms, one run each: 15
  short runs. **Stop and wait.**
- Grade the answers. Correct the example if needed, and choose `named` or `bare`
  for the full trial. Tell the user the reason.

## 3. Full trial

- Give the user all tasks in two arms: `today` and the chosen one. Three runs
  each, so 42 v2 answers. **Stop and wait.**
- For each answer with an error, write a second prompt file with the model's
  answer and the real error text. Give these files to the user. **Stop and wait.**

## 4. Repair trial

The prompt does not teach names for two captures, `...deleted`, the paste boundary,
overlap, matching before the task, and the real `...`. Normal answers may never
cause these errors. Thus test them with fixed prompts.

- Write fixed repair prompts: the snippet, the file, a wrong block, and its
  real error text. The model must send a correct block. Make at least 3 for each
  family of `facts.md` 4.1 (Find, Place, Names, Real `...`, Paste boundary, Order,
  Done, Indentation), and 3 for section 4.2. This is at least 27 prompts.
- Give them to the user. **Stop and wait.** Grade them by family.

## 5. Record and decide

- Record for **each task and arm**, not only totals: first try, after one
  error, silent wrong (see "Definitions"), turns, and all input
  and output tokens with the retries. If the model tool does not show tokens, count
  characters, and say so.
- Record marks and line numbers that were not needed, false notes, and bare
  `...` on both sides.
- **Gate** (proposed limits; the user can change them):
  - At least 30 v2 answers, and no silent wrong result that `today` does not also
    give in the same task. With 42 answers and no silent wrong result, the real
    rate can still be about 7%. Write this next to the result.
  - First-try success of v2 is not lower than `today`.
  - At least 90% of all errors are repaired on the next try, and no family has
    less than 2 of 3. Three cases per family can find a bad error text, but they
    do not prove a rate.
  - On the long tasks (K1 to K8), output tokens are at least 50% lower, and all
    tokens with the retries are lower.
  - The control stays a plain block, with no more turns than `today`.
- Decide from the data if note N1 stays. Update `facts.md`.

If the gate fails, change the example or the error texts one time, and repeat 3 and
4. If it fails again, stop and ask the user.

## Definitions

- **Silent wrong:** the run ends with exit 0, and a file is not what the task asked
  for. A note does not change this: a lazy agent does not read notes. Example: the
  full `SEARCH` with `...` only in `REPLACE` writes a real `...`, and prints N1.
- **First try:** the first answer gives the correct files.
- **After the error:** the next answer, with only the error text, gives the correct
  files.
- **All tokens:** input and output of all turns of the task, with the retries.

## Results

Date, models, and settings: not run yet.

The trial files are in `../aider_edit_v2_trial`, next to this repo: the checker, 42
task prompts (15 for the pilot), 27 repair prompts, and `grade.py`. No model was
used to make or test them. On 2026-12-18, `grade.py --self` passed: a correct
answer for each of the 14 tasks, with the syntax of today and with v2, and 3 wrong
answers. Each of the 27 repair cases has an answer that the checker accepts.

"Checker" is the small program of step 1. The engine result is the one that counts.

### Pilot

| Task | Arm | Correct | Silent wrong | Mistake |
|---|---|---|---|---|
| _not run_ | | | | |

Chosen arm and reason: not run yet.

### Full trial, one row per task and arm

| Task | Arm | Runs | First try | After the error | Silent wrong | Turns | Output tokens | All tokens | Same on engine |
|---|---|---|---|---|---|---|---|---|---|
| _not run_ | | | | | | | | | |

| Count | Result |
|---|---|
| False notes N1 (K12) | not run yet |
| `...` only in `REPLACE`, to keep lines (K13) | not run yet |
| Bare `...` on both sides | not run yet |
| Marks that were not needed (K14) | not run yet |
| Line numbers that were not needed | not run yet |

### Repair trial, by family

| Family | Cases | Repaired on the next try | Silent wrong |
|---|---|---|---|
| Find | not run yet | | |
| Place | not run yet | | |
| Names | not run yet | | |
| Real `...` | not run yet | | |
| Paste boundary | not run yet | | |
| Order | not run yet | | |
| Done | not run yet | | |
| Indentation | not run yet | | |
| Today's errors (4.2) | not run yet | | |

Gate result with the checker: not run yet.

Gate result with the engine: not run yet.
