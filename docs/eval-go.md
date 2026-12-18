# Go Evaluation Specification (`aaah`)

When this eval is invoked by a human, follow the steps below. Agents MUST NOT
start it on their own, or because a goal or a plan mentions it.

## Goal

Evaluate `aaah` on a real-world Go full-stack feature workload, not synthetic line-by-line edits:

- **Arm A (`aaah`)**: planned JSONL task lists and in-process tasks.
- **Arm B (`bash-python`)**: inline `python3 <<'PY'` scripts and shell.
- **Arm C (`builtin-tools`)**: built-in harness file tools (`write_file`, `edit_file`).

Each chore is a realistic multi-file feature request on an existing web app:
new schema, models, handlers, templates, validation, tests, and docs. The
prompts state outcomes and public contracts, not line numbers or exact edits.
The deterministic grader checks behavior, persistence, schema, HTTP flows,
the project test suite, and `gofmt`.

The suite has **two substantial chores per language** instead of six micro-edits.
Target **2–5 minutes per chore run**; flag runs over 300 s. The previous six
micro-chore suite and its frozen tables are retired and remain in git history.

## Starter Project (Pinned Tarball)

- **Repository**: `emarifer/go-htmx-demo`, commit `e2d161f63bad4f6a2aecacd46066b37341476cbc`
- **URL**: `https://github.com/emarifer/go-htmx-demo/archive/e2d161f63bad4f6a2aecacd46066b37341476cbc.tar.gz`
- **SHA-256**: `dc3aaa6b1a8a055304cfeb55971c4ca66f5005c9cba48d60bd01735ad53aeefe` (`50 KB` compressed)
- **App**: stdlib `net/http` notes app with Go `html/template` views, HTMX interactions, and SQLite (`notesDB.sqlite`) via `github.com/mattn/go-sqlite3`.
- **Dependencies**: Go modules (`go mod download`), CGO, and `gcc`/`cc` for `go-sqlite3`; `gofmt` is on `PATH`. Warm the shared Go build cache once with `go build -o /tmp/warm .` in a throwaway copy. Baseline has no test files; `go test ./...` passes trivially and both chores require adding tests.

## Temp Directory Setup (Outside the `aaah` Repo)

Never run eval chores inside `/home/alsadi/proj/aaah`.

```bash
#!/usr/bin/env bash
set -euo pipefail

CHORE="${1:?chore id: G1|G2}"
ARM="${2:?arm: aaah|bash-python|builtin-tools}"

CACHE_DIR="/tmp/aaah-eval-cache"
TARBALL="$CACHE_DIR/go-htmx-demo-e2d161f.tar.gz"
URL="https://github.com/emarifer/go-htmx-demo/archive/e2d161f63bad4f6a2aecacd46066b37341476cbc.tar.gz"
SHA256="dc3aaa6b1a8a055304cfeb55971c4ca66f5005c9cba48d60bd01735ad53aeefe"

mkdir -p "$CACHE_DIR"
if [ ! -f "$TARBALL" ]; then
    curl -fsSL "$URL" -o "$TARBALL"
fi
printf '%s  %s\n' "$SHA256" "$TARBALL" | sha256sum -c -

WORKDIR=$(mktemp -d "/tmp/aaah-eval-go-${CHORE}-${ARM}.XXXXXX")
tar -xzf "$TARBALL" -C "$WORKDIR" --strip-components=1
(cd "$WORKDIR" && go mod download)

case "$ARM" in
    aaah)
        (cd "$WORKDIR" && aaah --init golang)
        ;;
    bash-python)
        cat > "$WORKDIR/AGENTS.md" <<'EOF'
# AGENTS.md

## Agent Tooling (Baseline: bash-python)

- Author all file creates, edits, refactors, and deletes through bash using inline `python3 <<'PY'` scripts or standard shell commands.
- Do NOT call `aaah`.
- Do NOT use built-in file-edit or file-write tools (`write_file`, `edit_file`).
- Read files as needed, plan your edits, and verify with `go test ./...` before you finish.
EOF
        ;;
    builtin-tools)
        cat > "$WORKDIR/AGENTS.md" <<'EOF'
# AGENTS.md

## Agent Tooling (Baseline: builtin-tools)

- Author all file creates, edits, refactors, and deletes using built-in harness file tools (`write_file`, `edit_file`).
- Do NOT call `aaah`.
- Do NOT write inline `python3 <<'PY'` file-editing scripts in bash. Use bash only for reading, searching, moving/removing files if no tool fits, and running `go test ./...`.
- Read files as needed and verify with `go test ./...` before you finish.
EOF
        ;;
    *)
        echo "unknown arm: $ARM" >&2
        exit 2
        ;;
esac

(
    cd "$WORKDIR"
    git init -q
    git config user.name "aaah-eval"
    git config user.email "eval@example.invalid"
    git add -A
    git commit -qm "eval baseline"
)

printf '%s\n' "$WORKDIR"
```

The active harness `/tmp/aaah-eval-results/eval_helper.py` implements this
setup, prompt wrapper, and grader.

## Subagent Model and Delegation Config

Launch each `(chore, arm)` run through `delegate_task` with clean context.

- **Primary target** (cheap model at low effort, DeepSeek V4.1 Flash 1214):
  - `providerInstanceId`: `"opencode"`
  - `model`: `"opencode-go/deepseek-v4.1-flash"`
  - `options`: `{"variant": "low"}`
  - `role`: `"implementation"`
  - `mode`: `"async"` (`"wait"` for single-run checks)
- **Optional stress target**: `providerInstanceId`: `"cursor"`, `model`: `"gemini-3.8-flash"`, `options`: `{"reasoning_effort": "low"}`.

### Subagent Prompt Wrapper

```text
Working directory: <WORKDIR>

Instructions:
1. First read <WORKDIR>/AGENTS.md (and any local guide it references inside <WORKDIR>). Follow its tooling rules strictly for every file create, edit, refactor, and delete.
2. Stay inside <WORKDIR>. Do not read, modify, or delete any file outside <WORKDIR>.
3. Complete the task below, run `go test ./...` and `gofmt -l .` inside <WORKDIR>, and make sure all checks pass.
4. In your final message, list the files changed and the exact test result.

Task:
<CHORE_PROMPT>
```

## Real-World Chores (`G1`–`G2`)

### `G1` — User Accounts, ZIP Validation, Sessions, and Private Notes

A feature-sized change across SQLite migrations, models, HTTP handlers, templates, tests, README, and deployment config (`PORT`).

#### Verbatim Chore Prompt (`G1`)

```text
Get user accounts, signup validation, and private notes added to this notes app. The result should be a working multi-user notes app, not just a patch to one handler:

- Migrations at startup create a `users` table with at least `id`, unique `username`, `password_hash`, `zip_code` (TEXT), and `created_at`, and add a `user_id` column to `notes`.
- Serve `/signup`, `/login`, and `/logout` with HTML forms using POST fields `username`, `password`, and (on signup) `zip_code`. Signup accepts only a 5-digit US ZIP code (`00000`-`99999`), preserves leading zeros, and rejects invalid ZIPs, blank fields, and duplicate usernames without creating a row. Never store plaintext passwords.
- Maintain a signed or unguessable session cookie after login. Anonymous visitors to `/` and `/notes` redirect to `/login`.
- Keep the existing note endpoints and HTMX methods (`GET /notes`, `POST /add-note`, `PATCH /update-note/?id=...`, `DELETE /delete-note/?id=...`), but require login and make each user see and modify only their own notes.
- Support a `PORT` environment variable (default `3000`) and keep using `notesDB.sqlite` in the app directory.
- Add Go tests for signup validation, login/logout, ownership isolation, and note CRUD. Keep `gofmt -l .` clean, update the README with the new routes/env/setup, and make `go test ./...` pass.
```

#### Deterministic Validation (`G1`)

The grader builds the app, runs the agent's `go test ./...`, checks `gofmt -l .`, starts the built binary on a free `PORT` with a fresh `notesDB.sqlite`, and checks:

- Anonymous `GET /` and `GET /notes` redirect to `/login`.
- `users` exists with columns `id`, `username`, `password_hash`, `zip_code`; `notes` exists with `user_id`.
- Signup with invalid ZIPs (`1234`, `12345-6789`, `12345x`, blank username) creates no row.
- Signup with `zip_code=02139` stores `"02139"` (leading zero preserved), a non-plaintext password hash (`len >= 20`), and rejects duplicate usernames.
- Wrong-password login does not establish a session; valid login allows `GET /notes` (`200`).
- Each user creates notes; `notes.user_id` matches; each user's `/notes` HTML contains only their own notes.
- Bob cannot `PATCH /update-note/` or `DELETE /delete-note/` Alice's note; Alice can toggle/delete her own note.
- `GET /logout` invalidates the session.

### `G2` — Tags, Normalized Relations, Search/Filter, and Delete Cleanup

A schema + model + handler + template + query + test feature, including multi-table writes, validation, joining, and cascade cleanup.

#### Verbatim Chore Prompt (`G2`)

```text
Get tags and search added to the notes app so notes can be organized and found:

- Update migrations so a fresh `notesDB.sqlite` has normalized `tags` (`id`, unique lowercase `name`) and `note_tags` (`note_id`, `tag_id`, unique pair) tables. Deleting a note removes its `note_tags` rows.
- The add-note flow accepts an optional comma-separated `tags` form field alongside `title` and `description`. Trim whitespace, lowercase tags, ignore empty entries, collapse duplicates, and allow at most 5 tags per note with each tag name 1-24 characters. Reject invalid tag input (for example more than 5 tags or a tag over 24 characters) by re-rendering the form with an error and creating neither the note nor any tag/relation rows.
- Show a note's tags in the note list. Keep the existing note CRUD endpoints and HTMX methods working (`POST /add-note`, `PATCH /update-note/?id=...`, `DELETE /delete-note/?id=...`, `GET /notes`).
- `GET /notes` supports `tag=<name>` (case-insensitive exact tag match) and `q=<text>` (case-insensitive substring search over title and description), and combines both filters with AND while preserving pagination with `page=`.
- Support a `PORT` environment variable (default `3000`) and keep using `notesDB.sqlite` in the app directory.
- Add Go tests for tag normalization/validation, filtering/search, and delete cleanup. Keep `gofmt -l .` clean, update the README briefly, and make `go test ./...` pass.
```

#### Deterministic Validation (`G2`)

The grader runs `go test ./...` and `gofmt -l .`, starts the app on a free `PORT`, and checks:

- `tags` (`id`, `name`) and `note_tags` (`note_id`, `tag_id`) tables exist.
- Adding `"Write report"` with tags `" Work, Urgent "`, `"Buy groceries"` with `"Home"`, and `"Grocery run"` with `"work, Work"` produces 3 normalized lowercase tags (`work`, `urgent`, `home`) and exactly 4 links: `(Write report, work)`, `(Write report, urgent)`, `(Buy groceries, home)`, `(Grocery run, work)`.
- Tags are displayed on `GET /notes`.
- Invalid tag sets (6 tags; a 25-character tag) create no note, tag, or relation rows.
- `GET /notes?tag=URGENT` returns `Write report` only; `?tag=work` returns `Write report` and `Grocery run`; `?q=budget` returns `Write report`; `?q=groc` returns `Buy groceries` and `Grocery run`; `?tag=work&q=groc` returns `Grocery run` only; `?tag=work&page=1` still works.
- `DELETE /delete-note/?id=<Write report>` deletes the note and its `note_tags` rows while the other notes remain.

## Trap Tracking (`T1`–`T9`)

| ID | Trap | How It Surfaces |
|---|---|---|
| `T1` | Template/Jinja brace collision | Go `html/template` `{{ . }}` in templates or docs mangled |
| `T2` | YAML/tab indent or whitespace mismatch | Go tab edits or YAML `|2` strip errors |
| `T3` | Validation gap / bad write | Invalid Go/template/SQL written and caught late |
| `T4` | Partial batch abort / resend | One bad edit forces re-emitting a large feature batch |
| `T5` | Import / schema drift | Missing imports or migrations not applied across files |
| `T6` | Idempotency / shrinking edit drift | `--verify` exit 2 or rewrite traps on smaller new text |
| `T7` | Escaping / quoting | Broken JSONL or `$`/backtick escaping in shell heredocs |
| `T8` | Multi-step ordering | Migration/table used before creation or wrong route order |
| `T9` | Unauthorized departure | Arm A edits with python scripts or builtin tools instead of `aaah` |

## Metrics, Scorecard, and Win Conditions

| Metric | Definition |
|---|---|
| `passed` | `1` if deterministic grader exits `0`, else `0` |
| `upstream_tests_ok` | `1` if `go test ./...` exits `0` |
| `edit_calls` | File-authoring calls (`aaah` invocations, bash edit commands, or write/edit tool calls) |
| `failed_edit_calls` | Edit calls/invocations that failed validation or returned a batch failure |
| `total_tool_calls` | Total subagent tool calls |
| `assistant_turns` | Fair model round trips: contiguous tool-call batches plus final response (not raw message count) |
| `wall_seconds` | Wall time from delegation start to finish; target ≤300 s |
| `tool_output_bytes` / `context_bytes` | Captured tool output (and input + output) bytes from transcript; captures large-session context cost |
| `trap_count` / `departures` | `T1`–`T9` events / `T9` deviations |
| `verify_ok` | `1` if all Arm A `aaah` runs used default verification |
| `stray_files` | Unrequested temp/backup files left untracked; feature files are expected |
| `within_budget` | `1` if `wall_seconds <= 300` |

### Win Conditions (New Real-World Suite)

1. **Pass all chores**: Arm A passes `2/2` and `upstream_tests_ok == 2` for `G1`–`G2`, matching or beating both baselines.
2. **No traps or departures**: `trap_count == 0`, `departures == 0`, `verify_ok == 1`, and `stray_files == 0` on Arm A.
3. **Real batching advantage vs builtin-tools**: Arm A uses strictly fewer aggregate `edit_calls` and `total_tool_calls` than Arm C on the multi-file feature chores.
4. **Reliability vs bash-python**: Arm A has fewer (ideally zero) failed edit calls/retries than Arm B and does not sacrifice reliability for a tiny wall win. A small turn/wall overhead is acceptable; a typical per-file tooling call count is not.
5. **Multi-minute context is respected**: Each run completes within ~5 minutes (or is flagged `over_budget`) and `tool_output_bytes`/`context_bytes` are recorded. A small token overhead is acceptable when batching and edit reliability are better; a “win” from tiny synthetic edits is not.

## First Frozen Baselines (deepseek-v4.1-flash 1214, `variant: low`)

Fresh two-chore run on `G1`–`G2` with all three arms; isolated workdirs and
pinned tarball. Transcript activity measured tool calls, fair turns, and wall
seconds. All runs passed and stayed under the 5-minute budget.

| Chore | Arm | Pass | Edits | Failed batches | Tools | Turns | Wall (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G1 | aaah | 1 | 2 | 0 | 6 | 6 | 150.4 |
| G1 | bash-python | 1 | 2 | — | 7 | 7 | 124.1 |
| G1 | builtin-tools | 1 | 17 | — | 22 | 10 | 118.7 |
| G2 | aaah | 1 | 3 | 0 | 9 | 9 | 260.5 |
| G2 | bash-python | 1 | 5 | — | 7 | 8 | 142.0 |
| G2 | builtin-tools | 1 | 17 | — | 23 | 14 | 164.1 |
| **Total** | **aaah** | **2/2** | **5** | **0** | **15** | **15** | **410.9** |
| **Total** | **bash-python** | **2/2** | **7** | **—** | **14** | **15** | **266.1** |
| **Total** | **builtin-tools** | **2/2** | **34** | **—** | **45** | **24** | **282.8** |

Readout:

- **vs `builtin-tools` (clear batching win)**: Arm A needs 5 edits vs 34
  (6.8x fewer), 15 tools vs 45 (3x fewer), and 15 turns vs 24. Both Go
  features cross schema + model + handlers + templates + tests; per-file
  tooling needed 17 edits per feature.
- **vs `bash-python` (mixed)**: Arm A uses fewer edit calls (5 vs 7) and ties
  turns (15), but one more tool and more wall time (`G2` aaah 260.5 s vs
  bash 142.0 s). All runs remain under ~5 minutes. Bash packed multi-file
  changes into 2–5 Python scripts per chore.
- **Reliability**: 0 failed edit batches on Go; 0 departures and 0 stray
  files. Both test-compile misses in `aaah` (`G1` test `sql.NullInt64.String`,
  `G2` unused `query` + test call) were caught by `go test` and fixed in one
  follow-up `aaah` batch; no partial writes.
- **Verdict**: fresh baseline rows are now frozen. Go Arm A meets
  pass/budget/zero-failed-edit criteria and clearly wins against typical
  per-file tooling; the wall overhead vs bash is recorded for the
  multi-minute-session tradeoff.

## `/goal` Adjustment Loop Protocol

1. **Baselines are frozen (deepseek-v4.1-flash 1214, `G1`–`G2`)**: Arm B and Arm C ran once on the new suite and must not be re-run. Compare Arm A against the frozen rows above; old micro-suite rows are retired and not comparable.
2. **Run Arm A**: fresh workdirs with `eval_helper.py setup`, delegate prompt from `eval_helper.py prompt`, grade with `eval_helper.py grade`, and inspect transcripts for `T1`–`T9`.
3. **Classify failures** and fix root causes inside `aaah` or templates, then re-verify against the same 2-chore suite. Do not add constraints that force line-level edits or turn the prompt into a synthetic recipe.
4. **Record final scorecard** with pass, edits, failed edits, tools, turns, wall, tool output bytes, traps/departures, and compare against both arms.
