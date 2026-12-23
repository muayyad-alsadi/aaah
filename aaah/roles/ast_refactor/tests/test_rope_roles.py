"""Fast unit tests for Python AST refactor and restructure helpers."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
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

    def _move(self, files: dict[str, str], symbol: str, src: str, dest: str) -> dict[str, str]:
        """Move a symbol. Each file must load when Python imports it first."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, text in files.items():
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).write_text(text, encoding="utf-8")
            req = {"root": tmp, "op": "move", "path": src, "symbol": symbol, "to": dest}
            self.assertTrue(ast_refactor.run(req)["changed"])
            out = {str(p.relative_to(root)): p.read_text() for p in root.rglob("*.py")}
            for name in out:
                module = name.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
                proc = subprocess.run(
                    [sys.executable, "-c", f"import {module}"],
                    cwd=tmp, capture_output=True, text=True, check=False,
                )
                self.assertEqual(proc.returncode, 0, f"import {name}: {proc.stderr}\n{out}")
            return out

    def test_move_does_not_import_the_old_file(self) -> None:
        # The old file has `__all__`, and it uses the moved code.
        src = (
            "import re\nfrom os.path import join\n\n__all__ = ['a', 'b', 'join']\n\n\n"
            "def a(x):\n    return re.escape(x)\n\n\ndef b(x):\n    return a(x)\n"
        )
        out = self._move({"old.py": src}, "a", "old.py", "new.py")
        self.assertEqual(out["new.py"], "import re\n\n\ndef a(x):\n    return re.escape(x)\n")

    def test_move_takes_the_name_out_of_all(self) -> None:
        code = "\n\n\ndef a(x):\n    return x\n\n\ndef b(x):\n    return x\n\n\nc = 1\n"
        star = "from old import *\n\n\ndef go():\n    return a(1), b(1)\n"
        for before, after in (
            ("__all__ = ['a', 'b']", "__all__ = ['b']"),
            ("__all__ = ['b', 'a']", "__all__ = ['b']"),
            ("__all__ = ('b', 'a')", "__all__ = ('b',)"),
            ("__all__ = 'a', 'b'", "__all__ = ('b',)"),
            ("__all__ = ('a', 'b', 'c')", "__all__ = ('b', 'c')"),
            ("__all__ = ['b']\n__all__ += ['a']", "__all__ = ['b']\n__all__ += []"),
            ('__all__ = [\n    "a",  # é\n    "b",\n]', '__all__ = [\n    "b",\n]'),
            ('__all__ = [\n    "b",\n    "a",\n]', '__all__ = [\n    "b",\n]'),
        ):
            with self.subTest(before):
                out = self._move({"old.py": before + code, "star.py": star}, "a", "old.py", "new.py")
                self.assertTrue(out["old.py"].startswith(after + "\n"), out["old.py"])
                self.assertIn("return new.a(1), b(1)", out["star.py"])
                self.assertIn("from old import *\n", out["star.py"])

    def _move_in_pkg(self, old: str, **files: str) -> dict[str, str]:
        """Move `a` from pkg/old.py to pkg/new.py."""
        pkg = {"__init__": "", "old": old, **files}
        return self._move({f"pkg/{n}.py": t for n, t in pkg.items()}, "a", "pkg/old.py", "pkg/new.py")

    def test_move_keeps_an_import_alias(self) -> None:
        for line in ("from .old import b, a as pa", "from pkg.old import b, a as pa"):
            with self.subTest(line):
                old = "def a(x):\n    return x\n\n\ndef b(x):\n    return x\n"
                out = self._move_in_pkg(old, user=f"{line}\n\nX = pa(1), b(2)\n")
                self.assertIn("from pkg.new import a as pa\n", out["pkg/user.py"])
                self.assertIn("X = pa(1), b(2)\n", out["pkg/user.py"])

    def test_move_takes_the_private_names_that_only_it_uses(self) -> None:
        src = (
            "import re\nimport os\n\nRATE = 2\n\n"
            '# about _AMOUNT\n_AMOUNT = re.compile("x")\n\n\n'
            "class _Base:\n    size = RATE\n\n\n"
            "def b():\n    return os.sep\n\n\n"
            "class A(_Base):\n    def go(self):\n        return _AMOUNT, _show(self)\n\n\n"
            "def _show(x):\n    return A, x\n"
        )
        out = self._move({"old.py": src}, "A", "old.py", "new.py")
        self.assertEqual(out["old.py"], "import os\n\nRATE = 2\n\n\ndef b():\n    return os.sep\n")
        self.assertEqual(
            out["new.py"],
            "import re\nfrom old import RATE\n\n\n"
            '# about _AMOUNT\n_AMOUNT = re.compile("x")\n\n\n'
            "class _Base:\n    size = RATE\n\n\n"
            "class A(_Base):\n    def go(self):\n        return _AMOUNT, _show(self)\n\n\n"
            "def _show(x):\n    return A, x\n",
        )

    def test_move_leaves_a_private_name_that_other_code_needs(self) -> None:
        cases = {
            "the old file": ("_x = 1", "\n\ndef b():\n    return _x\n", {}),
            "__all__": ("_x = 1\n__all__ = ['_x']", "", {}),
            "a test": ("_x = 1", "", {"test_old.py": "import old\n\nassert old._x\n"}),
            "its value is for this file": ("_x = __name__", "", {}),
            "a default that rope loses": ("y = 1\n\n\ndef _x(y=y):\n    return y", "", {}),
        }
        for name, (top, rest, files) in cases.items():
            with self.subTest(name):
                src = f"{top}\n\n\ndef a():\n    return _x\n{rest}"
                out = self._move({"old.py": src, **files}, "a", "old.py", "new.py")
                self.assertEqual(out["new.py"], "from old import _x\n\n\ndef a():\n    return _x\n")

    def test_the_last_user_takes_the_private_name(self) -> None:
        for use in ("from pkg.old import _x\n\n\ndef c():\n    return _x\n",
                    "from .old import _x, b\n\n\ndef c():\n    return _x, b\n",
                    "import pkg.old\n\n\ndef c():\n    return pkg.old._x\n"):
            with self.subTest(use):
                old = "_x = 1\n\n\ndef a():\n    return _x\n\n\ndef b():\n    return 2\n"
                out = self._move_in_pkg(old, new=use)
                self.assertEqual(out["pkg/old.py"], "def b():\n    return 2\n")
                self.assertIn("_x = 1\n\n\ndef a():\n    return _x\n", out["pkg/new.py"])
                self.assertNotIn("old._x", out["pkg/new.py"])
                self.assertNotIn("import _x", out["pkg/new.py"])

    def test_move_stops_when_a_name_would_change_its_meaning(self) -> None:
        cases = (
            ("_x = 1\n\n\ndef a():\n    return _x\n", "_x = 5\n",
             "new.py has another _x, and a uses the one in old.py. Rename one of them first"),
            ("def f():\n    return 1\n\n\ndef a(f=f):\n    return f()\n", "",
             "old.py: the move loses f in `f=f`. Rename the parameter f first"),
            ("n = 3\n\n\nclass a:\n    def go(self, x, size=1<<n):\n        return size\n\n\ndef b():\n    return a()\n",
             "", "old.py and new.py would import each other, and new.py needs n to load. Move n to new.py first"),
        )
        for src, new, message in cases:
            with self.subTest(message), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "old.py").write_text(src, encoding="utf-8")
                (Path(tmp) / "new.py").write_text(new, encoding="utf-8")
                with self.assertRaises(Exception) as ctx:
                    ast_refactor.run({"root": tmp, "op": "move", "path": "old.py", "symbol": "a", "to": "new.py"})
                self.assertEqual(str(ctx.exception).splitlines()[0], message)
                self.assertEqual((Path(tmp) / "old.py").read_text(), src)

    def test_rename_changes_all(self) -> None:
        files = {
            "old.py": '__all__ = ["a", "b"]\n\n\ndef a():\n    return "a"\n\n\ndef b():\n    return 1\n',
            "again.py": "from old import a\n\n__all__ = ('a',)\n",
            # This file has another `a`.
            "other.py": "import old\n\n__all__ = ['a']\n\n\ndef a():\n    return old.a()\n",
        }
        for name, text in files.items():
            (self.root / name).write_text(text, encoding="utf-8")
        self.assertTrue(self._run(op="rename", path="old.py", symbol="a", to="new_a")["changed"])
        out = {name: (self.root / name).read_text() for name in files}
        self.assertEqual(out["old.py"], files["old.py"].replace('["a"', '["new_a"').replace("def a", "def new_a"))
        self.assertEqual(out["again.py"], "from old import new_a\n\n__all__ = ('new_a',)\n")
        self.assertEqual(out["other.py"], files["other.py"].replace("old.a()", "old.new_a()"))

    def test_move_when_the_two_files_need_each_other(self) -> None:
        src = "def h(x):\n    return x\n\n\ndef a(x):\n    return h(x)\n\n\ndef b(x):\n    return a(x)\n"
        out = self._move({"old.py": src}, "a", "old.py", "new.py")
        self.assertEqual(out["new.py"], "import old\n\n\ndef a(x):\n    return old.h(x)\n")

    def test_move_error_when_the_two_files_cannot_load(self) -> None:
        src = "class Base:\n    pass\n\n\nclass A(Base):\n    pass\n\n\ndef b():\n    return A()\n"
        (self.root / "old.py").write_text(src, encoding="utf-8")
        with self.assertRaisesRegex(Exception, r"Move Base to new\.py first"):
            self._run(op="move", path="old.py", symbol="A", to="new.py")
        self.assertFalse((self.root / "new.py").exists())
        self.assertEqual((self.root / "old.py").read_text(), src)
        self._run(op="move", path="old.py", symbol="Base", to="new.py")
        self._run(op="move", path="old.py", symbol="A", to="new.py")
        self.assertIn("class A(Base):", (self.root / "new.py").read_text())

    def test_move_in_a_package_fixes_relative_imports(self) -> None:
        out = self._move(
            {
                "pkg/__init__.py": "from .old import a, b\n",
                "pkg/old.py": (
                    "from __future__ import annotations\n\n__all__ = ['a', 'b']\n\n\n"
                    "def a(x):\n    return x\n\n\ndef b(x):\n    return a(x)\n"
                ),
                "pkg/new.py": "from .old import b\n\n\ndef c(x):\n    return b(x)\n",
                "pkg/user.py": "from .old import a, b\n\n\ndef go():\n    return a(1), b(1)\n",
            },
            "a", "pkg/old.py", "pkg/new.py",
        )
        self.assertEqual(out["pkg/__init__.py"], "from .old import b\nfrom pkg.new import a\n")
        self.assertIn("from .old import b\n", out["pkg/user.py"])
        self.assertIn("return pkg.new.a(1), b(1)", out["pkg/user.py"])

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
    def test_folder_is_each_python_file_below_it(self) -> None:
        for paths in (["pkg/"], ["."], ["pkg/sub/a.py", "pkg"]):
            with self.subTest(paths), tempfile.TemporaryDirectory() as tmp:
                names = ("pkg/a.py", "pkg/sub/a.py")
                for name in names:
                    path = Path(tmp, name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("x = old(1, 2)\n", encoding="utf-8")
                req = {"root": tmp, "lang": "python", "paths": paths, "pattern": "old(${a}, ${b})", "goal": "new(${b}, ${a})"}
                self.assertTrue(ast_restructure.run(req)["changed"])
                for name in names:
                    self.assertEqual(Path(tmp, name).read_text(encoding="utf-8"), "x = new(2, 1)\n")
                with self.assertRaisesRegex(Exception, "none/: not found"):
                    ast_restructure.run({**req, "paths": ["none/"]})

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

    def test_normalize_lines_and_paths_shapes(self) -> None:
        from aaah.roles.ast_refactor.files.ast_refactor import _normalize_lines
        from aaah.roles.ast_restructure.files.ast_restructure import _normalize_paths

        req: dict[str, object] = {"lines": [10]}
        _normalize_lines(req)
        self.assertEqual(req["lines"], "10")
        req = {"lines": "L10-L20"}
        _normalize_lines(req)
        self.assertEqual(req["lines"], "10-20")
        req2: dict[str, object] = {"paths": "pkg/a.py"}
        _normalize_paths(req2)
        self.assertEqual(req2["paths"], ["pkg/a.py"])

    def test_ts_restructure_errors_clearly(self) -> None:
        with self.assertRaises(ast_restructure.RestructureError) as ctx:
            ast_restructure.run({"lang": "ts", "pattern": "a", "goal": "b"})
        self.assertIn("not yet supported", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
