"""Fast unit tests for Python AST refactor and restructure helpers."""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

ROLES_DIR = Path(__file__).resolve().parents[2]


def _load_module(name: str, rel_path: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROLES_DIR / rel_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {rel_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ast_refactor = _load_module("ast_refactor", "ast_refactor/files/ast_refactor.py")
rope_refactor = _load_module("rope_refactor", "ast_refactor/files/rope_refactor.py")
ast_restructure = _load_module(
    "ast_restructure", "ast_restructure/files/ast_restructure.py"
)


class RopeRefactorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(suffix="_ast_refactor_py")
        self.root = Path(self._tmp.name)
        (self.root / "__init__.py").write_text("", encoding="utf-8")
        (self.root / "src.py").write_text(
            "def old_helper(a, b):\n"
            "    return a + b\n\n\n"
            "def compute(val):\n"
            "    res = val * 2\n"
            "    return res + 1\n\n\n"
            "def other(val):\n"
            "    return val\n\n\n"
            "def double_it(x):\n"
            "    return x * 2\n\n\n"
            "def use_double(n):\n"
            "    return double_it(n)\n",
            encoding="utf-8",
        )
        (self.root / "dst.py").write_text('"""Destination."""\n', encoding="utf-8")
        (self.root / "caller.py").write_text(
            "from src import old_helper\n\n\ndef run():\n    return old_helper(1, 2)\n",
            encoding="utf-8",
        )
        (self.root / "star.py").write_text(
            "from src import *\n\n\ndef call_other(v):\n    return other(v)\n",
            encoding="utf-8",
        )
        (self.root / "oop.py").write_text(
            "def square_plus_one(x):\n"
            "    return x * x + 1\n\n\n"
            "def calc(n):\n"
            "    return n * n + 1\n\n\n"
            "class Box:\n"
            "    def __init__(self, v):\n"
            "        self.v = v\n\n"
            "    def process(self):\n"
            "        total = self.v + 10\n"
            "        return total\n\n\n"
            "def make_box():\n"
            "    return Box(5)\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, **kwargs: object) -> dict[str, object]:
        return ast_refactor.run({"root": str(self.root), **kwargs})

    def test_rename_local_and_check_mode(self) -> None:
        chk = self._run(
            op="rename", path="src.py", symbol="compute:val", to="amount", check=True
        )
        self.assertTrue(chk["changed"])
        self.assertIn("def compute(val):", (self.root / "src.py").read_text())

        res1 = self._run(op="rename", path="src.py", symbol="compute:val", to="amount")
        self.assertTrue(res1["changed"])
        src = (self.root / "src.py").read_text()
        self.assertIn("def compute(amount):", src)
        self.assertIn("def other(val):", src)

        res2 = self._run(op="rename", path="src.py", symbol="compute:val", to="amount")
        self.assertFalse(res2["changed"])

    def test_rename_move_and_signature(self) -> None:
        self.assertTrue(
            self._run(op="rename", path="src.py", symbol="old_helper", to="add_nums")[
                "changed"
            ]
        )
        self.assertIn("add_nums(1, 2)", (self.root / "caller.py").read_text())

        self.assertTrue(
            self._run(op="move", path="src.py", symbol="add_nums", to="dst.py")[
                "changed"
            ]
        )
        self.assertIn("def add_nums(a, b):", (self.root / "dst.py").read_text())
        self.assertIn("dst.add_nums", (self.root / "caller.py").read_text())
        self.assertFalse(
            self._run(op="move", path="src.py", symbol="add_nums", to="dst.py")[
                "changed"
            ]
        )

        params = {"add": [{"name": "bias", "default": "0"}]}
        self.assertTrue(
            self._run(op="signature", path="dst.py", symbol="add_nums", params=params)[
                "changed"
            ]
        )
        self.assertIn("def add_nums(a, b, bias=0):", (self.root / "dst.py").read_text())
        self.assertFalse(
            self._run(op="signature", path="dst.py", symbol="add_nums", params=params)[
                "changed"
            ]
        )

    def test_move_file_rename_and_relocate(self) -> None:
        # Rename in same directory
        chk = self._run(op="move_file", path="dst.py", to="target.py", check=True)
        self.assertTrue(chk["changed"])
        self.assertTrue((self.root / "dst.py").exists())
        self.assertFalse((self.root / "target.py").exists())

        res = self._run(op="move_file", path="dst.py", to="target.py")
        self.assertTrue(res["changed"])
        self.assertFalse((self.root / "dst.py").exists())
        self.assertTrue((self.root / "target.py").exists())
        self.assertFalse(
            self._run(op="move_file", path="dst.py", to="target.py")["changed"]
        )

        # Move to a new package directory and update imports
        (self.root / "sub").mkdir()
        (self.root / "sub" / "__init__.py").write_text("", encoding="utf-8")
        chk2 = self._run(
            op="move_file", path="src.py", to="sub/helpers.py", check=True
        )
        self.assertTrue(chk2["changed"])
        self.assertTrue((self.root / "src.py").exists())

        res2 = self._run(op="move_file", path="src.py", to="sub/helpers.py")
        self.assertTrue(res2["changed"])
        self.assertFalse((self.root / "src.py").exists())
        self.assertTrue((self.root / "sub" / "helpers.py").exists())
        self.assertIn("sub.helpers", (self.root / "caller.py").read_text())
        self.assertFalse(
            self._run(op="move_file", path="src.py", to="sub/helpers.py")["changed"]
        )

    def test_move_and_move_file_contract_errors(self) -> None:
        with self.assertRaisesRegex(Exception, "symbol"):
            self._run(op="move", path="src.py", to="dst.py")

        with self.assertRaisesRegex(Exception, "symbol"):
            self._run(op="move_file", path="src.py", symbol="other", to="dst.py")

    def test_extract_inline_and_imports(self) -> None:
        self.assertTrue(
            self._run(op="extract", path="src.py", lines="6-7", to="doubled_plus_one")[
                "changed"
            ]
        )
        self.assertIn("def doubled_plus_one(", (self.root / "src.py").read_text())
        self.assertFalse(
            self._run(op="extract", path="src.py", lines="6-7", to="doubled_plus_one")[
                "changed"
            ]
        )

        self.assertTrue(
            self._run(op="inline", path="src.py", symbol="double_it")["changed"]
        )
        src = (self.root / "src.py").read_text()
        self.assertNotIn("def double_it(", src)
        self.assertIn("n * 2", src)

        self.assertTrue(
            self._run(op="imports", path="star.py", to="expand_stars")["changed"]
        )
        star = (self.root / "star.py").read_text()
        self.assertNotIn("import *", star)
        self.assertIn("from src import other", star)

    def test_use_function_local_to_field_and_factory(self) -> None:
        self.assertTrue(
            self._run(op="use_function", path="oop.py", symbol="square_plus_one")[
                "changed"
            ]
        )
        self.assertIn("return square_plus_one(n)", (self.root / "oop.py").read_text())
        self.assertFalse(
            self._run(op="use_function", path="oop.py", symbol="square_plus_one")[
                "changed"
            ]
        )

        self.assertTrue(
            self._run(op="local_to_field", path="oop.py", symbol="Box.process:total")[
                "changed"
            ]
        )
        self.assertIn("self.total = self.v + 10", (self.root / "oop.py").read_text())
        self.assertFalse(
            self._run(op="local_to_field", path="oop.py", symbol="Box.process:total")[
                "changed"
            ]
        )

        self.assertTrue(
            self._run(
                op="introduce_factory", path="oop.py", symbol="Box", to="create"
            )["changed"]
        )
        oop = (self.root / "oop.py").read_text()
        self.assertIn("def create(", oop)
        self.assertIn("Box.create(5)", oop)
        self.assertFalse(
            self._run(
                op="introduce_factory", path="oop.py", symbol="Box", to="create"
            )["changed"]
        )

    def test_errors(self) -> None:
        with self.assertRaisesRegex(Exception, "not found"):
            self._run(op="rename", path="src.py", symbol="nope", to="still_nope")
        (self.root / "bad.py").write_text("def broken(\n", encoding="utf-8")
        with self.assertRaisesRegex(Exception, "syntax error"):
            self._run(op="rename", path="bad.py", symbol="broken", to="fixed")
        with self.assertRaises(ast_refactor.RefactorError):
            self._run(op="modernize", lang="python", path="src.py")

    def test_move_autocreates_missing_target_and_check_is_clean(self) -> None:
        (self.root / "newpkg").mkdir(exist_ok=True)
        (self.root / "newpkg" / "__init__.py").write_text("", encoding="utf-8")
        chk = self._run(
            op="move", path="src.py", symbol="other", to="newpkg/moved.py", check=True
        )
        self.assertTrue(chk["changed"])
        self.assertFalse((self.root / "newpkg" / "moved.py").exists())

        applied = self._run(
            op="move", path="src.py", symbol="other", to="newpkg/moved.py"
        )
        self.assertTrue(applied["changed"])
        self.assertIn("def other(val):", (self.root / "newpkg" / "moved.py").read_text())
        self.assertFalse(
            self._run(
                op="move", path="src.py", symbol="other", to="newpkg/moved.py"
            )["changed"]
        )

    def test_path_may_be_relative_to_cwd_when_root_is_a_subdir(self) -> None:
        pkg = self.root / "pkg"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "mod.py").write_text(
            "def helper(v):\n    return v\n", encoding="utf-8"
        )
        prev = Path.cwd()
        os.chdir(self.root)
        try:
            res = ast_refactor.run(
                {
                    "root": str(pkg),
                    "op": "rename",
                    "path": "pkg/mod.py",
                    "symbol": "helper",
                    "to": "assist",
                }
            )
        finally:
            os.chdir(prev)
        self.assertTrue(res["changed"])
        self.assertIn("def assist(v):", (pkg / "mod.py").read_text())


class RopeRestructureTests(unittest.TestCase):
    def test_restructure_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory(suffix="_ast_restructure_py") as tmp:
            root = Path(tmp)
            (root / "app.py").write_text(
                "def legacy_add(a, b):\n    return a + b\n\n\n"
                "def run():\n    return legacy_add(2, 3)\n",
                encoding="utf-8",
            )
            req = {
                "root": str(root),
                "pattern": "legacy_add(${a}, ${b})",
                "goal": "(${a} + ${b})",
            }
            self.assertTrue(ast_restructure.run({**req, "check": True})["changed"])
            self.assertIn("legacy_add(2, 3)", (root / "app.py").read_text())

            self.assertTrue(ast_restructure.run(req)["changed"])
            self.assertIn("return (2 + 3)", (root / "app.py").read_text())
            self.assertFalse(ast_restructure.run(req)["changed"])

    def test_ts_restructure_errors_clearly(self) -> None:
        with self.assertRaises(ast_restructure.RestructureError) as ctx:
            ast_restructure.run({"lang": "ts", "pattern": "a", "goal": "b"})
        self.assertIn("not yet supported", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
