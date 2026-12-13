"""Tests for aaah v0.3.0: idempotent summary, non-happy expansion, auto-validate, --retry, undo."""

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


class TestAaahContract(unittest.TestCase):
    def test_happy_run_is_one_bpe_friendly_idempotency_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            yml = (
                "- copy:\n"
                "    dest: a.txt\n"
                "    content: \"hello\\n\"\n"
                "- copy:\n"
                "    dest: b.txt\n"
                "    content: \"world\\n\"\n"
            )
            # Default run applies AND verifies idempotency, emitting 1 clean BPE-friendly line.
            p1 = _run([], cwd, stdin=yml)
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            self.assertEqual(p1.stdout.strip(), "changed 2, ok 0, skipped 0, failed 0")
            # Second run proves idempotency explicitly in 1 line (no '=' signs, no t1..tN noise).
            p2 = _run([], cwd, stdin=yml)
            self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
            self.assertEqual(p2.stdout.strip(), "changed 0, ok 2, skipped 0, failed 0")

    def test_default_verify_catches_non_idempotent_batch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            non_idem = (
                "- copy:\n"
                "    dest: app.py\n"
                "    content: \"x = 1\\n\"\n"
                "- text_replace:\n"
                "    edits:\n"
                "      - path: app.py\n"
                "        old_text: 'x = 1'\n"
                "        new_text: 'x = 2'\n"
            )
            p_fail = _run([], cwd, stdin=non_idem)
            self.assertEqual(p_fail.returncode, 2, p_fail.stdout + p_fail.stderr)
            self.assertIn("verify failed", p_fail.stdout)
            # --no-verify opts out explicitly when needed.
            p_ok = _run(["--no-verify"], cwd, stdin=non_idem)
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)

    def test_non_happy_run_expands_full_task_log_on_skip_and_debug(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            yml = (
                "- copy: {dest: a.txt, content: \"ok\\n\"}\n"
                "- debug: {msg: 'hello-debug'}\n"
                "- copy: {dest: b.txt, content: \"never\\n\"}\n"
                "  when: false\n"
            )
            proc = _run([], cwd, stdin=yml)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("t1 copy", proc.stdout)
            self.assertIn("> hello-debug", proc.stdout)
            self.assertIn("t3 copy: skipped 1", proc.stdout)
            self.assertIn("changed 1, ok 1, skipped 1, failed 0", proc.stdout)

    def test_copy_and_text_replace_auto_validate_and_auto_unsafe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            # copy auto-validates .py and rejects broken syntax before touching disk.
            bad_copy = "- copy:\n    dest: broken.py\n    content: \"def f(:\\n\"\n"
            p_bad = _run([], cwd, stdin=bad_copy)
            self.assertNotEqual(p_bad.returncode, 0)
            self.assertFalse((cwd / "broken.py").exists())

            # Valid idempotent copy (force: false) + text_replace with literal {{ .Host }} without !unsafe.
            ok_batch = (
                "- copy:\n"
                "    dest: app.py\n"
                "    force: false\n"
                "    content: !unsafe |2\n"
                "      def greet():\n"
                "          return 'host={{ .Host }}'\n"
                "- text_replace:\n"
                "    edits:\n"
                "      - path: app.py\n"
                "        old_text: \"return 'host={{ .Host }}'\"\n"
                "        new_text: \"return 'addr={{ .Host }}'\"\n"
            )
            p_ok = _run([], cwd, stdin=ok_batch)
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)
            self.assertIn("addr={{ .Host }}", (cwd / "app.py").read_text(encoding="utf-8"))

            # text_replace rejects broken Python syntax without corrupting app.py.
            bad_edit = (
                "- text_replace:\n"
                "    edits:\n"
                "      - path: app.py\n"
                "        old_text: \"return 'addr={{ .Host }}'\"\n"
                "        new_text: \"return (\"\n"
            )
            p_bad_edit = _run([], cwd, stdin=bad_edit)
            self.assertNotEqual(p_bad_edit.returncode, 0)
            self.assertIn("python syntax error", p_bad_edit.stdout)
            self.assertIn("addr={{ .Host }}", (cwd / "app.py").read_text(encoding="utf-8"))

    def test_failed_playbook_saves_last_yml_and_retry_recovers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "a.txt").write_text("alpha\n", encoding="utf-8")
            (cwd / "b.txt").write_text("one\ntwo\n", encoding="utf-8")
            failing = (
                "- text_replace:\n"
                "    edits:\n"
                "      - path: a.txt\n"
                "        old_text: 'alpha'\n"
                "        new_text: 'ALPHA'\n"
                "- text_replace:\n"
                "    edits:\n"
                "      - path: b.txt\n"
                "        old_text: 'one_typo'\n"
                "        new_text: 'ONE'\n"
            )
            p1 = _run(["--verify"], cwd, stdin=failing)
            self.assertNotEqual(p1.returncode, 0)
            # Task 1 applied; task 2 failed with closest-window diff and saved .aaah/last.yml.
            self.assertEqual((cwd / "a.txt").read_text(encoding="utf-8"), "ALPHA\n")
            self.assertIn("closest match near line", p1.stdout)
            self.assertIn("saved .aaah/last.yml (failed at t2)", p1.stderr)
            last_yml = cwd / ".aaah" / "last.yml"
            self.assertTrue(last_yml.is_file())

            # Fix only the 1 typo in .aaah/last.yml and run `aaah --retry --from-failed`.
            fix = (
                "- text_replace:\n"
                "    edits:\n"
                "      - path: .aaah/last.yml\n"
                "        old_text: 'one_typo'\n"
                "        new_text: 'one'\n"
            )
            p_fix = _run([], cwd, stdin=fix)
            self.assertEqual(p_fix.returncode, 0, p_fix.stdout + p_fix.stderr)

            p_retry = _run(["--retry", "--from-failed"], cwd)
            self.assertEqual(p_retry.returncode, 0, p_retry.stdout + p_retry.stderr)
            self.assertEqual(p_retry.stdout.strip(), "changed 1, ok 0, skipped 0, failed 0")
            self.assertEqual((cwd / "b.txt").read_text(encoding="utf-8"), "ONE\ntwo\n")
            # Saved retry state is cleaned up automatically after success.
            self.assertFalse(last_yml.exists())

    def test_autofix_imports_diff_and_undo(self) -> None:
        if not shutil.which("ruff"):
            self.skipTest("ruff not installed")
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            src = cwd / "mod.py"
            src.write_text("import os\n\nx = os.getcwd()\n", encoding="utf-8")
            yml = (
                "- text_replace:\n"
                "    autofix: true\n"
                "    edits:\n"
                "      - path: mod.py\n"
                "        old_text: 'x = os.getcwd()'\n"
                "        new_text: \"x = 'static'\"\n"
            )
            p1 = _run(["--diff"], cwd, stdin=yml)
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            self.assertIn("-import os", p1.stdout)
            self.assertNotIn("import os", src.read_text(encoding="utf-8"))

            # Undo restores original file including import os.
            p_undo = _run(["undo"], cwd)
            self.assertEqual(p_undo.returncode, 0, p_undo.stdout + p_undo.stderr)
            self.assertEqual(src.read_text(encoding="utf-8"), "import os\n\nx = os.getcwd()\n")


if __name__ == "__main__":
    unittest.main()
