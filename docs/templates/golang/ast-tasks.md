  - Agents SHOULD prefer Go AST tasks over rewriting files: `ast_refactor`
    (`op`: `rename`|`move`|`extract`|`imports`|`modernize`; `path`, `symbol`?,
    `to`?, `lines`?), `ast_restructure` (`pattern`+`goal` or `script`;
    `paths`?).
