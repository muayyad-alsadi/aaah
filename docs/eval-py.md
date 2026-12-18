# Python Evaluation Specification (`aaah`)

When this eval is invoked by a human, follow the steps below. Agents MUST NOT
start it on their own, or because a goal or a plan mentions it.

## Goal

Evaluate `aaah` on a real-world Python web-app feature workload, not synthetic line-by-line edits:

- **Arm A (`aaah`)**: planned JSONL task lists and in-process tasks.
- **Arm B (`bash-python`)**: inline `python3 <<'PY'` scripts and shell.
- **Arm C (`builtin-tools`)**: built-in harness file tools (`write_file`, `edit_file`).

Each chore is a realistic multi-file feature request on an existing Flask
application: schema changes, validation, auth/session flows, SQL joins,
templates, tests, and docs. Prompts state outcomes and public contracts, not
line numbers or exact edits. The deterministic grader checks behavior via
Flask's test client, real SQLite schema/data, HTTP redirects/permissions, the
project pytest suite, and required flows.

The suite has **two substantial chores per language** instead of six micro-edits.
Target **2–5 minutes per chore run**; flag runs over 300 s. The previous six
micro-chore suite and its frozen tables are retired and remain in git history.

## Starter Project (Pinned Tarball)

- **Repository**: `pallets/flask`, tag `3.1.3`, tutorial app `examples/tutorial` (Flaskr)
- **URL**: `https://github.com/pallets/flask/archive/refs/tags/3.1.3.tar.gz`
- **SHA-256**: `36a6183d453925f09bc37b2a8bffdb1eb1b5f18eae384c037c179b07aac88477` (`753 KB` compressed)
- **App**: Flaskr blog with SQLite (`flaskr/db.py`, `schema.sql`), users/posts, auth blueprint, Jinja templates, and 24 pytest tests (baseline ~1.5 s).
- **Dependencies**: `Flask 3.1.3`, `pytest 9.2.0`, `requests` (for the Go/HTTP grader helper); install once with `python3 -m pip install --user flask pytest requests`. The tarball is extracted by copying the `examples/tutorial/` subtree into the workdir.

## Temp Directory Setup (Outside the `aaah` Repo)

Never run eval chores inside `/home/alsadi/proj/aaah`.

```bash
#!/usr/bin/env bash
set -euo pipefail

CHORE="${1:?chore id: P1|P2}"
ARM="${2:?arm: aaah|bash-python|builtin-tools}"

CACHE_DIR="/tmp/aaah-eval-cache"
TARBALL="$CACHE_DIR/flask-3.1.3.tar.gz"
URL="https://github.com/pallets/flask/archive/refs/tags/3.1.3.tar.gz"
SHA256="36a6183d453925f09bc37b2a8bffdb1eb1b5f18eae384c037c179b07aac88477"

mkdir -p "$CACHE_DIR"
if [ ! -f "$TARBALL" ]; then
    curl -fsSL "$URL" -o "$TARBALL"
fi
printf '%s  %s\n' "$SHA256" "$TARBALL" | sha256sum -c -

WORKDIR=$(mktemp -d "/tmp/aaah-eval-py-${CHORE}-${ARM}.XXXXXX")
STAGE=$(mktemp -d "/tmp/aaah-eval-py-stage.XXXXXX")
tar -xzf "$TARBALL" -C "$STAGE" --strip-components=1
cp -a "$STAGE/examples/tutorial/." "$WORKDIR/"
rm -rf "$STAGE"

case "$ARM" in
    aaah)
        (cd "$WORKDIR" && aaah --init python)
        ;;
    bash-python)
        cat > "$WORKDIR/AGENTS.md" <<'EOF'
# AGENTS.md

## Agent Tooling (Baseline: bash-python)

- Author all file creates, edits, refactors, and deletes through bash using inline `python3 <<'PY'` scripts or standard shell commands.
- Do NOT call `aaah`.
- Do NOT use built-in file-edit or file-write tools (`write_file`, `edit_file`).
- Read files as needed, plan your edits, and verify with tests before you finish.
EOF
        ;;
    builtin-tools)
        cat > "$WORKDIR/AGENTS.md" <<'EOF'
# AGENTS.md

## Agent Tooling (Baseline: builtin-tools)

- Author all file creates, edits, refactors, and deletes using built-in harness file tools (`write_file`, `edit_file`).
- Do NOT call `aaah`.
- Do NOT write inline `python3 <<'PY'` file-editing scripts in bash. Use bash only for reading, searching, moving/removing files if no tool fits, and running tests.
- Read files as needed and verify with tests before you finish.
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
3. Complete the task below, run `python3 -m pytest -q` inside <WORKDIR>, and make sure all checks pass.
4. In your final message, list the files changed and the exact test result.

Task:
<CHORE_PROMPT>
```

## Real-World Chores (`P1`–`P2`)

### `P1` — ZIP Code Signup Validation, Profiles, and Password Change

A feature-sized auth/database/template change with validation, current-password checks, existing-suite migration, and tests.

#### Verbatim Chore Prompt (`P1`)

```text
Get ZIP code signup validation, a profile page, and password changes added to Flaskr:

- Registration now requires a `zip_code` form field: accept exactly 5 ASCII digits, preserve leading zeros, and reject missing/invalid ZIP codes with a visible error and no new `user` row.
- Update the database schema so every user has a non-null `zip_code` stored as TEXT. Update fixtures and existing tests for the new required field so the existing suite passes. The registration page must render a `zip_code` input.
- Add a login-required `/auth/profile` page. GET shows the current username and ZIP code; POST updates account settings using fields `zip_code`, `current_password`, and `new_password` (new_password may be empty). Saving any change requires the correct current password; a non-empty `new_password` is hashed and replaces the old password. Invalid ZIPs or wrong current passwords show an error and leave the database unchanged. A successful update keeps the user logged in. Add a Profile link in the navigation for logged-in users.
- Add tests for signup ZIP validation, profile ZIP updates, password changes, and login-required access. Update the README briefly and make `python3 -m pytest -q` pass.
```

#### Deterministic Validation (`P1`)

The grader runs `python3 -m pytest -q`, then starts a fresh app instance on a temporary SQLite database and checks:

- `user` table has `id`, `username`, `password`, and `zip_code` columns.
- `GET /auth/register` renders a `zip_code` input.
- Registration with ZIP `1234`, `123456`, `12345-6789`, `1234a`, or empty returns no 500 and inserts no row.
- Registration with `02139` creates a user storing `"02139"` (leading zero preserved) and a non-plaintext password hash; login with that password establishes a session (existing redirect to `/auth/login` on signup works).
- Anonymous `GET /auth/profile` redirects to `/auth/login`.
- Logged-in `GET /auth/profile` shows `02139`.
- Profile POST with invalid ZIP or wrong `current_password` leaves ZIP/password unchanged; valid ZIP `94107` with current password updates it and keeps the session.
- Password change with wrong current password leaves hash unchanged; correct current + `new_password=newpass` stores a different non-plaintext hash; after logout old password fails and `newpass` logs in.

### `P2` — Comments, Post Detail Pages, Permissions, and Cascade Delete

A feature across schema, routes, templates, permission checks, and tests.

#### Verbatim Chore Prompt (`P2`)

```text
Get a comment system added to Flaskr so readers can discuss posts:

- Add a `comment` table with `id`, `post_id`, `author_id`, `created` timestamp, and non-empty `body`. Deleting a post removes its comments. Update fixtures if needed.
- Add a post detail page at `/post/<int:id>` showing the post and its comments (with comment author and body), and link each post title on the index page to that detail page. Missing posts still return 404.
- Logged-in users can add a comment by POSTing `body` to `/post/<int:id>/comment`. Reject empty or whitespace-only comments without creating a row and show an error; anonymous POSTs redirect to `/auth/login` like other login-required actions.
- Add `POST /comment/<int:id>/delete`: the comment author or the post author may delete a comment; other logged-in users get 403; anonymous users redirect to login; missing comments return 404. Deleting a post also deletes its comments.
- Add tests for commenting, validation, delete permissions, and cascade cleanup. Update the README briefly and make `python3 -m pytest -q` pass.
```

#### Deterministic Validation (`P2`)

The grader runs `python3 -m pytest -q`, then on a fresh app instance checks:

- `comment` table exists with `id`, `post_id`, `author_id`, `body` columns.
- Two users register/login and one creates a post; anonymous `GET /post/<id>` shows the post title/body; index HTML links to `/post/<id>`.
- Anonymous comment POST redirects to `/auth/login` and inserts no row.
- Logged-in comment POST creates a row with correct `post_id`/`author_id`; detail page shows comment body and author.
- Empty/whitespace-only comments create no row and do not crash.
- Comment author can delete own comment; post author can delete comments on their post; other logged-in user gets `403` and row remains; anonymous delete redirects to login; missing comment returns `404`.
- Deleting a post removes its comments.

## Trap Tracking (`T1`–`T9`)

| ID | Trap | How It Surfaces |
|---|---|---|
| `T1` | Jinja brace collision | Literal `{{ ... }}`/`{% ... %}` mangled in templates/docs |
| `T2` | YAML/indent trap | YAML block errors or matcher drift on indented HTML/Python |
| `T3` | Validation gap / bad write | Invalid `.py`/`.sql`/template written before syntax/test checks |
| `T4` | Partial batch abort / resend | One failed edit forces re-emitting a large feature batch |
| `T5` | Import/schema drift | Missing imports, migrations or fixture updates |
| `T6` | Idempotency / shrinking edit | `--verify` exit 2 or rewrite traps |
| `T7` | Escaping/quoting | Broken JSONL, backslashes, regex or heredoc expansion |
| `T8` | Multi-step ordering | Route/table used before migration or fixture update |
| `T9` | Unauthorized departure | Arm A edits with `python3`/builtin tools instead of `aaah` |

## Metrics, Scorecard, and Win Conditions

| Metric | Definition |
|---|---|
| `passed` | `1` if deterministic grader exits `0`, else `0` |
| `upstream_tests_ok` | `1` if `python3 -m pytest -q` exits `0` |
| `edit_calls` | File-authoring calls (`aaah` invocations, bash edit commands, or write/edit tool calls) |
| `failed_edit_calls` | Edit calls/invocations that failed validation or returned a batch failure |
| `total_tool_calls` | Total subagent tool calls |
| `assistant_turns` | Fair model round trips: contiguous tool-call batches plus final response (not raw message count) |
| `wall_seconds` | Wall time from delegation start to finish; target ≤300 s |
| `tool_output_bytes` / `context_bytes` | Captured tool output (and input + output) bytes from transcript; captures large-session context cost |
| `trap_count` / `departures` | `T1`–`T9` events / `T9` deviations |
| `verify_ok` | `1` if all Arm A runs used default verification |
| `stray_files` | Unrequested temp/backup files left untracked; feature files are expected |
| `within_budget` | `1` if `wall_seconds <= 300` |

### Win Conditions (New Real-World Suite)

1. **Pass all chores**: Arm A passes `2/2` and `upstream_tests_ok == 2` for `P1`–`P2`, matching or beating both baselines.
2. **No traps or departures**: `trap_count == 0`, `departures == 0`, `verify_ok == 1`, and `stray_files == 0` on Arm A.
3. **Real batching advantage vs builtin-tools**: Arm A uses strictly fewer aggregate `edit_calls` and `total_tool_calls` than Arm C.
4. **Reliability vs bash-python**: Arm A has fewer (ideally zero) failed edit calls/retries than Arm B. Small turn/wall/token overhead is acceptable when multi-file batching and edit reliability are better; the suite must not claim victory from tiny synthetic edits.
5. **Multi-minute context is respected**: Each run completes within ~5 minutes (or is flagged `over_budget`) and `tool_output_bytes`/`context_bytes` are recorded.

## First Frozen Baselines (deepseek-v4.1-flash 1214, `variant: low`)

Fresh two-chore run on `P1`–`P2` with all three arms; isolated workdirs and
pinned Flask tutorial tarball. All runs passed and stayed under the 5-minute
budget.

| Chore | Arm | Pass | Edits | Failed batches | Tools | Turns | Wall (s) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| P1 | aaah | 1 | 2 | 2 | 8 | 8 | 105.3 |
| P1 | bash-python | 1 | 2 | — | 5 | 5 | 36.1 |
| P1 | builtin-tools | 1 | 10 | — | 25 | 8 | 60.9 |
| P2 | aaah | 1 | 2 | 1 | 7 | 8 | 116.5 |
| P2 | bash-python | 1 | 3 | — | 6 | 6 | 67.2 |
| P2 | builtin-tools | 1 | 14 | — | 34 | 12 | 93.3 |
| **Total** | **aaah** | **2/2** | **4** | **3** | **15** | **16** | **221.8** |
| **Total** | **bash-python** | **2/2** | **5** | **—** | **11** | **11** | **103.3** |
| **Total** | **builtin-tools** | **2/2** | **24** | **—** | **59** | **20** | **154.2** |

Readout:

- **vs `builtin-tools` (clear batching win)**: Arm A needs 4 edits vs 24
  (6x fewer), 15 tools vs 59 (~4x fewer), and 16 turns vs 20. Both features
  touch schema, routes, templates, tests + fixtures; builtin needed 10–14
  file-change calls per chore.
- **vs `bash-python` (mixed)**: Arm A uses fewer edit calls (4 vs 5), but more
  tools/turns/wall (15/16/221.8 s vs 11/11/103.3 s). Bash crammed each change
  into 2–3 inline Python scripts. All runs stayed under 5 minutes.
- **Reliability and current fixes**: The 3 failed Arm A batches were all
  recovered with fresh batches: `P1` hit one malformed JSONL batch plus one
  `aider_edit` atomic mismatch (`atomic: 0 files written` — no partial
  write), and `P2` hit one multi-line-invalid JSONL batch. This is direct
  evidence the v0.5.2 all-or-nothing preflight worked, but failed batches
  remain a real cost and should be triaged before claiming the zero-failure
  win condition. 0 departures and 0 stray files.
- **Verdict**: fresh baseline rows are now frozen. Arm A wins clearly on
  per-file edit reliability/batching vs builtin-tools; versus bash it trades
  extra tool/wall overhead for fewer edit calls on these 2-minute features.

## `/goal` Adjustment Loop Protocol

1. **Baselines are frozen (deepseek-v4.1-flash 1214, `P1`–`P2`)**: Arm B and Arm C ran once on the new suite and must not be re-run. Compare Arm A against the frozen rows above; older suites are retired and not comparable.
2. **Run Arm A**: fresh workdirs with `eval_helper.py setup`, delegate the `eval_helper.py prompt`, grade with `eval_helper.py grade`, inspect transcripts for `T1`–`T9`.
3. **Classify failures** and fix root causes in `aaah`/templates, then re-run same suite. Keep prompts outcome-based; do not add line-by-line recipes.
4. **Record final scorecard** with pass, edits, failed edits, tools, turns, wall, tool output bytes, traps/departures, and compare against both arms.
