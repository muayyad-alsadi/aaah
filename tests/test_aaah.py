"""Tests for the aaah contract: summary, expansion, validation, retry, undo."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_TEST_ENV: dict[str, str] = {}


def _run(
    args: list[str], cwd: Path, *, stdin: str | None = None, env_extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    if "XDG_RUNTIME_DIR" in _TEST_ENV:
        env["XDG_RUNTIME_DIR"] = _TEST_ENV["XDG_RUNTIME_DIR"]
        env.pop("AAAH_NO_DAEMON", None)
    else:
        env.setdefault("AAAH_NO_DAEMON", "1")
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
    _rdir: tempfile.TemporaryDirectory[str] | None = None
    _daemon: subprocess.Popen[bytes] | None = None

    @classmethod
    def setUpClass(cls) -> None:
        cls._rdir = tempfile.TemporaryDirectory(prefix="aaah-test-run-")
        _TEST_ENV["XDG_RUNTIME_DIR"] = cls._rdir.name
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        env["XDG_RUNTIME_DIR"] = cls._rdir.name
        env["AAAH_DAEMON_IDLE"] = "60"
        env.pop("AAAH_NO_DAEMON", None)
        cls._daemon = subprocess.Popen(
            [sys.executable, "-m", "aaah.daemon"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        sock_dir = Path(cls._rdir.name) / "aaah"
        for _ in range(100):
            if sock_dir.is_dir() and any(sock_dir.glob("worker-*.sock")):
                break
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls) -> None:
        _TEST_ENV.pop("XDG_RUNTIME_DIR", None)
        if cls._daemon is not None:
            cls._daemon.terminate()
            try:
                cls._daemon.wait(timeout=3)
            except subprocess.TimeoutExpired:
                cls._daemon.kill()
                cls._daemon.wait()
            cls._daemon = None
        if cls._rdir is not None:
            cls._rdir.cleanup()
            cls._rdir = None
    def test_happy_run_is_one_bpe_friendly_idempotency_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "a.txt").write_text("hello\n", encoding="utf-8")
            (cwd / "b.txt").write_text("world\n", encoding="utf-8")
            yml = (
                "- text_replace:\n"
                "    edits: [{path: a.txt, old_text: 'hello', new_text: 'HELLO'}]\n"
                "- text_replace:\n"
                "    edits: [{path: b.txt, old_text: 'world', new_text: 'WORLD'}]\n"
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
            (cwd / "a.txt").write_text("old\n", encoding="utf-8")
            yml = (
                "- text_replace: {edits: [{path: a.txt, old_text: 'old', new_text: 'ok'}]}\n"
                "  register: tr\n"
                "- debug: {msg: 'hello-debug'}\n"
                "- text_replace: {edits: [{path: a.txt, old_text: 'x', new_text: 'y'}]}\n"
                "  when: false\n"
                "- assert: {that: [tr.changed]}\n"
            )
            proc = _run([], cwd, stdin=yml)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("t1 text_replace", proc.stdout)
            self.assertIn("> hello-debug", proc.stdout)
            self.assertIn("t3 text_replace: skipped 1", proc.stdout)
            self.assertIn("changed 1, ok 2, skipped 1, failed 0", proc.stdout)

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

    def test_failed_playbook_saves_external_last_yml_and_retry_recovers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as sdir:
            cwd = Path(tmp)
            state_env = {"AAAH_STATE_DIR": sdir}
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
            p1 = _run(["--verify"], cwd, stdin=failing, env_extra=state_env)
            self.assertNotEqual(p1.returncode, 0)
            self.assertEqual((cwd / "a.txt").read_text(encoding="utf-8"), "ALPHA\n")
            self.assertIn("closest match near line", p1.stdout)
            last_jsonl = Path(sdir) / "last.jsonl"
            saved_runs = sorted(Path(sdir).glob("failed-*.jsonl"))
            self.assertEqual(len(saved_runs), 1)
            self.assertIn(f"saved {saved_runs[0]} (failed at t2)", p1.stderr)
            self.assertTrue(last_jsonl.is_file())
            self.assertFalse((cwd / ".aaah").exists())

            # Patching last.jsonl with aaah itself preserves it for --retry.
            fix = (
                json.dumps(
                    {
                        "text_replace": {
                            "edits": [
                                {
                                    "path": str(last_jsonl),
                                    "old_text": "one_typo",
                                    "new_text": "one",
                                }
                            ]
                        }
                    }
                )
                + "\n"
            )
            p_fix = _run([], cwd, stdin=fix, env_extra=state_env)
            self.assertEqual(p_fix.returncode, 0, p_fix.stdout + p_fix.stderr)
            self.assertTrue(last_jsonl.is_file())

            p_retry = _run(["--retry", "--from-failed"], cwd, env_extra=state_env)
            self.assertEqual(p_retry.returncode, 0, p_retry.stdout + p_retry.stderr)
            self.assertEqual(p_retry.stdout.strip(), "changed 1, ok 0, skipped 0, failed 0")
            self.assertEqual((cwd / "b.txt").read_text(encoding="utf-8"), "ONE\ntwo\n")
            self.assertFalse(last_jsonl.exists())
            self.assertFalse((cwd / ".aaah").exists())

    def test_jsonl_conditions(self) -> None:
        """Conditions are evaluated, a name that is not a variable stays literal."""
        reg = '{"command": "echo hi", "register": "r", "changed_when": false}\n'
        copy = '{"copy": {"dest": "o.txt", "content": "{{ other }}\\n"}, "when": %s}'
        text = "{{ other }}\n"
        cases = {
            "true": (reg + copy % '"r.stdout == \'hi\'"', text),
            "false": (reg + copy % '"r.stdout == \'no\'"', None),
            "list": (reg + copy % '["r.rc == 0", "r is success"]', text),
            "block": (reg + '{"block": [%s], "when": "r.rc == 0"}' % (copy % '"r.rc == 0"'), text),
            "play": (
                '{"hosts": "localhost", "gather_facts": false, "tasks": ['
                + reg.strip() + ", " + copy % '"r.rc == 0"' + "]}",
                text,
            ),
            "result": (
                '{"command": "echo hi", "register": "r", "until": "r.rc == 0", "retries": 1, '
                '"delay": 0, "changed_when": "r.rc > 0", "failed_when": "r.rc > 0"}\n'
                '{"assert": {"that": ["r.stdout == \'hi\'"]}}',
                None,
            ),
        }
        for name, (batch, want) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                proc = _run([], Path(tmp), stdin=batch + "\n")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                out = Path(tmp, "o.txt")
                self.assertEqual(out.read_text(encoding="utf-8") if out.exists() else None, want)

    def test_jsonl_variables(self) -> None:
        """`{{ name }}` is filled in if name is a variable of the batch. Code stays literal."""
        reg = '{"command": "echo hi", "register": "r", "changed_when": false}\n'
        code = "{{ title }} ${{ item }} {% for item in all %}{{ item }}{% endfor %} {{ .item }}\n"
        cases: dict[str, tuple[str, dict[str, str]]] = {
            "loop": (
                '{"copy": {"dest": "{{ item }}.txt", "content": "{{ item | upper }}\\n"}, "loop": ["p", "q"]}',
                {"p.txt": "P\n", "q.txt": "Q\n"},
            ),
            "loop over a result": (
                reg + '{"copy": {"dest": "{{ f }}.txt", "content": "{{ n }}"}, "loop": "{{ r.stdout_lines }}", '
                '"loop_control": {"loop_var": "f", "index_var": "n"}}',
                {"hi.txt": "0"},
            ),
            "vars, set_fact, register": (
                reg + '{"set_fact": {"b": "{{ r.stdout }}!"}}\n'
                '{"copy": {"dest": "o.txt", "content": "{{ a }} {{ b }}\\n"}, "vars": {"a": "x"}}',
                {"o.txt": "x hi!\n"},
            ),
            "block": (
                '{"block": [{"copy": {"dest": "{{ a }}.txt", "content": "1\\n"}, "register": "c"}], "vars": {"a": "x"}}\n'
                '{"copy": {"dest": "o.txt", "content": "{{ a }} {{ c.changed is defined }}\\n"}, "vars": {"a": "y"}}',
                {"o.txt": "y True\n", "x.txt": "1\n"},
            ),
            "code": (
                json.dumps({"copy": {"dest": "{{ item }}.txt", "content": code}, "loop": ["p"]}),
                {"p.txt": code},
            ),
            "raw block": (
                '<<< @c\n{{ item }}\n>>> @c\n{"copy": {"dest": "{{ item }}.txt", "@content": "c"}, "loop": ["p"]}',
                {"p.txt": "{{ item }}\n"},
            ),
            "text to edit": (
                '{"text_replace": {"edits": [{"path": "{{ item }}", "old_text": "old", "new_text": "{{ item }}"}]}, "loop": ["in.md"]}\n'
                '{"copy": {"src": "in.md", "dest": "o.txt"}}',
                {"o.txt": "{{ item }}\n"},
            ),
            "not a variable": (
                '{"copy": {"dest": "o.txt", "content": "{{ a }}\\n"}, "vars": {"b": 1}}',
                {"o.txt": "{{ a }}\n"},
            ),
        }
        for name, (batch, want) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "in.md").write_text("old\n", encoding="utf-8")
                proc = _run([], Path(tmp), stdin=batch + "\n")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual({p.name: p.read_text(encoding="utf-8") for p in Path(tmp).glob("*.txt")}, want)
        with tempfile.TemporaryDirectory() as tmp:
            batch = '{"copy": {"dest": "o.txt", "content": "{{ a }} {{ b }}\\n"}}\n'
            proc = _run(["-e", "a=1", "-e", '{"b": 2}'], Path(tmp), stdin=batch)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(Path(tmp, "o.txt").read_text(encoding="utf-8"), "1 2\n")
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.py").write_text("x = 1\n", encoding="utf-8")
            batch = (
                "<<< @b\na.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n>>> @b\n"
                '{"aider_edit": {"blocks": "@b"}}\n'
            )
            proc = _run([], Path(tmp), stdin=batch)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(Path(tmp, "a.py").read_text(encoding="utf-8"), "x = 2\n")
            self.assertNotIn("CryptographyDeprecationWarning", proc.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.py").write_text("x = 1\n", encoding="utf-8")
            Path(tmp, "b.py").write_text("y = 1\n", encoding="utf-8")
            batch = (
                "<<< @b\na.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n\n"
                "b.py\n<<<<<<< SEARCH\ny = 1\n=======\ny = 2\n>>>>>>> REPLACE\n>>> @b\n"
                '{"aider_edit": {"@blocks": "b"}}\n'
            )
            proc = _run([], Path(tmp), stdin=batch, env_extra={"AAAH_VERBOSE": "1"})
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("t1 aider_edit [a.py, b.py]: changed 1", proc.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.py").write_text("x = 1\n", encoding="utf-8")
            batch = (
                "<<< @b\na.py\n<<<<<<< SEARCH\nmissing = 1\n=======\nmissing = 2\n>>>>>>> REPLACE\n>>> @b\n"
                '{"aider_edit": {"@blocks": "b"}}\n'
                '{"copy": {"dest": "c.txt", "content": "ok\\n"}}\n'
            )
            state = {"AAAH_STATE_DIR": str(Path(tmp, "state"))}
            proc = _run([], Path(tmp), stdin=batch, env_extra=state)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("t2 did not run; saved ", proc.stderr)
            self.assertIn("aaah --retry --from-failed", proc.stderr)
            self.assertIn("with text_replace", proc.stderr)
        # Large 1-task aider_edit failure saves a per-run file and hints text_replace + --retry <file>.
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "big.py").write_text("x = 1\n", encoding="utf-8")
            pad_comment = "# " + ("a" * 80) + "\n"
            filler = pad_comment * 60
            batch = (
                f"<<< @b\nbig.py\n<<<<<<< SEARCH\nmissing = 1\n=======\n{filler}x = 2\n>>>>>>> REPLACE\n>>> @b\n"
                '{"aider_edit": {"@blocks": "b"}}\n'
            )
            state = {"AAAH_STATE_DIR": str(Path(tmp, "state"))}
            proc = _run([], Path(tmp), stdin=batch, env_extra=state)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("fix ", proc.stderr)
            self.assertIn("with text_replace and run 'aaah --retry ", proc.stderr)
            saved = sorted(Path(tmp, "state").glob("failed-*.jsonl"))
            self.assertEqual(len(saved), 1)
            fix_batch = json.dumps(
                {
                    "text_replace": {
                        "edits": [{"path": str(saved[0]), "old_text": "missing = 1", "new_text": "x = 1"}]
                    }
                }
            ) + "\n"
            p_fix = _run([], Path(tmp), stdin=fix_batch, env_extra=state)
            self.assertEqual(p_fix.returncode, 0, p_fix.stdout + p_fix.stderr)
            p_retry = _run(["--retry", str(saved[0])], Path(tmp), env_extra=state)
            self.assertEqual(p_retry.returncode, 0, p_retry.stdout + p_retry.stderr)
            self.assertIn("x = 2\n", Path(tmp, "big.py").read_text(encoding="utf-8"))
            self.assertFalse(saved[0].exists())

    def test_loop_over_copy_in_the_daemon(self) -> None:
        # `mode: u+x` needs the copy of Ansible and its temp folder. Run 2 is in a used daemon.
        batch = (
            '{"copy": {"dest": "{{ item }}.txt", "content": "new\\n"}, "loop": ["a", "b", "c"]}\n'
            '{"copy": {"dest": "run.sh", "content": "#!/bin/sh\\n", "mode": "u+x"}}\n'
        )
        for run in (1, 2):
            with self.subTest(run=run), tempfile.TemporaryDirectory() as tmp:
                files = [Path(tmp, f"{name}.txt") for name in "abc"]
                for path in files:
                    path.write_text("old\n", encoding="utf-8")
                state = {"AAAH_STATE_DIR": str(Path(tmp, "state"))}
                proc = _run([], Path(tmp), stdin=batch, env_extra=state)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertTrue(os.access(Path(tmp, "run.sh"), os.X_OK))
                self.assertEqual([path.read_text(encoding="utf-8") for path in files], ["new\n"] * 3)
                undo = _run(["undo"], Path(tmp), env_extra=state)
                self.assertEqual(undo.returncode, 0, undo.stdout + undo.stderr)
                self.assertEqual([path.read_text(encoding="utf-8") for path in files], ["old\n"] * 3)

    def test_the_example_for_agents_runs(self) -> None:
        section = ROOT / "docs" / "templates" / "python" / "agents-section.md"
        example = section.read_text(encoding="utf-8").partition("<<'JSONL'\n")[2].partition("JSONL\n```")[0]
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "pkg").mkdir()
            pad = "\n" * 17
            body = "    out = args\n    err = old_call(1, out)\n" + "\n" * 22
            (cwd / "pkg" / "cli.py").write_text(
                f"def old_call(a, b):\n    return a, b\n{pad}def run_build(args):\n{body}    return err\n",
                encoding="utf-8",
            )
            (cwd / "pkg" / "util.py").write_text(
                "def first():\n    return None\n" + "\n" * 85 + "def second(err):\n    return None\n",
                encoding="utf-8",
            )
            (cwd / "README.md").write_text("v1\n", encoding="utf-8")
            just = cwd / "bin" / "just"
            just.parent.mkdir()
            just.write_text("#!/bin/sh\necho \"$@\" >> just.log\n", encoding="utf-8")
            just.chmod(0o755)
            env = {"PATH": f"{just.parent}{os.pathsep}{os.environ['PATH']}", "AAAH_NO_DAEMON": "1"}
            proc = _run([], cwd, stdin=example, env_extra=env)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual((cwd / "just.log").read_text(encoding="utf-8"), "lint\ntest\n")
            code = (cwd / "pkg" / "cli.py").read_text(encoding="utf-8")
            self.assertIn("def run_build(args, dry_run=False):\n    out_path = args\n", code)
            self.assertIn("    err = new_call(out_path, 1)\n", code)
            self.assertIn('    return f"build: {err}"\n', code)
            util = (cwd / "pkg" / "util.py").read_text(encoding="utf-8")
            self.assertIn("def first():\n    return None\n", util)
            self.assertIn("def second(err):\n    return err\n", util)
            self.assertEqual((cwd / "README.md").read_text(encoding="utf-8"), "v2\n")

    def test_jsonl_copy_auto_unsafe_mkdir_and_validators(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            tasks = [
                {
                    "copy": {
                        "dest": "docs/page.html",
                        "content": "<title>{{ .Title }}</title>{{ if .Healthy }}<span>OK</span>{{ end }}\n",
                    }
                },
                {
                    "copy": {
                        "dest": ".github/workflows/ci.yml",
                        "content": "env:\n  WORK: ${{ github.workspace }}\n",
                    }
                },
                {
                    "copy": {
                        "dest": "docs/cat.xml",
                        "content": '<middlewares><middleware name="H">A &amp; B</middleware></middlewares>\n',
                    }
                },
                {
                    "copy": {
                        "dest": "config/app.ini",
                        "content": "[server]\nhost = 127.0.0.1\n",
                    }
                },
                {"file": {"path": "tmp_dir/sub", "state": "directory"}},
            ]
            jsonl = "\n".join(json.dumps(t) for t in tasks) + "\n"
            p_chk = _run(["--check"], cwd, stdin=jsonl)
            self.assertEqual(p_chk.returncode, 0, p_chk.stdout + p_chk.stderr)
            self.assertFalse((cwd / "docs").exists())

            p_ok = _run([], cwd, stdin=jsonl)
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)
            self.assertEqual(p_ok.stdout.strip(), "changed 5, ok 0, skipped 0, failed 0")
            self.assertIn("{{ .Title }}", (cwd / "docs" / "page.html").read_text(encoding="utf-8"))
            self.assertIn(
                "${{ github.workspace }}",
                (cwd / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"),
            )

            p_vars = _run(
                ["-e", "greeting=hello"],
                cwd,
                stdin=(
                    "- copy:\n    dest: out/hi.txt\n    content: \"say {{ greeting }}\\n\"\n"
                    "- copy:\n    dest: out/gh.yml\n    content: \"x: ${{ github.repository }}\\n\"\n"
                ),
            )
            self.assertEqual(p_vars.returncode, 0, p_vars.stdout + p_vars.stderr)
            self.assertEqual((cwd / "out" / "hi.txt").read_text(encoding="utf-8"), "say hello\n")
            self.assertEqual(
                (cwd / "out" / "gh.yml").read_text(encoding="utf-8"),
                "x: ${{ github.repository }}\n",
            )

            p_bad_xml = _run(
                [],
                cwd,
                stdin="- copy:\n    dest: docs/bad.xml\n    content: '<open>'\n",
            )
            self.assertNotEqual(p_bad_xml.returncode, 0)
            self.assertFalse((cwd / "docs" / "bad.xml").exists())
            p_bad_ini = _run(
                [],
                cwd,
                stdin="- copy:\n    dest: config/bad.ini\n    content: '[unclosed'\n",
            )
            self.assertNotEqual(p_bad_ini.returncode, 0)
            self.assertFalse((cwd / "config" / "bad.ini").exists())

    def test_roles_inproc_modules_and_daemon(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            pr = _run(["--roles"], cwd)
            self.assertEqual(pr.returncode, 0, pr.stdout + pr.stderr)
            for role_name in (
                "aider_edit",
                "ast_refactor",
                "ast_restructure",
                "text_replace",
            ):
                self.assertIn(f"`{role_name}`", pr.stdout)

            (cwd / "notes.txt").write_text("alpha\nbeta\n", encoding="utf-8")
            inproc = (
                "- lineinfile: {path: notes.txt, line: gamma}\n"
                "- replace: {path: notes.txt, regexp: beta, replace: BETA}\n"
                "- blockinfile: {path: notes.txt, block: 'tail'}\n"
            )
            p_in = _run([], cwd, stdin=inproc)
            self.assertEqual(p_in.returncode, 0, p_in.stdout + p_in.stderr)
            self.assertEqual(p_in.stdout.strip(), "changed 3, ok 0, skipped 0, failed 0")

            (cwd / "src.py").write_text("def helper():\n    return 42\n", encoding="utf-8")
            p_py = _run(
                [],
                cwd,
                stdin="- ast_refactor: {op: move, path: src.py, symbol: helper, to: pkg/dst.py}\n",
            )
            self.assertEqual(p_py.returncode, 0, p_py.stdout + p_py.stderr)
            self.assertEqual(p_py.stdout.strip(), "changed 1, ok 0, skipped 0, failed 0")
            self.assertIn("def helper():", (cwd / "pkg" / "dst.py").read_text(encoding="utf-8"))

            d_env = {"AAAH_NO_DAEMON": "0", "AAAH_DAEMON_IDLE": "5"}
            d1 = _run([], cwd, stdin='- copy: {dest: d1.txt, content: "one\\n"}\n', env_extra=d_env)
            d2 = _run([], cwd, stdin='- copy: {dest: d2.txt, content: "two\\n"}\n', env_extra=d_env)
            self.assertEqual(d1.returncode, 0, d1.stdout + d1.stderr)
            self.assertEqual(d2.returncode, 0, d2.stdout + d2.stderr)
            self.assertEqual((cwd / "d2.txt").read_text(encoding="utf-8"), "two\n")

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


    def test_invalid_jsonl_prints_parse_error_with_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            bad = (
                json.dumps({"copy": {"dest": "a.txt", "content": "ok\n"}})
                + "\n"
                + '{"text_replace": {"edits": [{"path": "a.txt", "old_text": "ok", "new_text": "no"}}\n'
            )
            p = _run([], cwd, stdin=bad)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("invalid JSONL on line 2", p.stderr)
            self.assertIn("near:", p.stderr)
            p_retry = _run(["--retry"], cwd)
            self.assertNotEqual(p_retry.returncode, 0)
            self.assertIn("invalid JSONL on line 2", p_retry.stderr)

    def test_pretty_printed_jsonl_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            batch = (
                "{\n"
                '  "copy": {\n'
                '    "dest": "note.md",\n'
                '    "content": "# Note\\n"\n'
                "  }\n"
                "}\n"
            )
            p = _run([], cwd, stdin=batch)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual((cwd / "note.md").read_text(encoding="utf-8"), "# Note\n")

    def test_text_replace_replace_all_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            plan = cwd / "plan.md"
            plan.write_text("- [ ] a\n- [ ] b\n", encoding="utf-8")
            jsonl = json.dumps(
                {
                    "text_replace": {
                        "edits": [
                            {
                                "path": "plan.md",
                                "old_text": "- [ ] ",
                                "new_text": "- [x] ",
                                "replace_all": True,
                            }
                        ]
                    }
                }
            ) + "\n"
            p = _run([], cwd, stdin=jsonl)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(plan.read_text(encoding="utf-8"), "- [x] a\n- [x] b\n")


    def test_named_raw_blocks_cli_and_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            target = cwd / "mod.py"
            target.write_text("def f():\n    return 1\n", encoding="utf-8")
            batch = (
                "<<< @shim\n"
                'public class S { String s = "\\""; }\n'
                ">>> @shim\n"
                "<<< @body\n"
                '    return "ok"\n'
                ">>> @body\n"
                '{"copy": {"dest": "S.java", "@content": "shim"}}\n'
                + json.dumps({"text_replace": {"edits": [{"path": "mod.py", "old_text": "    return 1\n", "@new_text": "body"}]}})
                + "\n"
            )
            p = _run([], cwd, stdin=batch)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual((cwd / "S.java").read_text(encoding="utf-8"), 'public class S { String s = "\\""; }\n')
            self.assertEqual(target.read_text(encoding="utf-8"), 'def f():\n    return "ok"\n')


if __name__ == "__main__":
    unittest.main()
