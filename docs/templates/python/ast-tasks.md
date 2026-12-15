  - Agents SHOULD prefer Python AST tasks over rewriting files: `ast_refactor`
    (`op`: `rename`|`move`|`move_file`|`inline`|`signature`|`extract`|`imports`|`use_function`|`local_to_field`|`introduce_factory`;
    `path`, `symbol`?, `to`?, `lines`?, `params`?), `ast_restructure`
    (`pattern`, `goal`, `paths`?).
