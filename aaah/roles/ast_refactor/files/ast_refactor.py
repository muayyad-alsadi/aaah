#!/usr/bin/env python3
"""Unified AST refactoring dispatcher for Python, Go, and TypeScript/JavaScript."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent

_LANG_ALIASES: dict[str, str] = {
    "py": "python",
    "python": "python",
    "go": "golang",
    "golang": "golang",
    "ts": "typescript",
    "js": "typescript",
    "node": "typescript",
    "typescript": "typescript",
    "javascript": "typescript",
}

_TS_EXTS = frozenset({".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"})

VALID_OPS: dict[str, tuple[str, ...]] = {
    "python": (
        "rename",
        "move",
        "move_file",
        "inline",
        "signature",
        "extract",
        "imports",
        "use_function",
        "local_to_field",
        "introduce_factory",
    ),
    "golang": (
        "rename",
        "move",
        "extract",
        "imports",
        "modernize",
    ),
    "typescript": (
        "rename",
        "move",
        "move_file",
        "extract",
        "imports",
    ),
}

_BACKEND_FILES: dict[str, str] = {
    "python": "rope_refactor.py",
    "golang": "go_refactor.py",
    "typescript": "ts_refactor.py",
}

_MOD_CACHE: dict[str, ModuleType] = {}


class RefactorError(Exception):
    """Raised when an AST refactoring request is invalid or fails."""


def _load_backend(lang: str) -> ModuleType:
    mod = _MOD_CACHE.get(lang)
    if mod is not None:
        return mod
    filename = _BACKEND_FILES[lang]
    path = HERE / filename
    if not path.is_file():
        raise RefactorError(f"backend helper not found for {lang}: {path}")
    mod_name = f"_aaah_ast_refactor_{lang}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RefactorError(f"cannot load backend helper {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    _MOD_CACHE[lang] = mod
    return mod


def _infer_from_dir(directory: Path, root: Path) -> str | None:
    if directory.is_dir():
        if (directory / "go.mod").is_file() or any(directory.glob("*.go")):
            return "golang"
        if any(directory.glob("*.py")):
            return "python"
        if any(
            p.suffix.lower() in _TS_EXTS
            for p in directory.iterdir()
            if p.is_file()
        ):
            return "typescript"
    if (root / "go.mod").is_file():
        return "golang"
    if (root / "tsconfig.json").is_file() or (root / "package.json").is_file():
        return "typescript"
    if (root / "pyproject.toml").is_file() or (root / "setup.py").is_file():
        return "python"
    return None


def detect_lang(req: dict[str, Any]) -> str:
    """Resolve the target language from explicit 'lang', 'op', or 'path'."""
    raw_lang = req.get("lang")
    if raw_lang is not None and str(raw_lang).strip():
        key = str(raw_lang).strip().lower()
        resolved = _LANG_ALIASES.get(key)
        if resolved is None:
            raise RefactorError(
                f"unsupported lang {raw_lang!r}; use python, golang, or typescript"
            )
        return resolved

    op = str(req.get("op") or "").strip()
    if op == "modernize":
        return "golang"

    raw_path = str(req.get("path") or "").strip()
    if raw_path:
        if raw_path.endswith("/...") or raw_path == "...":
            return "golang"
        suffix = Path(raw_path).suffix.lower()
        if suffix == ".py":
            return "python"
        if suffix == ".go":
            return "golang"
        if suffix in _TS_EXTS:
            return "typescript"

    root = Path(req.get("root") or Path.cwd()).resolve()
    target = Path(raw_path) if raw_path else root
    if not target.is_absolute():
        target = (root / target).resolve()
    inferred = _infer_from_dir(target, root)
    if inferred is not None:
        return inferred

    raise RefactorError(
        f"cannot infer language from path {raw_path!r}; pass 'lang' (python, golang, or typescript)"
    )


def run(req: dict[str, Any]) -> dict[str, Any]:
    """Dispatch one AST refactoring request to the appropriate language backend."""
    op = str(req.get("op") or "").strip()
    if not op:
        raise RefactorError("ast_refactor requires 'op'")
    lang = detect_lang(req)
    valid = VALID_OPS[lang]
    if op not in valid:
        raise RefactorError(
            f"unsupported op {op!r} for {lang}; valid ops: {', '.join(valid)}"
        )
    backend = _load_backend(lang)
    return backend.run(req)


def main() -> int:
    try:
        req = json.loads(sys.stdin.read())
        result = run(req)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"ast_refactor: {exc}\n")
        return 1
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
