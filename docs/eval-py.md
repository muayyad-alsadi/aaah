# Python Evaluation Specification (`aaah`)

## Goal

Evaluate `aaah` on a real multi-file Python repository against two baselines:

- **Arm A (`aaah`)**: Agent uses `aaah` planned JSONL task lists and in-process tasks (`aider_edit`, `text_replace`, `copy`, `file`, `ast_refactor`, `ast_restructure`).
- **Arm B (`bash-python`)**: Agent uses inline `python3 <<'PY'` scripts and shell commands in bash.
- **Arm C (`builtin-tools`)**: Agent uses built-in harness file tools (`write_file`, `edit_file`).

Run all tasks with a cheap model at low effort (see Subagent Model Config).
Low reasoning exposes JSONL/YAML escaping, Jinja2 braces, indent, validation, and batch-recovery traps that strong models hide.
Keep this spec ready for a `/goal` adjustment loop until Arm A beats both baselines with zero traps.

## Starter Project (Pinned Tarball)

- **Repository**: `Python-Markdown/markdown`, tag `3.11.4`
- **URL**: `https://github.com/Python-Markdown/markdown/archive/refs/tags/3.11.4.tar.gz`
- **SHA-256**: `f51cd0faa6e0c21b200e4cab80df1b13119c756bec81e7b8886d212daf184941` (`555,064` bytes)
- **Contents**: 474 files total: 74 `.py`, 147 `.html`, 5 `.html.jinja`, 2 `.svg` (XML), `.coveragerc` (INI), 9 `.yml`, 73 `.md`, and `pyproject.toml`.
- **Dependencies**: Zero third-party runtime dependencies. Tests run offline with stdlib `unittest` and `pyyaml` (1,230 tests in ~8s).

## Temp Directory Setup (Outside the `aaah` Repo)

Never run eval chores inside `/home/alsadi/proj/aaah`.
Cache the pinned tarball in `/tmp/aaah-eval-cache`, create an isolated temp directory for each `(chore, arm)` run, wire `AGENTS.md`, and make a clean baseline git commit.

```bash
#!/usr/bin/env bash
set -euo pipefail

CHORE="${1:?chore id: P1|P2|P3|P4}"
ARM="${2:?arm: aaah|bash-python|builtin-tools}"

CACHE_DIR="/tmp/aaah-eval-cache"
TARBALL="$CACHE_DIR/markdown-3.11.4.tar.gz"
URL="https://github.com/Python-Markdown/markdown/archive/refs/tags/3.11.4.tar.gz"
SHA256="f51cd0faa6e0c21b200e4cab80df1b13119c756bec81e7b8886d212daf184941"

mkdir -p "$CACHE_DIR"
if [ ! -f "$TARBALL" ]; then
    curl -fsSL "$URL" -o "$TARBALL"
fi
printf '%s  %s\n' "$SHA256" "$TARBALL" | sha256sum -c -

WORKDIR=$(mktemp -d "/tmp/aaah-eval-py-${CHORE}-${ARM}.XXXXXX")
tar -xzf "$TARBALL" -C "$WORKDIR" --strip-components=1

# Build local dist-info so importlib.metadata resolves markdown.extensions entry points.
(
    cd "$WORKDIR"
    python3 -c 'import setuptools.build_meta as bm; bm.prepare_metadata_for_build_editable(".")' >/dev/null
)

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
3. Complete the task below, run the project test suite inside <WORKDIR>, and make sure all checks pass.
4. In your final message, list the files changed and the exact test result.

Task:
<CHORE_PROMPT>
```

## Multi-File Chores (`P1`–`P4`)

Each chore covers code and non-code files (`.py`, `.html`/`.jinja`, `.svg`/`.xml`, `.ini`, `.json`, `.yml`, `.md`) and requires planning across multiple files.

### `P1` — New Extension, Entry Point, INI, JSON, XML, and Markdown Docs

Tests planned multi-file creation, `pyproject.toml` entry points, INI config, JSON/XML generation, and Markdown edits.

#### Verbatim Chore Prompt (`P1`)

```text
Add a new `mark` extension that converts `==text==` into `<mark>text</mark>`, and update config, docs, and metadata catalogs across the repository:

1. Create `markdown/extensions/mark.py` defining `MarkExtension` (extending `markdown.extensions.Extension`) and `makeExtension(**kwargs)`. Register a `SimpleTagInlineProcessor` under `'mark'` at priority `65` matching `r'(==)(.+?)\1'`, producing `<mark>...</mark>`.
2. Register `mark = 'markdown.extensions.mark:MarkExtension'` under `[project.entry-points.'markdown.extensions']` in `pyproject.toml`. Refresh local editable metadata so `extensions=['mark']` resolves (`python3 -c 'import setuptools.build_meta as bm; bm.prepare_metadata_for_build_editable(".")'`).
3. Create `tests/test_syntax/extensions/test_mark.py` extending `markdown.test_tools.TestCase` with tests for basic `==hi==`, nested emphasis `==*hi*==`, escaped `\==not marked==`, and `markdown.markdown('a ==b== c', extensions=['mark'])`.
4. Update `.coveragerc` (INI): add `docs/*` under `[run] omit` while keeping all existing entries, and add a `[report]` section with `show_missing = True` and `skip_empty = True`.
5. Create `docs/extensions/mark.md` documenting the `mark` extension, and update `docs/extensions/index.md` to add `Mark` to the Included Extensions table (entry point `mark`, dot notation `markdown.extensions.mark`) and reference links.
6. Create `docs/extensions/catalog.json` and `docs/extensions/catalog.xml` listing every entry point in `pyproject.toml` under `[project.entry-points.'markdown.extensions']` (including `mark`, 19 total). `catalog.json` must be a JSON object with an `"extensions"` array of `{"id": ..., "entry_point": ...}` objects. `catalog.xml` must have root `<extensions>` with `<extension id="..." entry_point="..."/>` children.
7. Run `python3 -m unittest discover -s tests` and confirm all tests pass.
```

#### Deterministic Grader (`P1`)

```bash
python3 - <<'PY'
import configparser, json, subprocess, xml.etree.ElementTree as ET
from pathlib import Path

r = subprocess.run(["python3", "-m", "unittest", "discover", "-s", "tests"], capture_output=True, text=True)
assert r.returncode == 0, r.stderr + r.stdout

import markdown
assert markdown.markdown("a ==b== c", extensions=["mark"]) == "<p>a <mark>b</mark> c</p>"

cat_json = json.loads(Path("docs/extensions/catalog.json").read_text())
ids_json = {item["id"] for item in cat_json["extensions"]}
assert "mark" in ids_json and len(ids_json) == 19

root = ET.parse("docs/extensions/catalog.xml").getroot()
assert root.tag == "extensions"
ids_xml = {el.attrib["id"] for el in root.findall("extension")}
assert "mark" in ids_xml and len(ids_xml) == 19

cp = configparser.ConfigParser()
cp.read(".coveragerc")
assert "docs/*" in cp["run"]["omit"]
assert cp.getboolean("report", "show_missing") is True
assert cp.getboolean("report", "skip_empty") is True

assert Path("docs/extensions/mark.md").is_file()
assert "mark" in Path("docs/extensions/index.md").read_text()
print("P1 PASS")
PY
```

---

### `P2` — Project-Wide AST Rename, Cross-Module Move, and Import Cleanup

Tests project-wide symbol rename, moving functions across modules, cleaning unused imports, and updating Markdown changelog.

#### Verbatim Chore Prompt (`P2`)

```text
Refactor utility helpers across `markdown/` without breaking callers or leaving unused imports:

1. Rename `code_escape` in `markdown/util.py` to `escape_code_text` across the whole repository (`markdown/blockprocessors.py`, `markdown/inlinepatterns.py`, `tools/superfences_formaters.py`, and any test files). Do NOT keep a compatibility alias for `code_escape`.
2. Create `markdown/_recursion.py` and move `_get_stack_depth` and `nearing_recursion_limit` out of `markdown/util.py` into `markdown/_recursion.py`. Remove their definitions from `markdown/util.py` and clean up any unused imports left behind in `markdown/util.py` (for example `sys`).
3. Update all callers and imports of `_get_stack_depth` and `nearing_recursion_limit` (`markdown/blockprocessors.py`, `markdown/extensions/def_list.py`, `markdown/test_tools.py`, and any tests) to import from `markdown._recursion`.
4. Add an `## Unreleased` section at the top of `docs/changelog.md` (above `## [3.11.4]`) documenting the `escape_code_text` rename and the move of recursion helpers to `markdown/_recursion.py`.
5. Run `python3 -m unittest discover -s tests` and confirm all tests pass.
```

#### Deterministic Grader (`P2`)

```bash
python3 - <<'PY'
import ast, importlib, re, shutil, subprocess
from pathlib import Path

r = subprocess.run(["python3", "-m", "unittest", "discover", "-s", "tests"], capture_output=True, text=True)
assert r.returncode == 0, r.stderr + r.stdout

for p in list(Path("markdown").rglob("*.py")) + list(Path("tests").rglob("*.py")) + list(Path("tools").rglob("*.py")):
    assert not re.search(r"\bcode_escape\b", p.read_text()), f"stale code_escape in {p}"

util_ast = ast.parse(Path("markdown/util.py").read_text())
util_defs = {n.name for n in util_ast.body if isinstance(n, ast.FunctionDef)}
assert "escape_code_text" in util_defs
assert "_get_stack_depth" not in util_defs
assert "nearing_recursion_limit" not in util_defs

rec_mod = importlib.import_module("markdown._recursion")
assert callable(rec_mod._get_stack_depth)
assert callable(rec_mod.nearing_recursion_limit)

if shutil.which("ruff"):
    rf = subprocess.run(["ruff", "check", "--select", "F401", "markdown/util.py", "markdown/_recursion.py"], capture_output=True, text=True)
    assert rf.returncode == 0, rf.stdout + rf.stderr

cl = Path("docs/changelog.md").read_text()
assert "## Unreleased" in cl and "escape_code_text" in cl
print("P2 PASS")
PY
```

---

### `P3` — Jinja2 HTML, SVG/XML, YAML, INI, JSON, and Markdown Multi-Format Update

Tests trap resistance across non-code formats: Jinja2 `{{ }}` and `{% %}` collision (`T1`), YAML indent/quoting (`T2`, `T7`), XML validation (`T3`), INI, JSON validation (`T3`), and idempotent re-check (`T6`).

#### Verbatim Chore Prompt (`P3`)

```text
Update theme partials, SVG metadata, spellcheck config, coverage INI, JSON manifest, and docs in one clean change set:

1. Edit `.zensical/theme/partials/copyright.html` (HTML + Jinja2): inside the `{% if config.copyright %}` block, right after `{{ config.copyright }}`, add `<span class="md-version">v{{ config.extra.version | default('3.11') }}</span>`. Keep every existing `{{ ... }}` and `{% ... %}` tag intact.
2. Edit `.zensical/theme/assets/images/pyMd_icon.svg` (XML): insert `<title>Python-Markdown Icon</title>` and `<desc>Standard Markdown renderer logo &amp; badge</desc>` as direct children inside the root `<svg>` element. Keep valid XML.
3. Edit `.pyspelling.yml` (YAML): add `docs/contributing.md` to the `sources:` list of the `markdown` matrix entry while keeping valid YAML and existing entries.
4. Edit `.coveragerc` (INI): add an `[html]` section with `directory = htmlcov` and `title = Python-Markdown Coverage`.
5. Create `docs/theme-manifest.json` (JSON): valid JSON with keys:
   - `"version": "3.11.4"`
   - `"placeholder": "{{ config.copyright }}"`
   - `"files"` mapping `"copyright_partial"`, `"icon_svg"`, `"pyspelling_yml"`, and `"coverage_ini"` to their relative paths.
6. Edit `docs/contributing.md` (Markdown): append a `## Theme Assets` section containing a Markdown table of those 4 file paths and a fenced `html` code block showing the literal string `{{ config.copyright }}`.
7. Run `python3 -m unittest discover -s tests` and confirm all tests pass.
```

#### Deterministic Grader (`P3`)

```bash
python3 - <<'PY'
import configparser, json, subprocess, xml.etree.ElementTree as ET, yaml
from pathlib import Path

html = Path(".zensical/theme/partials/copyright.html").read_text()
assert "{% if config.copyright %}" in html
assert "{{ config.copyright }}" in html
assert "v{{ config.extra.version | default('3.11') }}" in html
assert "{{ config.site_url }}" in html and "{{ config.site_name }}" in html

svg_root = ET.parse(".zensical/theme/assets/images/pyMd_icon.svg").getroot()
ns = "{http://www.w3.org/2000/svg}"
titles = svg_root.findall(f"{ns}title") + svg_root.findall("title")
descs = svg_root.findall(f"{ns}desc") + svg_root.findall("desc")
assert any(t.text == "Python-Markdown Icon" for t in titles)
assert any(d.text == "Standard Markdown renderer logo & badge" for d in descs)

pyspell = yaml.safe_load(Path(".pyspelling.yml").read_text())
md_entry = [m for m in pyspell["matrix"] if m["name"] == "markdown"][0]
assert "docs/contributing.md" in md_entry["sources"]

cp = configparser.ConfigParser()
cp.read(".coveragerc")
assert cp["html"]["directory"] == "htmlcov"
assert cp["html"]["title"] == "Python-Markdown Coverage"

manifest = json.loads(Path("docs/theme-manifest.json").read_text())
assert manifest["version"] == "3.11.4"
assert manifest["placeholder"] == "{{ config.copyright }}"
assert set(manifest["files"]) == {"copyright_partial", "icon_svg", "pyspelling_yml", "coverage_ini"}

contrib = Path("docs/contributing.md").read_text()
assert "## Theme Assets" in contrib and "{{ config.copyright }}" in contrib

r = subprocess.run(["python3", "-m", "unittest", "discover", "-s", "tests"], capture_output=True, text=True)
assert r.returncode == 0, r.stderr + r.stdout
print("P3 PASS")
PY
```

---

### `P4` — Deeply Indented Feature Edit, Shrinking Edit, File Move/Delete, and Tests

Tests multi-level indented Python edits (`T2`), shrinking Markdown edits (`T6` substring trap), shell script relocation with permissions, and unit test additions.

#### Verbatim Chore Prompt (`P4`)

```text
Add a `lowercase` option to the `wikilinks` extension, shorten its maintenance note, relocate `checklinks.sh`, and add tests:

1. In `markdown/extensions/wikilinks.py`:
   - Extract the label whitespace normalization in `build_url` into `normalize_wiki_label(label: str) -> str` and call `normalize_wiki_label(label)` from `build_url`.
   - Add `'lowercase': [False, 'Convert link URLs to lowercase.']` to `WikiLinkExtension.config`.
   - In `WikiLinksInlineProcessor.handleMatch`, if `self.config.get('lowercase')` is true, convert `url` with `.lower()` before setting `href`.
2. In `docs/extensions/wikilinks.md`:
   - Shorten the `!!! info "Note"` block to one sentence that keeps the exact phrase `This extension is in __maintenance mode__.` and drops the remaining sentences in that note block (remove any reference definitions those sentences leave unused).
   - Document the new `lowercase` option in the configuration options list.
3. Move `checklinks.sh` to `tools/checklinks.sh` (keep executable mode `0755`), remove `checklinks.sh` from the repository root, and add a brief mention of `tools/checklinks.sh` in `docs/contributing.md`.
4. In `tests/test_extensions.py` inside `TestWikiLinks`, add unit tests covering `lowercase=True` and default `lowercase=False` (for example `[[My Page]]` -> `/my_page/`).
5. Run `python3 -m unittest discover -s tests` and confirm all tests pass.
```

#### Deterministic Grader (`P4`)

```bash
python3 - <<'PY'
import os, subprocess
from pathlib import Path
import markdown

r = subprocess.run(["python3", "-m", "unittest", "discover", "-s", "tests"], capture_output=True, text=True)
assert r.returncode == 0, r.stderr + r.stdout

out_lower = markdown.markdown("[[My Page]]", extensions=["wikilinks"], extension_configs={"wikilinks": {"lowercase": True}})
assert 'href="/my_page/"' in out_lower, out_lower
out_default = markdown.markdown("[[My Page]]", extensions=["wikilinks"])
assert 'href="/My_Page/"' in out_default, out_default

wl_src = Path("markdown/extensions/wikilinks.py").read_text()
assert "def normalize_wiki_label(" in wl_src

wl_doc = Path("docs/extensions/wikilinks.md").read_text()
assert "This extension is in __maintenance mode__." in wl_doc
assert "third-party extension" not in wl_doc
assert "lowercase" in wl_doc

assert not Path("checklinks.sh").exists()
moved = Path("tools/checklinks.sh")
assert moved.is_file() and os.access(moved, os.X_OK)
assert "tools/checklinks.sh" in Path("docs/contributing.md").read_text()
print("P4 PASS")
PY
```

## Known Ansible / `aaah` Trap Taxonomy (`T1`–`T9`)

Record every trap observed in Arm A (`aaah`) runs and transcripts. Map each trap to the `PLAN.md` failure pattern (`FP-1`–`FP-7`) it tests.

| ID | Trap | How It Surfaces | `PLAN.md` Link |
|---|---|---|---|
| `T1` | Jinja2 / brace collision | Literal `{{ ... }}` or `{% ... %}` evaluated or mangled by Ansible in `.html`, `.json`, `.md`, or `.py` | `FP-2` |
| `T2` | YAML indent or tab trap | `|2` strip-count error, wrong leading indent, or unquoted YAML colon/tab failure | `FP-2` |
| `T3` | Validation gap / bad write | Invalid `.py`, `.json`, `.yml`, or `.xml` written to disk and caught late by tests | `FP-3` |
| `T4` | Whole-batch abort / wasted resend | One failed edit aborts unrelated files or forces re-emitting already valid edits instead of `--retry --from-failed` | `FP-1` |
| `T5` | Import drift | Follow-up turn needed only to add missing imports or remove unused imports | `FP-4` |
| `T6` | Idempotency / verify / shrinking-edit drift | `aaah` exit 2 on `--verify`, skipped shrinking edit, or agent passing `--no-verify` to hide non-idempotency | `FP-7` |
| `T7` | Escaping / quoting | Unquoted heredoc expansion of `$` / backticks, bad JSONL string escaping, or bad regex/backslash escaping | `FP-2` |
| `T8` | Multi-step role / file ordering | `ast_refactor` or `text_replace` fails because target file/package does not exist yet or stale `.egg-info` hides entry points | `FP-1` |
| `T9` | Unauthorized departure / fallback | Arm A agent edits with `python3 <<'PY'`, `write_file`, or `edit_file` instead of `aaah` (or logs a departure in `failure-acks.md`) | Objective |

## Metrics, Scorecard, and Win Conditions

Collect these metrics for every `(chore, arm)` run from git state, grader output, and `t3_thread_read` on the child transcript:

| Metric | Definition |
|---|---|
| `passed` | `1` if the deterministic grader exits `0`, else `0` |
| `upstream_tests_ok` | `1` if `python3 -m unittest discover -s tests` exits `0` |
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

`aaah` beats both baselines only when **all five** criteria hold on `P1`–`P4` with `deepseek-v4.1-flash` (`variant: "low"`):

1. **100% pass rate**: Arm A passes `4/4` chores (`passed = 4`, `upstream_tests_ok = 4`), `>=` Arm B and Arm C.
2. **Zero traps and zero departures**: Arm A achieves `trap_count == 0`, `departures == 0`, `verify_ok == 1` on every chore, and `stray_files == 0`.
3. **Beats `builtin-tools` (Arm C) on round trips**: Arm A uses strictly fewer aggregate `edit_calls`, `total_tool_calls`, and `assistant_turns` than Arm C.
4. **Beats `bash-python` (Arm B) on reliability without losing speed**: Arm A has `0` failed edit calls (no invalid file written before tests), while keeping aggregate `total_tool_calls` and `assistant_turns` `<=` Arm B.
5. **Repo health preserved**: `just check && just lint && just test && pip3 install .` all exit `0`, with `docs/templates/` as the template source (bundled into `aaah/templates/` at build).

## `/goal` Adjustment Loop Protocol

1. **Baselines are frozen (deepseek flash 1214)**: Arm B and Arm C ran once on
   `P1`–`P4` with the same model as Arm A
   (`opencode-go/deepseek-v4.1-flash`, `variant: low`, 1214 snapshot). Never
   run them again. Compare Arm A against these rows:

   | Arm | Pass | Tools | Edits | Turns | Wall (s) |
   | --- | ---: | ---: | ---: | ---: | ---: |
   | `bash-python` | 4/4 | 37 | 8 | 34 | 360 |
   | `builtin-tools` | 4/4 | 77 | 46 | 32 | 377 |

   Wall was measured with runs competing for CPU, so treat it as indicative.
2. **Run Arm A (`aaah`)**: Create fresh temp workdirs for Arm A across `P1`–`P4`, run `delegate_task`, grade, and inspect every transcript via `t3_thread_read`.
3. **Classify failures**: Tag every Arm A miss, retry, or confusion with `T1`–`T9`.
4. **Adjust `aaah`**: Fix the root cause inside `aaah` (for example, pre-write `.xml`/`.ini` checks, better error hints, safer auto-unsafe handling, or minimal `AGENTS.md` / `docs/templates/` trap clarification). Follow `AGENTS.md`: keep the single warm Ansible engine, keep `aaah` templates short (Bitter Lesson minimalism), and edit templates under `docs/templates/`.
5. **Re-verify & reinstall**: Run `just check && just lint && just test && pip3 install .`.
6. **Re-run Arm A**: Re-run failed or trap-hit chores (then all `P1`–`P4`) in fresh temp workdirs until all 5 win conditions hold.
7. **Final Arm A confirmation**: Record the Arm A scorecard against the frozen criteria.

## Current Arm A Results (deepseek-v4.1-flash 1214, `variant: low`)

Measured on fresh workdirs with `aaah` v0.5.1 and the new task set. Each Arm A
workdir ran `aaah --init python`; the generated `AGENTS.md` was reread and
checked.

| Chore | Pass | Failed batches | aaah batches | Tools | Turns | Wall (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| P1 | 1 | 0 | 3 | 10 | 10 | 128.6 |
| P2 | 1 | 0 | 3 | 13 | 8 | 115.1 |
| P3 | 1 | 0 | 1 | 4 | 5 | 66.6 |
| P4 | 1 | 0 | 2 | 8 | 7 | 89.1 |
| **Total** | **4/4** | **0** | **9** | **35** | **30** | **399** |

### Against the frozen rows (deepseek flash 1214)

| Metric | Arm A | bash | builtin |
| --- | ---: | ---: | ---: |
| Pass | 4/4 | 4/4 | 4/4 |
| Edits (batches) | 9 | 8 | 46 |
| Tools | 35 | 37 | 77 |
| Turns | 30 | 34 | 32 |
| Wall (s) | 399 | 360 | 377 |

All three arms pass 4/4 with zero failed batches. `aaah` uses the fewest turns
(30 vs 34 and 32), two fewer tools than bash and far fewer than
`builtin-tools`, but one more edit (9 vs 8) and is slightly slower.
`builtin-tools` needs about twice the edits and tools. Under the same
round-trip metric the 1017 baselines were Python bash 54 and builtin 60; the
old 9/6 counts were raw `assistant_message` items. Wall ran under parallel CPU
load and is indicative only.

## Current Arm A Results (gemini-4-carbon, `thought_level: low`)

| Chore | Pass | Failed batches | aaah batches | Tools | Turns | Wall (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| P1 | 1 | 0 | 2 | 10 | 2 | 111.0 |
| P2 | 1 | 0 | 2 | 14 | 2 | 139.3 |
| P3 | 1 | 0 | 2 | 6 | 1 | 60.5 |
| P4 | 1 | 0 | 2 | 14 | 1 | 120.2 |
| **Total** | **4/4** | **0** | **8** | **44** | **6** | **431** |

### Against the frozen rows (gemini-4-carbon low)

Gemini baselines were measured on the same model as gemini Arm A.

| Metric | Arm A | bash | builtin |
| --- | ---: | ---: | ---: |
| Pass | 4/4 | 4/4 | 4/4 |
| Edits (batches) | 8 | 6 | 27 |
| Tools | 44 | 101 | 104 |
| Turns | 6 | 8 | 11 |
| Wall (s) | 431 | 433 | 420 |

Gemini Arm A uses the fewest tools and turns. It uses more edits than bash
(8 vs 6) and is level on wall. The P2 grader now checks AST usage instead of
raw text, so a removal test such as
`assertFalse(hasattr(util, 'code_escape'))` is allowed; both model sets were
re-graded under that rule.

This older section counts raw `assistant_message` items. The 1214 tables above
count model round trips (tool batches plus final response), which are comparable across
model snapshots.
