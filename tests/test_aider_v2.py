"""Tests for the aider_edit contract in goals/aider_edit_v2/facts.md.

The tests use only the public functions, the command line, and the bytes of the files.
Thus the same tests can run against an older engine, where they must fail.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import itertools
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aaah.fast import (  # noqa: E402
    FastEditError,
    apply_undo,
    list_undo,
    run_aider_edit_batch,
    run_text_replace_batch,
)

LOAD = "    def load(self):\n"
LOAD_END = "        return config\n"
TAIL = "def tail(x):\n"
TAIL_END = "    return y\n"
A = (
    "class C:\n"
    f"{LOAD}"
    "        # read it\n"
    "        config = {}\n"
    "        config['a'] = 1\n"
    f"{LOAD_END}"
    "\n"
    "    def other(self):\n"
    "        config = 2\n"
    f"{LOAD_END}"
    "\n"
    f"{TAIL}"
    "    y = x\n"
    f"{TAIL_END}"
    "z = 1\n"
)
LOAD_ALL = "".join(A.splitlines(keepends=True)[1:6])
TAIL_ALL = TAIL + "    y = x\n" + TAIL_END
TWO = (
    "class A:\n    def get(cls):\n        x = 1\n        return x\n"
    "\n"
    "class B:\n    def get(cls):\n        x = 2\n        return x\n"
)
GET = "    def get(cls):\n...\n        return x\n"
SAME = "def f():\n    a = 1\n    return a\n"
EQUAL = f"{SAME}\n{SAME}"
F = "def f():\n...\n    return a\n"
STORY = "long\nlong long ago\n...\nthere was a king\nthe end\n"
GO = "func a() {\n\tx()\n\tif y {\n\t\tz()\n\t}\n}\n\nfunc b() {\n\tq()\n}\n"
NESTED = (
    "class K:\n    k = 0\n"
    "def g(x):\n    if x:\n        x = 1\n\n"
    '    s = """\nraw\n      in\n"""\n    return x\n'
)
DOC = 'EX = r"""\ndef h(x):\n...\n    return x\n"""\ndef h(x):\n    y = 1\n    return x\n'
TABLE = "head\n| a | long text here\n| b | x\n| c | more text\nend\n"
LONG = "x = 1\nThis is a very long long long long line with many thing\nz = 2\n"
SHORT_START = "This is a very long long long long line\n"
FILES = {
    "a.py": A,
    "t.py": TWO,
    "e.py": EQUAL,
    "s.md": STORY,
    "g.go": GO,
    "x.py": NESTED,
    "doc.py": DOC,
    "m.md": TABLE,
    "u.py": "import os\n",
    "o.js": "const o = {\n  ...base\n}\n",
    "p.py": "def st(x):\n    ...\n\ndef real(x):\n    y = x\n    return x\n",
}
CODE_LIKE = (
    "def f():", "    return x", "\treturn x", "        return x", "# note", "    # note", "}",
    "  }", "class A:", "    def f():", "## Title", "x",
)
LAST_LINE = "0 files written. Correct the chunks and send the task again"


def mark_like(line: str) -> bool:
    """A line of real text that a patch reads as syntax. Other tests have these."""
    return bool(re.search(r"\.\.\.\w*\s*$|^\s*(<{7}|={7}|>{7})", line))


def b(path: str, old: str, new: str) -> str:
    return f"{path}\n<<<<<<< SEARCH\n{old}=======\n{new}>>>>>>> REPLACE\n"


def sub(text: str, old: str, new: str) -> str:
    if old not in text:
        raise AssertionError(f"{old!r} is not in the text")
    return text.replace(old, new, 1)


class Stopped(BaseException):
    """The process stops here."""


class Sandbox(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "repo"
        self.root.mkdir()
        self.state = self.root.parent / "state"
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        env = mock.patch.dict(os.environ, {"AAAH_STATE_DIR": str(self.state)})
        env.start()
        self.addCleanup(env.stop)

    def put(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8", "surrogateescape"))

    def get(self) -> dict[str, str]:
        return {
            str(path.relative_to(self.root)): path.read_bytes().decode("utf-8", "surrogateescape")
            for path in self.root.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        }

    def start(self, files: dict[str, str]) -> None:
        """Begin again: only these files, and no record."""
        shutil.rmtree(self.state, ignore_errors=True)
        for path in list(self.root.iterdir()):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        self.put(files)

    def run_edit(self, chunks: str, run: str = "1", *, check: bool = False, **options: Any) -> dict[str, Any]:
        os.environ["AAAH_RUN_ID"] = run
        return run_aider_edit_batch(chunks, mode="check" if check else "apply", **options)

    def no_change(self, chunks: str, run: str = "2", *, check: bool = False) -> None:
        before = self.get()
        self.assertEqual(self.run_edit(chunks, run, check=check)["changed"], 0)
        self.assertEqual(self.get(), before)

    def error(self, chunks: str, run: str = "1", *, check: bool = False, **options: Any) -> str:
        """Run chunks that must fail, and return the error. Nothing may be written."""
        before = self.get()
        with self.assertRaises(FastEditError) as ctx:
            self.run_edit(chunks, run, check=check, **options)
        self.assertEqual(self.get(), before)
        return str(ctx.exception)

    def says(
        self,
        files: dict[str, str],
        chunks: str,
        text: str,
        *,
        fixed: str | None = None,
        want: dict[str, str] | None = None,
    ) -> None:
        """The error has this first line. The fix that it suggests works."""
        self.start(files)
        first = self.error(chunks).split("\n")[0]
        self.assertEqual(re.sub(r"^chunk #\d+: [^ ]+: ", "", first), text)
        self.assertLessEqual(len(text), 200)
        if fixed is not None:
            self.works(files, fixed, want or {})

    def works(self, files: dict[str, str], chunks: str, want: dict[str, str]) -> None:
        """The edit gives these files. The check pass and a second run change nothing."""
        self.start(files)
        self.run_edit(chunks, validate=False)
        self.assertEqual(self.get(), {**files, **want})
        self.no_change(chunks, "1", check=True)
        self.no_change(chunks, "2")

    @contextlib.contextmanager
    def stop_after(self, count: int) -> Generator[None, None, None]:
        """Stop the process before file number count + 1 is written."""
        real, written = Path.replace, 0

        def replace(path: Path, target: str | Path) -> Path:
            nonlocal written
            if self.state not in Path(target).parents:
                if written == count:
                    raise Stopped
                written += 1
            return real(path, target)

        with mock.patch.object(Path, "replace", replace), contextlib.suppress(Stopped):
            yield

    def cli(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "PYTHONPATH": str(ROOT), "AAAH_NO_DAEMON": "1"}
        env.pop("AAAH_RUN_ID", None)
        return subprocess.run(
            [sys.executable, "-m", "aaah.cli", *args],
            input=stdin,
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )


ADD = b("a.py", f"{TAIL}...body\n{TAIL_END}", f"{TAIL}    log()\n...body\n{TAIL_END}")
ADDED = sub(A, TAIL, f"{TAIL}    log()\n")
CUT = b("a.py", f"{TAIL}...body\n{TAIL_END}", "")
PASTE = b("u.py", "import os\n", f"import os\n{TAIL}...body\n{TAIL_END}")
MOVED = {"a.py": sub(A, TAIL_ALL, ""), "u.py": "import os\n" + TAIL_ALL}
CUT_FIRST = b("e.py:1-3", F, "")
ONE_LEFT = EQUAL[len(SAME) :]


class TestDoneRules(Sandbox):
    def test_v2_r1_step_hash_is_done(self) -> None:
        for name, chunks, after in (("a.py", ADD, ADDED), ("e.py", CUT_FIRST, ONE_LEFT)):
            with self.subTest(name):
                self.works({name: FILES[name]}, chunks, {name: after})

    def test_v2_r2_later_step_applies(self) -> None:
        two = b("a.py", "    log()\n", "    log(x)\n")
        self.put({"a.py": A})
        self.run_edit(ADD)
        with self.stop_after(0):
            self.run_edit(two)
        self.assertEqual(self.get()["a.py"], ADDED)
        self.no_change(ADD, "2")
        self.assertEqual(self.run_edit(two, "2")["changed"], 1)
        self.assertEqual(self.get()["a.py"], sub(ADDED, "log()", "log(x)"))

    def test_v2_r3_check_pass_after_later_task(self) -> None:
        self.put({"e.py": EQUAL, "a.py": A})
        both = CUT_FIRST + CUT.replace("...body", "...")
        self.run_edit(both)
        # A formatter changed the files, so no step has their hash.
        self.put({name: text + "# later\n" for name, text in self.get().items()})
        self.no_change(both, "1", check=True)

    def test_v2_r4_old_numbers_error(self) -> None:
        self.put({"e.py": EQUAL})
        self.run_edit(CUT_FIRST)
        self.put({"e.py": ONE_LEFT.lstrip() + "# later\n"})
        self.assertIn("chunk already applied, and the file changed since", self.error(CUT_FIRST, "2"))

    def test_v2_r5_replace_is_there(self) -> None:
        self.put({"a.py": A})
        self.run_edit(ADD)
        self.put({"a.py": ADDED + "# later\n"})
        self.no_change(ADD)

    def test_v2_r6_deleted_text_is_gone(self) -> None:
        chunks = b("a.py", f"{TAIL}...\n{TAIL_END}", "")
        self.put({"a.py": A})
        self.run_edit(chunks)
        self.put({"a.py": MOVED["a.py"] + "# later\n"})
        self.no_change(chunks)

    def test_v2_r7_replace_missing_error(self) -> None:
        chunks = b("a.py", f"{TAIL}...\n{TAIL_END}", "def new():\n    return 1\n")
        self.put({"a.py": A})
        self.run_edit(chunks)
        self.put({"a.py": "z = 2\n"})
        self.assertIn("chunk already applied, and the file changed since", self.error(chunks, "2"))

    def test_v2_r8_text_is_back_applies(self) -> None:
        self.put({"a.py": A})
        self.run_edit(ADD)
        self.put({"a.py": A + "# later\n"})
        self.assertEqual(self.run_edit(ADD, "2")["changed"], 1)
        self.assertEqual(self.get()["a.py"], ADDED + "# later\n")

    def test_v2_r9_no_record_is_never_done(self) -> None:
        self.put({"a.py": ADDED})
        self.assertIn("REPLACE is already at L12", self.error(ADD))
        plain = {"path": "a.py", "old_text": TAIL, "new_text": f"{TAIL}    log()\n"}
        with self.assertRaisesRegex(FastEditError, "the new text is already at L12"):
            run_text_replace_batch([plain])
        self.assertEqual(self.get()["a.py"], ADDED)

    def test_new_text_hint_needs_evidence(self) -> None:
        hint = "the new text is already in the file"
        # REPLACE is a part of SEARCH: it is in the file before and after the edit.
        self.put({"a.py": "def a():\n    return 1\n\n\ndef b():\n    return 2\n"})
        got = self.error(b("a.py", "def a():\n    return 9\n\n\ndef b():\n", "def b():\n"))
        self.assertNotIn(hint, got)
        self.assertNotIn("100%", got)
        self.assertIn(hint, self.error(b("a.py", "    return 9\n", "    return 2\n")))
        for old, new, want in (
            ("return 9\n\n\ndef b", "def b", False),
            ("return 9", "return 2", True),
        ):
            with self.assertRaises(FastEditError) as ctx:
                run_text_replace_batch([{"path": "a.py", "old_text": old, "new_text": new}])
            self.assertEqual(hint in str(ctx.exception), want)

    def test_check_pass_after_a_later_task_changed_the_moved_code(self) -> None:
        move = '{"ast_refactor": {"op": "move", "path": "a.py", "symbol": "%s", "to": "b.py"}}\n'
        rename = '{"text_replace": {"path": "b.py", "old_text": "def f(", "new_text": "def g("}}\n'
        self.put({"a.py": "def f():\n    return 1\n\n\ndef k():\n    return 2\n"})
        proc = self.cli(stdin=move % "f" + rename)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("def g(", self.get()["b.py"])
        # It is an error in a new run, and for a name that no file has.
        for batch in (move % "f", move % "k" + move % "nope"):
            proc = self.cli(stdin=batch)
            self.assertEqual(proc.returncode, 2, proc.stdout)
            self.assertIn("is in neither a.py nor b.py", proc.stdout)

    def test_v2_r10_paste_after_capture_done(self) -> None:
        self.put({"a.py": A, "u.py": "import os\n"})
        self.run_edit(CUT + PASTE)
        self.assertEqual(self.get(), MOVED)
        self.put({"u.py": MOVED["u.py"] + "# later\n"})
        self.no_change(CUT + PASTE)
        self.put({"u.py": "import os\n"})
        # The file is as it was before the run, so only the cut is done.
        self.assertIn("was already moved, but it is not here", self.error(CUT + PASTE, "3"))


class TestProof(Sandbox):
    def test_v2_p1_stop_after_record_before_write(self) -> None:
        self.put({"a.py": A})
        with self.stop_after(0):
            self.run_edit(ADD)
        self.assertEqual(self.get()["a.py"], A)
        self.assertEqual(self.run_edit(ADD, "2")["changed"], 1)
        self.assertEqual(self.get()["a.py"], ADDED)
        self.no_change(ADD, "3")

    def test_v2_p2_stop_after_each_file_of_a_move(self) -> None:
        for chunks in (CUT + PASTE, PASTE + CUT):
            for count in range(3):
                with self.subTest(count=count, first=chunks[:4]):
                    self.start({"a.py": A, "u.py": "import os\n"})
                    with self.stop_after(count):
                        self.run_edit(chunks)
                    now = self.get()
                    self.assertTrue(any(TAIL_ALL in text for text in now.values()))
                    self.assertFalse([name for name in now if name not in MOVED])
                    self.run_edit(chunks, "2")
                    self.assertEqual(self.get(), MOVED)
                    self.no_change(chunks, "3")

    def test_v2_p3_partial_write_atomic_false(self) -> None:
        self.put({"a.py": A, "t.py": TWO})
        with self.assertRaisesRegex(FastEditError, r"already written: a\.py"):
            self.run_edit(ADD + b("t.py", "no = 1\n", "no = 2\n"), atomic=False)
        self.assertEqual(self.get(), {"a.py": ADDED, "t.py": TWO})
        self.no_change(ADD)
        apply_undo()
        self.assertEqual(self.get(), {"a.py": A, "t.py": TWO})
        # Files that share a name are one group: the cut waits for the paste.
        self.put({"u.py": "import os\n"})
        bad = PASTE.replace("import os\n=", "import sys\n=")
        self.assertIn(LAST_LINE, self.error(CUT + bad, "3", atomic=False))

    def test_v2_p4_ring_removed_the_run(self) -> None:
        self.put({"a.py": A, "e.py": f"{SAME}\n{EQUAL}", "n.txt": "0\n"})
        self.run_edit(ADD + CUT_FIRST, "0")
        for i in range(20):
            self.run_edit(b("n.txt", f"{i}\n", f"{i + 1}\n"), f"1{i:02}")
        self.assertEqual(len(list_undo()), 20)
        self.assertIn("REPLACE is already at L12", self.error(ADD, "200"))
        self.assertIn("SEARCH is not at L1-3", self.error(CUT_FIRST, "200"))

    def test_v2_p5_one_run_with_25_tasks(self) -> None:
        self.put({"n.txt": "0\n"})
        tasks = [b("n.txt", f"{i}\n", f"{i + 1}\n") for i in range(25)]
        for task in tasks:
            self.run_edit(task)
        for task in tasks:
            self.no_change(task, "1", check=True)
        for task in tasks:
            self.no_change(task, "2")
        self.assertEqual(len(list_undo()), 1)
        apply_undo()
        self.assertEqual(self.get()["n.txt"], "0\n")

    def test_v2_p6_other_hash_one_match(self) -> None:
        self.put({"a.py": A})
        self.run_edit(ADD)
        for text, changed in ((ADDED + "# later\n", 0), (A + "# later\n", 1)):
            with self.subTest(changed=changed):
                self.put({"a.py": text})
                self.assertEqual(self.run_edit(ADD, "2", check=True)["changed"], changed)

    def test_v2_p7_other_hash_two_matches(self) -> None:
        self.put({"a.py": A})
        self.run_edit(ADD)
        self.put({"a.py": ADDED + ADDED})
        self.no_change(ADD)
        self.put({"a.py": A + A})
        self.assertIn("2 matches. Write the path as one of: a.py:12-14, a.py:27-29", self.error(ADD, "3"))

    def test_v2_p8_no_undo_env(self) -> None:
        self.put({"a.py": A, "u.py": "import os\n"})
        self.run_edit(b("u.py", "import os\n", "import re\n"), "0")
        with mock.patch.dict(os.environ, {"AAAH_NO_UNDO": "1"}):
            self.run_edit(ADD)
            self.no_change(ADD)
        with self.assertRaises(FastEditError) as ctx:
            apply_undo()
        self.assertEqual(
            str(ctx.exception),
            f"aaah undo: no saved text (AAAH_NO_UNDO=1). Option: restore with git: {self.root / 'a.py'}",
        )
        with mock.patch.dict(os.environ, {"AAAH_NO_UNDO": "1"}):
            self.run_edit(b("a.py", "z = 1\n", "z = 2\n") + b("new.py", "", "n = 1\n"), "2")
        with self.assertRaises(FastEditError) as ctx:
            apply_undo()
        self.assertTrue(
            str(ctx.exception).endswith(
                f"Option: restore with git: {self.root / 'a.py'}; delete: {self.root / 'new.py'}"
            )
        )
        self.assertEqual(
            self.get(), {"a.py": sub(ADDED, "z = 1", "z = 2"), "u.py": "import re\n", "new.py": "n = 1\n"}
        )
        saved = "".join(p.read_text(encoding="utf-8") for p in self.state.rglob("1.json"))
        self.assertIn('"data": ""', saved)

    def test_v2_p9_check_in_a_new_process(self) -> None:
        files = {"a.py": A, "u.py": "import os\n", "n.txt": "1\n"}
        self.put(files)
        two = b("a.py", "z = 1\n", "z = 2\n")
        batch = (
            f"<<< @one\n{CUT}{PASTE}>>> @one\n"
            f"<<< @two\n{two}>>> @two\n"
            '{"aider_edit": {"@blocks": "one"}}\n'
            '{"aider_edit": {"@blocks": "two"}}\n'
            '{"text_replace": {"edits": [{"path": "n.txt", "old_text": "1\\n", "new_text": "1\\n2\\n"}]}}\n'
            '{"copy": {"dest": "new.txt", "content": "new\\n"}}\n'
        )
        want = {
            "a.py": sub(MOVED["a.py"], "z = 1", "z = 2"),
            "u.py": MOVED["u.py"],
            "n.txt": "1\n2\n",
            "new.txt": "new\n",
        }
        typo = batch.replace(CUT, CUT.replace("def tail", "def tial"))
        first = self.cli("--check", stdin=typo)
        self.assertNotEqual(first.returncode, 0)
        self.assertIn("SEARCH not found. Closest to 'def tial(x):': L12", first.stdout + first.stderr)
        self.assertEqual(self.get(), files)
        for run in ("first", "second"):
            with self.subTest(run):
                proc = self.cli(stdin=batch)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual(self.get(), want)
                self.assertEqual("changed 0" in proc.stdout, run == "second", proc.stdout)
        self.assertEqual(self.cli("undo").returncode, 0)
        self.assertEqual(self.get(), files)

    def test_v2_p10_retry_after_task_2_failed(self) -> None:
        self.put({"a.py": A})
        two = b("a.py", "z = 1\n", "z = 2\n")
        self.run_edit(ADD)
        self.error(b("a.py", "z = 9\n", "z = 2\n"))
        # Run 2 finds task 1 done, and changes the file in task 2 only.
        self.no_change(ADD)
        self.run_edit(two, "2")
        want = sub(ADDED, "z = 1", "z = 2")
        self.assertEqual(self.get()["a.py"], want)
        for run, check in (("2", True), ("3", False), ("3", True)):
            for task in (ADD, two):
                self.no_change(task, run, check=check)
        with self.subTest("with --retry"):
            self.start({"a.py": A})
            tasks = (
                f"<<< @one\n{ADD}>>> @one\n"
                '{"aider_edit": {"@blocks": "one"}}\n{"assert": {"that": ["%s"]}}\n'
            )
            self.assertNotEqual(self.cli(stdin=tasks % "1 == 2").returncode, 0)
            self.assertEqual(self.get()["a.py"], ADDED)
            retry = self.cli("--retry")
            self.assertIn("changed 0", retry.stdout + retry.stderr)
            self.assertEqual(self.get()["a.py"], ADDED)

    def test_v2_p11_same_batch_with_one_more_task(self) -> None:
        one, two = CUT_FIRST, b("e.py", "    a = 1\n", "    a = 2\n")
        self.put({"e.py": EQUAL})
        self.run_edit(one)
        self.no_change(one, "1", check=True)
        self.no_change(one)
        self.run_edit(two, "2")
        want = sub(ONE_LEFT, "a = 1", "a = 2")
        self.assertEqual(self.get()["e.py"], want)
        for run, check in (("2", True), ("3", False), ("3", True)):
            for task in (one, two):
                self.no_change(task, run, check=check)


STUB = f"{TAIL}...\n{TAIL_END}"
COPY = "def t2(x):\n...\n" + TAIL_END


class TestErrors(Sandbox):
    """Each error text of facts.md 4.1, and the text that it suggests."""

    def test_v2_e1_wrong_first_line(self) -> None:
        self.says(
            {"a.py": A},
            b("a.py", f"def tial(x):\n...\n{TAIL_END}", ""),
            "SEARCH not found. Closest to 'def tial(x):': L12 'def tail(x):'",
            fixed=b("a.py", STUB, ""),
            want={"a.py": MOVED["a.py"]},
        )

    def test_v2_e2_wrong_last_line(self) -> None:
        self.says(
            {"a.py": A},
            b("a.py", f"{TAIL}...\n    return q\n", ""),
            "the first lines match at L12, but the last lines are not below them. "
            "Closest to 'return q': L14 'return y'",
            fixed=b("a.py", STUB, ""),
            want={"a.py": MOVED["a.py"]},
        )

    def test_v2_e3_comment_mark(self) -> None:
        for mark in ("    # ... existing code ...\n", "    // ...\n", "    # rest of the code ...\n"):
            with self.subTest(mark):
                self.says(
                    {"a.py": A},
                    b("a.py", TAIL + mark + TAIL_END, ""),
                    "SEARCH not found. To skip lines, write only '...' on the line",
                    fixed=b("a.py", STUB, ""),
                    want={"a.py": MOVED["a.py"]},
                )

    def test_v2_e4_no_line_around_mark(self) -> None:
        for search in (f"{TAIL}...\n", f"...\n{TAIL_END}", "...\n", f"{TAIL}...a\n...b\n{TAIL_END}"):
            with self.subTest(search):
                self.says(
                    {"a.py": A}, b("a.py", search, ""), "write a line before and after each '...'"
                )

    def test_v2_e5_many_places(self) -> None:
        self.says(
            {"t.py": TWO},
            b("t.py", GET, ""),
            "2 matches. Write the path as one of: t.py:2-4, t.py:7-9",
            fixed=b("t.py:7-9", GET, ""),
            want={"t.py": TWO[: TWO.index("class B")] + "class B:\n"},
        )
        self.says(
            {"e.py": f"{SAME}\n" * 7},
            b("e.py", F, ""),
            "7 matches. Write the path as one of: "
            "e.py:1-3, e.py:5-7, e.py:9-11, e.py:13-15, e.py:17-19 ...",
        )

    def test_v2_e6_numbers_do_not_fit(self) -> None:
        want = TWO[: TWO.index("class B")] + "class B:\n"
        self.says(
            {"t.py": TWO},
            b("t.py:99", GET, ""),
            "SEARCH is not at L99. Write the path as one of: t.py:2-4, t.py:7-9",
            fixed=b("t.py:7-9", GET, ""),
            want={"t.py": want},
        )

    def test_v2_e6_limiting_window(self) -> None:
        # Unique match in file: works inside window AND acts with a note even if range drifted.
        self.works({"a.py": A}, b("a.py:10-16", STUB, ""), {"a.py": MOVED["a.py"]})
        self.start({"a.py": A})
        notes = self.run_edit(b("a.py:1-5", STUB, ""), validate=False)["notes"]
        self.assertEqual(self.get()["a.py"], MOVED["a.py"])
        self.assertIn("a.py:12-14: matched outside L1-5 (only match). Wrong? 'aaah undo'", notes)
        self.works({"a.py": A}, b("a.py:99", STUB, ""), {"a.py": MOVED["a.py"]})
        # Multiple matches in file: range disambiguates; ambiguous or missed range errors.
        want = TWO[: TWO.index("class B")] + "class B:\n"
        self.works({"t.py": TWO}, b("t.py:6-10", GET, ""), {"t.py": want})
        self.says(
            {"t.py": TWO},
            b("t.py:1-10", GET, ""),
            "2 matches. Write the path as one of: t.py:2-4, t.py:7-9",
            fixed=b("t.py:6-10", GET, ""),
            want={"t.py": want},
        )
        self.says(
            {"t.py": TWO},
            b("t.py:20-30", GET, ""),
            "SEARCH is not at L20-30. Write the path as one of: t.py:2-4, t.py:7-9",
            fixed=b("t.py:6-10", GET, ""),
            want={"t.py": want},
        )
        # Neighbor chunk narrows a 2-match file to 1 unique valid range, rescuing a drifted range.
        both = b("t.py:20-30", GET, "") + b("t.py", "class B:\n    def get(cls):\n...\n        return x\n", "class B:\n")
        self.works({"t.py": TWO}, both, {"t.py": "class A:\n\nclass B:\n"})

    def test_v2_fully_constrained_relaxations(self) -> None:
        # 1. Trailing/leading no-op '...name' (identical at the same edge of SEARCH and REPLACE).
        src = "def a():\n    x = 1\n    return x\n\ndef b():\n    y = 2\n    return y\n"
        chunk = b(
            "a.py",
            "def a():\n...a_body\ndef b():\n...b_body\n",
            "def a2():\n...a_body\ndef b2():\n...b_body\n",
        )
        self.works({"a.py": src}, chunk, {"a.py": sub(sub(src, "def a", "def a2"), "def b", "def b2")})
        # Leading no-op '...name' works too.
        lead = b("a.py", "...head\n    return y\n", "...head\n    return y + 1\n")
        self.works({"a.py": src}, lead, {"a.py": sub(src, "return y", "return y + 1")})
        # Unframed delete or move still errors.
        self.says({"a.py": src}, b("a.py", "def b():\n...b_body\n", ""), "write a line before and after each '...'")
        # 2. Uniform indent shift on a chunk containing '...body'.
        indented = "class C:\n    def run(self):\n        x = 1\n        return x\n"
        shifted = b(
            "c.py",
            "def run(self):\n...body\n    return x\n",
            "def run(self):\n...body\n    return x + 1\n",
        )
        self.works({"c.py": indented}, shifted, {"c.py": sub(indented, "return x", "return x + 1")})
        # 3. Markdown code fence outside a chunk and trailing colon on path:START-END:.
        fenced = "a.py:1-3:\n```python\n<<<<<<< SEARCH\ndef a():\n=======\ndef a2():\n>>>>>>> REPLACE\n```\n"
        self.works({"a.py": src}, fenced, {"a.py": sub(src, "def a", "def a2")})
        # 4. Same-chunk named capture with a deleted line before or after '...name'.
        imports = "import a\nimport b\nimport c\nimport d\n"
        del_before = b("i.py", "import a\n...mid\nimport d\n", "...mid\nimport e\n")
        self.start({"i.py": imports})
        notes = self.run_edit(del_before)["notes"]
        self.assertEqual(self.get()["i.py"], "import b\nimport c\nimport e\n")
        self.assertIn("i.py: deleted 'import a' before '...mid'. Wrong? 'aaah undo'", notes)
        self.works({"i.py": imports}, del_before, {"i.py": "import b\nimport c\nimport e\n"})
        del_both = b("i.py", "import a\n...mid\nimport d\n", "...mid\n")
        self.works({"i.py": imports}, del_both, {"i.py": "import b\nimport c\n"})
        # 5. Tabs <-> spaces uniform indent repair on plain and '...' chunks.
        go_src = "func run() {\n\tif ok {\n\t\tx = 1\n\t\ty = 2\n\t}\n}\n"
        go_chunk = b(
            "g.go",
            "    if ok {\n...body\n    }\n",
            "    if ok {\n...body\n        z = 3\n    }\n",
        )
        self.works(
            {"g.go": go_src},
            go_chunk,
            {"g.go": "func run() {\n\tif ok {\n\t\tx = 1\n\t\ty = 2\n\t\tz = 3\n\t}\n}\n"},
        )
        # 6. Two chunks sharing an unchanged literal boundary line succeed.
        adj = "def a():\n    return 1\n\ndef b():\n    return 2\n"
        shared = (
            b("s.py", "def a():\n    return 1\n\ndef b():\n", "def a():\n    return 10\n\ndef b():\n")
            + b("s.py", "def b():\n    return 2\n", "def b():\n    return 20\n")
        )
        self.works({"s.py": adj}, shared, {"s.py": "def a():\n    return 10\n\ndef b():\n    return 20\n"})
        # 7. Trailing whitespace drift on a unique line matches and preserves unchanged trailing spaces.
        trail = "a = 1  \nb = 2  \n"
        self.start({"t.md": trail})
        notes = self.run_edit(b("t.md", "a = 1\nb = 2\n", "a = 1\nb = 3\n"), validate=False)["notes"]
        self.assertEqual(self.get()["t.md"], "a = 1  \nb = 3\n")
        self.assertIn("t.md:1-2: matched ignoring trailing spaces. Wrong? 'aaah undo'", notes)
        # 8. Inherited path missing SEARCH hints at missing file header.
        self.start({"a.py": src})
        err = self.error(
            "a.py\n<<<<<<< SEARCH\ndef a():\n=======\ndef a2():\n>>>>>>> REPLACE\n\n"
            "<<<<<<< SEARCH\nmissing_in_a = 1\n=======\nmissing_in_a = 2\n>>>>>>> REPLACE\n"
        )
        self.assertIn("inherited path from chunk #1; add the file path above this chunk", err)
        # 9. JS spread '...base' added in REPLACE while another chunk uses bare '...' delete.
        js_src = "const o = {\n  a: 1\n}\n"
        both_js = (
            b("a.py", "def a():\n...\n    return x\n", "")
            + b("o.js", "const o = {\n  a: 1\n}\n", "const o = {\n  a: 1,\n  ...base\n}\n")
        )
        self.works(
            {"a.py": src, "o.js": js_src},
            both_js,
            {"a.py": "\ndef b():\n    y = 2\n    return y\n", "o.js": "const o = {\n  a: 1,\n  ...base\n}\n"},
        )
        # 10. Long verbatim failing SEARCH (>=10 lines) hints to skip middle with '...'.
        long_src = "".join(f"line_{i} = {i}\n" for i in range(15))
        long_bad = "".join(f"line_{i} = {i}\n" for i in range(12)).replace("line_5 = 5", "line_5 = 999")
        self.start({"long.py": long_src})
        long_err = self.error(b("long.py", long_bad, ""))
        self.assertIn("for long chunks, keep first and last lines and skip the middle with '...'", long_err)

    def test_v2_skip_ends_at_the_first_match(self) -> None:
        """The text decides, not the code: a skip can go over a `def` line."""
        chunk = b("a.py", f"{LOAD}...\n        config = 2\n{LOAD_END}", "")
        self.works({"a.py": A}, chunk, {"a.py": "class C:\n" + A[A.index(f"\n{TAIL}") :]})
        self.start({"a.py": A})
        self.assertEqual(
            self.run_edit(chunk, validate=False)["notes"], ["a.py:3-8: '...' deleted 6 lines. Wrong? 'aaah undo'"]
        )

    def test_v2_e8_new_file_with_numbers(self) -> None:
        self.says(
            {"a.py": A},
            b("logs:1", "", "x\n"),
            "a new file cannot have line numbers. If the name is 'logs:1', use copy",
        )

    def test_v2_e9_two_bare_marks(self) -> None:
        old, new = "        config = {}\n", "        config = dict()\n"
        chunk = f"{LOAD}...\n{old}...\n{LOAD_END}"
        named = f"{LOAD}...a\n{old}...b\n{LOAD_END}"
        self.says(
            {"a.py": A},
            b("a.py", chunk, sub(chunk, old, new)),
            "2 '...' in SEARCH. Name the ones you paste: '...a', '...b'; "
            "name the others '...deleted'",
            fixed=b("a.py", named, sub(named, old, new)),
            want={"a.py": sub(A, "{}", "dict()")},
        )

    def test_v2_e10_bare_pasted_twice(self) -> None:
        self.works(
            {"a.py": A},
            b("a.py", STUB, STUB + COPY),
            {"a.py": sub(A, TAIL_ALL, TAIL_ALL + sub(TAIL_ALL, "tail", "t2"))},
        )

    def test_v2_e11_bare_move(self) -> None:
        move = b("a.py", STUB, "") + b("u.py", "import os\n", f"import os\n{STUB}")
        files = {"a.py": A, "u.py": "import os\n"}
        self.says(
            files,
            move,
            "this chunk did not capture '...', and a.py would lose its skipped text. "
            "Use '...body' in both places to move it, or '...deleted' in SEARCH to delete it",
            fixed=move.replace("...", "...body"),
            want=MOVED,
        )
        self.works(
            files,
            move.replace("...", "...deleted", 1),
            {"a.py": MOVED["a.py"], "u.py": f"import os\n{STUB}"},
        )

    def test_v2_e12_name_not_pasted(self) -> None:
        self.says(
            {"a.py": A},
            CUT,
            "'...body' is never pasted. Write it in a REPLACE, "
            "or use '...deleted' in SEARCH to delete it",
            fixed=CUT.replace("...body", "...deleted"),
            want={"a.py": MOVED["a.py"]},
        )

    def test_v2_e13_name_captured_twice(self) -> None:
        # Independent chunks that each capture and paste '...a' locally succeed.
        one = b("a.py", STUB, STUB).replace("...", "...a")
        load = f"{LOAD}...a\n{LOAD_END}"
        new = sub(load, "load", "load2")
        self.works({"a.py": A}, one + b("a.py", load, new), {"a.py": sub(A, "load", "load2")})
        # Same chunk capturing '...a' twice is ambiguous and errors.
        dup_in_one = b("a.py", f"{LOAD}...a\n        return config\n...a\n{TAIL_END}", "")
        self.says({"a.py": A}, dup_in_one, "'...a' is captured 2 times. Use another name")
        # Two external cuts of '...a' pasted into a third chunk are ambiguous and error.
        cut_load = b("a.py", load, "")
        cut_tail = b("a.py", f"{TAIL}...a\n{TAIL_END}", "")
        paste_u = b("u.py", "import os\n", f"import os\n{TAIL}...a\n{TAIL_END}")
        self.says(
            {"a.py": A, "u.py": "import os\n"},
            cut_load + cut_tail + paste_u,
            "'...a' is captured 2 times. Use another name",
            fixed=cut_load.replace("...a", "...deleted") + cut_tail + paste_u,
            want={"a.py": sub(sub(A, LOAD_ALL, ""), TAIL_ALL, ""), "u.py": "import os\n" + TAIL_ALL},
        )

    def test_v2_e14_wrong_paste_kind(self) -> None:
        self.says(
            {"m.md": TABLE},
            b("m.md", "| a | long ...r\n", "...r\n"),
            "'...r' is the rest of a line; write it after the start of that line",
            fixed=b("m.md", "| a | long ...r\n", "| a | short ...r\n"),
            want={"m.md": sub(TABLE, "long", "short")},
        )
        self.says(
            {"a.py": A},
            b("a.py", f"{TAIL}...a\n{TAIL_END}", f"{TAIL}    q = ...a\n{TAIL_END}"),
            "'...a' is whole lines; write it alone on a line",
        )

    def test_v2_e15_skip_over_real_mark(self) -> None:
        self.says(
            {"s.md": STORY},
            b("s.md", "long\n...\nthe end\n", ""),
            "'...' skips L2-4, and L3 is a real '...'. "
            "Name the skip: '...body' to paste it, '...deleted' to delete it",
            fixed=b("s.md", "long\n...deleted\nthe end\n", ""),
            want={"s.md": ""},
        )
        keep = b("s.md", "long\n...body\nthe end\n", "short\n...body\nthe end\n")
        self.works({"s.md": STORY}, keep, {"s.md": sub(STORY, "long", "short")})

    def test_v2_e16_line_lost_named(self) -> None:
        bad = PASTE.replace(f"{TAIL}...", "...")
        self.says(
            {"a.py": A, "u.py": "import os\n"},
            CUT + bad.replace("import os\n...", "import os\n\n..."),
            "'def tail(x):' would be lost. Write it, or a new line, before '...body' in REPLACE",
            fixed=CUT + PASTE,
            want=MOVED,
        )

    def test_v2_e17_line_lost_bare(self) -> None:
        self.says(
            {"a.py": A},
            b("a.py", STUB, f"{TAIL}...\n"),
            "'return y' would be lost. Write it, or a new line, after '...' in REPLACE. "
            "For a real '...', use '...deleted' in SEARCH",
            fixed=b("a.py", STUB, f"{TAIL}...\n    return 0\n"),
            want={"a.py": sub(A, "return y", "return 0")},
        )
        self.works(
            {"a.py": A},
            b("a.py", STUB.replace("...", "...deleted"), f"{TAIL}    ...\n"),
            {"a.py": sub(A, TAIL_ALL, f"{TAIL}    ...\n")},
        )

    def test_v2_e18_overlap(self) -> None:
        # Chunks sharing only an unchanged boundary line succeed.
        one = b("a.py", f"{TAIL}    y = x\n", "def t2(x):\n    y = x\n")
        two = b("a.py", f"    y = x\n{TAIL_END}", "    y = x\n    return 0\n")
        self.works(
            {"a.py": A},
            one + two,
            {"a.py": sub(A, TAIL_ALL, "def t2(x):\n    y = x\n    return 0\n")},
        )
        # Chunks that both modify the same line still error.
        bad1 = b("a.py", f"{TAIL}    y = x\n", "def t2(x):\n    y = 1\n")
        bad2 = b("a.py", f"    y = x\n{TAIL_END}", "    y = 2\n    return 0\n")
        self.says(
            {"a.py": A},
            bad1 + bad2,
            "a.py: chunks #1 (L12-13) and #2 (L13-14) overlap. Write them as one chunk",
            fixed=b("a.py", TAIL_ALL, "def t2(x):\n    y = 2\n    return 0\n"),
            want={"a.py": sub(A, TAIL_ALL, "def t2(x):\n    y = 2\n    return 0\n")},
        )
        self.start({"a.py": A})
        new = b("n.py", "", "a = 1\n") + b("n.py", "", "b = 1\n")
        self.assertIn("chunks #1 and #2 create the same file", self.error(new))

    def test_v2_e19_quotes_earlier_chunk(self) -> None:
        one = b("a.py", TAIL, "def t3(x):\n")
        text = (
            "SEARCH not found. It quotes an earlier chunk, but SEARCH sees the file "
            "before this task. Quote the old text, or join the chunks"
        )
        for search in (f"def t3(x):\n...\n{TAIL_END}", "def t3(x):\n    y = x\n"):
            with self.subTest(search):
                self.says({"a.py": A}, one + b("a.py", search, "q = 1\n"), text)
        self.works(
            {"a.py": A}, b("a.py", STUB, "q = 1\n"), {"a.py": sub(A, TAIL_ALL, "q = 1\n")}
        )

    def test_v2_e20_already_applied(self) -> None:
        self.put({"a.py": A})
        two = b("a.py", "z = 1\n", "z = 2\n")
        self.run_edit(two)
        self.put({"a.py": sub(A, "z = 1", "z = 3")})
        got = self.error(two, "2").split("\n")[0]
        self.assertEqual(
            got,
            "chunk #1: a.py: chunk already applied, and the file changed since. "
            "Remove the chunk; to apply it again, add a line to SEARCH",
        )

    def test_v2_e21_replace_already_there(self) -> None:
        more = b("u.py", "import os\n", "import os\nimport re\n")
        self.says(
            {"u.py": "import os\nimport re\nq = 1\n"},
            more,
            "REPLACE is already at L1. Remove the chunk; to add it again, add a line to SEARCH",
            fixed=b("u.py", "import re\nq = 1\n", "import re\nimport re\nq = 1\n"),
            want={"u.py": "import os\nimport re\nimport re\nq = 1\n"},
        )

    def test_v2_e22_moved_text_missing(self) -> None:
        self.put({"a.py": A, "u.py": "import os\n"})
        self.run_edit(CUT + PASTE)
        self.put({"u.py": "import os\n"})
        self.assertEqual(
            self.error(CUT + PASTE, "2").split("\n")[0],
            "chunk #2: u.py: '...body' was already moved, but it is not here. "
            "Run 'aaah undo', then send the batch again",
        )
        apply_undo()
        self.run_edit(CUT + PASTE, "3")
        self.assertEqual(self.get(), MOVED)

    def test_v2_e23_tabs_and_spaces(self) -> None:
        new = "func a() {\n  if ok {\n%s...body\n  }\n}\n"
        old = "func a() {\n...body\n}\n"
        self.says(
            {"g.go": GO},
            b("g.go", old, new % "    "),
            "'...body' holds lines that start with tabs. "
            "Indent the mark in the same way, or write the lines",
            fixed=b("g.go", old, new % "\t\t"),
            want={
                "g.go": sub(
                    GO,
                    "\tx()\n\tif y {\n\t\tz()\n\t}\n",
                    "  if ok {\n\t\tx()\n\t\tif y {\n\t\t\tz()\n\t\t}\n  }\n",
                )
            },
        )

    def test_v2_middle_line_is_the_first_match(self) -> None:
        text = "def f():\n    a = 1\n    x = 1\n    b = 1\n    x = 1\n    c = 1\n    return a\n"
        chunk = "def f():\n...a\n    x = 1\n...b\n    return a\n"
        self.works({"a.py": text}, b("a.py", chunk, sub(chunk, "x = 1", "x = 2")), {"a.py": sub(text, "x = 1", "x = 2")})

    def test_v2_e25_name_not_captured(self) -> None:
        self.says(
            {"a.py": A},
            b("a.py", STUB, f"def t2(x):\n...body\n{TAIL_END}"),
            "'...body' is not captured. Name the skip '...body' in SEARCH too, "
            "or '...deleted' to delete it",
            fixed=b("a.py", STUB, COPY).replace("...", "...body"),
            want={"a.py": sub(A, "tail", "t2")},
        )
        self.start({"a.py": A})
        gone = STUB.replace("...", "...deleted")
        self.assertIn("'...deleted' cannot be pasted. Use another name", self.error(b("a.py", gone, gone)))


class TestNotesAndOldErrors(Sandbox):
    def notes(self, files: dict[str, str], chunks: str, run: str = "1") -> list[str]:
        self.start(files)
        return self.run_edit(chunks, run, validate=False).get("notes", [])

    def test_v2_n1_note_uncaptured_mark(self) -> None:
        head = "a.py: wrote "
        tail = " as text. To paste, capture it with '...name' in SEARCH"
        for new, line in (
            (f"{TAIL}    ...\n", "'...'"),
            (f"{TAIL}    # ... rest\n{TAIL_END}", "'# ... rest'"),
        ):
            with self.subTest(line):
                self.assertEqual(self.notes({"a.py": A}, b("a.py", TAIL_ALL, new)), [head + line + tail])
                self.assertEqual(self.get()["a.py"], sub(A, TAIL_ALL, new))
        clean = b("a.py", "z = 1\n", "z = 2\n") + b("n.py", "", "def f():\n    ...\n")
        self.assertEqual(self.notes({"a.py": A}, clean), [])

    def test_v2_n2_note_skipped_range(self) -> None:
        files = {"a.py": A, "u.py": "import os\n", "m.md": TABLE}
        for chunks, note in (
            (CUT + PASTE, "a.py:13-13: '...body' moved 1 line"),
            (ADD, "a.py:13-13: '...body' kept 1 line"),
            (b("a.py", STUB, ""), "a.py:13-13: '...' deleted 1 line"),
            (b("a.py", STUB, COPY), "a.py:13-13: '...' kept 1 line"),
            (b("m.md", "| a | ...\n", "| z | ...\n"), "m.md:2: '...' kept 14 characters"),
        ):
            with self.subTest(note):
                self.assertEqual(self.notes(files, chunks), [f"{note}. Wrong? 'aaah undo'"])
                again = self.run_edit(chunks, "1", check=True)
                self.assertEqual(again["notes"], [])

    def test_v2_n3_note_indentation(self) -> None:
        paste = b("a.py", "class C:\n", "class C:\n    def tail(self, x):\n        ...body\n        return y\n")
        note = "a.py: '...body' indented from 4 to 8. Wrong? 'aaah undo'"
        self.assertIn(note, self.notes({"a.py": A}, CUT + paste))

    def test_v2_t1_many_places_old_text(self) -> None:
        self.says(
            {"t.py": TWO},
            b("t.py", LOAD_END.replace("config", "x"), "        return 9\n"),
            "2 matches. Write the path as one of: t.py:4-4, t.py:9-9",
            fixed=b("t.py:4-4", "        return x\n", "        return 9\n"),
            want={"t.py": sub(TWO, "return x", "return 9")},
        )

    def test_v2_t2_not_found_keeps_diff(self) -> None:
        self.put({"a.py": A})
        got = self.error(b("a.py", f"{TAIL}    y = q\n{TAIL_END}", "q = 1\n"))
        self.assertEqual(got.split("\n")[0], "chunk #1: a.py: SEARCH not found.")
        self.assertIn("-    y = q\n+    y = x\n", got)

    def test_v2_t3_part_of_a_line(self) -> None:
        self.says(
            {"m.md": TABLE},
            b("m.md", "long text\n", "short\n"),
            "SEARCH is a part of L2. Write the full line, or use text_replace",
            fixed=b("m.md", "| a | long text here\n", "| a | short here\n"),
            want={"m.md": sub(TABLE, "long text", "short")},
        )

    def test_v2_t4_file_exists(self) -> None:
        self.says(
            {"a.py": A},
            b("a.py", "", "q = 1\n"),
            "file already exists; provide SEARCH lines to edit it",
        )

    def test_v2_t5_one_last_line(self) -> None:
        self.put({"a.py": A})
        bad = b("a.py", "no = 1\n", "") + b("a.py", f"{TAIL}...\n    return q\n", "")
        got = self.error(bad)
        self.assertIn("chunk #1: a.py: SEARCH not found.", got)
        self.assertIn("chunk #2: a.py: the first lines match at L12", got)
        self.assertEqual(got.split("\n")[-1], LAST_LINE)
        batch = (
            f"<<< @one\n{bad}>>> @one\n"
            '{"aider_edit": {"@blocks": "one"}}\n'
            '{"copy": {"dest": "n1.txt", "content": "1\\n"}}\n'
            '{"copy": {"dest": "n2.txt", "content": "2\\n"}}\n'
        )
        proc = self.cli(stdin=batch)
        out = proc.stdout + proc.stderr
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(out.count(LAST_LINE), 1, out)
        self.assertIn("t2 to t3 did not run; saved ", out)
        self.assertIn("aaah --retry --from-failed", out)
        one_only = f"<<< @one\n{bad}>>> @one\n" + '{"aider_edit": {"@blocks": "one"}}\n'
        proc1 = self.cli(stdin=one_only)
        out1 = proc1.stdout + proc1.stderr
        self.assertNotEqual(proc1.returncode, 0)
        self.assertNotIn("--retry", out1)
        self.assertNotIn("saved ", out1)


ONE_BLOCK = f"{LOAD}...a\n        config = {{}}\n...b\n{LOAD_END}"
METHOD = "    def tail(self, x):\n        y = x\n        return y\n"
AS_METHOD = b(
    "a.py", "class C:\n", "class C:\n    def tail(self, x):\n        ...body\n        return y\n"
)
BODY = "...body\n"
WORKS: dict[str, tuple[str, dict[str, str]]] = {
    "delete": (b("a.py", f"{LOAD}...\n{LOAD_END}", ""), {"a.py": sub(A, LOAD_ALL, "")}),
    "rename and keep": (
        b("a.py", f"{LOAD}...\n{LOAD_END}", f"    def load2(self):\n...\n{LOAD_END}"),
        {"a.py": sub(A, "load", "load2")},
    ),
    "add a line first": (ADD, {"a.py": ADDED}),
    "add a line last": (
        b("a.py", f"{LOAD}...\n{LOAD_END}", f"{LOAD}...\n        log()\n{LOAD_END}"),
        {"a.py": sub(A, LOAD_END, f"        log()\n{LOAD_END}")},
    ),
    "two marks around one line": (
        b("a.py", ONE_BLOCK, sub(ONE_BLOCK, "{}", "dict()")),
        {"a.py": sub(A, "{}", "dict()")},
    ),
    "swap two functions": (
        b(
            "a.py",
            f"{LOAD}...a\n{LOAD_END}\n    def other(self):\n...b\n{LOAD_END}\n{TAIL}",
            f"    def other(self):\n...b\n{LOAD_END}\n{LOAD}...a\n{LOAD_END}\n{TAIL}",
        ),
        {
            "a.py": "class C:\n    def other(self):\n        config = 2\n        return config\n\n"
            + LOAD_ALL
            + A[A.index(f"\n{TAIL}") :]
        },
    ),
    "move to a file": (CUT + PASTE, MOVED),
    "move to a new file": (
        CUT + b("n.py", "", f"{TAIL}...body\n{TAIL_END}"),
        {"a.py": MOVED["a.py"], "n.py": TAIL_ALL},
    ),
    "move with a new first line": (
        CUT + PASTE.replace("tail", "tail2"),
        {"a.py": MOVED["a.py"], "u.py": MOVED["u.py"].replace("tail", "tail2")},
    ),
    "paste before cut": (PASTE + CUT, MOVED),
    "function to method": (
        CUT + AS_METHOD,
        {"a.py": sub(MOVED["a.py"], "class C:\n", f"class C:\n{METHOD}")},
    ),
    "method to function": (
        b("a.py", f"{LOAD}        ...body\n{LOAD_END}", "")
        + b("u.py", "import os\n", "import os\ndef load():\n    ...body\n    return config\n"),
        {
            "a.py": sub(A, LOAD_ALL, ""),
            "u.py": "import os\ndef load():\n    # read it\n    config = {}\n"
            "    config['a'] = 1\n    return config\n",
        },
    ),
    "nested lines, a blank line, a string at column 0": (
        b("x.py:3-11", f"def g(x):\n{BODY}    return x\n", "")
        + b("x.py", "class K:\n", f"class K:\n    def g(self, x):\n        {BODY}        return x\n"),
        {
            "x.py": "class K:\n    def g(self, x):\n        if x:\n            x = 1\n\n"
            '        s = """\nraw\n          in\n"""\n        return x\n    k = 0\n'
        },
    ),
    "tabs": (
        b("g.go", f"func a() {{\n{BODY}}}\n", f"func a() {{\n\tif ok {{\n\t\t{BODY}\t}}\n}}\n"),
        {
            "g.go": "func a() {\n\tif ok {\n\t\tx()\n\t\tif y {\n\t\t\tz()\n\t\t}\n\t}\n}\n"
            "\nfunc b() {\n\tq()\n}\n"
        },
    ),
    "path:START": (b("t.py:7", GET, ""), {"t.py": TWO[: TWO.index("class B")] + "class B:\n"}),
    "path:START-END": (b("t.py:7-9", GET, ""), {"t.py": TWO[: TWO.index("class B")] + "class B:\n"}),
    "path:LINE:COLUMN": (
        b("t.py:4:9", "        return x\n", "        return 9\n"),
        {"t.py": sub(TWO, "return x", "return 9")},
    ),
    "path:L2-L4": (b("t.py:L2-L4", GET, ""), {"t.py": "class A:\n" + TWO[TWO.index("\nclass B") :]}),
    "one of two equal functions": (CUT_FIRST, {"e.py": ONE_LEFT}),
    "common last line": (
        b("a.py", f"    def other(self):\n...\n{LOAD_END}", ""),
        {"a.py": sub(A, "    def other(self):\n        config = 2\n        return config\n", "")},
    ),
    "last line is }": (b("g.go", "func a() {\n...\n}\n", ""), {"g.go": GO[GO.index("\nfunc b") :]}),
    "two methods with a range": (
        b("a.py:2-10", f"{LOAD}...\n{LOAD_END}", ""),
        {"a.py": "class C:\n" + A[A.index(f"\n{TAIL}") :]},
    ),
    "long lines, delete": (
        b("m.md", "| a | lo...\n...\n| c | mo...\n", ""),
        {"m.md": "head\nend\n"},
    ),
    "long line, new start": (
        b("m.md", "| a | long ...\n", "| a | short ...\n"),
        {"m.md": sub(TABLE, "long", "short")},
    ),
    "long line, longer start": (
        b("m.md", "| a | long ...\n", "| a | long long ...\n"),
        {"m.md": sub(TABLE, "long", "long long")},
    ),
    "real mark replaced": (
        b("s.md", "long long ago\n...\n", "long long ago\nonce\n"),
        {"s.md": sub(STORY, "...", "once")},
    ),
    "real mark kept": (
        b("s.md", "long long ago\n...\n", "long long ago\nnew\n...\n"),
        {"s.md": sub(STORY, "...", "new\n...")},
    ),
    "real mark added": (
        b("s.md", "there was a king\n", "there was a king\n...\n"),
        {"s.md": sub(STORY, "king\n", "king\n...\n")},
    ),
    "JavaScript ...base": (
        b("o.js", "  ...base\n", "  ...other\n"),
        {"o.js": sub(FILES["o.js"], "base", "other")},
    ),
    "stub, one line": (
        b("a.py", STUB, "def tail(x): ...\n"),
        {"a.py": sub(A, TAIL_ALL, "def tail(x): ...\n")},
    ),
    "stub, two lines": (
        b("a.py", STUB.replace("...", "...deleted"), f"{TAIL}    ...\n"),
        {"a.py": sub(A, TAIL_ALL, f"{TAIL}    ...\n")},
    ),
    "stub, full SEARCH": (
        b("a.py", TAIL_ALL, f"{TAIL}    ...\n"),
        {"a.py": sub(A, TAIL_ALL, f"{TAIL}    ...\n")},
    ),
    "skip in a file with a real mark": (
        b("p.py", "def real(x):\n...\n    return x\n", ""),
        {"p.py": FILES["p.py"][: FILES["p.py"].index("def real")]},
    ),
    "plain and skip in one file": (
        b("a.py", "z = 1\n", "z = 2\n") + b("a.py", STUB, COPY),
        {"a.py": sub(sub(A, "z = 1", "z = 2"), "tail", "t2")},
    ),
    "two chunks that touch": (
        b("a.py", TAIL, "def t2(x):\n") + b("a.py", "    y = x\n", "    y = x + 1\n"),
        {"a.py": sub(sub(A, "tail", "t2"), "y = x", "y = x + 1")},
    ),
    "a move and a stub": (
        b("a.py", STUB, "") + b("u.py", "import os\n", "import os\ndef q():\n    ...\n"),
        {"a.py": MOVED["a.py"], "u.py": "import os\ndef q():\n    ...\n"},
    ),
}
ERRORS = {
    "bare move": b("a.py", STUB, "") + b("u.py", "import os\n", f"import os\n{STUB}"),
    "paste with no line on one side": b("a.py", STUB, f"...\n{TAIL_END}"),
    "only the paste": CUT + b("u.py", "import os\n", "import os\n...body\n"),
    "name never pasted": CUT,
    "typo in the name": ADD.replace("...body", "...bdy", 1),
    "last line of the next function": b("a.py", f"{LOAD}...\n        config = 2\n{LOAD_END}", ""),
    "two places": b("t.py", GET, ""),
    "two equal functions": b("e.py", F, ""),
    "numbers do not fit": b("t.py:99", GET, ""),
    "verbatim here, skip there": b("doc.py", "def h(x):\n...\n    return x\n", ""),
    "skip over a real mark": b("s.md", "long\n...\nthe end\n", ""),
    "old text above a real mark": b("s.md", "long\n...\nthere was a king\n", "long\n"),
    "two bare marks, pasted": b("a.py", ONE_BLOCK, ONE_BLOCK).replace("...a", "...").replace("...b", "..."),
    "rest of a line as whole lines": b("m.md", "| a | long ...r\n", "...r\n"),
    "spaces for tabs": b("g.go", f"func a() {{\n{BODY}}}\n", f"func a() {{\n    {BODY}}}\n"),
    "comment mark": b("a.py", f"{TAIL}    # ...\n{TAIL_END}", ""),
    "no last line": b("a.py", f"{TAIL}...\n", ""),
    "wrong first line": b("a.py", f"def tial(x):\n...\n{TAIL_END}", ""),
    "wrong last line": b("a.py", f"{TAIL}...\n    return q\n", ""),
    "quotes an earlier chunk": b("a.py", TAIL, "def t3(x):\n")
    + b("a.py", f"def t3(x):\n...\n{TAIL_END}", ""),
    "overlap, same line": b("a.py", "z = 1\n", "z = 2\n") + b("a.py", "z = 1\n", "z = 3\n"),
    "overlap, skipped line": b("a.py", "    y = x\n", "    y = 2\n") + b("a.py", STUB, COPY),
    "new file with numbers": b("logs:1", "", "x\n"),
}


class TestCutLine(Sandbox):
    """A SEARCH line with no '...' matches a longer file line by its start."""

    def edit(self, files: str, chunk: str) -> tuple[str, list[str]]:
        self.start({"m.md": files})
        try:
            notes = self.run_edit(chunk, validate=False)["notes"]
        except FastEditError as exc:
            return str(exc).split("\n")[0], []
        return self.get()["m.md"], notes

    def test_v2_cut_line_without_mark(self) -> None:
        new = "PREFIX This is a very long long long long line with many thing NEW SUFFIX\n"
        got = self.edit(LONG, b("m.md", SHORT_START, new))
        note = "m.md:2 matched by its start, accepted for now. Next time, end a cut line with ..."
        self.assertEqual(got, (sub(LONG, f"{SHORT_START[:-1]} with many thing", new[:-1]), [note]))
        self.no_change(b("m.md", SHORT_START, new), "1", check=True)
        self.no_change(b("m.md", SHORT_START, new))

    def test_v2_cut_line_kept_in_replace(self) -> None:
        text, notes = self.edit(LONG, b("m.md", f"x = 1\n{SHORT_START}", f"x = 10\n{SHORT_START}"))
        self.assertEqual(text, sub(LONG, "x = 1", "x = 10"))
        self.assertIn("m.md:2 matched by its start, kept the rest of the line. Wrong? 'aaah undo'", notes)
        rest = f"{SHORT_START[:-1]}...rest\n"
        text, _ = self.edit(LONG, b("m.md", f"x = 1\n{rest}", f"x = 10\n{rest}"))
        self.assertEqual(text, sub(LONG, "x = 1", "x = 10"))

    def test_v2_cut_line_too_short_or_twice(self) -> None:
        text, _ = self.edit("x = 10\nz = 2\n", b("m.md", "x = 1\nz = 2\n", "x = 2\nz = 2\n"))
        self.assertEqual(text, "chunk #1: m.md: SEARCH not found.")
        text, _ = self.edit(LONG + LONG, b("m.md", SHORT_START, "new\n"))
        self.assertIn("2 matches. Write the path as one of: m.md:2-2, m.md:5-5", text)
        text, _ = self.edit(LONG + LONG, b("m.md:5-5", SHORT_START, "new\n"))
        self.assertEqual(text, LONG + sub(LONG, f"{SHORT_START[:-1]} with many thing", "new"))


class TestContract(Sandbox):
    def test_v2_works(self) -> None:
        for name, (chunks, want) in WORKS.items():
            with self.subTest(name):
                self.works(FILES, chunks, want)
                after = self.get()
                # After a later edit, a second run changes nothing: done, or an error.
                self.put({path: after[path] + "# later\n" for path in want})
                later = self.get()
                with contextlib.suppress(FastEditError):
                    self.run_edit(chunks, "3")
                self.assertEqual(self.get(), later)
                # After `aaah undo` the same batch works again.
                self.put(after)
                apply_undo()
                self.assertEqual(self.get(), FILES)
                self.run_edit(chunks, "4", validate=False)
                self.assertEqual(self.get(), after)
                # `git checkout` gives the old bytes back, and the record stays.
                self.put(FILES)
                self.run_edit(chunks, "5", validate=False)
                self.assertEqual(self.get(), after)

    def test_v2_works_many_tasks(self) -> None:
        x = b("a.py", "z = 1\n", "z = 2\n")
        y = b("a.py", "z = 2\n", "z = 1\n")
        self.put({"a.py": A})
        for run, (chunks, end) in enumerate(((x, 2), (y, 1), (x, 2))):
            self.assertEqual(self.run_edit(chunks, str(run))["changed"], 1)
            self.assertEqual(self.get()["a.py"], sub(A, "z = 1", f"z = {end}"))

    def test_v2_errors_write_nothing(self) -> None:
        for name, chunks in ERRORS.items():
            with self.subTest(name):
                self.start(FILES)
                got = self.error(chunks)
                self.assertTrue(got.endswith(LAST_LINE), got)
                self.assertEqual(list_undo(), [])

    def test_v2_examples(self) -> None:
        text = (ROOT / "goals" / "aider_edit_v2" / "facts.md").read_text(encoding="utf-8")
        part = text[text.index("### 1.1") : text.index("### 1.3")]
        examples = [x for x in re.findall(r"```text\n(.*?)```", part, re.S) if "SEARCH" in x]
        self.assertEqual(len(examples), 7)
        load = 'def load(path):\n    # open it\n    data = read(path)\n    config = data["a"]\n'
        get = "    def get_instance(cls):\n        cls.one = cls.one or cls()\n        return cls.one\n"
        traps = "| **`ansible.posix.patch` traps** | Requires a", "| **Pre-trained module name collision** | Overriding b"
        head = "\n" * 19 + "def run_build(args):\n    err = build(args)\n" + "\n" * 23
        rows = "def render(rows):\n"
        kept = load.replace("load(", "load_config(").replace("read(", "parse(") + "    return data\n"
        cases: list[tuple[dict[str, str], dict[str, str]]] = [
            ({"pkg/cli.py": f"{head}    return err\n"}, {"pkg/cli.py": f'{head}    return f"build: {{err}}"\n'}),
            (
                {"pkg/report.py": f'{rows}    out = []\n    return "\\n".join(out)\n'},
                {"pkg/report.py": f"{rows}    return format_rows(rows)\n"},
            ),
            ({"pkg/cli.py": f"{load}    return data\n"}, {"pkg/cli.py": kept}),
            (
                {"pkg/cli.py": f"{load}    return config\n", "pkg/loader.py": "class Loader:\n    k = 1\n"},
                {
                    "pkg/cli.py": "",
                    "pkg/loader.py": "class Loader:\n    def load(self, path):\n        # open it\n"
                    '        data = read(path)\n        config = data["a"]\n        return config\n    k = 1\n',
                },
            ),
            (
                {"pkg/models.py": f"class A:\n{get}\nclass B:\n{get}"},
                {"pkg/models.py": f"class A:\n{get}\nclass B:\n"},
            ),
            ({"docs/traps.md": f"# T\n{traps[0]}\n| x |\n{traps[1]}\n"}, {"docs/traps.md": "# T\n"}),
            ({"story.md": STORY[5:]}, {"story.md": sub(STORY[5:], "...", "once")}),
        ]
        for chunks, (files, want) in zip(examples, cases, strict=True):
            with self.subTest(chunks.split("\n")[0]):
                self.works(files, chunks, want)

    def test_v2_end_line_two_times(self) -> None:
        """The example of docs/traps.md: the skip ends at the first match."""
        end = "        return self.new()\n"
        one = (
            "def a():\n    val = read()\n    if not val:\n" + end
            + "    try:\n        return load(val)\n    except BadSignature:\n" + end
        )
        src = one + "\n" + one.replace("a()", "b()")
        new = "        return None\n"

        def edit(path: str, more: str = "") -> str:
            return b(path, f"def a():\n...body\n{more}{end}", f"def a():\n...body\n{more}{new}")

        first = {"s.py": sub(src, end, new)}
        last = {"s.py": sub(one[::-1], end[::-1], new[::-1])[::-1] + src[len(one) :]}
        self.works({"s.py": src}, edit("s.py"), first)
        # The result is valid Python, so the note must say where the later end is.
        self.start({"s.py": src})
        note = "s.py:2-3: '...body' kept 2 lines"
        later = ". Later end? 'aaah undo', use s.py:1-8"
        self.assertEqual(self.run_edit(edit("s.py"))["notes"], [note + later])
        note += ". Wrong? 'aaah undo'"
        apply_undo()
        self.run_edit(edit("s.py:1-8"), run="2")
        self.assertEqual(self.get(), last)
        # No note if the next chunk starts before the later end, or if the agent gave the end.
        self.start({"s.py": src})
        patch = edit("s.py") + b("s.py:5-6", "    try:\n        return load(val)\n", "    try:\n        return 1\n")
        self.assertEqual(self.run_edit(patch)["notes"], [note])
        self.start({"s.py": src})
        self.assertEqual(self.run_edit(edit("s.py:1-4"))["notes"], [note])
        # Two ways to a later end: the lines, or one more line of text.
        self.works({"s.py": src}, edit("s.py:1-8"), last)
        self.works({"s.py": src}, edit("s.py", "    except BadSignature:\n"), last)

    def both_orders(self, src: str, chunks: list[str], want: str) -> None:
        for order in (chunks, chunks[::-1]):
            self.works({"s.py": src}, "".join(order), {"s.py": want})

    def test_v2_disjoint_chunks(self) -> None:
        """Chunks with the same last line are clear, if each one has its own range."""
        end = "    return to_json(res)\n"
        heads = {
            "function": "def {0}():\n",
            "decorator": '@bp.get("/{0}")\ndef {0}():\n',
            "long decorator": '@bp.get(\n    "/{0}",\n)\n@login\ndef {0}():\n',
            "comment": "# load {0}\ndef {0}():\n",
        }
        for name, head in heads.items():
            for functions in ("ab", "abc"):
                with self.subTest(name, functions=functions):
                    src = "\n".join(f"{head.format(n)}    res = {n}1\n{end}" for n in functions)
                    want, chunks = src, []
                    for n in "ab":
                        h, body = head.format(n), f"    res = {n}1\n"
                        new = f"{h}    log()\n...\n    return None\n"
                        chunks.append(b("s.py", f"{h}...\n{end}", new))
                        want = sub(want, f"{h}{body}{end}", f"{h}    log()\n{body}    return None\n")
                    self.both_orders(src, chunks, want)
        with self.subTest("no indentation"):
            parts = [f"## {n}\ntext {n}\nSee above.\n" for n in "ABC"]
            chunks = [b("s.py", f"## {n}\n...\nSee above.\n", f"## {n}\n...\nEnd.\n") for n in "ABC"]
            src = "".join(parts)
            self.both_orders(src, chunks, src.replace("See above.", "End."))
            # With no chunk for C, the chunk of B still ends at its first match.
            self.both_orders(src, chunks[:2], src.replace("See above.", "End.", 2))

    def test_v2_lesson_10_example(self) -> None:
        """The example of the owner for lesson 10 in docs/rationale.md. Do not weaken this."""
        src = (
            "def a():\n  res = do_it()\n  return to_json(res)\n"
            "\n# keep this out\n\n"
            "def b():\n  res = do_it()\n  return to_json(res)\n"
        )
        chunks = [
            f"<<<<<<< SEARCH\ndef {n}():\n...\n  return to_json(res)\n=======\n"
            f"def {n}():\n  res = new_do_{n}()\n  return to_json(res)\n>>>>>>> REPLACE\n"
            for n in "ab"
        ]
        want = (
            "def a():\n  res = new_do_a()\n  return to_json(res)\n"
            "\n# keep this out\n\n"
            "def b():\n  res = new_do_b()\n  return to_json(res)\n"
        )
        for patch in ("".join(chunks), "".join(reversed(chunks))):
            self.works({"s.py": src}, f"s.py\n{patch}", {"s.py": want})

    def test_v2_lesson_10_is_sealed(self) -> None:
        """Lesson 10 in docs/rationale.md, on synthetic text. Do not weaken this.

        The files have many equal lines. One half is random lines with random indentation,
        and one half is Python functions. `check_patch` has the rule.
        """
        rng = random.Random(10)  # noqa: S311
        seen = {True: 0, False: 0}
        for case in range(3000):
            if case % 2:
                alphabet = rng.sample(CODE_LIKE, rng.randint(3, len(CODE_LIKE)))
                lines = [rng.choice(alphabet) for _ in range(rng.randint(3, 12))]
            else:
                lines = []
                for name in "fgh"[: rng.randint(2, 3)]:
                    body = [f"    {rng.choice(('x()', 'y()', 'return z'))}" for _ in range(rng.randint(1, 4))]
                    lines += [f"def {name}():", *body, ""]
            with self.subTest(case=case):
                seen[self.check_patch(lines, self.make_chunks(rng, lines))] += 1
        self.assertGreater(min(seen.values()), 500, "the test must see both kinds of patch")

    def test_v2_lesson_10_on_real_files(self) -> None:
        """Lesson 10 in docs/rationale.md, on the code and docs of this repo. Do not weaken this."""
        rng = random.Random(10)  # noqa: S311
        globs = {
            "Python": ("aaah/**/*.py", "tests/*.py"),
            "Markdown": ("README.md", "AGENTS.md", "docs/**/*.md"),
            "Go": ("aaah/roles/**/*.go",),
            "JavaScript": ("aaah/roles/**/*.mjs",),
            "YAML": ("aaah/roles/**/*.yml",),
        }
        errors = 0
        for language, patterns in globs.items():
            texts = [p.read_text(encoding="utf-8") for glob in patterns for p in sorted(ROOT.glob(glob))]
            files = [(text.split("\n")[:-1], self.units(language, text)) for text in texts]
            files = [(lines, units) for lines, units in files if len(units) > 1]
            self.assertTrue(files, language)
            seen = {True: 0, False: 0}
            for case in range(150):
                lines, units = rng.choice(files)
                chunks = self.chunks_of_units(rng, lines, units)
                if not chunks:
                    continue
                with self.subTest(language, case=case):
                    seen[self.check_patch(lines, chunks)] += 1
            self.assertGreater(seen[True], 50, language)
            errors += seen[False]
        self.assertGreater(errors, 25, "the test must see both kinds of patch")

    @staticmethod
    def units(language: str, text: str) -> list[tuple[int, int]]:
        """Return the parts that an agent edits: functions, sections, or paragraphs."""
        lines = text.split("\n")[:-1]
        if language == "Python":
            kinds = (ast.FunctionDef, ast.AsyncFunctionDef)
            nodes = [n for n in ast.walk(ast.parse(text)) if isinstance(n, kinds)]
            return sorted((n.lineno - 1, n.end_lineno or n.lineno) for n in nodes)
        if language == "Markdown":
            edges = [i for i, line in enumerate(lines) if line.startswith("#")]
        else:
            edges = [i for i, line in enumerate(lines) if line and (not i or not lines[i - 1])]
        found = []
        for first, end in itertools.pairwise([*edges, len(lines)]):
            size = len("\n".join(lines[first:end]).rstrip("\n").split("\n"))
            found.append((first, first + size))
        return found

    @staticmethod
    def chunks_of_units(
        rng: random.Random, lines: list[str], units: list[tuple[int, int]]
    ) -> list[list[str]]:
        """Return chunks from head to tail, in the shapes that agents write."""
        chunks: list[list[str]] = []
        low = 0
        for first, end in sorted(rng.sample(units, min(len(units), rng.randint(1, 4)))):
            part = lines[first:end]
            marker = any(mark_like(line) for line in part)  # text of a patch in a patch
            if first < low or marker:
                continue
            shape = rng.choice(("full", "skip", "skip", "two end lines", "piece"))
            if shape == "piece":
                at = rng.randrange(len(part))
                part = part[at : at + rng.randint(1, 3)]
            elif shape != "full" and len(part) > 3:
                part = [part[0], "...", *part[-2 if shape == "two end lines" else -1 :]]
            if part[0].strip():
                chunks.append(part)
                low = end
        return chunks

    def check_patch(self, lines: list[str], chunks: list[list[str]]) -> bool:
        """Check the rule of lesson 10 for a patch that is listed from head to tail.

        Count the ways to put the chunks in the file with no overlap. With one way, the
        patch must give exactly that result. With more ways, it must be an error that
        changes nothing. The count compares only text, and it shares no code with the
        engine. So the test also fails if the engine looks at functions, indentation, or a
        language. Each second skip is kept, to check the captured text too.
        """
        ways = self.all_ways(lines, chunks)
        self.assertTrue(ways, "the test made a patch that has no place")
        kept = [len(c) > 2 and c[1] == "..." and "..." not in c[2:] and i % 2 == 0 for i, c in enumerate(chunks)]
        patch = ""
        for i, chunk in enumerate(chunks):
            old, new = list(chunk), [f"new {i}"]
            if kept[i]:
                old[1] = f"...body{i}"
                new = [old[0], f"new {i}", *old[1:]]
            patch += b("s.txt", "".join(f"{ln}\n" for ln in old), "".join(f"{ln}\n" for ln in new))
        text = "".join(f"{ln}\n" for ln in lines)
        self.start({"s.txt": text})
        if len(ways) > 1:
            self.assertIn(" matches. Write the path as one of: ", self.error(patch), patch)
            return False
        want = list(lines)
        for i, (first, end) in reversed(list(enumerate(ways[0]))):
            want[first:end] = [lines[first], f"new {i}", *lines[first + 1 : end]] if kept[i] else [f"new {i}"]
        self.run_edit(patch)
        self.assertEqual(self.get()["s.txt"], "".join(f"{ln}\n" for ln in want), patch)
        return True

    @staticmethod
    def make_chunks(rng: random.Random, lines: list[str]) -> list[list[str]]:
        """Return chunks from head to tail. Some are full text, some have one or two skips."""
        chunks: list[list[str]] = []
        at = 0
        while at < len(lines):
            part = lines[at : at + rng.randint(1, 5)]
            if rng.random() < 0.4:
                at += 1
                continue
            at += len(part)
            if len(part) > 1 and rng.random() < 0.6:
                middle = [part[2], "..."] if len(part) > 3 and rng.random() < 0.5 else []
                part = [part[0], "...", *middle, part[-1]]
            chunks.append(part)
        return chunks or [[lines[0]]]

    @staticmethod
    def all_ways(lines: list[str], chunks: list[list[str]]) -> list[tuple[tuple[int, int], ...]]:
        """Return the ways to put the chunks from head to tail with no overlap. Stop at two."""

        def spans(chunk: list[str]) -> list[tuple[int, int]]:
            """Return each begin, with the first end below it."""
            parts = [part.split("\n") for part in "\n".join(chunk).split("\n...\n")]
            places = [[i for i in range(len(lines)) if lines[i : i + len(p)] == p] for p in parts]
            found = []
            for first in places[0]:
                end: int | None = first + len(parts[0])
                for part, starts in zip(parts[1:], places[1:], strict=True):
                    at = next((i for i in starts if end is not None and i >= end), None)
                    end = None if at is None else at + len(part)
                if end is not None:
                    found.append((first, end))
            return found

        every = [spans(chunk) for chunk in chunks]

        @functools.cache
        def ways(n: int, low: int) -> list[tuple[tuple[int, int], ...]]:
            if n == len(every):
                return [()]
            longer = ((span, *rest) for span in every[n] if span[0] >= low for rest in ways(n + 1, span[1]))
            return list(itertools.islice(longer, 2))

        return ways(0, 0)

    def test_v2_shapes_of_real_text(self) -> None:
        """Code and docs as agents see them. Each case gives the lines that change."""
        comment = "def a():\n    if y:\n        z()\n    return x\n{0}# old()\n    w()\n    return x\n"
        route = '@bp.get("/{0}")\n@login\ndef {0}():\n    if no:\n        abort(404)\n    return page("{0}")\n\n\n'
        cls = "class {0}:\n    def __init__(self):\n        self.k = {1}\n\n    def get(self):\n        return self.k\n\n\n"
        go = "func {0}(w io.Writer) error {{\n\tif err != nil {{\n\t\treturn err\n\t}}\n\treturn nil\n}}\n\n"
        ts = "app.get('/{0}', async (req, res) => {{\n  const x = await {0}();\n  res.json(x);\n}});\n\n"
        md = "## {0}\n\nText of {0}.\n\n```bash\n# not a title\njust {0}\n```\n\n- one\n- two\n\n"
        table = "| a | b |\n| --- | --- |\n| x | 1 |\n| y | 2 |\n\n| a | b |\n| --- | --- |\n| x | 1 |\n"
        yml = "- name: {0}\n  file:\n    path: /tmp/{0}\n  when: ok\n\n"
        doc = 'def f():\n    """Example:\n\n    def f():\n        return 1\n    """\n    return 1\n'
        cases: list[tuple[str, str, list[tuple[str, int, int]]]] = [
            ("Python, comment at column 0", comment.format(""), [("def a():\n...\n    return x\n", 1, 4)]),
            ("Python, comment at column 100", comment.format(" " * 100), [("def a():\n...\n    return x\n", 1, 4)]),
            (
                "Python, two routes from the decorator",
                route.format("a") + route.format("b"),
                [
                    ('@bp.get("/a")\n...\n    return page("a")\n', 1, 6),
                    ('@bp.get("/b")\n...\n    return page("b")\n', 9, 14),
                ],
            ),
            (
                "Python, equal methods in two classes",
                cls.format("A", 1) + cls.format("B", 2),
                [
                    ("class A:\n", 1, 1),
                    ("    def get(self):\n        return self.k\n", 5, 6),
                    ("class B:\n...\n        self.k = 2\n", 9, 11),
                    ("    def get(self):\n        return self.k\n", 13, 14),
                ],
            ),
            (
                "Python, code in a docstring",
                doc,
                [("    def f():\n        return 1\n", 4, 5), ("    return 1\n", 7, 7)],
            ),
            (
                "Go, equal last lines",
                go.format("A") + go.format("B"),
                [("func A(w io.Writer) error {\n...\n}\n", 1, 6), ("func B(w io.Writer) error {\n...\n}\n", 8, 13)],
            ),
            (
                "TypeScript, equal last lines",
                ts.format("a") + ts.format("b"),
                [("app.get('/a', async (req, res) => {\n...\n});\n", 1, 4), ("  res.json(x);\n});\n", 8, 9)],
            ),
            (
                "Markdown, equal code and lists",
                md.format("A") + md.format("B"),
                [("## A\n...\n- two\n", 1, 11), ("# not a title\n", 18, 18), ("- one\n- two\n", 22, 23)],
            ),
            ("Markdown, equal tables", table, [("| x | 1 |\n| y | 2 |\n", 3, 4), ("| x | 1 |\n", 8, 8)]),
            (
                "YAML, equal keys",
                yml.format("a") + yml.format("b"),
                [("- name: a\n...\n  when: ok\n", 1, 4), ("  when: ok\n", 9, 9)],
            ),
        ]
        for name, src, chunks in cases:
            with self.subTest(name):
                want = src.splitlines(keepends=True)
                for i, (_, first, end) in reversed(list(enumerate(chunks))):
                    want[first - 1 : end] = [f"new {i}\n"]
                patch = "".join(b("s.txt", old, f"new {i}\n") for i, (old, _, _) in enumerate(chunks))
                self.works({"s.txt": src}, patch, {"s.txt": "".join(want)})

    def test_v2_matches_are_counted_in_the_range(self) -> None:
        """The same rule, in the shapes that agents write."""
        body = "    res = do_it()\n    return to_json(res)\n"
        src = f"def a():\n{body}\ndef b():\n{body}"
        one, two = (body.replace("do_it", name) for name in ("do_a", "do_b"))
        want = {"s.py": f"def a():\n{one}\ndef b():\n{two}"}
        end = "    return to_json(res)\n"
        shapes = {
            "full functions": (f"def a():\n{body}", f"def a():\n{one}", f"def b():\n{body}", f"def b():\n{two}"),
            "equal bodies": (body, one, body, two),
            "body, then function": (body, one, f"def b():\n{body}", f"def b():\n{two}"),
            "function, then body": (f"def a():\n{body}", f"def a():\n{one}", body, two),
            "skips": (f"def a():\n...\n{end}", f"def a():\n{one}", f"def b():\n...\n{end}", f"def b():\n{two}"),
            "wrong indentation": (
                body.replace("    ", ""), one.replace("    ", ""), f"def b():\n{body}", f"def b():\n{two}"
            ),
        }
        for name, (old_a, new_a, old_b, new_b) in shapes.items():
            with self.subTest(name):
                self.works({"s.py": src}, b("s.py", old_a, new_a) + b("s.py", old_b, new_b), want)
        # One of the two equal bodies, and no other chunk: only the agent knows which one.
        self.start({"s.py": src})
        self.assertIn("2 matches. Write the path as one of: s.py:2-3, s.py:6-7", self.error(b("s.py", body, one)))

    def test_v2_range_note_is_a_call_to_action(self) -> None:
        """The note says what to do, and doing that gives the other result."""
        src = "x = 1\ny = 1\nx = 1\nz = 1\n"
        patch = b("s.py", "x = 1\n", "x = 2\n") + b("s.py", "y = 1\n", "y = 2\n")
        self.start({"s.py": src})
        self.assertEqual(
            self.run_edit(patch)["notes"],
            [
                "chunk #1 changed s.py:1-1. collision with s.py:3-3. "
                "Option: 'aaah undo', edit and go again"
            ],
        )
        apply_undo()
        self.run_edit(patch.replace("s.py", "s.py:3-3", 1), run="2")
        self.assertEqual(self.get()["s.py"], "x = 1\ny = 2\nx = 2\nz = 1\n")
        # The other place has another indentation.
        self.start({"s.py": "if a:\n    x()\n    y()\nb = 1\nif c:\n        x()\n        y()\n"})
        notes = self.run_edit(b("s.py", "  x()\n  y()\n", "  z()\n") + b("s.py", "b = 1\n", "b = 2\n"))["notes"]
        self.assertIn("chunk #1 changed s.py:2-3. collision with s.py:6-7. ", "".join(notes))

    def test_v2_range_edit_is_not_made_two_times(self) -> None:
        """The equal text at the other place stays, also when the file changes later."""
        src = "x = 1\ny = 1\nx = 1\nz = 1\n"
        patch = b("s.py", "x = 1\n", "") + b("s.py", "y = 1\nx = 1\n", "y = 2\nx = 1\n")
        done = "y = 2\nx = 1\nz = 1\n"
        self.start({"s.py": src})
        self.run_edit(patch)
        self.assertEqual(self.get()["s.py"], done)
        later = done.replace("z = 1", "z = 2")
        self.run_edit(b("s.py", "z = 1\n", "z = 2\n"))
        self.run_edit(patch, check=True)
        self.assertEqual(self.get()["s.py"], later)
        self.put({"s.py": later + "w = 1\n"})
        self.assertIn("chunk already applied", self.error(b("s.py", "x = 1\n", "")))
        self.assertEqual(self.get()["s.py"], later + "w = 1\n")

    def test_v2_chunk_inside_the_range(self) -> None:
        """A chunk ends before the next chunk, also when that one has another last line."""
        end = "    return x\n"
        src = f"def a():\n    if y:\n        z()\n{end}    y = 3\n{end}"
        whole = b("s.py", f"def a():\n...\n{end}", "def a():\n...\n    return 0\n")
        line = b("s.py", "    y = 3\n", "    y = 4\n")
        want = sub(src, end, "    return 0\n").replace("y = 3", "y = 4")
        self.both_orders(src, [whole, line], want)
        # All errors come together: one for the place, and one of another kind.
        self.start({"s.py": src})
        got = self.error(b("s.py", end, "") + b("s.py", "no = 1\n", "no = 2\n"))
        self.assertIn("chunk #1: s.py: 2 matches", got)
        self.assertIn("chunk #2: s.py: SEARCH not found", got)

    def test_v2_tail_is_applied_first(self) -> None:
        """The first chunk adds lines. The numbers of the next chunks are from before that."""
        src = "".join(f"{SAME}\n" for _ in range(3))
        new = "def f():\n" + "    log()\n" * 5 + "...\n    return a\n"
        chunks = [b(f"s.py:{i}-{i + 2}", F, new) for i in (1, 5, 9)]
        grown = SAME.replace("def f():\n", "def f():\n" + "    log()\n" * 5)
        self.both_orders(src, chunks, f"{grown}\n" * 3)
        self.both_orders(src, [chunks[0], b("s.py:9-11", F, "")], f"{grown}\n{SAME}\n\n")

    def test_v2_role_keeps_code_verbatim(self) -> None:
        """include_role gets the same chunks, also when the code has {{ }} or @."""
        src = '@bp.get("/a")\ndef a():\n    res = "{{ name }}"\n    return to_json(res)\n'
        chunks = b("s.py", src, src.replace("to_json(res)", '"{{ other }}"'))
        self.put({"s.py": src})
        batch = (
            f"<<< @b\n{chunks}>>> @b\n"
            '{"include_role": {"name": "aider_edit"}, "vars": {"@blocks": "b", "autofix": false}}\n'
        )
        for run in ("first", "second"):
            with self.subTest(run):
                proc = self.cli(stdin=batch)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual(self.get(), {"s.py": src.replace("to_json(res)", '"{{ other }}"')})

    def test_v2_collision_with_unrelated_text(self) -> None:
        """Unrelated text gives the same edit, or an error. It is never another edit."""
        extra = {
            "a real mark": "def st(q):\n...\n    return q\n",
            "the same first line": f"{TAIL}    pass\n",
            "the same chunk in a docstring": f'D = """\n{STUB}"""\n',
            "an equal function": TAIL_ALL,
            "the same last line": TAIL_END,
        }
        seen = {True: 0, False: 0}
        for name, text in extra.items():
            for files in ({"a.py": f"{text}\n{A}"}, {"a.py": f"{A}\n{text}"}):
                with self.subTest(name):
                    self.start(files)
                    try:
                        self.run_edit(b("a.py", STUB, COPY), validate=False)
                    except FastEditError:
                        seen[False] += 1
                        self.assertEqual(self.get(), files)
                    else:
                        seen[True] += 1
                        self.assertEqual(self.get()["a.py"], files["a.py"].replace(A, sub(A, "tail", "t2")))
        self.assertEqual(seen, {True: 5, False: 5})

    def test_v2_indentation_exact_bytes(self) -> None:
        body = '    if x:\n        x = 1\n\n  odd\nraw\n    \n\ty\n'
        src = f"def g(x):\n{body}    return x\n"
        cases = {
            "": body,
            "    ": body,
            "        ": "        if x:\n            x = 1\n\n  odd\nraw\n    \n\ty\n",
            "  ": "  if x:\n      x = 1\n\n  odd\nraw\n    \n\ty\n",
        }
        for to, want in cases.items():
            with self.subTest(repr(to)):
                self.start({"a.txt": src})
                new = f"def h(x):\n{to}...body\n{to}return x\n"
                self.run_edit(b("a.txt:1-9", "def g(x):\n...body\n    return x\n", new))
                self.assertEqual(self.get()["a.txt"], f"def h(x):\n{want}{to}return x\n")

    def test_v2_match_before_task(self) -> None:
        self.put({"a.py": "a = 1\nb = 2\nc = 3\n"})
        # Chunk 2 has the new text of chunk 1. It still means line 2 of the old file.
        self.run_edit(b("./a.py", "a = 1\n", "x = 0\nb = 2\n") + b("a.py:2", "b = 2\n", "b = 9\n"))
        self.assertEqual(self.get()["a.py"], "x = 0\nb = 2\nb = 9\nc = 3\n")

    def test_v2_speed_limit(self) -> None:
        method = "def get(self):\n    x = 1\n    y = 2\n    return x\n\n"
        chunks = b("a.py", "def get(self):\n...\n    return x\n", "")

        def seconds(count: int) -> float:
            self.start({"a.py": method * count})
            best = 99.0
            for _ in range(3):
                begin = time.perf_counter()
                self.assertIn(f"{count} matches", self.error(chunks))
                best = min(best, time.perf_counter() - begin)
            return best

        small, large = seconds(4000), seconds(16000)
        self.assertLess(small, 2)
        self.assertLess(large, 6 * max(small, 0.02))
        # Many marks on lines that are there many times: no slow search.
        self.start({"a.py": "def f():\n" + "    x = 1\n" * 60 + "z = 1\n    return 1\n"})
        begin = time.perf_counter()
        self.run_edit(b("a.py", "def f():\n" + "...\n    x = 1\n" * 9 + "...\n    return 1\n", ""))
        self.assertLess(time.perf_counter() - begin, 2)


class TestBytes(Sandbox):
    def test_v2_line_endings(self) -> None:
        for src, dst in (("\r\n", "\n"), ("\n", "\r\n"), ("\r\n", "\r\n")):
            with self.subTest(f"{src!r} to {dst!r}"):
                files: dict[str, str] = {"a.py": A.replace("\n", src), "u.py": "import os\n".replace("\n", dst)}
                want: dict[str, str] = {
                    "a.py": MOVED["a.py"].replace("\n", src),
                    "u.py": MOVED["u.py"].replace("\n", dst),
                }
                self.works(files, CUT + PASTE, want)
                # The batch itself can have CRLF too.
                self.works(files, (CUT + PASTE).replace("\n", "\r\n"), want)
        mixed = "a = 1\r\nb = 2\nc = 3\r\n"
        self.works({"a.py": mixed}, b("a.py", "c = 3\n", "c = 4\n"), {"a.py": sub(mixed, "c = 3", "c = 4")})

    def test_v2_no_final_newline(self) -> None:
        f = "def f():\n    a = 1\n    return a"
        files = {"a.py": f"x = 1\n{f}", "u.py": "import os"}
        cut = b("a.py", "def f():\n...body\n    return a\n", "")
        paste = b("u.py", "import os\n", "import os\ndef f():\n...body\n    return a\n")
        self.works(files, cut + paste, {"a.py": "x = 1\n", "u.py": f"import os\n{f}"})
        self.works({"m.md": "a\n| a | long"}, b("m.md", "| a | ...\n", "| b | ...\n"), {"m.md": "a\n| b | long"})

    def test_v2_bytes_that_are_not_utf8(self) -> None:
        raw = "def f():\n    s = '\udcff\udc80'\n    # \u2028 \x0c x\n    return s\n"
        files = {"a.txt": f"{raw}z\n", "b.txt": "\udcfe\nq\n"}
        chunks = b("a.txt", "def f():\n...body\n    return s\n", "") + b(
            "b.txt", "q\n", "def f():\n...body\n    return s\nq\n"
        )
        self.works(files, chunks, {"a.txt": "z\n", "b.txt": f"\udcfe\n{raw}q\n"})

    @unittest.skipUnless(shutil.which("ruff"), "ruff is not installed")
    def test_v2_autofix_second_run(self) -> None:
        files = {"a.py": "def f(x):\n    import json\n    y = x\n    return y\n", "u.py": "import os\n\nprint(os)\n"}
        chunks = b("a.py", "def f(x):\n...body\n    return y\n", "Z = 1\n") + b(
            "u.py", "print(os)\n", "print(os)\n\n\ndef f(x):\n...body\n    return y\n"
        )
        self.put(files)
        self.assertEqual(self.run_edit(chunks, autofix=True)["changed"], 2)
        self.assertNotIn("json", self.get()["u.py"])
        self.assertIn("    y = x\n", self.get()["u.py"])
        for run, check in (("1", True), ("2", False)):
            before = self.get()
            self.assertEqual(self.run_edit(chunks, run, check=check, autofix=True)["changed"], 0)
            self.assertEqual(self.get(), before)


if __name__ == "__main__":
    unittest.main()
