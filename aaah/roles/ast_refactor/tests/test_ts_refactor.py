"""Unit tests for the JS/TS AST refactoring backend (ts_refactor)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from aaah.roles.ast_refactor.files import ts_refactor

_FILES_DIR = Path(__file__).resolve().parents[1] / "files"
_SCRIPT = _FILES_DIR / "ts_refactor.mjs"


def _has_node_and_typescript() -> bool:
    node = shutil.which("node")
    if not node:
        return False
    probe = subprocess.run(
        [node, str(_SCRIPT)],
        input=json.dumps({"op": "__probe__"}),
        text=True,
        capture_output=True,
        check=False,
    )
    return "typescript package not found" not in probe.stdout


_HAS_TS = _has_node_and_typescript()


class TestTsRefactorErrors(unittest.TestCase):
    """Error handling tests that do not require TypeScript."""

    def test_missing_node_raises_refactor_error(self) -> None:
        with (
            mock.patch.object(shutil, "which", return_value=None),
            self.assertRaises(ts_refactor.RefactorError) as ctx,
        ):
            ts_refactor.run({"op": "rename", "path": "a.ts", "symbol": "x", "to": "y"})
        self.assertIn("node", str(ctx.exception).lower())

    def test_missing_typescript_error_is_propagated(self) -> None:
        fake_proc = subprocess.CompletedProcess(
            args=["node", str(_SCRIPT)],
            returncode=1,
            stdout=json.dumps(
                {
                    "error": (
                        "typescript package not found; install it in your project "
                        "(npm i -D typescript) or globally (npm i -g typescript)"
                    )
                }
            ),
            stderr="",
        )
        with (
            mock.patch.object(shutil, "which", return_value="/usr/bin/node"),
            mock.patch.object(subprocess, "run", return_value=fake_proc),
            self.assertRaises(ts_refactor.RefactorError) as ctx,
        ):
            ts_refactor.run({"op": "rename", "path": "a.ts", "symbol": "x", "to": "y"})
        self.assertIn("typescript package not found", str(ctx.exception))

    def test_nonzero_stderr_raises_refactor_error(self) -> None:
        fake_proc = subprocess.CompletedProcess(
            args=["node", str(_SCRIPT)],
            returncode=1,
            stdout="",
            stderr="fatal crash",
        )
        with (
            mock.patch.object(shutil, "which", return_value="/usr/bin/node"),
            mock.patch.object(subprocess, "run", return_value=fake_proc),
            self.assertRaises(ts_refactor.RefactorError) as ctx,
        ):
            ts_refactor.run({"op": "imports", "path": "a.ts"})
        self.assertIn("fatal crash", str(ctx.exception))


class TestTsRefactorBackend(unittest.TestCase):
    """Integration tests exercising raw ts.LanguageService via ts_refactor."""

    def setUp(self) -> None:
        if not _HAS_TS:
            self.skipTest("node and typescript are required for ts_refactor tests")
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        if hasattr(self, "_tmp"):
            self._tmp.cleanup()

    def _write(self, rel: str, content: str) -> Path:
        full = self.root / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content, encoding="utf-8")
        return full

    def _write_tsconfig(
        self, rel: str = "tsconfig.json", extra: dict[str, Any] | None = None
    ) -> Path:
        cfg: dict[str, Any] = {
            "compilerOptions": {
                "target": "ES2022",
                "module": "ESNext",
                "moduleResolution": "Bundler",
                "strict": True,
                "noEmit": True,
            },
            "include": ["**/*.ts", "**/*.tsx"],
        }
        if extra:
            cfg.update(extra)
        return self._write(rel, json.dumps(cfg, indent=2) + "\n")

    def test_rename_cross_file_and_idempotency(self) -> None:
        self._write_tsconfig()
        self._write(
            "src/math.ts",
            "export function addNums(a: number, b: number): number {\n  return a + b;\n}\n",
        )
        self._write(
            "src/app.ts",
            'import { addNums } from "./math";\nexport const total = addNums(1, 2);\n',
        )

        # Dry run (check=True) leaves disk untouched
        check_res = ts_refactor.run(
            {
                "op": "rename",
                "root": str(self.root),
                "path": "src/math.ts",
                "symbol": "addNums",
                "to": "sumNums",
                "check": True,
            }
        )
        self.assertTrue(check_res["changed"])
        self.assertIn("sumNums", check_res["diff"])
        self.assertIn("addNums", (self.root / "src/math.ts").read_text(encoding="utf-8"))

        # Apply rename
        res = ts_refactor.run(
            {
                "op": "rename",
                "root": str(self.root),
                "path": "src/math.ts",
                "symbol": "addNums",
                "to": "sumNums",
            }
        )
        self.assertTrue(res["changed"])
        self.assertIn("export function sumNums", (self.root / "src/math.ts").read_text(encoding="utf-8"))
        self.assertIn("sumNums(1, 2)", (self.root / "src/app.ts").read_text(encoding="utf-8"))

        # Idempotent second run
        again = ts_refactor.run(
            {
                "op": "rename",
                "root": str(self.root),
                "path": "src/math.ts",
                "symbol": "addNums",
                "to": "sumNums",
            }
        )
        self.assertFalse(again["changed"])
        self.assertEqual(again["diff"], "")

    def test_undo_restores_a_moved_file_and_its_importers(self) -> None:
        from unittest import mock

        from aaah.fast import apply_undo, run_role_helper

        self._write_tsconfig()
        self._write("src/a.ts", "export function foo() {\n  return 1;\n}\n")
        self._write("src/b.ts", 'import { foo } from "./a";\n\nexport const x = foo();\n')
        before = {p.name: p.read_text() for p in self.root.rglob("*.ts")}
        req = {"root": str(self.root), "op": "move_file", "path": "src/a.ts", "to": "src/lib/c.ts"}
        with mock.patch.dict(os.environ, {"AAAH_STATE_DIR": str(self.root / ".state")}):
            res = run_role_helper("ast_refactor/files/ast_refactor.py", req)
            self.assertEqual(res, {"changed": True})
            self.assertIn("./lib/c", (self.root / "src/b.ts").read_text())
            apply_undo()
        self.assertEqual({p.name: p.read_text() for p in self.root.rglob("*.ts")}, before)

    def test_rename_class_method_and_local_var(self) -> None:
        self._write_tsconfig()
        self._write(
            "src/calc.ts",
            (
                "export class Calc {\n"
                "  compute(val: number): number {\n"
                "    const step = val * 2;\n"
                "    return step + 1;\n"
                "  }\n"
                "}\n"
                "export const out = new Calc().compute(3);\n"
            ),
        )

        res_method = ts_refactor.run(
            {
                "op": "rename",
                "root": str(self.root),
                "path": "src/calc.ts",
                "symbol": "Calc.compute",
                "to": "evaluate",
            }
        )
        self.assertTrue(res_method["changed"])
        text = (self.root / "src/calc.ts").read_text(encoding="utf-8")
        self.assertIn("evaluate(val: number)", text)
        self.assertIn("new Calc().evaluate(3)", text)

        res_local = ts_refactor.run(
            {
                "op": "rename",
                "root": str(self.root),
                "path": "src/calc.ts",
                "symbol": "Calc.evaluate:step",
                "to": "doubled",
            }
        )
        self.assertTrue(res_local["changed"])
        text2 = (self.root / "src/calc.ts").read_text(encoding="utf-8")
        self.assertIn("const doubled = val * 2;", text2)
        self.assertIn("return doubled + 1;", text2)

    def test_move_symbol_to_new_file_and_idempotency(self) -> None:
        self._write_tsconfig()
        self._write(
            "src/index.ts",
            (
                "export function helper(x: number): number {\n"
                "  return x + 1;\n"
                "}\n"
                "export function main(): number {\n"
                "  return helper(41);\n"
                "}\n"
            ),
        )

        # Dry run must not create destination file
        check_res = ts_refactor.run(
            {
                "op": "move",
                "root": str(self.root),
                "path": "src/index.ts",
                "symbol": "helper",
                "to": "src/utils/helper.ts",
                "check": True,
            }
        )
        self.assertTrue(check_res["changed"])
        self.assertFalse((self.root / "src/utils/helper.ts").exists())

        # Apply move
        res = ts_refactor.run(
            {
                "op": "move",
                "root": str(self.root),
                "path": "src/index.ts",
                "symbol": "helper",
                "to": "src/utils/helper.ts",
            }
        )
        self.assertTrue(res["changed"])
        dest = self.root / "src/utils/helper.ts"
        self.assertTrue(dest.is_file())
        self.assertIn("export function helper", dest.read_text(encoding="utf-8"))
        self.assertIn("helper(41)", (self.root / "src/index.ts").read_text(encoding="utf-8"))

        # Idempotent second run
        again = ts_refactor.run(
            {
                "op": "move",
                "root": str(self.root),
                "path": "src/index.ts",
                "symbol": "helper",
                "to": "src/utils/helper.ts",
            }
        )
        self.assertFalse(again["changed"])

    def test_move_file_updates_imports_and_idempotency(self) -> None:
        self._write_tsconfig()
        self._write("src/old.ts", "export const GREETING = 'hello';\n")
        self._write(
            "src/main.ts",
            'import { GREETING } from "./old";\nexport const msg = GREETING;\n',
        )

        # Dry run
        check_res = ts_refactor.run(
            {
                "op": "move_file",
                "root": str(self.root),
                "path": "src/old.ts",
                "to": "src/sub/renamed.ts",
                "check": True,
            }
        )
        self.assertTrue(check_res["changed"])
        self.assertTrue((self.root / "src/old.ts").exists())
        self.assertFalse((self.root / "src/sub/renamed.ts").exists())

        # Apply
        res = ts_refactor.run(
            {
                "op": "move_file",
                "root": str(self.root),
                "path": "src/old.ts",
                "to": "src/sub/renamed.ts",
            }
        )
        self.assertTrue(res["changed"])
        self.assertFalse((self.root / "src/old.ts").exists())
        self.assertTrue((self.root / "src/sub/renamed.ts").is_file())
        main_text = (self.root / "src/main.ts").read_text(encoding="utf-8")
        self.assertIn("./sub/renamed", main_text)

        # Idempotent second run
        again = ts_refactor.run(
            {
                "op": "move_file",
                "root": str(self.root),
                "path": "src/old.ts",
                "to": "src/sub/renamed.ts",
            }
        )
        self.assertFalse(again["changed"])

    def test_extract_function_and_idempotency(self) -> None:
        self._write_tsconfig()
        self._write(
            "src/order.ts",
            (
                "export function checkout(price: number, qty: number): number {\n"
                "  const subtotal = price * qty;\n"
                "  const tax = subtotal * 0.1;\n"
                "  return subtotal + tax;\n"
                "}\n"
            ),
        )

        res = ts_refactor.run(
            {
                "op": "extract",
                "root": str(self.root),
                "path": "src/order.ts",
                "lines": "2-3",
                "to": "calcAmounts",
            }
        )
        self.assertTrue(res["changed"])
        text = (self.root / "src/order.ts").read_text(encoding="utf-8")
        self.assertIn("calcAmounts", text)
        self.assertIn("function calcAmounts", text)

        # Idempotent second run
        again = ts_refactor.run(
            {
                "op": "extract",
                "root": str(self.root),
                "path": "src/order.ts",
                "lines": "2-3",
                "to": "calcAmounts",
            }
        )
        self.assertFalse(again["changed"])

    def test_imports_organizes_and_adds_missing(self) -> None:
        self._write_tsconfig()
        self._write("src/a.ts", "export const alpha = 1;\n")
        self._write("src/b.ts", "export const beta = 2;\n")
        self._write("src/unused.ts", "export const dead = 3;\n")
        self._write(
            "src/use.ts",
            (
                'import { dead } from "./unused";\n'
                'import { beta } from "./b";\n'
                "export const sum = alpha + beta;\n"
            ),
        )

        res = ts_refactor.run(
            {
                "op": "imports",
                "root": str(self.root),
                "path": "src/use.ts",
            }
        )
        self.assertTrue(res["changed"])
        text = (self.root / "src/use.ts").read_text(encoding="utf-8")
        self.assertNotIn("unused", text)
        self.assertIn("alpha", text)
        self.assertIn("./a", text)

        # Idempotent second run
        again = ts_refactor.run(
            {
                "op": "imports",
                "root": str(self.root),
                "path": "src/use.ts",
            }
        )
        self.assertFalse(again["changed"])

    def test_validate_mode(self) -> None:
        node = shutil.which("node")
        assert node is not None
        good_ts = self._write("good.ts", "export const x: number = 1;\n")
        bad_ts = self._write("bad.ts", "export const x: number = ;\n")
        good_js = self._write("good.js", "export const y = 2;\n")
        bad_js = self._write("bad.js", "export function ( {}\n")

        for path in (good_ts, good_js):
            proc = subprocess.run(
                [node, str(_SCRIPT), "--validate", str(path)],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

        for path in (bad_ts, bad_js):
            proc = subprocess.run(
                [node, str(_SCRIPT), "--validate", str(path)],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(str(path), proc.stderr)

    def test_plain_js_without_tsconfig(self) -> None:
        self._write(
            "lib.js",
            "export function greet(name) {\n  return `hi ${name}`;\n}\n",
        )
        self._write(
            "index.js",
            'import { greet } from "./lib.js";\nexport const msg = greet("world");\n',
        )

        res = ts_refactor.run(
            {
                "op": "rename",
                "root": str(self.root),
                "path": "lib.js",
                "symbol": "greet",
                "to": "sayHi",
            }
        )
        self.assertTrue(res["changed"])
        self.assertIn("export function sayHi", (self.root / "lib.js").read_text(encoding="utf-8"))
        self.assertIn('sayHi("world")', (self.root / "index.js").read_text(encoding="utf-8"))

    def test_monorepo_nested_tsconfig(self) -> None:
        self._write_tsconfig("packages/pkg-a/tsconfig.json")
        self._write_tsconfig("packages/pkg-b/tsconfig.json")
        self._write(
            "packages/pkg-a/src/foo.ts",
            "export function foo(): number {\n  return 1;\n}\n",
        )
        self._write(
            "packages/pkg-a/src/use.ts",
            'import { foo } from "./foo";\nexport const a = foo();\n',
        )
        self._write(
            "packages/pkg-b/src/foo.ts",
            "export function foo(): number {\n  return 2;\n}\n",
        )

        res = ts_refactor.run(
            {
                "op": "rename",
                "root": str(self.root),
                "path": "packages/pkg-a/src/foo.ts",
                "symbol": "foo",
                "to": "bar",
            }
        )
        self.assertTrue(res["changed"])
        self.assertIn("export function bar", (self.root / "packages/pkg-a/src/foo.ts").read_text(encoding="utf-8"))
        self.assertIn("bar()", (self.root / "packages/pkg-a/src/use.ts").read_text(encoding="utf-8"))
        # pkg-b should be untouched
        self.assertIn("export function foo", (self.root / "packages/pkg-b/src/foo.ts").read_text(encoding="utf-8"))

    def test_unknown_op_raises_refactor_error(self) -> None:
        with self.assertRaises(ts_refactor.RefactorError) as ctx:
            ts_refactor.run({"op": "nonexistent", "root": str(self.root)})
        self.assertIn("unknown op", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
