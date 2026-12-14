"""Tests for aaah --init and docs/templates/ resolution."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from aaah.cli import _templates_dir

ROOT = Path(__file__).resolve().parent.parent


def _run_aaah(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    env.setdefault("AAAH_NO_DAEMON", "1")
    return subprocess.run(
        [sys.executable, "-m", "aaah.cli", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class TestInit(unittest.TestCase):
    def test_templates_dir_resolves_to_repo_docs(self) -> None:
        self.assertEqual(_templates_dir(), ROOT / "docs" / "templates")

    def test_init_python_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            proc = _run_aaah(["--init", "python", "--verify"], cwd)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            agents = (cwd / "AGENTS.md").read_text(encoding="utf-8")
            ansible_md = (cwd / "docs" / "agents" / "ansible.md").read_text(encoding="utf-8")
            self.assertIn("## Agent Tooling (aaah)", agents)
            self.assertIn("<!-- /aaah -->", agents)
            self.assertNotIn("Drop this section", agents)
            self.assertIn("py_refactor", agents)
            self.assertIn("py_refactor", ansible_md)

    def test_init_autodetects_golang(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "go.mod").write_text("module example.com/demo\n\ngo 1.24\n", encoding="utf-8")
            (cwd / "AGENTS.md").write_text("# AGENTS.md\n\nExisting rules.\n", encoding="utf-8")
            proc = _run_aaah(["--init", "--no-verify"], cwd)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            agents = (cwd / "AGENTS.md").read_text(encoding="utf-8")
            ansible_md = (cwd / "docs" / "agents" / "ansible.md").read_text(encoding="utf-8")
            self.assertIn("Existing rules.", agents)
            self.assertIn("go_refactor", agents)
            self.assertIn("go_refactor", ansible_md)

    def test_templates_list_bundled_roles_without_discovery(self) -> None:
        tpl = _templates_dir()
        py = (tpl / "python" / "agents-section.md").read_text(encoding="utf-8")
        go = (tpl / "golang" / "agents-section.md").read_text(encoding="utf-8")
        for role in ("py_refactor", "py_restructure", "text_replace"):
            self.assertIn(role, py)
        for role in ("go_move", "go_refactor", "go_restructure", "text_replace"):
            self.assertIn(role, go)
        for text in (py, go):
            self.assertIn("Agents MUST NOT run `aaah --help`", text)
            self.assertIn("MUST NOT write text before the first tool call", text)

    def test_inotify_watcher_triggers_on_touch(self) -> None:
        if sys.platform != "linux":
            self.skipTest("Linux-only inotify watcher")
        import select

        from aaah._inotify_linux import open_watcher

        with tempfile.TemporaryDirectory() as tmp:
            watch_dir = Path(tmp)
            fd = open_watcher([watch_dir])
            self.assertIsNotNone(fd)
            assert fd is not None
            try:
                ready_before, _, _ = select.select([fd], [], [], 0.05)
                self.assertEqual(ready_before, [])
                (watch_dir / "probe.py").write_text("x = 1\n", encoding="utf-8")
                ready_after, _, _ = select.select([fd], [], [], 1.0)
                self.assertEqual(ready_after, [fd])
            finally:
                os.close(fd)


if __name__ == "__main__":
    unittest.main()
