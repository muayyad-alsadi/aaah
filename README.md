# aaah — Ansible as a Harness

`aaah` wraps `ansible-core` into a fast, atomic file-editing, validation, and
AST refactoring harness for AI coding agents.

## Background

Several people independently noted that allowing a coding agent to write code is more effective than giving it tools. Giving it a `bash` shell and it will beat purpose-built harnesses.

- [Freehand, bash-only harness by microsoft](https://arxiv.org/html/2612.02442v1)
- [Is Bash All You Need?](https://arxiv.org/html/2609.11999v1)
- [I deleted 90% of my harness (And It Got Better) — Philipp Schmid, Google DeepMind](https://www.youtube.com/watch?v=AnUH-wLTizU)

The motto was give your harness a computer to work on not a set of tools to play with. buf if you look closely you would see the agent is actually inlining a python code 

```bash
python3 <<'PY'
# ...
PY
```

and that rings a bell. What is better than crafting Python code on the fly?

## Why `aaah`?

Built-in agent file tools write raw text to disk without syntax checks,
idempotency checks, or AST-aware refactoring. `aaah` gives agents one
consistent CLI across harnesses:

- **Pre-write validation:** validate `.py` (`py_compile`), `.go` (`gofmt -e`),
  JSON, or XML before replacing the target file. Failed checks roll back before
  touching disk, catching syntax errors before tests run.
- **In-process `text_replace`:** atomic byte-for-byte edits that fail loudly
  on 0 or 2+ matches and print indent-shift hints.
- **AST refactoring roles:**
  - Python (default, via `rope`): `py_refactor`, `py_restructure`.
  - Go (optional `[golang]`, via `gopls`, `gofmt -r`, `rsc.io/rf`):
    `go_move`, `go_refactor`, `go_restructure`.
- **Automatic idempotency verification:** every run applies, then reruns
  `--check` in the same warm process and fails if anything still changes
  (`--no-verify` to opt out).
- **Token-minimal output (`agent_md`):** one explicit summary line
  (`changed N, ok N, skipped 0, failed 0`) on clean runs; full task log
  only on errors, skips, diffs, or warnings.
- **Named raw blocks (`<<< @name` … `>>> @name`):** embed multi-line or
  quote-heavy payloads without JSON escaping, bound to any key via
  `"@key": "name"`.
- **Cheap retry on failure:** failed batches and undo snapshots stay in
  external state (`aaah --retry --from-failed`, `aaah undo`).
- Save round trips and tokens.

It's important because blind edits will bite you after 20 minutes of CI unittests! While with this tool, the agent would know directly it missed up.

Another Aspect is that tool calling is expensive (under the hood a single tool call involves multiple rounds between the LLM and its agent)

## Install

Python support is included by default:

```bash
pip3 install aaah
```

With Go support (`go` and `gofmt` must be on `PATH`):

```bash
pip3 install 'aaah[golang]'
```

## Go Tools

The Go roles call three external tools. Install them once into a
directory that is on `PATH` (for example `~/.local/bin`) and call the
binaries directly:

```bash
GOBIN=$HOME/.local/bin go install golang.org/x/tools/gopls@latest
GOBIN=$HOME/.local/bin go install golang.org/x/tools/cmd/goimports@latest
GOBIN=$HOME/.local/bin go install rsc.io/rf@latest
command -v gopls goimports rf
```

If a tool is missing, the roles fall back to `go run ...@version`. That
fallback costs about one second per call. Install the binaries once per
host to keep each edit fast.

## Quick Start

```bash
# Wire AGENTS.md and docs/agents/ansible.md in a target repo (auto-detects go.mod or python)
aaah --init
aaah --init golang

# List bundled and project-local roles
aaah --roles

# Planned one-round-trip Ansible task list (auto-validated + verified idempotent)
aaah <<'YML'
- copy:
    dest: notes.py
    force: false
    content: !unsafe |2
      PORT = 8080
- text_replace:
    autofix: true
    edits:
      - path: app.py
        old_text: 'return err'
        new_text: 'return f"error: {err}"'
- include_role: {name: py_refactor}
  vars: {op: rename, path: app.py, symbol: 'run:out', to: output_path}
- file: {path: tmp/old.txt, state: absent}
YML

# Resume a failed batch from the failed task
aaah --retry --from-failed
```

## Target Project Docs

Copy the matching files from `docs/templates/<lang>/` into your target repository:

| Language | Put in `AGENTS.md` | Put in `docs/agents/ansible.md` |
|---|---|---|
| Python | [docs/templates/python/agents-section.md](docs/templates/python/agents-section.md) | [docs/templates/python/ansible.md](docs/templates/python/ansible.md) |
| Go | [docs/templates/golang/agents-section.md](docs/templates/golang/agents-section.md) | [docs/templates/golang/ansible.md](docs/templates/golang/ansible.md) |

## Rationale & Plan

- [docs/rationale.md](docs/rationale.md): problem statement, research
  backstory, and lessons learned from production runs and experiments.
- [PLAN.md](PLAN.md): observed failure patterns and the fixes in `aaah`.
