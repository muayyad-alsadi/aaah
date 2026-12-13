"""Tests for PLAN.md Phases 1-3: fast path, edit/write/rm/undo, auto-validate, autofix, diff."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(
    args: list[str], cwd: Path, *, stdin: str | None = None, env_extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "aaah.cli", *args],
        cwd=str(cwd),
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


class TestFastPlan(unittest.TestCase):
    def test_edit_auto_validates_python_and_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            app = cwd / "app.py"
            app.write_text("def greet():\n    return 'hi'\n", encoding="utf-8")

            # Valid edit with --diff succeeds without YAML or !unsafe.
            patch = "<<<OLD\n    return 'hi'\n===\n    return '{{ hello }}'\n>>>\n"
            proc = _run(["edit", "app.py", "--diff"], cwd, stdin=patch)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("changed 1", proc.stdout)
            self.assertIn("+    return '{{ hello }}'", proc.stdout)
            self.assertIn("{{ hello }}", app.read_text(encoding="utf-8"))

            # Broken Python syntax is rejected BEFORE touching the file.
            bad = "<<<OLD\n    return '{{ hello }}'\n===\n    return (\n>>>\n"
            proc_bad = _run(["edit", "app.py"], cwd, stdin=bad)
            self.assertNotEqual(proc_bad.returncode, 0)
            self.assertIn("python syntax error", proc_bad.stderr)
            self.assertIn("{{ hello }}", app.read_text(encoding="utf-8"))

    def test_write_rm_and_undo_ring(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            # Write valid JSON (auto-validated).
            p1 = _run(["write", "cfg.json"], cwd, stdin='{"ok": true}\n')
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            self.assertTrue((cwd / "cfg.json").is_file())

            # Invalid JSON is rejected.
            p_bad = _run(["write", "cfg.json"], cwd, stdin="{broken")
            self.assertNotEqual(p_bad.returncode, 0)
            self.assertEqual((cwd / "cfg.json").read_text(encoding="utf-8"), '{"ok": true}\n')

            # Safe rm refuses outside-cwd and removes inside-cwd.
            p_esc = _run(["rm", "../outside.txt"], cwd)
            self.assertNotEqual(p_esc.returncode, 0)
            p_rm = _run(["rm", "cfg.json"], cwd)
            self.assertEqual(p_rm.returncode, 0, p_rm.stdout + p_rm.stderr)
            self.assertFalse((cwd / "cfg.json").exists())

            # Undo restores deleted file.
            p_list = _run(["undo", "--list"], cwd)
            self.assertIn("cfg.json", p_list.stdout)
            p_undo = _run(["undo"], cwd)
            self.assertEqual(p_undo.returncode, 0, p_undo.stdout + p_undo.stderr)
            self.assertEqual((cwd / "cfg.json").read_text(encoding="utf-8"), '{"ok": true}\n')

    def test_per_file_atomic_partial_commit_and_closest_window_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "a.txt").write_text("alpha\nbeta\n", encoding="utf-8")
            (cwd / "b.txt").write_text("one\ntwo\nthree\n", encoding="utf-8")
            yml = (
                "- text_replace:\n"
                "    edits:\n"
                "      - path: a.txt\n"
                "        old_text: 'alpha'\n"
                "        new_text: 'ALPHA'\n"
                "      - path: b.txt\n"
                "        old_text: \"one\\ntwo_typo\\n\"\n"
                "        new_text: \"ONE\\nTWO\\n\"\n"
            )
            proc = _run([], cwd, stdin=yml)
            self.assertNotEqual(proc.returncode, 0)
            # File a.txt was committed; error tells agent what succeeded and shows closest match.
            self.assertEqual((cwd / "a.txt").read_text(encoding="utf-8"), "ALPHA\nbeta\n")
            self.assertIn("already committed: a.txt", proc.stderr)
            self.assertIn("closest match near line", proc.stderr)

    def test_auto_unsafe_jinja_without_tag_in_ansible_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "tmpl.txt").write_text("host={{ .Host }}\n", encoding="utf-8")
            yml = (
                "- text_replace:\n"
                "    edits:\n"
                "      - path: tmpl.txt\n"
                "        old_text: 'host={{ .Host }}'\n"
                "        new_text: 'addr={{ .Host }}'\n"
            )
            # --verify forces full Ansible path; auto-unsafe prevents Jinja2 crash.
            proc = _run(["--verify"], cwd, stdin=yml)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual((cwd / "tmpl.txt").read_text(encoding="utf-8"), "addr={{ .Host }}\n")

    def test_autofix_removes_unused_python_import(self) -> None:
        if not shutil.which("ruff"):
            self.skipTest("ruff not installed")
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            src = cwd / "mod.py"
            src.write_text("import os\n\nx = os.getcwd()\n", encoding="utf-8")
            patch = "<<<OLD\nx = os.getcwd()\n===\nx = 'static'\n>>>\n"
            proc = _run(["edit", "mod.py", "--fix-imports"], cwd, stdin=patch)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertNotIn("import os", src.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
