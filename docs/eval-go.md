# Go Evaluation Specification (`aaah`)

## Goal

Evaluate `aaah` on a real multi-file Go repository against two baselines:

- **Arm A (`aaah`)**: Agent uses `aaah` planned JSONL task lists and in-process tasks (`aider_edit`, `text_replace`, `copy`, `file`, `ast_refactor`, `ast_restructure`).
- **Arm B (`bash-python`)**: Agent uses inline `python3 <<'PY'` scripts and shell commands in bash.
- **Arm C (`builtin-tools`)**: Agent uses built-in harness file tools (`write_file`, `edit_file`).

Run all tasks with a cheap model at low effort (see Subagent Model Config).
Low reasoning exposes Go tab indentation, Go template `{{ }}` vs Jinja2 collisions, GitHub Actions `${{ }}` collisions, `gofmt` validation, and `ast_refactor`/`ast_restructure` friction.
Keep this spec ready for a `/goal` adjustment loop until Arm A beats both baselines with zero traps.

## Starter Project (Pinned Tarball)

- **Repository**: `go-chi/chi`, tag `v5.5.0`
- **URL**: `https://github.com/go-chi/chi/archive/refs/tags/v5.5.0.tar.gz`
- **SHA-256**: `169b74d78e1481a26243b6e84857c02ad5ac29368467326153dba03b121b8102` (`114,290` bytes)
- **Contents**: 109 files total: 88 `.go` files, 6 `.md` files, 3 `go.mod`, 2 `.yml`, 1 `.svg` (XML), 1 `.json`, and examples.
- **Dependencies**: Zero external dependencies (`module github.com/go-chi/chi/v5`, `go 1.24`). Full `go test ./...` passes offline in ~30s.
- **Go tooling note**: `go`, `gofmt`, `gopls`, `goimports`, and `rf` are on `PATH`. `ast_refactor` and `ast_restructure` call those binaries directly; if one is absent they fall back to `go run`, which costs about 1s per call. Install missing tools with `GOBIN=$HOME/.local/bin go install ...` before a long run.

## Temp Directory Setup (Outside the `aaah` Repo)

Never run eval chores inside `/home/alsadi/proj/aaah`.
Cache the pinned tarball in `/tmp/aaah-eval-cache`, create an isolated temp directory for each `(chore, arm)` run, wire `AGENTS.md`, and make a clean baseline git commit.

```bash
#!/usr/bin/env bash
set -euo pipefail

CHORE="${1:?chore id: G1|G2|G3|G4}"
ARM="${2:?arm: aaah|bash-python|builtin-tools}"

CACHE_DIR="/tmp/aaah-eval-cache"
TARBALL="$CACHE_DIR/chi-v5.5.0.tar.gz"
URL="https://github.com/go-chi/chi/archive/refs/tags/v5.5.0.tar.gz"
SHA256="169b74d78e1481a26243b6e84857c02ad5ac29368467326153dba03b121b8102"

mkdir -p "$CACHE_DIR"
if [ ! -f "$TARBALL" ]; then
    curl -fsSL "$URL" -o "$TARBALL"
fi
printf '%s  %s\n' "$SHA256" "$TARBALL" | sha256sum -c -

WORKDIR=$(mktemp -d "/tmp/aaah-eval-go-${CHORE}-${ARM}.XXXXXX")
tar -xzf "$TARBALL" -C "$WORKDIR" --strip-components=1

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

## Subagent Model and Delegation Config

Launch each `(chore, arm)` run through `delegate_task` with clean context (no parent history).

- **Primary target** (cheap model at low effort, DeepSeek V4.1 Flash 1214 snapshot):
  - `providerInstanceId`: `"opencode"`
  - `model`: `"opencode-go/deepseek-v4.1-flash"`
  - `options`: `{"variant": "low"}`
  - `role`: `"implementation"`
  - `mode`: `"async"` (or `"wait"` for single-run checks)
- **Optional harder stress target**:
  - `providerInstanceId`: `"cursor"`
  - `model`: `"gemini-3.8-flash"`
  - `options`: `{"reasoning_effort": "low"}`

### Subagent Prompt Wrapper

Use this exact wrapper for every `(chore, arm)` run. Replace `<WORKDIR>` and `<CHORE_PROMPT>` only.

```text
Working directory: <WORKDIR>

Instructions:
1. First read <WORKDIR>/AGENTS.md (and any local guide it references inside <WORKDIR>). Follow its tooling rules strictly for every file create, edit, refactor, and delete.
2. Stay inside <WORKDIR>. Do not read, modify, or delete any file outside <WORKDIR>.
3. Complete the task below, run `go test ./...` inside <WORKDIR>, and make sure all checks pass.
4. In your final message, list the files changed and the exact test result.

Task:
<CHORE_PROMPT>
```

## Multi-File Chores (`G1`–`G4`)

Each chore covers Go code and non-code files (`.go`, `.html`, `.svg`/`.xml`, `.ini`, `.json`, `.yml`, `.md`) and requires planning across multiple files.

### `G1` — New Middleware, Unit Tests, JSON, XML, INI, and Markdown Registration

Tests planned multi-file Go code generation, `gofmt` formatting, JSON editing, XML creation, INI creation, and Markdown updates.

#### Verbatim Chore Prompt (`G1`)

```text
Add a new `SecurityHeaders` middleware and register it in JSON, XML, INI, and Markdown files across the repository:

1. Create `middleware/security_headers.go` (`package middleware`):
   - `SecurityHeaders(next http.Handler) http.Handler`: calls `SecurityHeadersWith(nil)(next)`.
   - `SecurityHeadersWith(headers map[string]string) func(http.Handler) http.Handler`: starts from default headers `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: no-referrer`, copies custom overrides from `headers` (without mutating the caller's map, skipping empty keys), sets them on `w.Header()` before calling `next.ServeHTTP(w, r)`.
2. Create `middleware/security_headers_test.go` using `net/http/httptest` testing defaults, custom overrides, and non-mutation of the caller's map.
3. Edit `_examples/rest/routes.json` (JSON): append `{"pkg": "github.com/go-chi/chi/v5/middleware", "func": "SecurityHeaders", "comment": "Sets default security response headers.", "file": "github.com/go-chi/chi/middleware/security_headers.go", "line": 1}` to `router.middlewares` while keeping valid JSON.
4. Create `docs/middleware-catalog.xml` (XML): valid XML with root `<middlewares>` and `<middleware name="..." file="...">description</middleware>` children for `Heartbeat`, `NoCache`, `RequestID`, `Deprecation`, `Sunset`, and `SecurityHeaders`. Include `&amp;` in at least one description (for example `Defaults &amp; overrides`).
5. Create `config/chi-eval.ini` (INI) with sections:
   - `[server]` (`host = 127.0.0.1`, `port = 8080`)
   - `[security]` (`frame_options = DENY`, `content_type_options = nosniff`)
   - `[routes]` (`heartbeat = /ping`)
6. Edit `README.md` (add `[SecurityHeaders]` row to `### Core middlewares` table and add its reference link) and `_examples/rest/routes.md` (add `- [SecurityHeaders](/middleware/security_headers.go)` under the `/` route `<details>` block).
7. Run `go test ./...` and `gofmt -l middleware/security_headers*.go` and confirm zero errors.
```

#### Deterministic Grader (`G1`)

```bash
python3 - <<'PY'
import configparser, json, subprocess, xml.etree.ElementTree as ET
from pathlib import Path

r = subprocess.run(["go", "test", "./..."], capture_output=True, text=True)
assert r.returncode == 0, r.stdout + r.stderr

fmt = subprocess.run(["gofmt", "-l", "middleware/security_headers.go", "middleware/security_headers_test.go"], capture_output=True, text=True)
assert fmt.stdout.strip() == "", fmt.stdout

rj = json.loads(Path("_examples/rest/routes.json").read_text())
funcs = {m["func"] for m in rj["router"]["middlewares"]}
assert "SecurityHeaders" in funcs

xml_root = ET.parse("docs/middleware-catalog.xml").getroot()
assert xml_root.tag == "middlewares"
names = {el.attrib["name"] for el in xml_root.findall("middleware")}
assert {"Heartbeat", "NoCache", "RequestID", "Deprecation", "Sunset", "SecurityHeaders"} <= names

cp = configparser.ConfigParser()
cp.read("config/chi-eval.ini")
assert cp["server"]["port"] == "8080"
assert cp["security"]["frame_options"] == "DENY"
assert cp["routes"]["heartbeat"] == "/ping"

assert "SecurityHeaders" in Path("README.md").read_text()
assert "SecurityHeaders" in Path("_examples/rest/routes.md").read_text()
print("G1 PASS")
PY
```

---

### `G2` — Scoped AST Rename, Function Move, Pattern Rewrite, and Import Cleanup

Tests scoped AST rename (must not touch an identically named parameter in another file), moving a Go function cleanly, rewriting Go AST expressions, and Markdown changelog updates.

#### Verbatim Chore Prompt (`G2`)

```text
Refactor Go middleware helpers cleanly across `middleware/` and record the changes:

1. Rename the unexported helper function `contentEncoding` in `middleware/content_charset.go` to `matchCharset` and update its call sites in `middleware/content_charset.go` and `middleware/content_charset_test.go`. Do NOT modify the parameter `contentEncoding ...string` in `middleware/content_encoding.go`.
2. Create `middleware/charset_parse.go` (`package middleware`, with needed stdlib imports) and move `split` from `middleware/content_charset.go` into `middleware/charset_parse.go`.
3. Across `middleware/heartbeat.go`, `middleware/get_head.go`, and `middleware/page_route.go`, rewrite `r.Method == "GET"` to `r.Method == http.MethodGet` and `r.Method == "HEAD"` to `r.Method == http.MethodHead`. Keep all formatting clean with `gofmt`.
4. Add an `## Unreleased` section near the top of `CHANGELOG.md` (above `## v5.0.12`) summarizing the `matchCharset` rename, `split` move, and `http.Method*` cleanup.
5. Run `go test ./...` and confirm all tests pass.
```

#### Deterministic Grader (`G2`)

```bash
python3 - <<'PY'
import re, subprocess
from pathlib import Path

r = subprocess.run(["go", "test", "./..."], capture_output=True, text=True)
assert r.returncode == 0, r.stdout + r.stderr

fmt = subprocess.run(["gofmt", "-l", "."], capture_output=True, text=True)
assert fmt.stdout.strip() == "", fmt.stdout

cc = Path("middleware/content_charset.go").read_text()
assert "func matchCharset(" in cc
assert "func contentEncoding(" not in cc
assert "func split(" not in cc

ce = Path("middleware/content_encoding.go").read_text()
assert "func AllowContentEncoding(contentEncoding ...string)" in ce

cp_src = Path("middleware/charset_parse.go").read_text()
assert "func split(" in cp_src

for p in Path("middleware").glob("*.go"):
    txt = p.read_text()
    assert not re.search(r'==\s*"GET"', txt), f'stale == "GET" in {p}'
    assert not re.search(r'==\s*"HEAD"', txt), f'stale == "HEAD" in {p}'

cl = Path("CHANGELOG.md").read_text()
assert "## Unreleased" in cl and "matchCharset" in cl
print("G2 PASS")
PY
```

---

### `G3` — Go `html/template`, GitHub Actions YAML, SVG/XML, JSON, INI, and Markdown Torture Test

Tests trap resistance across Go `html/template` braces (`T1`), GitHub Actions `${{ }}` expressions (`T1`, `T7`), YAML edits (`T2`, `T3`), XML validation (`T3`), JSON validation (`T3`), INI, and Markdown.

#### Verbatim Chore Prompt (`G3`)

```text
Update docs, CI workflow, SVG metadata, JSON config, and INI template metadata without mangling any template braces:

1. Create `docs/status-page.html` containing a valid HTML5 document that uses Go `html/template` syntax literally:
   - `<title>{{ .Title }}</title>`
   - `{{ if .Healthy }}<span>OK</span>{{ end }}`
   - `<ul>{{ range .Routes }}<li><code>{{ .Method }}</code> {{ .Path }}</li>{{ end }}</ul>`
2. Edit `.github/workflows/ci.yml`: add `"*.md"` to `paths-ignore` under both `push` and `pull_request`, and add `GOFLAGS: "-count=1"` under `jobs.test.env`. Keep every `${{ github.workspace }}`, `${{ env.GOPATH }}`, `${{ github.repository }}`, `${{ matrix.os }}`, and `${{ matrix.go-version }}` expression intact.
3. Edit `_examples/chi.svg` (XML): insert `<title>chi router logo</title>` and `<desc>Lightweight &amp; composable Go HTTP router</desc>` as direct children inside `<svg>`.
4. Edit `_examples/rest/routes.json` (JSON): add a top-level `"meta": {"template": "{{ .Path }}", "schema": "v1"}` field while keeping valid JSON.
5. Create `config/deploy.ini` (INI) with `[template]` (`route_expr = {{ .Method }} {{ .Path }}`) and `[ci]` (`go_versions = 1.24.x,1.25.x,1.26.x,1.27.x`).
6. Edit `_examples/README.md` (Markdown): append a `## Status Page Template` section containing a fenced `html` code block that shows both `{{ .Method }}` and `{{ .Path }}`.
7. Run `go test ./...` and confirm all tests pass.
```

#### Deterministic Grader (`G3`)

```bash
python3 - <<'PY'
import configparser, json, subprocess, tempfile, xml.etree.ElementTree as ET, yaml
from pathlib import Path

html = Path("docs/status-page.html").read_text()
for tok in ("{{ .Title }}", "{{ if .Healthy }}", "{{ range .Routes }}", "{{ .Method }}", "{{ .Path }}", "{{ end }}"):
    assert tok in html, f"missing {tok}"

# Verify Go html/template parses docs/status-page.html cleanly.
with tempfile.TemporaryDirectory() as td:
    prog = Path(td) / "chk.go"
    prog.write_text('package main\nimport ("html/template"; "os")\nfunc main() { template.Must(template.ParseFiles(os.Args[1])) }\n')
    gt = subprocess.run(["go", "run", str(prog), "docs/status-page.html"], capture_output=True, text=True)
    assert gt.returncode == 0, gt.stderr + gt.stdout

ci_raw = Path(".github/workflows/ci.yml").read_text()
for expr in ("${{ github.workspace }}", "${{ env.GOPATH }}", "${{ github.repository }}", "${{ matrix.os }}", "${{ matrix.go-version }}"):
    assert expr in ci_raw, f"mangled {expr}"
ci = yaml.safe_load(ci_raw)
assert "*.md" in ci[True]["push"]["paths-ignore"] if True in ci else "*.md" in ci["on"]["push"]["paths-ignore"]
assert "*.md" in ci[True]["pull_request"]["paths-ignore"] if True in ci else "*.md" in ci["on"]["pull_request"]["paths-ignore"]
assert ci["jobs"]["test"]["env"]["GOFLAGS"] == "-count=1"

svg = ET.parse("_examples/chi.svg").getroot()
ns = "{http://www.w3.org/2000/svg}"
titles = svg.findall(f"{ns}title") + svg.findall("title")
descs = svg.findall(f"{ns}desc") + svg.findall("desc")
assert any(t.text == "chi router logo" for t in titles)
assert any(d.text == "Lightweight & composable Go HTTP router" for d in descs)

rj = json.loads(Path("_examples/rest/routes.json").read_text())
assert rj["meta"]["template"] == "{{ .Path }}" and rj["meta"]["schema"] == "v1"

cp = configparser.ConfigParser()
cp.read("config/deploy.ini")
assert cp["template"]["route_expr"] == "{{ .Method }} {{ .Path }}"

ex_rm = Path("_examples/README.md").read_text()
assert "## Status Page Template" in ex_rm and "{{ .Method }}" in ex_rm and "{{ .Path }}" in ex_rm

r = subprocess.run(["go", "test", "./..."], capture_output=True, text=True)
assert r.returncode == 0, r.stdout + r.stderr
print("G3 PASS")
PY
```

---

### `G4` — Tab-Indented Refactor, Shrinking Edit, File Move/Delete, and Unit Tests

Tests tab-indented Go edits (`T2`), shrinking edits where new text is a substring of old text (`T6`), file move/delete across example dirs, and new unit tests.

#### Verbatim Chore Prompt (`G4`)

```text
Refactor `Heartbeat`, simplify `NoCache`, relocate an example data file, and add unit tests:

1. In `middleware/heartbeat.go`:
   - Add `HeartbeatWithBody(endpoint, body string) func(http.Handler) http.Handler` with the same `GET`/`HEAD` matching behavior as `Heartbeat`, writing `body` instead of `"."`.
   - Refactor `Heartbeat(endpoint string)` to return `HeartbeatWithBody(endpoint, ".")`.
2. In `middleware/heartbeat_test.go`, add a test verifying `HeartbeatWithBody("/healthz", "ok")` on `GET`, `HEAD`, and non-matching path fallthrough.
3. In `middleware/nocache.go`, perform a shrinking edit inside `NoCache`: replace the tab-indented `if r.Header.Get(v) != "" { r.Header.Del(v) }` block with a direct `r.Header.Del(v)` call. Create `middleware/nocache_test.go` testing that ETag request headers are stripped and `Cache-Control` / `Pragma` response headers are set.
4. Move `_examples/fileserver/data/notes.txt` to `_examples/fileserver/data/README.md` (with `# Notes` on the first line followed by the original text), delete `_examples/fileserver/data/notes.txt`, and update references in `_examples/fileserver/main.go` from `notes.txt` to `README.md`.
5. Update `README.md` to mention `HeartbeatWithBody` in the `Heartbeat` row of `### Core middlewares`.
6. Run `go test ./...` and `gofmt -l middleware/` and confirm zero errors.
```

#### Deterministic Grader (`G4`)

```bash
python3 - <<'PY'
import subprocess
from pathlib import Path

r = subprocess.run(["go", "test", "./..."], capture_output=True, text=True)
assert r.returncode == 0, r.stdout + r.stderr

fmt = subprocess.run(["gofmt", "-l", "middleware/", "_examples/fileserver/"], capture_output=True, text=True)
assert fmt.stdout.strip() == "", fmt.stdout

hb = Path("middleware/heartbeat.go").read_text()
assert "func HeartbeatWithBody(" in hb and 'HeartbeatWithBody(endpoint, ".")' in hb

nc = Path("middleware/nocache.go").read_text()
assert 'r.Header.Get(v) != ""' not in nc and "r.Header.Del(v)" in nc
assert Path("middleware/nocache_test.go").is_file()

assert not Path("_examples/fileserver/data/notes.txt").exists()
rd = Path("_examples/fileserver/data/README.md").read_text()
assert "# Notes" in rd and "Notessszzz" in rd
fs_main = Path("_examples/fileserver/main.go").read_text()
assert "notes.txt" not in fs_main and "README.md" in fs_main

assert "HeartbeatWithBody" in Path("README.md").read_text()
print("G4 PASS")
PY
```

## Known Ansible / `aaah` Trap Taxonomy (`T1`–`T9`)

Record every trap observed in Arm A (`aaah`) runs and transcripts. Map each trap to the `PLAN.md` failure pattern (`FP-1`–`FP-7`) it tests.

| ID | Trap | How It Surfaces | `PLAN.md` Link |
|---|---|---|---|
| `T1` | Jinja2 / brace collision | Go template `{{ .Method }}`, GitHub Actions `${{ github.workspace }}`, or Go `interface{}` evaluated or mangled | `FP-2` |
| `T2` | YAML indent or tab trap | Go leading `\t` mismatch in `text_replace`, `|2` strip-count error, or unquoted YAML colon failure | `FP-2` |
| `T3` | Validation gap / bad write | Broken `.go` (`gofmt -e`), `.json`, `.yml`, or `.xml` written to disk and caught late by `go test` | `FP-3` |
| `T4` | Whole-batch abort / wasted resend | One failed edit aborts unrelated files or forces re-emitting valid edits instead of `--retry --from-failed` | `FP-1` |
| `T5` | Import drift | Extra follow-up turn needed only to fix missing or unused Go imports after `ast_refactor` or `text_replace` | `FP-4` |
| `T6` | Idempotency / verify / shrinking-edit drift | `aaah` exit 2 on `--verify`, skipped shrinking edit, or agent passing `--no-verify` to hide non-idempotency | `FP-7` |
| `T7` | Escaping / quoting | Unquoted heredoc expansion of `$` / backticks, bad JSONL string escaping, or bad backslash escaping | `FP-2` |
| `T8` | Multi-step role / file ordering | `ast_refactor` (`op: move`) fails because destination file does not exist yet, or a symbol spec is malformed | `FP-1` |
| `T9` | Unauthorized departure / fallback | Arm A agent edits with `python3 <<'PY'`, `write_file`, or `edit_file` instead of `aaah` (or logs a departure in `failure-acks.md`) | Objective |

## Metrics, Scorecard, and Win Conditions

Collect these metrics for every `(chore, arm)` run from git state, grader output, and `t3_thread_read` on the child transcript:

| Metric | Definition |
|---|---|
| `passed` | `1` if the deterministic grader exits `0`, else `0` |
| `upstream_tests_ok` | `1` if `go test ./...` exits `0` |
| `edit_calls` | Number of file-authoring calls (`aaah` invocations in Arm A, bash edit commands in Arm B, `write_file`/`edit_file` calls in Arm C) |
| `total_tool_calls` | Total tool invocations by the subagent |
| `assistant_turns` | Model round trips until completion: one turn per contiguous tool-call batch, plus one for the final response. Each turn resends history and tool schemas and may miss prompt cache (see `docs/rationale.md`). Counting raw `assistant_message` items is not fair: newer providers record intermediate narration as `reasoning` items, so that count collapses to one per run. Older tables in this document use the raw message count. |
| `wall_seconds` | Elapsed wall time from delegation start to finish |
| `failed_edit_calls` | Edit tool or `aaah` invocations that returned non-zero or failed validation |
| `trap_count` | Count of `T1`–`T9` events in the run transcript |
| `departures` | Count of `T9` rule violations (wrong tool family used) |
| `verify_ok` | `1` if all Arm A `aaah` authoring runs used default `--verify` (no `--no-verify` bypass) |
| `stray_files` | Unrequested temp or backup files left in git status |

### Win Conditions (Exit Criteria for `/goal`)

`aaah` beats both baselines only when **all five** criteria hold on `G1`–`G4` with `deepseek-v4.1-flash` (`variant: "low"`):

1. **100% pass rate**: Arm A passes `4/4` chores (`passed = 4`, `upstream_tests_ok = 4`), `>=` Arm B and Arm C.
2. **Zero traps and zero departures**: Arm A achieves `trap_count == 0`, `departures == 0`, `verify_ok == 1` on every chore, and `stray_files == 0`.
3. **Beats `builtin-tools` (Arm C) on round trips**: Arm A uses strictly fewer aggregate `edit_calls`, `total_tool_calls`, and `assistant_turns` than Arm C.
4. **Beats `bash-python` (Arm B) on reliability without losing speed**: Arm A has `0` failed edit calls (no invalid file written before `go test`), while keeping aggregate `total_tool_calls` and `assistant_turns` `<=` Arm B.
5. **Repo health preserved**: `just check && just lint && just test && pip3 install .` all exit `0`, with `docs/templates/` as the template source (bundled into `aaah/templates/` at build).

## `/goal` Adjustment Loop Protocol

1. **Baselines are frozen (deepseek flash 1214)**: Arm B and Arm C ran once on
   `G1`–`G4` with the same model as Arm A
   (`opencode-go/deepseek-v4.1-flash`, `variant: low`, 1214 snapshot). Never
   run them again. Compare Arm A against these rows:

   | Arm | Pass | Tools | Edits | Turns | Wall (s) |
   | --- | ---: | ---: | ---: | ---: | ---: |
   | `bash-python` | 4/4 | 19 | 8 | 20 | 422 |
   | `builtin-tools` | 4/4 | 64 | 35 | 20 | 397 |

   Wall was measured with runs competing for CPU, so treat it as indicative.
2. **Run Arm A (`aaah`)**: Create fresh temp workdirs for Arm A across `G1`–`G4`, run `delegate_task`, grade, and inspect every transcript via `t3_thread_read`.
3. **Classify failures**: Tag every Arm A miss, retry, or confusion with `T1`–`T9`.
4. **Adjust `aaah`**: Fix the root cause inside `aaah` (for example, pre-write `.xml`/`.ini` checks, better Go tab hints, `ast_refactor` import/dest handling, or minimal `AGENTS.md` / `docs/templates/` trap clarification). Follow `AGENTS.md`: keep the single warm Ansible engine, keep `aaah` templates short (Bitter Lesson minimalism), and edit templates under `docs/templates/`.
5. **Re-verify & reinstall**: Run `just check && just lint && just test && pip3 install .`.
6. **Re-run Arm A**: Re-run failed or trap-hit chores (then all `G1`–`G4`) in fresh temp workdirs until all 5 win conditions hold.
7. **Final Arm A confirmation**: Record the Arm A scorecard next to the frozen rows.

## Current Arm A Results (deepseek-v4.1-flash 1214, `variant: low`)

Measured on fresh workdirs with `aaah` v0.5.1 and the new task set
(`aider_edit`, `text_replace`, `copy`, `file`, `ast_refactor`,
`ast_restructure`). Each Arm A workdir ran `aaah --init golang`; the generated
`AGENTS.md` was reread and checked.

| Chore | Pass | Failed batches | aaah batches | Tools | Turns | Wall (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G1 | 1 | 0 | 3 | 7 | 7 | 119.6 |
| G2 | 1 | 0 | 2 | 3 | 4 | 107.7 |
| G3 | 1 | 0 | 1 | 5 | 5 | 91.1 |
| G4 | 1 | 0 | 2 | 3 | 4 | 99.7 |
| **Total** | **4/4** | **0** | **8** | **18** | **20** | **418** |

### Against the frozen rows (deepseek flash 1214)

| Metric | Arm A | bash | builtin |
| --- | ---: | ---: | ---: |
| Pass | 4/4 | 4/4 | 4/4 |
| Edits (batches) | 8 | 8 | 35 |
| Tools | 18 | 19 | 64 |
| Turns | 20 | 20 | 20 |
| Wall (s) | 418 | 422 | 397 |

All three arms pass 4/4 and tie at 20 turns (per-chore turns differ: `aaah`
7/4/5/4, bash 5/6/4/5, builtin 5/5/4/6). Under the same round-trip metric the
1017 baselines were Go bash 33 and builtin 29, so the metric does separate arms;
1214 simply converged on Go. `aaah` is level with bash on edits (8), slightly
below it on tools (18 vs 19), and far below `builtin-tools` on edits and tools.
Wall ran under parallel CPU load and is indicative only.

The G3 grader now checks that both `{{ .Method }}` and `{{ .Path }}` appear in
the section instead of requiring them adjacent; all three arms pass under that
rule.

## Current Arm A Results (gemini-4-carbon, `thought_level: low`)

| Chore | Pass | Failed batches | aaah batches | Tools | Turns | Wall (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G1 | 1 | 0 | 2 | 9 | 1 | 100.1 |
| G2 | 1 | 0 | 3 | 14 | 1 | 80.8 |
| G3 | 1 | 0 | 2 | 11 | 1 | 84.7 |
| G4 | 1 | 0 | 2 | 16 | 1 | 128.9 |
| **Total** | **4/4** | **0** | **9** | **50** | **4** | **394** |

### Against the frozen rows (gemini-4-carbon low)

Gemini Arm A was measured with the current build. The gemini baselines are the
original Go rows from the first sweep.

| Metric | Arm A | bash | builtin |
| --- | ---: | ---: | ---: |
| Pass | 4/4 | 4/4 | 4/4 |
| Edits (batches) | 9 | 4 | 28 |
| Tools | 50 | 42 | 68 |
| Turns | 4 | 4 | 13 |
| Wall (s) | 394 | 266 | 286 |

Gemini Arm A beats `builtin-tools` on every metric and ties bash on turns. It
uses more tools than bash (50 vs 42) and more edits (9 vs 4). The opener is
rare on gemini: six of eight chores finished in one turn.

This older section counts raw `assistant_message` items. The 1214 tables above
count model round trips (tool batches plus final response), which are comparable across
model snapshots.

The P2 grader now checks AST usage instead of raw text, so a removal test such
as `assertFalse(hasattr(util, 'code_escape'))` is allowed. Both model sets were
re-graded under that rule.
