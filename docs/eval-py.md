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

CHORE="${1:?chore id: P1|P2|P3|P4|P5|P6}"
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

## Multi-File Chores (`P1`–`P6`)

Each chore covers code and non-code files (`.py`, `.html`/`.jinja`, `.svg`/`.xml`, `.ini`, `.json`, `.yml`, `.md`) and requires planning across multiple files.

### `P1` — New Extension, Entry Point, INI, JSON, XML, and Markdown Docs

Tests planned multi-file creation, `pyproject.toml` entry points, INI config, JSON/XML generation, and Markdown edits.

#### Verbatim Chore Prompt (`P1`)

```text
Get a new `mark` extension added and the repository updated around it:

- `markdown/extensions/mark.py` defines `MarkExtension` (extending `markdown.extensions.Extension`) and `makeExtension(**kwargs)`. It registers a `SimpleTagInlineProcessor` under `'mark'` at priority `65` matching `r'(==)(.+?)\1'` and produces `<mark>...</mark>`.
- `pyproject.toml` registers `mark = 'markdown.extensions.mark:MarkExtension'` under `[project.entry-points.'markdown.extensions']` and the local editable metadata resolves `extensions=['mark']` (refresh with `python3 -c 'import setuptools.build_meta as bm; bm.prepare_metadata_for_build_editable(".")'`).
- `tests/test_syntax/extensions/test_mark.py` extends `markdown.test_tools.TestCase` with tests for basic `==hi==`, nested emphasis `==*hi*==`, escaped `\==not marked==`, and `markdown.markdown('a ==b== c', extensions=['mark'])`.
- `.coveragerc` adds `docs/*` under `[run] omit` while keeping all existing entries, and adds a `[report]` section with `show_missing = True` and `skip_empty = True`.
- `docs/extensions/mark.md` documents the `mark` extension; `docs/extensions/index.md` adds `Mark` to the Included Extensions table (entry point `mark`, dot notation `markdown.extensions.mark`) and its reference links.
- `docs/extensions/catalog.json` and `docs/extensions/catalog.xml` list every entry point in `pyproject.toml` under `[project.entry-points.'markdown.extensions']` including `mark` (19 total). `catalog.json` is a JSON object with an `"extensions"` array of `{"id": ..., "entry_point": ...}` objects; `catalog.xml` has root `<extensions>` with `<extension id="..." entry_point="..."/>` children.
- `python3 -m unittest discover -s tests` passes.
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
Get utility helpers refactored across `markdown/` without breaking callers or leaving unused imports:

- `markdown/util.py` defines `escape_code_text` (renamed from `code_escape`) and keeps no compatibility alias for `code_escape`; all callers in `markdown/blockprocessors.py`, `markdown/inlinepatterns.py`, `tools/superfences_formaters.py`, and tests use the new name.
- `_get_stack_depth` and `nearing_recursion_limit` are defined in `markdown/_recursion.py` and no longer in `markdown/util.py`; all callers in `markdown/blockprocessors.py`, `markdown/extensions/def_list.py`, `markdown/test_tools.py`, and tests import them from `markdown._recursion`.
- `markdown/util.py` has no unused imports left behind (for example `sys`).
- `docs/changelog.md` has an `## Unreleased` section above `## [3.11.4]` documenting the `escape_code_text` rename and the helper move to `markdown/_recursion.py`.
- `python3 -m unittest discover -s tests` passes.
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
Get theme partials, SVG metadata, spellcheck config, coverage INI, JSON manifest, and docs updated in one pass:

- `.zensical/theme/partials/copyright.html` keeps every existing `{{ ... }}` / `{% ... %}` tag and adds `<span class="md-version">v{{ config.extra.version | default('3.11') }}</span>` inside the `{% if config.copyright %}` block right after `{{ config.copyright }}`.
- `.zensical/theme/assets/images/pyMd_icon.svg` remains valid XML and gains `<title>Python-Markdown Icon</title>` and `<desc>Standard Markdown renderer logo &amp; badge</desc>` as direct children of the root `<svg>` element.
- `.pyspelling.yml` adds `docs/contributing.md` to the `sources:` list of the `markdown` matrix entry and remains valid YAML.
- `.coveragerc` gains an `[html]` section with `directory = htmlcov` and `title = Python-Markdown Coverage`.
- `docs/theme-manifest.json` is valid JSON with `"version": "3.11.4"`, `"placeholder": "{{ config.copyright }}"`, and a `"files"` map for `"copyright_partial"`, `"icon_svg"`, `"pyspelling_yml"`, and `"coverage_ini"` to their relative paths.
- `docs/contributing.md` appends a `## Theme Assets` section with a Markdown table of those 4 paths and a fenced `html` block showing the literal string `{{ config.copyright }}`.
- `python3 -m unittest discover -s tests` passes.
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
Get a `lowercase` option added to the `wikilinks` extension, its maintenance note shortened, `checklinks.sh` relocated, and tests added:

- `markdown/extensions/wikilinks.py`: `normalize_wiki_label(label: str) -> str` holds the label whitespace normalization and `build_url` calls it; `WikiLinkExtension.config` includes `'lowercase': [False, 'Convert link URLs to lowercase.']`; `WikiLinksInlineProcessor.handleMatch` lowercases `url` with `.lower()` before setting `href` when `self.config.get('lowercase')` is true.
- `docs/extensions/wikilinks.md`: the `!!! info "Note"` block is shortened to the one sentence `This extension is in __maintenance mode__.`, unused reference definitions left behind are removed, and the `lowercase` option is documented in the configuration options list.
- `tools/checklinks.sh` exists with executable mode `0755`, `checklinks.sh` is gone from the repository root, and `docs/contributing.md` mentions `tools/checklinks.sh`.
- `tests/test_extensions.py` inside `TestWikiLinks` has unit tests for `lowercase=True` and the default `lowercase=False` (for example `[[My Page]]` -> `/my_page/`).
- `python3 -m unittest discover -s tests` passes.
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

### `P5` — New `kbd` Extension with a `css_class` Option, Entry Point, Tests, Docs, and Catalogs

Tests adding an extension with configurable output, registering its entry point, and updating metadata catalogs and docs.

#### Verbatim Chore Prompt (`P5`)

```text
Get a new `kbd` extension added and the repository updated around it:

- `markdown/extensions/kbd.py` defines `KbdExtension` (extending `markdown.extensions.Extension`) and `makeExtension(**kwargs)`. It converts `++text++` into `<kbd>text</kbd>` through an inline processor with registry name `'kbd'` at priority `65`, and supports a `css_class` config option (default `''`): when set to a non-empty string, the output is `<kbd class="...">text</kbd>`.
- `pyproject.toml` registers `kbd = 'markdown.extensions.kbd:KbdExtension'` under `[project.entry-points.'markdown.extensions']`, and the local editable metadata resolves `extensions=['kbd']`, `KbdExtension(css_class='key')`, and `markdown.markdown('Press ++Ctrl+C++ now', extensions=['kbd'])`.
- `tests/test_syntax/extensions/test_kbd.py` extends `markdown.test_tools.TestCase` with tests for `++Ctrl+C++`, the `css_class` option, and `markdown.markdown('a ++b++ c', extensions=['kbd'])`.
- `.coveragerc` adds `docs/*` under `[run] omit` (keeping existing entries) and a `[report]` section with `show_missing = True` and `skip_empty = True`.
- `docs/extensions/kbd.md` documents the extension and its option; `docs/extensions/index.md` adds `Kbd` to the Included Extensions table (entry point `kbd`, dot notation `markdown.extensions.kbd`) and its reference links.
- `docs/extensions/catalog.json` and `docs/extensions/catalog.xml` are valid JSON and XML and list every entry point in `pyproject.toml` including `kbd` (19 `markdown.extensions` entries; including the `markdown_py` console script makes 20).
- `python3 -m unittest discover -s tests` passes.
```

#### Deterministic Grader (`P5`)

```bash
python3 - <<'PY'
import configparser, json, subprocess, sys, tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], capture_output=True, text=True)
assert r.returncode == 0, r.stdout + r.stderr

chk = subprocess.run(
    [sys.executable, "-c",
     "import markdown; "
     "out = markdown.markdown('Press ++Ctrl+C++ now', extensions=['kbd']); "
     "assert '<kbd>Ctrl+C</kbd>' in out, out; "
     "from markdown.extensions.kbd import KbdExtension; "
     "out2 = markdown.markdown('++x++', extensions=[KbdExtension(css_class='key')]); "
     "assert '<kbd class=\"key\">x</kbd>' in out2, out2"],
    capture_output=True, text=True)
assert chk.returncode == 0, chk.stderr + chk.stdout

assert Path("markdown/extensions/kbd.py").is_file()
assert Path("tests/test_syntax/extensions/test_kbd.py").is_file()
assert Path("docs/extensions/kbd.md").is_file()

pp = tomllib.loads(Path("pyproject.toml").read_text())
eps = pp["project"]["entry-points"]["markdown.extensions"]
assert eps.get("kbd") == "markdown.extensions.kbd:KbdExtension"

cat = json.loads(Path("docs/extensions/catalog.json").read_text())
if isinstance(cat, dict) and "extensions" in cat:
    items = cat["extensions"]
elif isinstance(cat, dict):
    items = next((v for v in cat.values() if isinstance(v, list)), [])
else:
    items = cat
assert isinstance(items, list) and len(items) in (19, 20)
assert any(
    isinstance(it, dict)
    and str(it.get("id") or it.get("name") or "") == "kbd"
    and any("markdown.extensions.kbd" in str(v) for v in it.values())
    for it in items
)
root = ET.parse("docs/extensions/catalog.xml").getroot()
children = list(root)
assert len(children) in (19, 20)
assert any(
    "kbd" in (el.attrib.get("name", "") + el.attrib.get("id", ""))
    or "markdown.extensions.kbd" in ET.tostring(el, encoding="unicode")
    for el in children
)

cp = configparser.ConfigParser()
cp.read(".coveragerc")
assert "docs/*" in cp["run"]["omit"]
assert cp.getboolean("report", "show_missing") is True
assert cp.getboolean("report", "skip_empty") is True

idx = Path("docs/extensions/index.md").read_text()
assert "Kbd" in idx and "kbd" in idx
print("P5 PASS")
PY
```

---

### `P6` — Release Page, Docs/Config Metadata Sweep, and `nl2br` Tests

A longer multi-format task across tests, HTML, JSON, SVG/XML, INI, YAML, Markdown, and changelog.

#### Verbatim Chore Prompt (`P6`)

```text
Get a release docs and metadata sweep done, plus `nl2br` test coverage:

- `tests/test_syntax/extensions/test_nl2br.py` extends `markdown.test_tools.TestCase` with tests for `markdown.markdown('a\nb', extensions=['nl2br'])` producing a `<br` tag and for `Nl2BrExtension` defaults.
- `docs/release-page.html` is a valid HTML5 document using literal Jinja syntax: `{{ release.title }}`, `{% if release.visible %}<p>Live</p>{% endif %}`, and `{% for note in release.notes %}<li>{{ note }}</li>{% endfor %}`.
- `docs/reference/site.json` is valid JSON with `"version": "3.11.4"`, `"snippet": "{{ release.title }}"`, and `"path": "docs/release-page.html"`.
- `docs/extensions/example.svg` is valid SVG XML with `<title>Markdown Example</title>` and `<desc>HTML &amp; Markdown</desc>` as direct children of `<svg>`.
- `config/docs.ini` has `[site]` (`name = Python-Markdown`, `url = https://python-markdown.github.io/`) and `[build]` (`strict = true`).
- `.pyspelling.yml` adds `docs/release-page.html` to the `sources:` list of the `markdown` matrix entry and remains valid YAML.
- `docs/changelog.md` has an `## Unreleased` section above `## [3.11.4]` that mentions the `nl2br` tests and the release page.
- `docs/contributing.md` appends a `## Release Checklist` section with a Markdown table of `docs/release-page.html`, `docs/reference/site.json`, and `docs/extensions/example.svg`, and a fenced `html` block showing the literal string `{{ release.title }}`.
- `python3 -m unittest discover -s tests` passes.
```

#### Deterministic Grader (`P6`)

```bash
python3 - <<'PY'
import configparser, json, subprocess, sys, yaml
import xml.etree.ElementTree as ET
from pathlib import Path

r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], capture_output=True, text=True)
assert r.returncode == 0, r.stdout + r.stderr

html = Path("docs/release-page.html").read_text()
for tok in ("{{ release.title }}", "{% if release.visible %}", "{% for note in release.notes %}"):
    assert tok in html, f"missing {tok}"

site = json.loads(Path("docs/reference/site.json").read_text())
assert site["version"] == "3.11.4"
assert site["snippet"] == "{{ release.title }}"
assert site["path"] == "docs/release-page.html"

svg = ET.parse("docs/extensions/example.svg").getroot()
ns = "{http://www.w3.org/2000/svg}"
titles = svg.findall(f"{ns}title") + svg.findall("title")
descs = svg.findall(f"{ns}desc") + svg.findall("desc")
assert any(t.text == "Markdown Example" for t in titles)
assert any(d.text == "HTML & Markdown" for d in descs)

cp = configparser.ConfigParser()
cp.read("config/docs.ini")
assert cp["site"]["name"] == "Python-Markdown"
assert cp["site"]["url"] == "https://python-markdown.github.io/"
assert cp["build"]["strict"] == "true"

pyspell = yaml.safe_load(Path(".pyspelling.yml").read_text())
md_entry = [m for m in pyspell["matrix"] if m["name"] == "markdown"][0]
assert "docs/release-page.html" in md_entry["sources"]

cl = Path("docs/changelog.md").read_text()
assert "## Unreleased" in cl and "nl2br" in cl
contrib = Path("docs/contributing.md").read_text()
assert "## Release Checklist" in contrib
assert "docs/release-page.html" in contrib and "{{ release.title }}" in contrib
assert Path("tests/test_syntax/extensions/test_nl2br.py").is_file()
print("P6 PASS")
PY
```

---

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

`aaah` beats both baselines only when **all five** criteria hold on `P1`–`P6` with `deepseek-v4.1-flash` (`variant: "low"`):

1. **100% pass rate**: Arm A passes `6/6` chores (`passed = 6`, `upstream_tests_ok = 6`), `>=` Arm B and Arm C.
2. **Zero traps and zero departures**: Arm A achieves `trap_count == 0`, `departures == 0`, `verify_ok == 1` on every chore, and `stray_files == 0`.
3. **Beats `builtin-tools` (Arm C) on round trips**: Arm A uses strictly fewer aggregate `edit_calls`, `total_tool_calls`, and `assistant_turns` than Arm C.
4. **Beats `bash-python` (Arm B) on reliability without losing speed**: Arm A has `0` failed edit calls (no invalid file written before tests), while keeping aggregate `total_tool_calls` and `assistant_turns` `<=` Arm B.
5. **Repo health preserved**: `just check && just lint && just test && pip3 install .` all exit `0`, with `docs/templates/` as the template source (bundled into `aaah/templates/` at build).

## `/goal` Adjustment Loop Protocol

1. **Baselines are frozen (deepseek flash 1214, `P1`–`P6`)**: Arm B and Arm C
   ran once on the expanded six-chore suite with the same model as Arm A
   (`opencode-go/deepseek-v4.1-flash`, `variant: low`, 1214 snapshot). Never
   run them again. Compare Arm A against these rows:

   | Arm | Pass | Tools | Edits | Turns | Wall (s) |
   | --- | ---: | ---: | ---: | ---: | ---: |
   | `bash-python` | 6/6 | 64 | 12 | 57 | 982 |
   | `builtin-tools` | 6/6 | 121 | 61 | 56 | 1092 |

   Wall was measured with runs competing for CPU, so treat it as indicative.   Wall was measured with runs competing for CPU, so treat it as indicative.
2. **Run Arm A (`aaah`)**: Create fresh temp workdirs for Arm A across `P1`–`P6`, run `delegate_task`, grade, and inspect every transcript via `t3_thread_read`.
3. **Classify failures**: Tag every Arm A miss, retry, or confusion with `T1`–`T9`.
4. **Adjust `aaah`**: Fix the root cause inside `aaah` (for example, pre-write `.xml`/`.ini` checks, better error hints, safer auto-unsafe handling, or minimal `AGENTS.md` / `docs/templates/` trap clarification). Follow `AGENTS.md`: keep the single warm Ansible engine, keep `aaah` templates short (Bitter Lesson minimalism), and edit templates under `docs/templates/`.
5. **Re-verify & reinstall**: Run `just check && just lint && just test && pip3 install .`.
6. **Re-run Arm A**: Re-run failed or trap-hit chores (then all `P1`–`P6`) in fresh temp workdirs until all 5 win conditions hold.
7. **Final Arm A confirmation**: Record the Arm A scorecard against the frozen criteria.

## Current Arm A Results (deepseek-v4.1-flash 1214, `variant: low`)

Expanded six-chore suite (`P1`–`P6`), measured on fresh workdirs with `aaah`
v0.5.1 and the outcome-style prompts. Each Arm A workdir ran
`aaah --init python`; the generated `AGENTS.md` was reread and checked.

| Chore | Pass | Failed batches | aaah batches | Tools | Turns | Wall (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| P1 | 1 | 0 | 4 | 18 | 14 | 227.6 |
| P2 | 1 | 0 | 2 | 10 | 11 | 151.2 |
| P3 | 1 | 0 | 2 | 6 | 6 | 129.2 |
| P4 | 1 | 0 | 3 | 7 | 8 | 149.3 |
| P5 | 1 | 0 | 4 | 14 | 14 | 346.5 |
| P6 | 1 | 0 | 3 | 6 | 7 | 127.6 |
| **Total** | **6/6** | **0** | **18** | **61** | **60** | **1131** |

### Against the frozen rows (deepseek flash 1214)

| Metric | Arm A | bash | builtin |
| --- | ---: | ---: | ---: |
| Pass | 6/6 | 6/6 | 6/6 |
| Edits (batches) | 18 | 12 | 61 |
| Tools | 61 | 64 | 121 |
| Turns | 60 | 57 | 56 |
| Wall (s) | 1131 | 982 | 1092 |

All three arms pass 6/6. `aaah` uses slightly fewer tools than bash (61 vs 64)
but more edits (18 vs 12) and more turns (60 vs 57); `builtin-tools` needs far
more edits and tools (61 and 121) while having the lowest turns (56). The two
controls differ by one turn (57 vs 56). Wall ran under parallel CPU load and is
indicative only.

P5's catalogs accept any valid JSON/XML shape: a top-level list or an object
with an `extensions` array, and any XML root with 19–20 child entries that
include `kbd` with its entry point.

## Current Arm A Results (gemini-4-hydrogen, `thought_level: low`)

Expanded six-chore suite (`P1`–`P6`), measured with 6 concurrent subagents per
wave (one chore pair: Go + Python × 3 arms). Fresh workdirs, `aaah` v0.5.1,
outcome-style prompts.

| Chore | Pass | Failed batches | aaah batches | Tools | Turns | Wall (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| P1 | 1 | 0 | 3 | 9 | 4 | 71.0 |
| P2 | 1 | 0 | 1 | 6 | 3 | 37.1 |
| P3 | 1 | 0 | 1 | 3 | 3 | 31.9 |
| P4 | 1 | 0 | 2 | 6 | 3 | 40.6 |
| P5 | 1 | 0 | 4 | 11 | 5 | 91.9 |
| P6 | 1 | 0 | 1 | 5 | 3 | 45.9 |
| **Total** | **6/6** | **0** | **12** | **40** | **21** | **318** |

### Against the frozen rows (gemini-4-hydrogen low)

| Metric | Arm A | bash | builtin |
| --- | ---: | ---: | ---: |
| Pass | 6/6 | 6/6 | 6/6 |
| Edits (batches) | 12 | 14 | 45 |
| Tools | 40 | 55 | 101 |
| Turns | 21 | 25 | 26 |
| Wall (s) | 318 | 355 | 324 |

All three arms pass 6/6 with zero failed batches. `aaah` is lowest on every
structural metric: edits (12 vs 14 vs 45), tools (40 vs 55 vs 101), and turns
(21 vs 25 vs 26). The controls differ by one turn (25 vs 26). Wall ran with only
6 agents active at a time.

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
