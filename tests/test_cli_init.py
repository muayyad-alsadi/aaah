"""Tests for aaah --init and template parity with docs/."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run_aaah(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    return subprocess.run(
        [sys.executable, "-m", "aaah.cli", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class TestInit(unittest.TestCase):
    def test_templates_match_docs(self) -> None:
        for lang in ("python", "golang"):
            for name in ("agents-section.md", "ansible.md"):
                doc = (ROOT / "docs" / lang / name).read_bytes()
                tpl = (ROOT / "aaah" / "templates" / lang / name).read_bytes()
                self.assertEqual(doc, tpl, f"mismatch for {lang}/{name}")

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
            proc = _run_aaah(["--init"], cwd)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            agents = (cwd / "AGENTS.md").read_text(encoding="utf-8")
            ansible_md = (cwd / "docs" / "agents" / "ansible.md").read_text(encoding="utf-8")
            self.assertIn("Existing rules.", agents)
            self.assertIn("go_refactor", agents)
            self.assertIn("go_refactor", ansible_md)


if __name__ == "__main__":
    unittest.main()
