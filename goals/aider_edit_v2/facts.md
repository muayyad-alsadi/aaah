# Facts: `aider_edit` v2

## 1. Syntax contract

### 1.1 Text for `AGENTS.md`

Add this to the `aider_edit` bullet, after "file path above each block":

> skip and capture with `...<name>?`

In the "One-batch example", use this block:

```text
pkg/cli.py:20-45
<<<<<<< SEARCH
def run_build(args):
...body
    return err
=======
def run_build(args):
...body
    return f"build: {err}"
>>>>>>> REPLACE
```

That is all. The example shows the rest. Do not add prose, a rule, or a second
example. The agent learns all other facts, such as `...deleted`, from an error when
it needs them.

The example has a range, because the first and the last line are often not enough
(`docs/traps.md`, "First, last, or an error"). The range is optional.

The name is optional: a bare `...` on both sides of one chunk pastes the skipped
text (rule 1.7.1).

### 1.2 More examples (not in the prompt)

Delete the middle: there is no mark in `REPLACE`.

```text
pkg/report.py
<<<<<<< SEARCH
def render(rows):
...
    return "\n".join(out)
=======
def render(rows):
    return format_rows(rows)
>>>>>>> REPLACE
```

Change one line in the middle. Two captures are pasted, so each has a name:

```text
pkg/cli.py
<<<<<<< SEARCH
def load(path):
...a
    data = read(path)
...b
    return data
=======
def load_config(path):
...a
    data = parse(path)
...b
    return data
>>>>>>> REPLACE
```

Move a function into a class, with a new first line and more indentation:

```text
pkg/cli.py
<<<<<<< SEARCH
def load(path):
...body
    return config
=======
>>>>>>> REPLACE
pkg/loader.py
<<<<<<< SEARCH
class Loader:
=======
class Loader:
    def load(self, path):
        ...body
        return config
>>>>>>> REPLACE
```

Choose one of two methods that have the same text:

```text
pkg/models.py:7-9
<<<<<<< SEARCH
    def get_instance(cls):
...
        return cls.one
=======
>>>>>>> REPLACE
```

Delete long lines, with only the start of each line:

```text
docs/traps.md
<<<<<<< SEARCH
| **`ansible.posix.patch` traps** | Requires ...
...
| **Pre-trained module name collision** | Overriding ...
=======
>>>>>>> REPLACE
```

Replace a real `...` line. The text is in the file, so nothing is skipped:

```text
story.md
<<<<<<< SEARCH
long long ago
...
=======
long long ago
once
>>>>>>> REPLACE
```

### 1.3 When a mark is plain text in `SEARCH`

Only the text at the matching place decides. Text at another place in the file
can cause an error, but it can never change what the chunk does.

1. A mark is plain text if the file has the same line at the matching place. The
   engine takes the reading with the most plain marks. Thus a `SEARCH` that is in
   the file verbatim is a plain chunk.
2. If the same chunk can also be read in another way at a place with no shared
   line, it is an error with path lines to copy. Example: a docstring has the
   text with a real `...`, and the function is below it.
3. If a bare `...` skips over a line that is only `...`, it is an error. The
   agent must use a name. This stops an old `SEARCH` with a real `...`.

### 1.4 What the mark stands for

1. Alone on a line, it stands for zero or more whole lines. There must be at
   least one line before it and one after it. A `SEARCH` can have many.
2. At the end of a line, it stands for the rest of that line. The text before it
   must match the start of the line exactly.
3. All other text must match exactly. There is no indent repair in a chunk that
   has a mark.

### 1.5 Which place is chosen

1. **Text, not code.** The engine compares lines. It does not know functions,
   indentation, or a language.
2. A chunk begins where its first lines match. A skip ends at the **first match** of
   the lines after it. Later matches of these lines do not count.
3. For a later end, add one more line before it, or write `path:START-END`.
4. If the first lines match at two or more places, count only the matches in the valid
   range: after the chunks above this one in the list, and before the chunks below it.
   If there is one way to put all chunks in the file from head to tail, the patch
   works. If there is more than one way, it is an error with path lines to copy. This
   is lesson 10 in `docs/rationale.md`, and it is sealed.
5. **Find each place where the chunk can begin.** The prototype stopped after 400
   matches, did not see the other places, and silently changed the first one.

### 1.6 `path:START-END`

1. The numbers are 1-based and inclusive, from the first to the last line of
   `SEARCH`.
2. Also accept `path:START`, `path:LINE:COLUMN` (the output of `rg`), and
   `path:L20-L45`. The column is ignored.
3. The text must match at these lines. If it does not, it is an error with the
   correct path to copy, also when there is only one match. Without this rule, a
   second run with no record could delete the other one of two equal functions.
4. The numbers choose between matches. `START-END` also gives a later end than the
   first match. They are for the next chunk only, also when this chunk is plain.
5. If a file with the name `a.py:7` exists, the line is a normal path.
6. A chunk with an empty `SEARCH` (a new file) cannot have numbers. `logs:1` is an
   error, and does not create a file `logs`. Use `copy` for such a name.

### 1.7 Paste, delete, move

1. `...` in `REPLACE` pastes the one bare capture of the same chunk, one time.
2. If `SEARCH` has two or more captures, each one that is pasted needs a name.
3. A bare capture that is not pasted is deleted.
4. `...name` pastes the text in any `REPLACE` of the same task, one or more
   times, also before the chunk that captures it.
5. A name is letters, digits, and `_`, and does not start with a digit. Each name
   is captured one time in a task.
6. A name that is never pasted is an error. Only the reserved name `...deleted`
   needs no paste. It can be used many times.
7. A capture holds only the skipped lines. When it is pasted, the line before it
   and the line after it in `SEARCH` must also be in a `REPLACE`, or a new line
   must be directly at this side of the paste. Otherwise a line would be lost,
   and this is an error.
8. **Indentation of a named paste of whole lines.** `W` is the spaces or tabs
   before the first captured line that is not blank. `T` is the spaces or tabs
   before the mark in `REPLACE`. `S` is the same for the mark in `SEARCH`.
   - No change if `T` is empty, if `T` equals `S`, or if `T` equals `W`.
   - Otherwise, in each captured line that starts with `W`, replace this `W` with
     `T`. Do this one time, at the start of the line.
   - Blank lines, and lines that do not start with `W`, do not change. An example
     is a multi-line string at column 0.
   - If `W` and `T` do not use the same character (space or tab), it is an error.
     An empty `W` is always correct.

   Example: the body has 4 spaces, a nested line has 8, and the mark has 8. The
   result is 8 and 12. The 8 is the new place of the first line. It is not added
   to the 4.

### 1.8 `...` in `REPLACE` that nothing captured

It is plain text, and not an error. A line in `story.md`, a Python stub, and text
that ends in `...` are normal edits.

- A mark alone on a line pastes only captured lines. A mark at the end of a line
  pastes only the captured rest of a line. Thus `def f(x): ...` in `REPLACE` is
  plain text when `SEARCH` skipped whole lines.
- The engine prints a note, because a lazy agent can write the full `SEARCH` and
  then `...` to keep lines. The note is also for `# ...`, and for a long line
  that is cut with `...`. The trial ([trial.md](trial.md)) counts
  false notes.
- **One narrow error.** One chunk deletes text with a bare `...`. Another chunk
  has a `...` line that nothing captured, **and also the line next to that skip**.
  This is a move without a name, and the code would be lost. A stub or a
  `story.md` line in another chunk is not an error. `...deleted` in `SEARCH`
  confirms the delete.

### 1.9 Order

Every chunk, also a plain one, is matched with the files as they are before this
**task**. Today a later chunk sees the text of earlier chunks. This changes. A
later task in the same batch still sees the result of the earlier tasks.

- **Chunks in one file must not overlap.** A chunk covers all lines from its
  first to its last `SEARCH` line, also context lines and skipped lines. Two
  chunks that share a line are an error. Write near edits as one chunk.
- Chunks that touch, with no shared line, are correct.
- `./a.py` and `a.py` are the same file.
- The agent lists the chunks from head to tail. Another order gives the same result if
  each chunk is clear without the order. If the order does not fit the file, a chunk
  can use only the lines that no other chunk has.
- The engine applies the chunks of a file from the last line to the first. Thus
  an edit does not move the lines of the next one.
- With `atomic: false`, files that share a name are still one group: all of them
  are matched and validated before one of them is written.

## 2. Required behavior

An in-memory prototype gave these results on 2026-12-18. It is not the engine,
and no model has used this syntax yet. Each row needs a real test on the engine.

### 2.1 These work

The prototype ran 43 cases. Each one gave no change in the `--check` pass, in a
second run, and in a `--check` pass after a formatter changed the file. After a
later edit, a second run gave no change or a safe error. No case made a second
edit.

| Group | Cases |
|---|---|
| Delete and keep | Delete, rename and keep, add a line first or last |
| Many marks | `...a` and `...b` around one changed line, swap two functions |
| Move | To a file, to a new file, with a new first line, paste before cut |
| Indentation | Function to method, method to function, nested lines, blank lines, a string at column 0, tabs |
| Numbers | `:7`, `:7-9`, `:4:9`, `:L2-L4`, one of two equal functions |
| First match | Common last line, Go `}`, two methods on purpose with a range |
| Long lines | Delete, change the start, make the start longer |
| Real `...` | Replace it, keep it, add it, JavaScript `...base`, write a stub in 3 ways |
| Collision | A skip in a file that has a real `...` at another place |
| Order | Plain and skip in one file, two chunks that touch, a move and a stub in one task |
| Many tasks | Numbers and then a new edit, task 2 uses the text of task 1 |
| Runs | Batch X, batch Y back, then batch X again: X is applied |

### 2.2 These are errors

| Agent writes | Why it is dangerous |
|---|---|
| Bare `...` to move text to another chunk | Deletes text |
| Paste with no line on one side | Loses a line |
| Name never pasted, or a typo in the name | Deletes text |
| Same text in two places, with no number | Wrong place |
| Numbers that do not fit the text | Wrong place in a second run |
| Verbatim at one place, and a skip at another | Wrong place |
| Bare `...` that skips over a real `...` | Deletes text |
| Two or more bare `...` in `SEARCH`, and any in `REPLACE` | Wrong body |
| One bare `...`, pasted two times | Not clear |
| `...name` for the rest of a line, pasted as whole lines | Not clear |
| Mark with spaces for a text with tabs | Mixed indentation |
| `# ...` in `SEARCH`, no last line, wrong first or last line | No match |
| `SEARCH` quotes an earlier chunk of the task | No match |
| Two chunks share a line: changed, context, or skipped | Not clear |
| New file with numbers (`logs:1`) | Wrong file name |

### 2.3 How often one place is found

For each function of 20 or more lines, `SEARCH` had the first line, `...`, and
the last line or lines. "Too early" is a chunk that ended before the end of the
function. The other cases are an error, because the first line is there two times.

| Functions | Last lines | Full function | Too early | With `:START-END` |
|---|---|---|---|---|
| Python standard library, 2901 | 1 | 90.0% | 3.0% | 100% |
| Python standard library, 2901 | 2 | 93.2% | 0.4% | 100% |
| Go standard library, 1621 | 1 | 99.9% | 0% | 100% |
| Go standard library, 1621 | 2 | 100% | 0% | 100% |

If each later last line counts as a match, 23% of the Python functions and 91% of
the Go functions give an error.

**Speed.** In a file with 20,000 lines and 4,000 equal methods, `SEARCH` must find
all 4,000 places in less than 2 seconds on the CI machine. With 4 times the lines,
the time must be less than 6 times as long.

### 2.4 Accepted risks

- The agent remembers a Python stub (`def f(x):`, then `...`), but the file has
  real code there now. `...` then skips, and the edit replaces the real code.
- A lazy agent writes the full `SEARCH`, and `...` only in `REPLACE`. The code is
  replaced by a real `...`. This is also so today. The engine prints a note, but
  this result still counts as silent wrong in the trial.
- A chunk has more text than the agent remembers, or it ends at an earlier match than
  the agent means. The engine cannot know this.
- New indentation also changes the lines of a multi-line string that start with
  `W`.
- Two equal functions touch, with no line between them. After one is deleted, the
  other one is at the same lines. Without a record (rule R9), a second run deletes
  it. With a record, rule R1 stops this.

Thus the engine prints one line for each skipped range, and says what it did:
`a.py: ... = L12-40, 29 lines, deleted` (or `kept`, or `moved`). `aaah undo` can
restore the file.

## 3. Proof, write order, and the second run

`aaah` runs each batch again with `--check`. A chunk that adds a line and keeps
`...` still matches, so it would add the line **two times**. `path:START-END` can
delete one of two equal functions, and then the other one. Thus "done" needs
proof. The rules are for `aider_edit`, `text_replace`, and `copy`.

### 3.1 What is wrong today

Real runs of the engine at `86fe1fd` gave these results:

| Case | Today |
|---|---|
| `atomic: false`, the second file fails | The first file is changed, but there is no record. `aaah undo` says "nothing to undo". |
| Process stops after a write, before the record | The same: the record is written last. |
| Batch with two edit tasks, then `aaah undo` | Only the last task is restored. `README.md` says "the most recent batch". |
| Batch with 25 edit tasks | Only 20 entries are kept. The batch removes its own first records, and a second run fails. |

### 3.2 The record

- There is one entry for each **run** (one `aaah` batch), not for each task. The
  ring keeps 20 runs. It never removes the entry of the current run. `aaah undo`
  restores one run.
- For each file, the entry has the old text and a list of **steps**:
  - Step 0 has the hash before the run changed the file. It also has the chunks of
    this batch that were already done at that time.
  - Each task that changes the file adds a step: its chunks as written (path line,
    `SEARCH`, `REPLACE`), and the hash after it.
- Step 0 must keep the chunks that were already done. Example: task 1 passes, task
  2 fails, and the agent sends the batch again. This new run changes the file only
  in task 2. Without step 0, the newest run does not know task 1, and the
  `--check` pass fails. The first version of these rules had this error.
- With `AAAH_NO_UNDO=1`, save all this without the old text. `aaah undo` then stops
  with an error. It must not restore an older run.
- The `--check` pass is a new process. Give it the run ID, and read the saved
  record. Today it counts each edit as recorded, so `aaah --check` before the
  first run accepts a delete with a typo.

### 3.3 Write order

For each task:

1. Match and validate all chunks in memory. Write temporary files next to the
   targets.
2. Add the step to the record, and flush it to disk.
3. Rename the files one by one. First the files that do not lose captured text,
   then the files that lose it. Thus a stop in the middle of a move leaves the
   text in two files, and never in none.

With `atomic: false`, do this for each file, or for each group of files that share
a name.

After a stop, each file has the hash of its last step (written) or of the step
before it (not written). A second run then completes the batch with R1 and R2. If two
files give text to each other, no order is safe. Then R10 gives an error, and
`aaah undo` restores both files.

### 3.4 Is a chunk done?

"Newest run" is the newest run that changed this file. Older runs are never proof.
Otherwise the same batch, sent again after a later batch changed the text back, is
skipped silently. Captured text in `REPLACE` matches any text.

Compare the hash of the file with the steps of the newest run. If two steps have
the same hash, use the last one. "Other hash" means that no step has this hash. Use
the rules in this order:

| Rule | Condition | Result | Proof |
|---|---|---|---|
| R1 | File has the hash of a step. Chunk is in this step, or in an earlier one. | Done | Hash |
| R2 | File has the hash of a step. Chunk is only in a later step. | Not done, apply | Hash |
| R3 | `--check` pass of the same run. Other hash. Chunk has numbers, or `SEARCH` has no match. | Done | This run made the edit. A later task or a formatter changed the file. |
| R4 | Newest run, other hash. Chunk has numbers, and `SEARCH` matches at some place. | Error E20 | None: the numbers are old |
| R5 | Newest run, other hash. `REPLACE` is in the file, and `SEARCH` has no match, many matches, or would match again after the edit. | Done | Record, and the text is there |
| R6 | Newest run, other hash. `SEARCH` has no match, and `REPLACE` is empty. | Done | Record, and the text is gone |
| R7 | Newest run, other hash. `SEARCH` has no match, and `REPLACE` is not in the file. | Error E20 | None |
| R8 | Newest run, other hash. `SEARCH` has one match, and `REPLACE` is not there. | Not done, apply | The text is back |
| R9 | Not in the newest run. | Never done. If `REPLACE` is already at this place: error E21 | None |
| R10 | The capture chunk is done, but the chunk with the paste is not. | Done if this chunk is in the newest run and its `REPLACE` is in the file. Otherwise error E22. | Record, and the text is there |

- Check R5, R6, and R7 before any error for a wrong `...` line. An edit can remove
  a real `...`, and then `...` looks like a skip in the second run.
- Do not use R5 or R9 for a paste when the capture is in the same file. Do the cut
  and the paste again. The bytes are equal, so the result is `changed 0`.
- R9 changes today's behavior. Today an insert counts as done when the new text is
  already there, with no record. After 20 newer runs, a finished batch is an
  error.

The prototype stopped at each point of 4 batches with two files, and ran the batch
again. With a record, all of them were completed. Without a record, all of them
gave an error and changed nothing. It also ran 3 batches with two tasks for one
file in 3 ways: task 2 failed, a stop before the write of task 2, and the same
batch with one more task. All 9 were completed, and the next run changed nothing.

## 4. Error text

Rules for each error:

- Say what is wrong in a few words, then what to write. Give text to copy.
- Do not explain the syntax rules. Do not use words that the prompt does not use.
- Start with `chunk #N: path:`, as today. The tables do not show this part.
- Check all chunks, and report all errors together. Write nothing.
- Check E3 and E4 before E1. Otherwise E1 can say that the closest line to a line
  is the same line.
- Give at most 5 places, and the total number. `Closest to` shows at most 60
  characters of the line.

The families are for the repair trial in [trial.md](trial.md).

### 4.1 New errors (text of the prototype)

| ID | Family | Case | Text |
|---|---|---|---|
| E1 | Find | Wrong first line | `SEARCH not found. Closest to 'def tial(x):': L12 'def tail(x):'` |
| E2 | Find | Wrong last line | `the first lines match at L12, but the last lines are not below them. Closest to 'return q': L14 'return y'` |
| E3 | Find | `# ...` in `SEARCH` | `SEARCH not found. To skip lines, write only '...' on the line` |
| E4 | Find | No line before or after | `write a line before and after each '...'` |
| E5 | Place | Two or more places | `2 matches. Write the path as one of: t.py:2-4, t.py:7-9` |
| E6 | Place | Numbers do not fit | `SEARCH is not at L99. Write the path as one of: a.py:12-14` |
| E8 | Place | New file with numbers | `a new file cannot have line numbers. If the name is 'logs:1', use copy` |
| E9 | Names | Two or more bare `...` | `2 '...' in SEARCH. Name the ones you paste: '...a', '...b'; name the others '...deleted'` |
| E10 | Names | Bare `...` pasted two times | `'...' is pasted 2 times. Name it in both parts: '...body'` |
| E11 | Names | Bare `...` for a move | `this chunk did not capture '...', and a.py would lose its skipped text. Use '...body' in both places to move it, or '...deleted' in SEARCH to delete it` |
| E12 | Names | Name not pasted | `'...body' is never pasted. Write it in a REPLACE, or use '...deleted' in SEARCH to delete it` |
| E13 | Names | Name captured two times | `'...a' is captured 2 times. Use another name` |
| E14 | Names | Wrong kind of paste | `'...r' is the rest of a line; write it after the start of that line` |
| E15 | Real `...` | Skip over a real `...` | `'...' skips L2-4, and L3 is a real '...'. Name the skip: '...body' to paste it, '...deleted' to delete it` |
| E16 | Paste boundary | Line lost, with a name | `'def tail(x):' would be lost. Write it, or a new line, before '...body' in REPLACE` |
| E17 | Paste boundary | Line lost, bare | `'return y' would be lost. Write it, or a new line, after '...' in REPLACE. For a real '...', use '...deleted' in SEARCH` |
| E18 | Order | Two chunks overlap | `chunks #1 (L12-13) and #2 (L13-14) overlap. Write them as one chunk` |
| E19 | Order | Quotes an earlier chunk | `SEARCH not found. It quotes an earlier chunk, but SEARCH sees the file before this task. Quote the old text, or join the chunks` |
| E20 | Done | Chunk applied before | `chunk already applied, and the file changed since. Remove the chunk; to apply it again, add a line to SEARCH` |
| E21 | Done | New text is there, no record | `REPLACE is already at L1. Remove the chunk; to add it again, add a line to SEARCH` |
| E22 | Done | Moved text is missing | `'...body' was already moved, but it is not here. Run 'aaah undo', then send the batch again` |
| E23 | Indentation | Tabs and spaces | `'...body' holds lines that start with tabs. Indent the mark in the same way, or write the lines` |
| E25 | Names | Name in `REPLACE`, bare `...` in `SEARCH` | `'...body' is not captured. Name the skip '...body' in SEARCH too, or '...deleted' to delete it` |
| E26 | Names | `...deleted` in `REPLACE` | `'...deleted' cannot be pasted. Use another name` |
| E27 | Order | Two chunks for one new file | `chunks #1 and #2 create the same file. Write them as one chunk` |
| E28 | Done | R9 for `text_replace` | `the new text is already at L1. Remove this edit; to add the text again, add a line to old_text` |

E14 has a second form: `'...a' is whole lines; write it alone on a line`.

There is no E7 and no E24: they were for an engine that looked at code.

E25 to E28 were found when the engine was built. Without them, these cases were a
silent choice, a name written as text, or lost text.

Notes are not errors:

| ID | Case | Text |
|---|---|---|
| N1 | `...` in `REPLACE` that nothing captured | `note: a.py: wrote '...' as plain text; SEARCH did not capture it` |
| N2 | Each skipped range | `a.py: ...body = L12-40, 29 lines, moved` |
| N2 | The same last line is there again before the next chunk | `a.py: ...body = L12-40, 29 lines, kept. Later end? 'aaah undo', use a.py:11-52` |
| N3 | New indentation | `a.py: ...body, indent 4 -> 8` |
| N4 | The neighbors made a plain chunk clear | `chunk #1 changed a.py:2-3. collision with a.py:6-7. Option: 'aaah undo', edit and go again` |

### 4.2 Today's errors to change

| ID | Today | Change to |
|---|---|---|
| T1 | `the old text (block #2) is there 2 times; it must be there once` | E5 |
| T2 | `the old text (block #2) is there 0 times; it must be there once`, then a diff | `SEARCH not found.`, then the same diff |
| T3 | `matched as mid-line substring on L81; include the full line or use text_replace` | `SEARCH is a part of L81. Write the full line, or use text_replace` |
| T4 | `file already exists; provide SEARCH lines to edit it` | No change |
| T5 | Last line: `atomic: 0 files written; fix the failed blocks and re-run, or patch the saved batch and run ...`, then `saved ...; fix ... and run ...` | `0 files written. Correct the chunks and send the task again` |

Today's last lines give two ways to continue, and the saved path two times.
Agents in the `py2apk` runs never used `--retry` for a wrong `SEARCH`
(`docs/traps.md`, section 6, Trap A). Keep the `--retry` text for other failures.

## 5. Why this syntax

- `docs/traps.md` starts with the list of traps that led to this design.
- **Not a documented format.** The Aider docs and its prompt do not mention
  `...`. Its parser has a hidden fallback, "Try to handle when it elides code
  with ..." (`try_dotdotdots` in `editblock_coder.py`). It tries the verbatim
  text first, and `...` must be in both parts. This shows that models write
  `...` without a prompt. It does not show that they write it correctly.
- The prompt says only "skip and capture with `...<name>?`". The example has the
  same name on both sides, so the agent sees that a paste needs a capture.
- `...body` looks like JavaScript rest and spread: `[first, ...rest]`.
- `path:20-45` is a form that agents read in tool output each day.
- Lesson 1 in `docs/rationale.md` says not to add untrained patch syntax. This
  goal is an exception. A trial after the goal checks it ([trial.md](trial.md)).
- **Value.** `proposal-py2apk.md` reports 121 edit tasks. Two were long moves:
  406 lines, sent as about 812. The gain is large but rare. The number is from
  that report and is not verified.

### Rejected options

| Option | Why not |
|---|---|
| `SEARCH partial=...`, `as=`, `lines=a-b`, new verb `SPAN` | New syntax to teach. |
| Line numbers without text | Silent wrong edit when the file changed. |
| `@name` for the captured text | Looks like a Python decorator (`@cache`). |
| `...` always plain text, names always needed | The lazy form fails one time before the agent learns it. |
| Find the end of the function by indentation | The engine must understand code. It is a patch, and it compares text. |
| An error for a second last line | `}` is in each Go file many times. See 2.3. |
| Match two bare `...` by order | Silent wrong edit when the agent swaps two parts. |
| Error for each `...` that nothing captured | Blocks a normal edit, such as a Python stub. |
| Bare `...` on both sides written as plain text | Deletes the skipped text silently. |
| Any real `...` in the file makes `...` plain text | Unrelated text changes what a chunk means. |
| Old numbers are ignored when there is one match | A second run can delete the other equal function. |
| A long bullet that explains delete, move, and line numbers | The example and the errors teach this. |
| Ask for two last lines in the prompt | One more line or numbers do the job with less text. |
| Later chunks see earlier edits | Numbers and captured text are not clear. |
| Two chunks can share a context line | One more rule. One chunk is the correct way to write near edits. |

## 6. Known limits

- Backward compatibility is not a goal. JSONL batches are not kept.
- `...` in the middle of a line is plain text. Use `text_replace` for this.
- A chunk cannot hold `SEARCH/REPLACE` marker lines. Use `text_replace`, as today.
- Validation is on by default for each write (`validate: false` turns it off).
  An edit fails if any syntax error remains in the file.

## Git Pin Points
- goal first verification passed: `aeaa0e5`
- goal last verification passed: `29afe7e`
