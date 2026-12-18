  - Python AST: `ast_refactor` (`op`:
    `rename`|`move`|`move_file`|`signature`|`extract`|`inline`|`imports`;
    `path`, `symbol`?, `to`?, `lines`?, `params`?). Same code pattern in many
    places: MUST use `ast_restructure` (`pattern`, `goal`, `paths`?).
