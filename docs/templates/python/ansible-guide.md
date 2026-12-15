### Python AST refactors (`ast_refactor`, `ast_restructure`)

Symbols accept `func`, `Class`, `Class.method`, `func:var`, or
`Class.method:var`.

```bash
aaah <<'JSONL'
{"ast_refactor": {"op": "rename", "path": "pkg/cli.py", "symbol": "run_build:out", "to": "out_path", "docs": true}}
{"ast_refactor": {"op": "move", "path": "pkg/cli.py", "symbol": "find_jar", "to": "pkg/jars.py"}}
{"ast_refactor": {"op": "move_file", "path": "pkg/old.py", "to": "pkg/new.py"}}
{"ast_refactor": {"op": "signature", "path": "pkg/cli.py", "symbol": "run_build", "params": {"add": [{"name": "verbose", "default": "False"}], "remove": ["unused"]}}}
{"ast_refactor": {"op": "extract", "path": "pkg/cli.py", "lines": "40-55", "to": "sign_pkg"}}
{"ast_refactor": {"op": "inline", "path": "pkg/cli.py", "symbol": "tiny_wrapper"}}
{"ast_refactor": {"op": "imports", "path": "pkg/cli.py", "to": "expand_stars"}}
{"ast_restructure": {"pattern": "legacy_add(${a}, ${b})", "goal": "(${a} + ${b})", "paths": ["pkg/cli.py"]}}
JSONL
```
