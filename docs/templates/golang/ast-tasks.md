  - Go AST: `ast_refactor` (`op`:
    `rename`|`move`|`extract`|`imports`|`modernize`; `path`, `symbol`?, `to`?,
    `lines`?). Same code pattern in many places: MUST use `ast_restructure`
    (`pattern`+`goal` or `script`; `paths`?).
