"""Tests for aaah --init and docs/templates/ resolution."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from aaah.cli import _RFC, _check_typescript_tools, _detect_langs, _render_init_docs, _templates_dir
from aaah.records import new_file_mode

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
            self.assertIn("ast_refactor", agents)
            self.assertIn("ast_restructure", agents)
            self.assertIn("ast_refactor", ansible_md)
            self.assertIn("Python AST", ansible_md)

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
            self.assertIn("ast_refactor", agents)
            self.assertIn("Go AST", agents)
            self.assertIn("Go AST", ansible_md)

    def test_init_polyglot_comma_separated_respects_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            proc = _run_aaah(["--init", "python,ts", "--verify"], cwd)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            agents = (cwd / "AGENTS.md").read_text(encoding="utf-8")
            ansible_md = (cwd / "docs" / "agents" / "ansible.md").read_text(encoding="utf-8")
            self.assertIn("Python AST", agents)
            self.assertIn("JS/TS AST", agents)
            self.assertLess(agents.index("Python AST"), agents.index("JS/TS AST"))
            self.assertIn("Reference (Python, JS/TS)", ansible_md)
            self.assertLess(ansible_md.index("Python AST"), ansible_md.index("JS/TS AST"))

        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            proc = _run_aaah(["--init", "go,ts", "--no-verify"], cwd)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            agents = (cwd / "AGENTS.md").read_text(encoding="utf-8")
            ansible_md = (cwd / "docs" / "agents" / "ansible.md").read_text(encoding="utf-8")
            self.assertIn("Go AST", agents)
            self.assertIn("JS/TS AST", agents)
            self.assertLess(agents.index("Go AST"), agents.index("JS/TS AST"))
            self.assertIn("Reference (Go, JS/TS)", ansible_md)

    def test_init_no_ast(self) -> None:
        for choice, example in (("no-ast", "main.go"), ("python,no-ast", "cli.py"), ("no-ast,ts", "app.ts")):
            with self.subTest(choice), tempfile.TemporaryDirectory() as tmp:
                cwd = Path(tmp)
                (cwd / "go.mod").write_text("module example.com/demo\n\ngo 1.24\n", encoding="utf-8")
                proc = _run_aaah(["--init", choice], cwd)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertNotIn("ast_", proc.stdout)
                agents, guide = cwd / "AGENTS.md", cwd / "docs" / "agents" / "ansible.md"
                for path in (agents, guide):
                    text = path.read_text(encoding="utf-8")
                    self.assertNotRegex(text, r"(?i)\bast\b|ast_|`(op|goal)`|refactor|\{\{[#^/A-Z]|\n\n\n")
                self.assertIn(example, agents.read_text(encoding="utf-8"))
                self.assertIn("- Edits: `aider_edit`", agents.read_text(encoding="utf-8"))
                # A later init without `no-ast` brings the AST tasks back.
                proc = _run_aaah(["--init", "python", "--no-verify"], cwd)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                for path in (agents, guide):
                    self.assertIn("ast_refactor", path.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_aaah(["--init", "no-ast,rust"], Path(tmp))
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("choose from: golang, python, typescript, no-ast", proc.stderr)

    def test_init_links_claude_and_agents(self) -> None:
        rfc = "MUST, MUST NOT, SHOULD, SHOULD NOT: RFC 2119. "
        for have, link, target in (("AGENTS.md", "CLAUDE.md", "AGENTS.md"), ("CLAUDE.md", "AGENTS.md", "CLAUDE.md")):
            with self.subTest(have), tempfile.TemporaryDirectory() as tmp:
                cwd = Path(tmp)
                (cwd / have).write_text("# Rules\n\nWords as in RFC 2119.\n", encoding="utf-8")
                for _ in range(2):
                    proc = _run_aaah(["--init", "python", "--no-verify"], cwd)
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual(str((cwd / link).readlink()), target)
                text = (cwd / target).read_text(encoding="utf-8")
                self.assertEqual(text.count("## Agent Tooling (aaah)"), 1)
                self.assertNotIn(rfc, text)
                self.assertIn("Setup: `pip3 install aaah`.", text)
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "CLAUDE.md").write_text("# Claude\n", encoding="utf-8")
            (cwd / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            proc = _run_aaah(["--init", "python", "--no-verify"], cwd)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertFalse((cwd / "CLAUDE.md").is_symlink())
            self.assertEqual((cwd / "CLAUDE.md").read_text(encoding="utf-8"), "# Claude\n")
            self.assertIn(rfc, (cwd / "AGENTS.md").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            proc = _run_aaah(["--init", "python", "--no-verify"], cwd)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(str((cwd / "CLAUDE.md").readlink()), "AGENTS.md")
            self.assertEqual((cwd / "AGENTS.md").stat().st_mode & 0o777, new_file_mode())

    def test_detect_langs_orders_by_file_count_and_skips_ignored_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "src").mkdir()
            for idx in range(3):
                (cwd / "src" / f"f{idx}.ts").write_text("export const x = 1;\n", encoding="utf-8")
            (cwd / "app.py").write_text("x = 1\n", encoding="utf-8")
            # Ignored directories must not skew counts.
            nm = cwd / "node_modules" / "pkg"
            nm.mkdir(parents=True)
            for idx in range(10):
                (nm / f"m{idx}.py").write_text("x = 1\n", encoding="utf-8")
            self.assertEqual(_detect_langs(None, cwd), ["typescript", "python"])

        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "a.go").write_text("package main\n", encoding="utf-8")
            (cwd / "b.go").write_text("package main\n", encoding="utf-8")
            (cwd / "ui.tsx").write_text("export const A = 1;\n", encoding="utf-8")
            self.assertEqual(_detect_langs(None, cwd), ["golang", "typescript"])

        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "package.json").write_text('{"name": "demo"}\n', encoding="utf-8")
            self.assertEqual(_detect_langs(None, cwd), ["typescript"])

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(_detect_langs(None, Path(tmp)), ["python"])

    def test_check_typescript_tools_reports_missing_tools_and_format_hint(self) -> None:
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            buf = io.StringIO()
            with patch("shutil.which", return_value=None), redirect_stdout(buf):
                _check_typescript_tools(cwd)
            out = buf.getvalue()
            self.assertIn("Missing `node`", out)
            self.assertIn("`typescript` package not found", out)
            self.assertIn("No `format` script found in `package.json` or `justfile`", out)

        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "node_modules" / "typescript").mkdir(parents=True)
            (cwd / "package.json").write_text(
                '{"scripts": {"format": "prettier --write"}}\n', encoding="utf-8"
            )
            buf = io.StringIO()
            with (
                patch("shutil.which", side_effect=lambda name: f"/usr/bin/{name}"),
                redirect_stdout(buf),
            ):
                _check_typescript_tools(cwd)
            self.assertEqual(buf.getvalue(), "")

    def test_init_bullet_is_the_same(self) -> None:
        """One short rule and one example, the same in each place."""
        from unittest.mock import patch

        from aaah.fast import run_aider_edit_batch

        rule = (
            "  - `...name` in SEARCH -> capture; MUST paste `...name` in REPLACE (chunk-local,\n"
            "    or cross-chunk move).\n"
            "  - `...` or `...deleted` in SEARCH -> delete skipped lines (omit in REPLACE)."
        )
        tpl = _templates_dir()
        sections = [ROOT / "AGENTS.md", *sorted(tpl.glob("*/agents-section.md"))]
        self.assertEqual(len(sections), 5)
        for path in sections:
            self.assertEqual(path.read_text(encoding="utf-8").count(rule), 1, str(path))
        # The example has two files: one plain path, one limiting range :80-110 on a repeated line.
        pad, fill, gap = "\n" * 19, "\n" * 23, "\n" * 85
        before = {
            "python": (
                "def run_build(args):\n    err = 1\n%s    return err\n",
                f"def a():\n    return None\n{gap}def b(err):\n    return None\n",
            ),
            "golang": (
                "func run(args []string) error {\n\terr := open()\n%s\treturn err\n}\n",
                f"func a() error {{\n\treturn nil\n}}\n{gap}func b(err error) error {{\n\treturn nil\n}}\n",
            ),
            "typescript": (
                "export function load(path: string) {\n  const err = 1;\n%s  return err;\n}\n",
                f"function a() {{\n  return null;\n}}\n{gap}function b(err: unknown) {{\n  return null;\n}}\n",
            ),
        }
        for lang, (source, util_text) in before.items():
            text = pad + source % fill
            with self.subTest(lang), tempfile.TemporaryDirectory() as tmp:
                cwd = Path(tmp)
                proc = _run_aaah(["--init", lang, "--no-verify"], cwd)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                agents = (cwd / "AGENTS.md").read_text(encoding="utf-8")
                example = (tpl / lang / "aider-example.md").read_text(encoding="utf-8")
                self.assertEqual(agents.count(rule), 1)
                self.assertIn(example.strip(), agents)
                self.assertEqual(example.count("...body"), 2)
                raw = example.removeprefix("<<< @b\n").removesuffix(">>> @b\n")
                chunk1, chunk2 = raw.split("\n\n", 1)
                name1, _, body1 = chunk1.partition("\n")
                self.assertNotIn(":", name1)
                head2, _, body2 = chunk2.partition("\n")
                name2, _, place2 = head2.partition(":")
                self.assertEqual(place2, "80-110")
                t1, t2 = cwd / name1, cwd / name2
                for target, content in ((t1, text), (t2, util_text)):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")
                with patch.dict(os.environ, {"AAAH_STATE_DIR": str(cwd / "state")}):
                    result = run_aider_edit_batch(
                        f"{t1}\n{body1}\n\n{t2}:{place2}\n{body2}", validate=False
                    )
                self.assertEqual(result["changed"], 2)
                old, new = re.findall(r"\.\.\.body\n(.*)\n(?:=|>)", chunk1)
                self.assertEqual(t1.read_text(encoding="utf-8"), text.replace(old, new))
                self.assertNotEqual(t2.read_text(encoding="utf-8"), util_text)
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_aaah(["--init", "python,ts", "--no-verify"], Path(tmp))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            agents = (Path(tmp) / "AGENTS.md").read_text(encoding="utf-8")
            self.assertEqual(agents.count(rule), 1)

    def test_stored_docs_are_the_rendered_templates(self) -> None:
        for lang in ("python", "golang", "typescript"):
            agents, ansible = _render_init_docs([lang])
            for name, text in (("agents-section.md", agents), ("ansible.md", ansible)):
                with self.subTest(lang, name=name):
                    stored = (_templates_dir() / lang / name).read_text(encoding="utf-8")
                    self.assertEqual(stored, text.rstrip("\n") + "\n")
        agents, ansible = _render_init_docs(["python", "golang", "typescript"])
        # This repo's AGENTS.md names RFC 2119 before the section, so --init leaves that line out.
        self.assertIn(agents.replace(_RFC, "", 1).strip(), (ROOT / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertEqual(ansible.strip(), (ROOT / "docs/agents/ansible.md").read_text(encoding="utf-8").strip())

    def test_templates_list_bundled_roles_without_discovery(self) -> None:
        tpl = _templates_dir()
        py = (tpl / "python" / "agents-section.md").read_text(encoding="utf-8")
        go = (tpl / "golang" / "agents-section.md").read_text(encoding="utf-8")
        ts = (tpl / "typescript" / "agents-section.md").read_text(encoding="utf-8")
        for role in ("ast_refactor", "ast_restructure", "text_replace"):
            self.assertIn(role, py)
            self.assertIn(role, go)
        self.assertIn("ast_refactor", ts)
        self.assertIn("text_replace", ts)
        self.assertNotIn("ast_restructure", ts)
        for text in (py, go, ts):
            self.assertIn("MUST NOT run `aaah --help`", text)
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

    def test_init_golang_missing_tools_outputs_markdown_without_tty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            env = os.environ.copy()
            env["PYTHONPATH"] = str(ROOT) + (
                os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
            )
            env["AAAH_NO_DAEMON"] = "1"
            env["PATH"] = ""
            proc = subprocess.run(
                [sys.executable, "-m", "aaah.cli", "--init", "golang", "--no-verify"],
                cwd=str(cwd),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("## Missing Go tools", proc.stdout)
            self.assertIn("golang.org/x/tools/gopls@latest", proc.stdout)
            self.assertIn("golang.org/x/tools/cmd/goimports@latest", proc.stdout)
            self.assertIn("rsc.io/rf@latest", proc.stdout)

    def test_init_golang_missing_tools_prompts_on_tty(self) -> None:
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch

        from aaah.cli import _check_golang_tools

        def fake_which(name: str) -> str | None:
            return f"/usr/bin/{name}" if name in ("go", "gofmt") else None

        calls: list[list[str]] = []

        def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        buf = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, {"GOBIN": tmp}, clear=False),
            patch("shutil.which", side_effect=fake_which),
            patch("aaah.cli.sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value="y"),
            patch("subprocess.run", side_effect=fake_run),
            redirect_stdout(buf),
            patch.object(buf, "isatty", return_value=True),
        ):
            _check_golang_tools()
        self.assertEqual(
            calls,
            [
                ["go", "install", "golang.org/x/tools/gopls@latest"],
                ["go", "install", "golang.org/x/tools/cmd/goimports@latest"],
                ["go", "install", "rsc.io/rf@latest"],
            ],
        )


if __name__ == "__main__":
    unittest.main()
