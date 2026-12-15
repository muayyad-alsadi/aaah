"""Fast unit tests for Go op='move' via ast_refactor and go-decl.go."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

ROLE_DIR = Path(__file__).resolve().parents[1]
GO_DECL = ROLE_DIR / "files" / "go-decl.go"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ast_refactor = _load("ast_refactor", ROLE_DIR / "files" / "ast_refactor.py")


class GoMoveDeclTests(unittest.TestCase):
    _bin_dir: tempfile.TemporaryDirectory[str] | None = None
    _bin: Path

    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("go"):
            raise unittest.SkipTest("go not installed")
        cls._bin_dir = tempfile.TemporaryDirectory(suffix="_go_decl_bin")
        cls._bin = Path(cls._bin_dir.name) / "go-decl"
        proc = subprocess.run(
            ["go", "build", "-o", str(cls._bin), str(GO_DECL)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr or proc.stdout)

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._bin_dir is not None:
            cls._bin_dir.cleanup()

    def _decl(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self._bin), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_locate_and_delete_with_doc_raw_string_prefix_and_method(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src.go"
            src_text = (
                "package p\n\n"
                'import "fmt"\n\n'
                "// copyLoop copies.\n"
                "// It holds a raw string.\n"
                "func copyLoop() string {\n"
                "\ts := `a\n"
                "}\n"
                "{{ x }}`\n"
                '\treturn fmt.Sprint(s, "a\\n\\\\d")\n'
                "}\n\n"
                "func copyLoopX() {}\n\n"
                "// WriteAt is a method.\n"
                "func (t *Tree) WriteAt() {}\n\n"
                "type Tree struct{}\n"
            )
            src.write_text(src_text, encoding="utf-8")

            found = self._decl("copyLoop", str(src))
            self.assertEqual(found.returncode, 0, found.stderr)
            self.assertIn("// copyLoop copies.", found.stdout)
            self.assertIn("{{ x }}", found.stdout)
            self.assertNotIn("copyLoopX", found.stdout)

            chk = self._decl("--delete", "--check", "copyLoop", str(src))
            self.assertEqual(chk.returncode, 0, chk.stderr)
            self.assertEqual(chk.stdout.strip(), "changed")
            self.assertIn("func copyLoop()", src.read_text(encoding="utf-8"))

            d1 = self._decl("--delete", "--apply", "copyLoop", str(src))
            self.assertEqual(d1.returncode, 0, d1.stderr)
            d2 = self._decl("--delete", "--apply", "Tree.WriteAt", str(src))
            self.assertEqual(d2.returncode, 0, d2.stderr)
            self.assertEqual(
                src.read_text(encoding="utf-8"),
                'package p\n\nimport "fmt"\n\nfunc copyLoopX() {}\n\ntype Tree struct{}\n',
            )

    def test_eof_without_newline_raw_decoy_and_generic_receiver(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "edge_src.go"
            src.write_text(
                "package p\n\n"
                "var decoy = `\nfunc tail() {}\n`\n\n"
                "type Box[T any] struct{}\n\n"
                "func (b (*Box[T])) Get() {}\n\n"
                "func tail() {}",
                encoding="utf-8",
            )

            got_get = self._decl("Box.Get", str(src))
            self.assertEqual(got_get.returncode, 0, got_get.stderr)
            self.assertIn("func (b (*Box[T])) Get() {}", got_get.stdout)

            got_tail = self._decl("tail", str(src))
            self.assertEqual(got_tail.returncode, 0, got_tail.stderr)
            self.assertEqual(got_tail.stdout.strip(), "func tail() {}")

            self.assertEqual(
                self._decl("--delete", "--apply", "Box.Get", str(src)).returncode, 0
            )
            self.assertEqual(
                self._decl("--delete", "--apply", "tail", str(src)).returncode, 0
            )
            self.assertEqual(
                src.read_text(encoding="utf-8"),
                "package p\n\nvar decoy = `\nfunc tail() {}\n`\n\ntype Box[T any] struct{}\n",
            )
            self.assertEqual(self._decl("tail", str(src)).stdout, "")

    def test_symlink_preservation_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            target = d / "target.go"
            link = d / "link.go"
            target.write_text(
                "package p\n\nfunc keep() {}\nfunc drop() {}\n", encoding="utf-8"
            )
            link.symlink_to(target)

            res = self._decl("--delete", "--apply", "drop", str(link))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(link.is_symlink())
            self.assertNotIn("drop", target.read_text(encoding="utf-8"))

            miss_print = self._decl("nope", str(target))
            self.assertEqual(miss_print.returncode, 0)
            self.assertEqual(miss_print.stdout, "")

            miss_del = self._decl("--delete", "--apply", "nope", str(target))
            self.assertNotEqual(miss_del.returncode, 0)

            bad = d / "bad.go"
            bad.write_text("package p\nfunc (\n", encoding="utf-8")
            self.assertNotEqual(self._decl("keep", str(bad)).returncode, 0)

    def test_ast_refactor_move_autocreates_dest_transfers_and_prunes_imports(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            src = d / "src.go"
            dst = d / "sub" / "dst.go"
            src.write_text(
                'package p\n\nimport (\n\t"fmt"\n\t"strings"\n)\n\n'
                "func stay(v int) string {\n\treturn fmt.Sprint(v)\n}\n\n"
                "func splitTwo(s string) (string, string) {\n"
                '\ta, b, _ := strings.Cut(s, ":")\n'
                "\treturn strings.TrimSpace(a), strings.TrimSpace(b)\n}\n",
                encoding="utf-8",
            )
            req = {
                "root": str(d),
                "op": "move",
                "path": "src.go",
                "symbol": "splitTwo",
                "to": "sub/dst.go",
                "want_diff": True,
            }
            chk = ast_refactor.run({**req, "check": True})
            self.assertTrue(chk["changed"])
            self.assertFalse(dst.parent.exists())

            mv = ast_refactor.run(req)
            self.assertTrue(mv["changed"])
            self.assertIn("splitTwo", mv["diff"])
            dst_txt = dst.read_text(encoding="utf-8")
            src_txt = src.read_text(encoding="utf-8")
            self.assertIn("package p", dst_txt)
            self.assertIn('import "strings"', dst_txt)
            self.assertIn("func splitTwo(", dst_txt)
            self.assertNotIn("splitTwo", src_txt)
            self.assertNotIn('"strings"', src_txt)
            self.assertIn('"fmt"', src_txt)

            idem = ast_refactor.run(req)
            self.assertFalse(idem["changed"])


if __name__ == "__main__":
    unittest.main()
