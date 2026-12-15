### Go AST refactors (`ast_refactor`, `ast_restructure`)

Symbols accept `Func`, `Type`, `Type.Method`, `Type.Field`, `Func:var`, or
`Type.Method:var`.

```bash
aaah <<'JSONL'
{"ast_refactor": {"op": "move", "path": "internal/local/file.go", "symbol": "copyLoop", "to": "internal/local/file_linux.go"}}
{"ast_refactor": {"op": "rename", "path": "internal/local/file.go", "symbol": "Tree.WriteAt", "to": "writeAt"}}
{"ast_refactor": {"op": "extract", "path": "internal/local/file.go", "lines": "40-55", "to": "openNoFollow"}}
{"ast_refactor": {"op": "imports", "path": "internal/local/file.go"}}
{"ast_refactor": {"op": "modernize", "path": "./internal/local"}}
{"ast_restructure": {"pattern": "interface{}", "goal": "any", "paths": ["internal/local"]}}
JSONL
```
