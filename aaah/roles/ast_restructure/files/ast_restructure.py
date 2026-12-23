#!/usr/bin/env python3
"""Unified AST restructure dispatcher for Python and Go."""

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

_BACKEND_FILES: dict[str, str] = {
    "python": "rope_restructure.py",
    "golang": "go_restructure.py",
}

_MOD_CACHE: dict[str, ModuleType] = {}


class RestructureError(Exception):
    """Raised when an AST restructure request is invalid or unsupported."""


def _load_backend(lang: str) -> ModuleType:
    mod = _MOD_CACHE.get(lang)
    if mod is not None:
        return mod
    path = HERE / _BACKEND_FILES[lang]
    if not path.is_file():
        raise RestructureError(f"backend helper not found for {lang}: {path}")
    mod_name = f"_aaah_ast_restructure_{lang}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RestructureError(f"cannot load backend helper {path}")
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


def _normalize_paths(req: dict[str, Any]) -> None:
    paths = req.get("paths")
    if isinstance(paths, str) and paths.strip():
        req["paths"] = [paths.strip()]


def detect_lang(req: dict[str, Any]) -> str:
    """Resolve target language from 'lang', 'script', 'paths[0]', or directory contents."""
    _normalize_paths(req)
    raw_lang = req.get("lang")
    if raw_lang is not None and str(raw_lang).strip():
        key = str(raw_lang).strip().lower()
        resolved = _LANG_ALIASES.get(key)
        if resolved is None:
            raise RestructureError(
                f"unsupported lang {raw_lang!r}; use python, golang, or typescript"
            )
        return resolved

    if req.get("script"):
        return "golang"

    root = Path(req.get("root") or Path.cwd()).resolve()
    paths = req.get("paths")
    if isinstance(paths, list) and paths:
        first = str(paths[0]).strip()
        if first:
            if first.endswith("/...") or first == "...":
                return "golang"
            suffix = Path(first).suffix.lower()
            if suffix == ".py":
                return "python"
            if suffix == ".go":
                return "golang"
            if suffix in _TS_EXTS:
                return "typescript"
            target = Path(first)
            if not target.is_absolute():
                target = (root / target).resolve()
            inferred = _infer_from_dir(target, root)
            if inferred is not None:
                return inferred

    inferred = _infer_from_dir(root, root)
    if inferred is not None:
        return inferred

    raise RestructureError(
        "cannot infer language for ast_restructure; pass 'lang' (python or golang) or explicit 'paths'"
    )


def run(req: dict[str, Any]) -> dict[str, Any]:
    """Dispatch one AST restructure request to the appropriate language backend."""
    lang = detect_lang(req)
    if lang == "typescript":
        raise RestructureError(
            "ast_restructure is not yet supported for JS/TS. Use aider_edit or ast_refactor instead"
        )
    backend = _load_backend(lang)
    return backend.run(req)


def main() -> int:
    try:
        req = json.loads(sys.stdin.read())
        result = run(req)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"ast_restructure: {exc}\n")
        return 1
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
