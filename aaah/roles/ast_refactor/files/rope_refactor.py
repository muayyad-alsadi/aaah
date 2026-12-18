#!/usr/bin/env python3
"""Run a rope refactoring from a JSON request on stdin."""

from __future__ import annotations

import ast
import itertools
import json
import re
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from rope.base.change import ChangeContents, ChangeSet
from rope.base.libutils import get_string_module, modname
from rope.base.project import Project
from rope.base.resources import File, Folder
from rope.refactor.change_signature import (
    ArgumentAdder,
    ArgumentRemover,
    ArgumentReorderer,
    ChangeSignature,
)
from rope.refactor.extract import ExtractMethod
from rope.refactor.importutils import FromImport, ImportTools, NormalImport
from rope.refactor.inline import create_inline
from rope.refactor.introduce_factory import IntroduceFactory
from rope.refactor.localtofield import LocalToField
from rope.refactor.move import MoveGlobal, create_move
from rope.refactor.rename import Rename
from rope.refactor.usefunction import UseFunction

FuncNode = ast.FunctionDef | ast.AsyncFunctionDef
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


class RefactorError(Exception):
    """Raised when a refactor request is invalid or cannot be resolved."""


def _line_char_offsets(source: str) -> list[int]:
    """Return 0-based character start offset for each 1-based line."""
    offsets = [0]
    pos = 0
    for line in source.splitlines(keepends=True):
        pos += len(line)
        offsets.append(pos)
    return offsets


def _utf8_col_to_char(line: str, col_bytes: int) -> int:
    """Convert an AST UTF-8 byte column offset to a str character offset."""
    return len(line.encode("utf-8")[:col_bytes].decode("utf-8"))


def _node_pos_to_offset(source: str, lineno: int, col_bytes: int) -> int:
    """Convert 1-based line and UTF-8 byte column to a str character offset."""
    lines = source.splitlines(keepends=True)
    line = lines[lineno - 1]
    base = _line_char_offsets(source)[lineno - 1]
    return base + _utf8_col_to_char(line, col_bytes)


def _def_name_offset(source: str, node: FuncNode | ast.ClassDef) -> int:
    """Return the character offset of the defined name in a def/class header."""
    lines = source.splitlines(keepends=True)
    line = lines[node.lineno - 1]
    start_char = _utf8_col_to_char(line, node.col_offset)
    keyword = "class" if isinstance(node, ast.ClassDef) else "def"
    kw_idx = line.find(keyword, start_char)
    search_from = kw_idx + len(keyword) if kw_idx != -1 else start_char
    name_idx = line.find(node.name, search_from)
    if name_idx == -1:
        raise RefactorError(f"cannot locate {node.name!r} on line {node.lineno}")
    return _line_char_offsets(source)[node.lineno - 1] + name_idx


def _find_assigned_name(
    body: list[ast.stmt], target_name: str, source: str
) -> int | None:
    """Find the first assignment target matching target_name in body."""
    for stmt in body:
        targets: list[ast.expr] = []
        if isinstance(stmt, ast.Assign):
            targets = stmt.targets
        elif isinstance(stmt, ast.AnnAssign | ast.For):
            targets = [stmt.target]
        for target in targets:
            for sub in ast.walk(target):
                if isinstance(sub, ast.Name) and sub.id == target_name:
                    return _node_pos_to_offset(source, sub.lineno, sub.col_offset)
    return None


def _iter_func_scope(stmts: list[ast.stmt]):
    """Yield AST nodes in a function's own scope, skipping nested defs/classes."""
    stack: list[ast.AST] = list(reversed(stmts))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        stack.extend(reversed(list(ast.iter_child_nodes(node))))


def _find_in_function(func: FuncNode, var_name: str, source: str) -> int | None:
    """Find a parameter or local binding inside a function definition."""
    all_args = (
        list(func.args.posonlyargs)
        + list(func.args.args)
        + list(func.args.kwonlyargs)
    )
    if func.args.vararg is not None:
        all_args.append(func.args.vararg)
    if func.args.kwarg is not None:
        all_args.append(func.args.kwarg)
    for arg in all_args:
        if arg.arg == var_name:
            return _node_pos_to_offset(source, arg.lineno, arg.col_offset)
    for node in _iter_func_scope(func.body):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id == var_name:
            return _node_pos_to_offset(source, node.lineno, node.col_offset)
    return None


def _find_in_class(cls: ast.ClassDef, member: str, source: str) -> int | None:
    """Find a method, class attribute, or self.<attr> inside a class."""
    for stmt in cls.body:
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef) and stmt.name == member:
            return _def_name_offset(source, stmt)
    found = _find_assigned_name(cls.body, member, source)
    if found is not None:
        return found
    for node in ast.walk(cls):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
            and node.attr == member
        ):
            lines = source.splitlines(keepends=True)
            line = lines[node.lineno - 1]
            start_char = _utf8_col_to_char(line, node.col_offset)
            attr_idx = line.find(f".{member}", start_char)
            if attr_idx != -1:
                return _line_char_offsets(source)[node.lineno - 1] + attr_idx + 1
    return None


def _find_symbol_offset(source: str, symbol: str) -> int | None:
    """Resolve symbol (func, Class.method, func:var, Class.method:var) to offset."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise RefactorError(f"syntax error: {exc}") from exc

    scope_part, var_part = (
        symbol.split(":", 1) if ":" in symbol else (symbol, None)
    )

    if "." in scope_part:
        cls_name, member_name = scope_part.split(".", 1)
        cls_node = next(
            (
                s
                for s in tree.body
                if isinstance(s, ast.ClassDef) and s.name == cls_name
            ),
            None,
        )
        if cls_node is None:
            return None
        if var_part is None:
            return _find_in_class(cls_node, member_name, source)
        method_node = next(
            (
                s
                for s in cls_node.body
                if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef)
                and s.name == member_name
            ),
            None,
        )
        if method_node is None:
            return None
        return _find_in_function(method_node, var_part, source)

    if var_part is not None:
        func_node = next(
            (
                s
                for s in tree.body
                if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef)
                and s.name == scope_part
            ),
            None,
        )
        if func_node is None:
            return None
        return _find_in_function(func_node, var_part, source)

    for stmt in tree.body:
        if (
            isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            and stmt.name == scope_part
        ):
            return _def_name_offset(source, stmt)
    return _find_assigned_name(tree.body, scope_part, source)


def _renamed_symbol_spec(symbol: str, new_name: str) -> str:
    """Return the symbol spec after renaming its leaf identifier to new_name."""
    if ":" in symbol:
        prefix, _ = symbol.split(":", 1)
        return f"{prefix}:{new_name}"
    if "." in symbol:
        prefix, _ = symbol.split(".", 1)
        return f"{prefix}.{new_name}"
    return new_name


def _rel_path(root: Path, raw_path: str) -> str:
    """Return raw_path relative to root in POSIX format."""
    p = Path(raw_path)
    if p.is_absolute():
        full = p.resolve()
    else:
        full = (root / p).resolve()
        if not full.exists():
            alt = p.resolve()
            if alt.exists():
                try:
                    alt.relative_to(root)
                except ValueError:
                    pass
                else:
                    full = alt
    try:
        return full.relative_to(root).as_posix()
    except ValueError as exc:
        raise RefactorError(f"{raw_path!r} is outside root {root}") from exc


def _require_str(req: dict[str, Any], key: str) -> str:
    """Return a non-empty string field from req or raise RefactorError."""
    val = req.get(key)
    if not isinstance(val, str) or not val.strip():
        raise RefactorError(f"{req.get('op')} requires {key!r}")
    return val.strip()


def _parse_lines(lines_spec: str, source: str) -> tuple[int, int]:
    """Convert 1-based 'start-end' (or 'line') to (start_offset, end_offset)."""
    parts = lines_spec.split("-", 1)
    try:
        start_line = int(parts[0])
        end_line = int(parts[1]) if len(parts) == 2 else start_line
    except ValueError as exc:
        raise RefactorError(f"invalid lines {lines_spec!r}; use 'start-end'") from exc
    line_starts = _line_char_offsets(source)
    total_lines = len(line_starts) - 1
    if start_line < 1 or end_line < start_line or end_line > total_lines:
        raise RefactorError(
            f"lines {lines_spec!r} out of range (1-{total_lines})"
        )
    start_off = line_starts[start_line - 1]
    end_off = line_starts[end_line]
    while end_off > start_off and source[end_off - 1] in "\r\n":
        end_off -= 1
    return start_off, end_off


def _do_rename(project: Project, root: Path, req: dict[str, Any]) -> ChangeSet | None:
    """Handle op='rename'."""
    rel = _rel_path(root, _require_str(req, "path"))
    new_name = _require_str(req, "to")
    docs = bool(req.get("docs", False))
    symbol = req.get("symbol")

    if not symbol:
        src_file = root / rel
        target_rel = (Path(rel).parent / f"{new_name}.py").as_posix()
        if not src_file.exists() and (root / target_rel).exists():
            return None
        if not src_file.exists():
            raise RefactorError(f"file not found: {rel}")
        resource = project.get_file(rel)
        return Rename(project, resource).get_changes(new_name, docs=docs)

    resource = project.get_file(rel)
    source = resource.read()
    offset = _find_symbol_offset(source, symbol)
    if offset is None:
        renamed_spec = _renamed_symbol_spec(symbol, new_name)
        if _find_symbol_offset(source, renamed_spec) is not None:
            return None
        raise RefactorError(f"symbol {symbol!r} not found in {rel}")
    leaf = symbol.split(":")[-1].split(".")[-1]
    if leaf == new_name:
        return None
    changes = Rename(project, resource, offset).get_changes(new_name, docs=docs)
    if symbol and "." not in symbol and ":" not in symbol:
        for change in changes.changes:
            if isinstance(change, ChangeContents):
                _rename_public_name(project, change, symbol, new_name)
    return changes


def _load_time_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Yield the nodes that Python runs when the file loads, so no function bodies."""
    yield node
    skip: set[str] = set()
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        skip = {"body"}
        if sys.version_info >= (3, 14):  # Python 3.14 reads annotations later
            skip.add("returns")
    elif isinstance(node, (ast.arg, ast.AnnAssign)) and sys.version_info >= (3, 14):
        skip = {"annotation"}
    for name, value in ast.iter_fields(node):
        if name not in skip:
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    yield from _load_time_nodes(child)


def _future_first(code: str) -> str:
    """Put `from __future__` imports above the other code, where Python needs them."""
    tree = ast.parse(code)
    body = tree.body[1:] if ast.get_docstring(tree) is not None else tree.body
    future = [n for n in body if isinstance(n, ast.ImportFrom) and n.module == "__future__"]
    if future == body[: len(future)]:
        return code
    lines = code.splitlines(keepends=True)
    spans = [(node.lineno - 1, node.end_lineno) for node in future]
    moved = [line for start, end in spans for line in lines[start:end]]
    for start, end in reversed(spans):
        del lines[start:end]
    at = body[0].lineno - 1
    return "".join([*lines[:at], *moved, *lines[at:]])


def _all_nodes(code: str) -> list[ast.AST]:
    """Return the nodes of each statement that sets `__all__`."""
    return [
        item
        for node in ast.parse(code).body
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign))
        and "__all__" in {getattr(t, "id", "") for t in getattr(node, "targets", None) or [node.target]}
        for item in ast.walk(node)
    ]


def _public_names(code: str) -> set[str]:
    """Return the names in `__all__`."""
    return {
        item.value
        for item in _all_nodes(code)
        if isinstance(item, ast.Constant) and isinstance(item.value, str)
    }


def _rename_public_name(project: Project, change: ChangeContents, old: str, new: str) -> None:
    """Rename a name in `__all__`, if the file has no other object with the old name."""
    code = change.new_contents
    if "__all__" not in code or old in get_string_module(project, code, change.resource):
        return
    spots = [n for n in _all_nodes(code) if isinstance(n, ast.Constant) and n.value == old]
    for node in sorted(spots, key=lambda n: (n.lineno, n.col_offset), reverse=True):
        start = _node_pos_to_offset(code, node.lineno, node.col_offset)
        end = _node_pos_to_offset(code, node.end_lineno, node.end_col_offset)
        code = code[:start] + code[start:end].replace(old, new) + code[end:]
    change.new_contents = code


def _drop_public_name(code: str, name: str) -> str:
    """Remove a name from `__all__`. If not, `from old import *` fails."""

    def span(node: Any) -> tuple[int, int]:
        return (
            _node_pos_to_offset(code, node.lineno, node.col_offset),
            _node_pos_to_offset(code, node.end_lineno, node.end_col_offset),
        )

    for box in _all_nodes(code):
        if not isinstance(box, (ast.List, ast.Tuple)):
            continue
        at = [i for i, e in enumerate(box.elts) if isinstance(e, ast.Constant) and e.value == name]
        if not at:
            continue
        i, (start, end), new = at[0], span(box), ""
        rest = box.elts[: at[0]] + box.elts[at[0] + 1 :]
        if isinstance(box, ast.Tuple) and len(rest) == 1:
            first, last = span(rest[0])
            new = f"({code[first:last]},)"  # `('b')` is not a tuple
        elif not rest:
            new = "()" if isinstance(box, ast.Tuple) else "[]"
        elif i < len(rest):
            start, end = span(box.elts[i])[0], span(box.elts[i + 1])[0]
        else:
            start, end = span(box.elts[i - 1])[1], span(box.elts[i])[1]
        return _drop_public_name(code[:start] + new + code[end:], name)
    return code


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text))


def _private_statements(code: str) -> dict[str, tuple[int, int]]:
    """Return the lines of each top-level `_name`, if its value is the same in another file."""
    lines = code.split("\n")
    body = ast.parse(code).body
    found: dict[str, tuple[int, int]] = {}
    for node, above, below in zip(body, [None, *body], [*body[1:], None], strict=False):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = node.name
            first = min([node.lineno, *(item.lineno for item in node.decorator_list)]) - 1
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            name = getattr(targets[0], "id", "") if len(targets) == 1 else ""
            first = node.lineno - 1
        else:
            continue
        last = node.end_lineno or node.lineno
        shared = (above and (above.end_lineno or 0) > first) or (below and below.lineno <= last)
        if not name.startswith("_") or not name.strip("_") or name.endswith("__") or shared:
            continue
        if _words("\n".join(lines[first:last])) & {"__name__", "__file__", "__path__", "__package__", "__spec__"}:
            continue
        # A comment above belongs to the name, but not a head for a group or for the file.
        top = first
        while top and lines[top - 1].startswith("#"):
            top -= 1
        if top and (last == len(lines) or not lines[last].strip()):
            first = top
        found[name] = (first, last)
    return found


def _cut_private(old: str, code: str, names: Iterable[str]) -> str:
    """Remove the statements of these names, and the blank lines that they leave."""
    lines, old_lines = code.split("\n"), old.split("\n")
    spans, old_spans = _private_statements(code), _private_statements(old)
    cuts = [spans[name] for name in names]
    for name in names:
        # rope can put an import between the comment and its statement.
        text = old_lines[slice(*old_spans[name])]
        size = len(text) - (spans[name][1] - spans[name][0])
        spots = [i for i in range(spans[name][0]) if size > 0 and lines[i : i + size] == text[:size]]
        cuts += [(i, i + size) for i in spots[-1:]]
    for first, last in sorted(cuts, reverse=True):
        above, below = first, last
        while above and not lines[above - 1].strip():
            above -= 1
        while below < len(lines) and not lines[below].strip():
            below += 1
        at_end = below == len(lines)
        blank = 1 if at_end else max(first - above, below - last)
        lines[above:below] = [""] * blank
    return "\n".join(lines)


def _hidden_defaults(code: str) -> set[str]:
    """Return each name that `def g(f=f)` needs: rope sees only the parameter."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            args = node.args
            values = [item for item in [*args.defaults, *args.kw_defaults] if item is not None]
            needed = {n.id for value in values for n in ast.walk(value) if isinstance(n, ast.Name)}
            params = {n.arg for n in ast.walk(args) if isinstance(n, ast.arg)}
            found |= needed & params
    return found


class _MoveGroup(MoveGlobal):
    """Move a global, and the private names that only it uses."""

    private: tuple[str, ...] = ()  # names that only the moved code uses: they go along

    def _find_private(self, dest: File, resources: Any) -> tuple[str, ...]:
        code = self.source.read()
        lines = code.split("\n")
        spans = _private_statements(code)
        spans.pop(self.old_name, None)
        start, end = self._get_moving_region()
        moved = range(code.count("\n", 0, start), code.count("\n", 0, end))
        texts = {name: "\n".join(lines[first:last]) for name, (first, last) in spans.items()}
        names: set[str] = set()
        used = _words(code[start:end]) & spans.keys()
        while used - names:
            names |= used
            used = {word for name in names for word in _words(texts[name])} & spans.keys()
        if not names:
            return ()
        module = modname(self.source).rsplit(".", 1)[-1]
        for file in resources:
            words = _words(file.read()) if file not in (self.source, dest) else set()
            if module in words or self.source.name == "__init__.py":
                names -= words
        names = {name for name in names if self._is_free(name, dest)}
        names -= {
            name
            for stmt in self.import_tools.module_imports(self.project.get_pymodule(dest)).imports
            for name, alias in getattr(stmt.import_info, "names_and_aliases", [])
            if alias
        }
        while names:
            gone = {i for name in names for i in range(*spans[name])} | {*moved}
            rest = _words("\n".join(line for i, line in enumerate(lines) if i not in gone))
            if not names & rest:
                break
            names -= rest
        return tuple(sorted(names, key=lambda name: spans[name]))

    def _is_free(self, name: str, dest: File) -> bool:
        """Tell if the new file has no other object with this name."""
        module = self.project.get_pymodule(dest)
        if name not in module:
            return True
        here = self.project.get_pymodule(self.source)[name].get_definition_location()
        there = module[name].get_definition_location()
        return here[0] is not None and there == here

    def _check_names(self, dest: File) -> None:
        """Stop if the moved code would lose a name, or use another object with this name."""
        moving, imports = self._get_moving_element_with_imports()
        known = {alias or name for i in imports for name, alias in getattr(i, "names_and_aliases", [])}
        for name in sorted(_hidden_defaults(moving) - known):
            if name in self.project.get_pymodule(self.source) and name not in self._module(moving, dest):
                raise RefactorError(
                    f"{self.source.path}: the move loses {name} in `{name}={name}`. "
                    f"Rename the parameter {name} first"
                )
        for info in imports:
            if isinstance(info, FromImport) and self._imports_file(info, self.source, dest.parent):
                for name, _ in info.names_and_aliases:
                    if not self._is_free(name, dest):
                        raise RefactorError(
                            f"{dest.path} has another {name}, and {self.old_name} uses the one in "
                            f"{self.source.path}. Rename one of them first"
                        )

    def _get_moving_element(self) -> str:
        code = self.source.read()
        lines = code.split("\n")
        spans = _private_statements(code)
        start = code.count("\n", 0, self._get_moving_region()[0])
        parts = [(start, super()._get_moving_element())]
        parts += [(spans[n][0], "\n".join(lines[slice(*spans[n])]) + "\n") for n in self.private]
        texts = [text for _, text in sorted(parts)]
        out = texts[0]
        for above, text in itertools.pairwise(texts):
            values = not any(isinstance(ast.parse(t).body[0], _DEFS) for t in (above, text))
            out += text if values else "\n\n" + text
        return out

    def _source_module_changes(self, dest: File) -> ChangeContents:
        change = super()._source_module_changes(dest)
        if self.private:
            code = _cut_private(self.source.read(), change.new_contents, self.private)
            module = self._module(code, self.source)
            change.new_contents = self.import_tools.organize_imports(module, sort=False)
        return change

    def _dest_module_changes(self, dest: File) -> ChangeContents:
        """The new file can have an import of a moved name. Use the name directly."""
        self._check_names(dest)
        change = super()._dest_module_changes(dest)
        code = change.new_contents
        for name in self.private:
            pyname = self.project.get_pymodule(self.source)[name]
            tools = type(self.tools)(self.project, self.source, pyname, name)
            code = tools.rename_in_module(name, self._module(code, dest)) or code
        moved = {(name, None) for name in (self.old_name, *self.private)}
        module_imports = self.import_tools.module_imports(self._module(code, dest))
        for stmt in module_imports.imports:
            info = stmt.import_info
            if isinstance(info, FromImport) and moved & {*info.names_and_aliases}:
                base = FromImport(info.module_name, info.level, [])
                if self._imports_file(base, self.source, dest.parent):
                    names = [pair for pair in info.names_and_aliases if pair not in moved]
                    stmt.import_info = FromImport(info.module_name, info.level, names)
        change.new_contents = self.import_tools.organize_imports(
            self._module(module_imports.get_changed_source(), dest),
            sort=False,
            selfs=False,
            import_filter=self._import_filter,
        )
        return change

    def _module(self, code: str, resource: File) -> Any:
        return get_string_module(self.project, code, resource)

    def _get_moving_element_with_imports(self) -> tuple[str, list[Any]]:
        moving, imports = super()._get_moving_element_with_imports()
        # rope also imports `__all__`, and then keeps each name in it. This asks rope for
        # the names that the code uses.
        module = self._module(self.tools.add_imports(self._module(moving, self.source), imports), self.source)
        return moving, self.import_tools.module_imports(module).get_used_imports(module)

    def _imports_file(self, info: Any, target: File, folder: Folder) -> bool:
        if isinstance(info, NormalImport):
            names, level = [name for name, _ in info.names_and_aliases], 0
        elif isinstance(info, FromImport):
            base, level = info.module_name, info.level
            names = [f"{base}.{n}" if base else n for n, _ in info.names_and_aliases]
            names.append(base)
        else:
            return False
        find = self.project.find_relative_module if level else self.project.find_module
        args = (folder, level) if level else (folder,)
        return any(name and find(name, *args) == target for name in names)


class _Move(_MoveGroup):
    """Move a global so that the old file and the new file can both still load."""

    def _calculate_changes(self, dest: File, resources: Any, task_handle: Any) -> ChangeSet:
        self.private = self._find_private(dest, resources)
        try:
            return self._all_changes(dest, resources, task_handle)
        except RefactorError:
            if not self.private:
                raise
            self.private = ()  # `_x = f()` needs `f` from the old file to load
            return self._all_changes(dest, resources, task_handle)

    def _all_changes(self, dest: File, resources: Any, task_handle: Any) -> ChangeSet:
        changes = super()._calculate_changes(dest, resources, task_handle)
        new = {change.resource: change for change in changes.changes}
        for file in resources:
            if file not in (self.source, dest) and self.old_name in (old := file.read()):
                code = new[file].new_contents if file in new else old
                fixed = self._fix_stale_import(file, old, code, dest)
                if file in new:
                    new[file].new_contents = fixed
                elif fixed != old:
                    changes.add_change(ChangeContents(file, fixed))
        if self.source in new:
            change = new[self.source]
            change.new_contents = _drop_public_name(change.new_contents, self.old_name)
        if self.source in new and dest in new:
            self._fix_cycle(new[self.source].new_contents, new[dest], dest)
            new[dest].new_contents = _future_first(new[dest].new_contents)
        return changes

    def _fix_stale_import(self, file: File, old: str, code: str, dest: File) -> str:
        """Fix `from .src import x` (rope sees only the full name), and keep a re-export."""

        def is_stale(stmt: Any) -> bool:
            info = stmt.import_info
            return (
                isinstance(info, FromImport)
                and any(name == self.old_name for name, _ in info.names_and_aliases)
                and self._imports_file(
                    FromImport(info.module_name, info.level, []), self.source, file.parent
                )
            )

        before = self.import_tools.module_imports(self._module(old, file)).imports
        if not (stale := [stmt for stmt in before if is_stale(stmt)]):
            return code
        module_imports = self.import_tools.module_imports(self._module(code, file))
        for stmt in filter(is_stale, module_imports.imports):
            info = stmt.import_info
            names = [pair for pair in info.names_and_aliases if pair[0] != self.old_name]
            stmt.import_info = FromImport(info.module_name, info.level, names)
        public = file.name == "__init__.py" or self.old_name in _public_names(old)
        pairs = [p for s in stale for p in s.import_info.names_and_aliases]
        # rope does not change the uses of an alias, so the alias must stay.
        moved = [(name, alias) for name, alias in pairs if name == self.old_name and (alias or public)]
        if moved:
            module_imports.add_import(FromImport(modname(dest), 0, moved))
        return module_imports.get_changed_source()

    def _fix_cycle(self, src_code: str, change: ChangeContents, dest: File) -> None:
        """Let two files that import each other still load."""
        code = change.new_contents

        def loads_source(stmt: Any) -> bool:
            return self._imports_file(stmt.import_info, self.source, dest.parent)

        src_imports = self.import_tools.module_imports(self._module(src_code, self.source)).imports
        dest_imports = self.import_tools.module_imports(self._module(code, dest)).imports
        if not any(map(loads_source, dest_imports)) or not any(
            self._imports_file(stmt.import_info, dest, self.source.parent) for stmt in src_imports
        ):
            return
        # Each file imports the other: `import src` can load, `from src import x` cannot.
        tools = self.import_tools
        code = tools.relatives_to_absolutes(self._module(code, dest), import_filter=loads_source)
        code = tools.froms_to_imports(self._module(code, dest), import_filter=loads_source)
        mod = modname(self.source)
        names = {
            alias or name
            for stmt in filter(loads_source, dest_imports)
            for name, alias in getattr(stmt.import_info, "names_and_aliases", [])
        }
        names = {name for name in names if name not in self._module(code, dest)}
        early = {
            node.attr if isinstance(node, ast.Attribute) else node.id
            for node in _load_time_nodes(ast.parse(code))
            if (isinstance(node, ast.Attribute) and ast.unparse(node.value) == mod)
            # rope does not see the use in `def g(size=1 << n)`.
            or (isinstance(node, ast.Name) and node.id in names)
        }
        if early:
            names = ", ".join(sorted(early))
            raise RefactorError(
                f"{self.source.path} and {dest.path} would import each other, and "
                f"{dest.path} needs {names} to load. Move {names} to {dest.path} first"
            )
        change.new_contents = code


def _do_move(project: Project, root: Path, req: dict[str, Any]) -> ChangeSet | None:
    """Handle op='move' (move a symbol to another Python file)."""
    src_rel = _rel_path(root, _require_str(req, "path"))
    dest_rel = _rel_path(root, _require_str(req, "to"))
    symbol = req.get("symbol")
    if not isinstance(symbol, str) or not symbol.strip():
        raise RefactorError("move requires 'symbol'; use op='move_file' to move a whole file")
    symbol = symbol.strip()

    if src_rel == dest_rel:
        raise RefactorError(f"source and target are the same file: {src_rel}")
    if not (root / src_rel).exists():
        raise RefactorError(f"source file not found: {src_rel}")
    if not (root / dest_rel).exists():
        raise RefactorError(f"target file not found: {dest_rel}")

    src_res: File = project.get_file(src_rel)
    dest_res: File = project.get_file(dest_rel)
    offset = _find_symbol_offset(src_res.read(), symbol)
    dest_offset = _find_symbol_offset(dest_res.read(), symbol)
    if offset is None:
        if dest_offset is not None:
            return None
        raise RefactorError(f"{symbol!r} is in neither {src_rel} nor {dest_rel}")
    if dest_offset is not None:
        raise RefactorError(f"{symbol!r} already exists in {dest_rel}")
    mover = create_move(project, src_res, offset)
    if type(mover) is MoveGlobal:
        mover = _Move(project, src_res, offset)
    return mover.get_changes(dest_res)


def _move_file_target(root: Path, src_rel: str, dest_rel: str) -> tuple[str, Path, bool]:
    """Return (final_dest_rel, dest_dir_full, is_dir_target) for op='move_file'."""
    dest_full = root / dest_rel
    is_dir_target = dest_full.is_dir() or Path(dest_rel).suffix != ".py"
    if is_dir_target:
        final_rel = (Path(dest_rel) / Path(src_rel).name).as_posix()
        return final_rel, dest_full, True
    return dest_rel, dest_full.parent, False


def _run_move_file(root: Path, req: dict[str, Any], check_mode: bool) -> dict[str, Any]:
    """Handle op='move_file' (move or rename a whole Python module)."""
    if req.get("symbol"):
        raise RefactorError(
            "move_file does not accept 'symbol'; use op='move' to move a symbol"
        )
    src_rel = _rel_path(root, _require_str(req, "path"))
    dest_rel = _rel_path(root, _require_str(req, "to"))
    docs = bool(req.get("docs", False))

    final_rel, dest_dir, is_dir_target = _move_file_target(root, src_rel, dest_rel)
    src_full = root / src_rel
    final_full = root / final_rel

    if src_rel == final_rel:
        return {"changed": False, "diff": ""}
    if not src_full.exists() and final_full.exists():
        return {"changed": False, "diff": ""}
    if not src_full.exists():
        raise RefactorError(f"source file not found: {src_rel}")
    if final_full.exists():
        raise RefactorError(f"target file already exists: {final_rel}")

    if not dest_dir.exists():
        if check_mode:
            return {"changed": True, "diff": f"move {src_rel} -> {final_rel}"}
        dest_dir.mkdir(parents=True, exist_ok=True)

    same_dir = Path(src_rel).parent == Path(final_rel).parent
    same_name = Path(src_rel).name == Path(final_rel).name

    project = Project(
        str(root), ropefolder=None, ignored_resources=_IGNORED_RESOURCES
    )
    try:
        src_res: File = project.get_file(src_rel)
        if same_dir:
            changes = Rename(project, src_res).get_changes(
                Path(final_rel).stem, docs=docs
            )
            if changes is None or not changes.changes:
                return {"changed": False, "diff": ""}
            diff = changes.get_description()
            if not check_mode:
                project.do(changes)
            return {"changed": True, "diff": diff}

        dest_folder_rel = dest_dir.relative_to(root).as_posix()
        dest_folder: Folder = project.get_folder(
            "" if dest_folder_rel == "." else dest_folder_rel
        )
        move_changes = create_move(project, src_res).get_changes(dest_folder)
        if move_changes is None or not move_changes.changes:
            return {"changed": False, "diff": ""}
        if is_dir_target or same_name:
            diff = move_changes.get_description()
            if not check_mode:
                project.do(move_changes)
            return {"changed": True, "diff": diff}

        if check_mode:
            return {
                "changed": True,
                "diff": f"{move_changes.get_description()}\nrename -> {final_rel}",
            }

        project.do(move_changes)
        moved_rel = (Path(dest_folder_rel) / Path(src_rel).name).as_posix()
        moved_res: File = project.get_file(moved_rel)
        rename_changes = Rename(project, moved_res).get_changes(
            Path(final_rel).stem, docs=docs
        )
        diffs = [move_changes.get_description()]
        if rename_changes is not None and rename_changes.changes:
            diffs.append(rename_changes.get_description())
            project.do(rename_changes)
        return {"changed": True, "diff": "\n".join(diffs)}
    finally:
        project.close()


def _do_inline(project: Project, root: Path, req: dict[str, Any]) -> ChangeSet | None:
    """Handle op='inline'."""
    rel = _rel_path(root, _require_str(req, "path"))
    symbol = _require_str(req, "symbol")
    resource = project.get_file(rel)
    offset = _find_symbol_offset(resource.read(), symbol)
    if offset is None:
        return None
    return create_inline(project, resource, offset).get_changes(remove=True)


def _do_signature(
    project: Project, root: Path, req: dict[str, Any]
) -> ChangeSet | None:
    """Handle op='signature'."""
    rel = _rel_path(root, _require_str(req, "path"))
    symbol = _require_str(req, "symbol")
    params = req.get("params")
    if not isinstance(params, dict) or not params:
        raise RefactorError("signature requires a non-empty 'params' dict")

    resource = project.get_file(rel)
    offset = _find_symbol_offset(resource.read(), symbol)
    if offset is None:
        raise RefactorError(f"symbol {symbol!r} not found in {rel}")

    changer = ChangeSignature(project, resource, offset)
    current = [name for name, _ in changer.get_args()]
    changers: list[Any] = []

    for item in params.get("add", []):
        name = item["name"]
        if name in current:
            continue
        idx = int(item.get("index", len(current)))
        default = item.get("default")
        value = item.get("value")
        changers.append(ArgumentAdder(idx, name, default=default, value=value))
        current.insert(idx, name)

    for name in params.get("remove", []):
        if name not in current:
            continue
        idx = current.index(name)
        changers.append(ArgumentRemover(idx))
        current.pop(idx)

    reorder = params.get("reorder")
    if reorder is not None:
        if set(reorder) != set(current) or len(reorder) != len(current):
            raise RefactorError(
                f"reorder {reorder!r} must contain the exact args {current!r}"
            )
        if list(reorder) != current:
            new_order = [current.index(name) for name in reorder]
            changers.append(ArgumentReorderer(new_order))

    if not changers:
        return None
    return changer.get_changes(changers)


def _do_extract(project: Project, root: Path, req: dict[str, Any]) -> ChangeSet | None:
    """Handle op='extract'."""
    rel = _rel_path(root, _require_str(req, "path"))
    lines_spec = _require_str(req, "lines")
    new_name = _require_str(req, "to")

    resource = project.get_file(rel)
    source = resource.read()
    if _find_symbol_offset(source, new_name) is not None:
        return None
    start_off, end_off = _parse_lines(lines_spec, source)
    return ExtractMethod(project, resource, start_off, end_off).get_changes(new_name)


def _do_imports(project: Project, root: Path, req: dict[str, Any]) -> ChangeSet | None:
    """Handle op='imports'."""
    rel = _rel_path(root, _require_str(req, "path"))
    mode = req.get("to") or "organize"
    resource = project.get_file(rel)
    old_code = resource.read()
    pymodule = project.get_pymodule(resource)
    tools = ImportTools(project)

    if mode == "organize":
        new_code = tools.organize_imports(pymodule)
    elif mode == "expand_stars":
        new_code = tools.expand_stars(pymodule)
    elif mode == "rel_to_abs":
        new_code = tools.relatives_to_absolutes(pymodule)
    else:
        raise RefactorError(
            f"unknown imports mode {mode!r}; use organize, expand_stars, or rel_to_abs"
        )

    if not new_code or new_code == old_code:
        return None
    changes = ChangeSet(f"imports ({mode}) in {rel}")
    changes.add_change(ChangeContents(resource, new_code))
    return changes


def _do_use_function(
    project: Project, root: Path, req: dict[str, Any]
) -> ChangeSet | None:
    """Handle op='use_function'."""
    rel = _rel_path(root, _require_str(req, "path"))
    symbol = _require_str(req, "symbol")
    resource = project.get_file(rel)
    offset = _find_symbol_offset(resource.read(), symbol)
    if offset is None:
        raise RefactorError(f"symbol {symbol!r} not found in {rel}")
    return UseFunction(project, resource, offset).get_changes()


def _do_local_to_field(
    project: Project, root: Path, req: dict[str, Any]
) -> ChangeSet | None:
    """Handle op='local_to_field'."""
    rel = _rel_path(root, _require_str(req, "path"))
    symbol = _require_str(req, "symbol")
    if "." not in symbol or ":" not in symbol:
        raise RefactorError(
            "local_to_field requires symbol in 'Class.method:var' form"
        )
    resource = project.get_file(rel)
    source = resource.read()
    offset = _find_symbol_offset(source, symbol)
    if offset is None:
        cls_name = symbol.split(".", 1)[0]
        var_name = symbol.split(":", 1)[1]
        if _find_symbol_offset(source, f"{cls_name}.{var_name}") is not None:
            return None
        raise RefactorError(f"symbol {symbol!r} not found in {rel}")
    return LocalToField(project, resource, offset).get_changes()


def _do_introduce_factory(
    project: Project, root: Path, req: dict[str, Any]
) -> ChangeSet | None:
    """Handle op='introduce_factory'."""
    rel = _rel_path(root, _require_str(req, "path"))
    symbol = _require_str(req, "symbol")
    factory_name = _require_str(req, "to")
    resource = project.get_file(rel)
    source = resource.read()
    if _find_symbol_offset(source, f"{symbol}.{factory_name}") is not None:
        return None
    offset = _find_symbol_offset(source, symbol)
    if offset is None:
        raise RefactorError(f"class {symbol!r} not found in {rel}")
    return IntroduceFactory(project, resource, offset).get_changes(factory_name)


_IGNORED_RESOURCES = [
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "build",
    "dist",
    "*.egg-info",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
]


def _preflight_and_prepare(
    op: str, root: Path, req: dict[str, Any], check_mode: bool
) -> dict[str, Any] | None:
    """Handle idempotency fast-paths and missing destination setup before opening rope."""
    if op == "rename" and req.get("symbol"):
        rel = _rel_path(root, _require_str(req, "path"))
        symbol = str(req["symbol"])
        new_name = _require_str(req, "to")
        src_path = root / rel
        if src_path.is_file():
            source = src_path.read_text(encoding="utf-8")
            leaf = symbol.split(":")[-1].split(".")[-1]
            if leaf == new_name:
                return {"changed": False, "diff": ""}
            if (
                _find_symbol_offset(source, symbol) is None
                and _find_symbol_offset(source, _renamed_symbol_spec(symbol, new_name))
                is not None
            ):
                return {"changed": False, "diff": ""}
    elif op == "move":
        src_rel = _rel_path(root, _require_str(req, "path"))
        dest_rel = _rel_path(root, _require_str(req, "to"))
        src_full = root / src_rel
        dest_full = root / dest_rel
        symbol = req.get("symbol")
        if not isinstance(symbol, str) or not symbol.strip():
            raise RefactorError(
                "move requires 'symbol'; use op='move_file' to move a whole file"
            )
        symbol = symbol.strip()
        if src_rel == dest_rel:
            raise RefactorError(f"source and target are the same file: {src_rel}")
        if not src_full.is_file():
            raise RefactorError(f"source file not found: {src_rel}")
        src_text = src_full.read_text(encoding="utf-8")
        src_off = _find_symbol_offset(src_text, symbol)
        dest_text = dest_full.read_text(encoding="utf-8") if dest_full.is_file() else ""
        dest_off = _find_symbol_offset(dest_text, symbol) if dest_text else None
        if src_off is None:
            if dest_off is not None:
                return {"changed": False, "diff": ""}
            raise RefactorError(f"{symbol!r} is in neither {src_rel} nor {dest_rel}")
        if dest_off is not None:
            raise RefactorError(f"{symbol!r} already exists in {dest_rel}")
        if not dest_full.exists():
            if check_mode:
                return {"changed": True, "diff": f"move {symbol} -> {dest_rel}"}
            dest_full.parent.mkdir(parents=True, exist_ok=True)
            dest_full.write_text("", encoding="utf-8")
    elif op == "extract":
        rel = _rel_path(root, _require_str(req, "path"))
        new_name = _require_str(req, "to")
        src_path = root / rel
        if src_path.is_file() and _find_symbol_offset(
            src_path.read_text(encoding="utf-8"), new_name
        ) is not None:
            return {"changed": False, "diff": ""}
    elif op == "inline":
        rel = _rel_path(root, _require_str(req, "path"))
        symbol = _require_str(req, "symbol")
        src_path = root / rel
        if src_path.is_file() and _find_symbol_offset(
            src_path.read_text(encoding="utf-8"), symbol
        ) is None:
            return {"changed": False, "diff": ""}
    elif op == "local_to_field":
        rel = _rel_path(root, _require_str(req, "path"))
        symbol = _require_str(req, "symbol")
        src_path = root / rel
        if "." in symbol and ":" in symbol and src_path.is_file():
            source = src_path.read_text(encoding="utf-8")
            if _find_symbol_offset(source, symbol) is None:
                cls_name = symbol.split(".", 1)[0]
                var_name = symbol.split(":", 1)[1]
                if _find_symbol_offset(source, f"{cls_name}.{var_name}") is not None:
                    return {"changed": False, "diff": ""}
    elif op == "introduce_factory":
        rel = _rel_path(root, _require_str(req, "path"))
        symbol = _require_str(req, "symbol")
        factory_name = _require_str(req, "to")
        src_path = root / rel
        if src_path.is_file() and _find_symbol_offset(
            src_path.read_text(encoding="utf-8"), f"{symbol}.{factory_name}"
        ) is not None:
            return {"changed": False, "diff": ""}
    return None


def run(req: dict[str, Any]) -> dict[str, Any]:
    """Execute one refactoring request and return {'changed': bool, 'diff': str}."""
    op = _require_str(req, "op")
    root = Path(req.get("root") or Path.cwd()).resolve()
    check_mode = bool(req.get("check", False))

    if op == "move_file":
        return _run_move_file(root, req, check_mode)

    handlers = {
        "rename": _do_rename,
        "move": _do_move,
        "inline": _do_inline,
        "signature": _do_signature,
        "extract": _do_extract,
        "imports": _do_imports,
        "use_function": _do_use_function,
        "local_to_field": _do_local_to_field,
        "introduce_factory": _do_introduce_factory,
    }
    handler = handlers.get(op)
    if handler is None:
        raise RefactorError(f"unknown op: {op!r}")

    new_file = root / _rel_path(root, str(req["to"])) if op == "move" and req.get("to") else None
    if new_file is not None and new_file.exists():
        new_file = None
    early = _preflight_and_prepare(op, root, req, check_mode)
    if early is not None:
        return early

    project = Project(
        str(root), ropefolder=None, ignored_resources=_IGNORED_RESOURCES
    )
    try:
        changes = handler(project, root, req)
        if changes is None or not changes.changes:
            return {"changed": False, "diff": ""}
        diff = changes.get_description()
        if not check_mode:
            project.do(changes)
        return {"changed": True, "diff": diff}
    except Exception:
        if new_file is not None and new_file.exists() and not new_file.read_bytes():
            new_file.unlink()
        raise
    finally:
        project.close()


def main() -> int:
    try:
        req = json.loads(sys.stdin.read())
        result = run(req)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"rope_refactor: {exc}\n")
        return 1
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
