# aaah — Ansible as a Harness

`aaah` wraps `ansible-core` into a fast, atomic file-editing, validation, and
AST refactoring harness for AI coding agents.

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
- **Idempotency verification (`--verify`):** runs apply, then reruns `--check`
  in the same process and fails if anything still changes.
- **Compact Markdown output (`agent_md`):** keeps agent context clean.

## Install

Python support is included by default:

```bash
pip3 install aaah
```

With Go support (`go` and `gofmt` must be on `PATH`):

```bash
pip3 install 'aaah[golang]'
```

## Quick Start

```bash
# Wire AGENTS.md and docs/agents/ansible.md in a target repo (auto-detects go.mod or python)
aaah --init
aaah --init golang

# Fast single-file edit (~25 ms, zero YAML indent tax, auto-validates .py/.go/.json/.yml)
aaah edit app.py --fix-imports --diff <<'PATCH'
<<<OLD
return err
===
return f"error: {err}"
>>>
PATCH

# Fast atomic write, safe delete, and undo
aaah write notes.py <<'EOF'
PORT = 8080
EOF
aaah rm tmp/old.txt
aaah undo

# List bundled and project-local roles
aaah --roles

# Multi-file literal YAML batch (runs on pure-Python fast path automatically)
aaah <<'YML'
- text_replace:
    edits:
      - path: app.py
        old_text: 'return err'
        new_text: 'return f"error: {err}"'
YML

# Run a Python AST refactor and verify idempotency
aaah --verify <<'YML'
- include_role: {name: py_refactor}
  vars: {op: rename, path: app.py, symbol: 'run:out', to: output_path}
YML
```

## Target Project Docs

Copy the matching files from `docs/<lang>/` into your target repository:

| Language | Put in `AGENTS.md` | Put in `docs/agents/ansible.md` |
|---|---|---|
| Python | [docs/python/agents-section.md](docs/python/agents-section.md) | [docs/python/ansible.md](docs/python/ansible.md) |
| Go | [docs/golang/agents-section.md](docs/golang/agents-section.md) | [docs/golang/ansible.md](docs/golang/ansible.md) |

## Roadmap & Efficiency Plan

See [PLAN.md](PLAN.md) for the root-cause analysis of repeated `ap.py`
efficiency failures and the systematic fixes planned for `aaah`.
