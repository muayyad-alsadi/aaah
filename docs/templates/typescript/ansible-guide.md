### JS/TS AST refactors (`ast_refactor`)

Symbols accept `func`, `Class`, `Class.method`, `func:var`, or
`Class.method:var`.

```bash
aaah <<'JSONL'
{"ast_refactor": {"op": "rename", "path": "src/app.ts", "symbol": "buildConfig", "to": "loadConfig"}}
{"ast_refactor": {"op": "move", "path": "src/app.ts", "symbol": "parseFlags", "to": "src/flags.ts"}}
{"ast_refactor": {"op": "move_file", "path": "src/legacy.ts", "to": "src/core/legacy.ts"}}
{"ast_refactor": {"op": "extract", "path": "src/app.ts", "lines": "20-35", "to": "formatOutput"}}
{"ast_refactor": {"op": "imports", "path": "src/app.ts"}}
JSONL
```
