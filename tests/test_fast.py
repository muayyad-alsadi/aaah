"""Fast in-process unit tests for aaah.fast and verify task guarding."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from collections.abc import Generator
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aaah.cli import (  # noqa: E402
    _needs_literal_pattern,
    _prepare_tasks,
    _print_yaml_hint,
    _skip_verify_tasks,
)
from aaah.fast import (  # noqa: E402
    FastEditError,
    apply_undo,
    find_js_format_cmd,
    list_undo,
    record_undo,
    run_text_replace_batch,
    state_dir,
    validate_and_write,
)


@contextlib.contextmanager
def _chdir(path: Path | str) -> Generator[None, None, None]:
    prev = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(prev)


class TestFastEngine(unittest.TestCase):
    def test_file_inline_crlf_jinja_delete_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            go_src = "package p\n\nfunc f() {\n\treturn err\n}\n"
            go_want = (
                "package p\n\nfunc f() {\n"
                '\treturn fmt.Errorf("{{ x }} {% raw %} {# c #} \\1 \\\\d %w", err)\n}\n'
            )
            (d / "a.go").write_bytes(go_src.encode("utf-8"))
            (d / "1.old").write_bytes(b"\treturn err\n")
            (d / "1.new").write_bytes(
                b'\treturn fmt.Errorf("{{ x }} {% raw %} {# c #} \\1 \\\\d %w", err)\n'
            )

            (d / "b.md").write_bytes(b"# T\n## Usage\n## API\n")
            (d / "2.old").write_bytes(b"## Usage\n")
            (d / "2.new").write_bytes(b"## Usage\n\nRun it.\n")

            (d / "c.txt").write_bytes(b"one\r\ntwo\r\ndrop\r\n")
            (d / "3.old").write_bytes(b"two\r\n")
            (d / "3.new").write_bytes(b"TWO\r\n")
            (d / "4.old").write_bytes(b"drop\r\n")
            (d / "4.new").write_bytes(b"")

            (d / "inline.go").write_bytes(b"package p\n\nconst v = 1\n")

            edits: list[dict[str, object]] = [
                {"path": str(d / "a.go"), "old": str(d / "1.old"), "new": str(d / "1.new"), "validate": False},
                {"path": str(d / "b.md"), "old": str(d / "2.old"), "new": str(d / "2.new")},
                {"path": str(d / "c.txt"), "old": str(d / "3.old"), "new": str(d / "3.new")},
                {"path": str(d / "c.txt"), "old": str(d / "4.old"), "new": str(d / "4.new")},
                {"path": str(d / "inline.go"), "old_text": "const v = 1\n", "new_text": "const v = 2\n"},
            ]

            with _chdir(d):
                res1 = run_text_replace_batch(edits, mode="apply")
                res2 = run_text_replace_batch(edits, mode="apply")
                del_edit = [{"path": str(d / "inline.go"), "old_text": "const v = 2\n", "new_text": ""}]
                del_res1 = run_text_replace_batch(del_edit, mode="apply")
                del_res2 = run_text_replace_batch(del_edit, mode="apply")
            self.assertEqual(res1["changed"], 5)
            self.assertEqual((d / "a.go").read_text(encoding="utf-8"), go_want)
            self.assertEqual((d / "b.md").read_text(encoding="utf-8"), "# T\n## Usage\n\nRun it.\n## API\n")
            self.assertEqual((d / "c.txt").read_bytes(), b"one\r\nTWO\r\n")
            self.assertEqual((d / "inline.go").read_text(encoding="utf-8"), "package p\n\n")
            self.assertEqual(res2["changed"], 0)
            self.assertEqual(del_res1["changed"], 1)
            self.assertEqual(del_res2["changed"], 0)

    def test_shrinking_and_expanding_edits_are_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "note.txt"
            p.write_text("alpha beta\n", encoding="utf-8")

            with _chdir(tmp):
                shrink = [{"path": str(p), "old_text": "alpha beta", "new_text": "alpha"}]
                self.assertEqual(run_text_replace_batch(shrink, mode="apply")["changed"], 1)
                self.assertEqual(p.read_text(encoding="utf-8"), "alpha\n")
                self.assertEqual(run_text_replace_batch(shrink, mode="apply")["changed"], 0)

                expand = [{"path": str(p), "old_text": "alpha", "new_text": "alpha beta"}]
                self.assertEqual(run_text_replace_batch(expand, mode="apply")["changed"], 1)
                self.assertEqual(p.read_text(encoding="utf-8"), "alpha beta\n")
                self.assertEqual(run_text_replace_batch(expand, mode="apply")["changed"], 0)

    def test_check_mode_errors_indent_hint_and_closest_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            md = d / "b.md"
            md.write_text("# T\n## Usage\n", encoding="utf-8")
            chk = run_text_replace_batch(
                [{"path": str(md), "old_text": "## Usage\n", "new_text": "## API\n"}],
                mode="check",
            )
            self.assertEqual(chk["changed"], 1)
            self.assertEqual(md.read_text(encoding="utf-8"), "# T\n## Usage\n")

            dup = d / "dup.txt"
            dup.write_text("x\nx\n", encoding="utf-8")
            with self.assertRaises(FastEditError) as ctx_dup:
                run_text_replace_batch([{"path": str(dup), "old_text": "x\n", "new_text": "y\n"}])
            self.assertIn("there 2 times", str(ctx_dup.exception))
            self.assertEqual(dup.read_text(encoding="utf-8"), "x\nx\n")

            with self.assertRaises(FastEditError) as ctx_miss:
                run_text_replace_batch([{"path": str(dup), "old_text": "absent\n", "new_text": "y\n"}])
            self.assertIn("there 0 times", str(ctx_miss.exception))

            with self.assertRaises(FastEditError):
                run_text_replace_batch([{"path": str(dup), "old_text": "", "new_text": "y\n"}])

            ind = d / "indent.py"
            ind.write_text("def g():\n    return 1\n", encoding="utf-8")
            with self.assertRaises(FastEditError) as ctx_ind:
                run_text_replace_batch(
                    [{"path": str(ind), "old_text": "      return 1\n", "new_text": "    return 2\n"}]
                )
            self.assertIn("shifted by -2 spaces", str(ctx_ind.exception))

            near = d / "near.txt"
            near.write_text("alpha_value = 100\nbeta_value = 200\n", encoding="utf-8")
            with self.assertRaises(FastEditError) as ctx_near:
                run_text_replace_batch(
                    [{"path": str(near), "old_text": "alpha_valeu = 100\n", "new_text": "ok\n"}]
                )
            self.assertIn("closest match near line", str(ctx_near.exception))

    def test_validation_rollback_atomic_and_partial_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            py_f = d / "mod.py"
            json_f = d / "cfg.json"
            yml_f = d / "cfg.yml"
            py_f.write_text("x = 1\n", encoding="utf-8")
            json_f.write_text('{"a": 1}\n', encoding="utf-8")
            yml_f.write_text("a: 1\n", encoding="utf-8")

            with self.assertRaises(FastEditError):
                run_text_replace_batch([{"path": str(py_f), "old_text": "x = 1", "new_text": "def f(:"}])
            self.assertEqual(py_f.read_text(encoding="utf-8"), "x = 1\n")

            with self.assertRaises(FastEditError):
                run_text_replace_batch([{"path": str(json_f), "old_text": '{"a": 1}', "new_text": "{bad"}])
            self.assertEqual(json_f.read_text(encoding="utf-8"), '{"a": 1}\n')

            with self.assertRaises(FastEditError):
                run_text_replace_batch([{"path": str(yml_f), "old_text": "a: 1", "new_text": "a: [1"}])
            self.assertEqual(yml_f.read_text(encoding="utf-8"), "a: 1\n")

            if shutil.which("gofmt"):
                go_f = d / "bad.go"
                go_f.write_text("package p\n\nconst v = 1\n", encoding="utf-8")
                with self.assertRaises(FastEditError) as ctx_go:
                    run_text_replace_batch(
                        [{"path": str(go_f), "old_text": "package p\n", "new_text": "package (\n"}],
                        validate="gofmt -e %s",
                    )
                self.assertIn("validate failed", str(ctx_go.exception))
                self.assertEqual(go_f.read_text(encoding="utf-8"), "package p\n\nconst v = 1\n")

            xml_f = d / "cat.xml"
            svg_f = d / "icon.svg"
            ini_f = d / "app.ini"
            xml_f.write_text("<root><a/></root>\n", encoding="utf-8")
            svg_f.write_text("<svg></svg>\n", encoding="utf-8")
            ini_f.write_text("[sec]\nk = 1\n", encoding="utf-8")
            with self.assertRaises(FastEditError) as ctx_xml:
                run_text_replace_batch([{"path": str(xml_f), "old_text": "<a/>", "new_text": "<a>"}])
            self.assertIn("invalid XML", str(ctx_xml.exception))
            with self.assertRaises(FastEditError) as ctx_svg:
                run_text_replace_batch([{"path": str(svg_f), "old_text": "</svg>", "new_text": ""}])
            self.assertIn("invalid XML", str(ctx_svg.exception))
            with self.assertRaises(FastEditError) as ctx_ini:
                run_text_replace_batch([{"path": str(ini_f), "old_text": "[sec]", "new_text": "[sec"}])
            self.assertIn("invalid INI", str(ctx_ini.exception))

            missing_parent = d / "absent_dir" / "sub" / "nested.txt"
            validate_and_write(missing_parent, b"ok\n", apply=False)
            self.assertFalse(missing_parent.parent.exists())
            if shutil.which("gofmt"):
                missing_go = d / "absent_go" / "sub.go"
                validate_and_write(missing_go, b"package p\n", apply=False)
                self.assertFalse(missing_go.parent.exists())

            f1 = d / "f1.txt"
            f2 = d / "f2.txt"
            f1.write_text("one\n", encoding="utf-8")
            f2.write_text("two\n", encoding="utf-8")
            bad_batch: list[dict[str, object]] = [
                {"path": str(f1), "old_text": "one", "new_text": "ONE"},
                {"path": str(f2), "old_text": "missing", "new_text": "TWO"},
            ]
            # Default atomic=True rolls back without writing f1 and reports footer.
            with self.assertRaises(FastEditError) as ctx_atomic:
                run_text_replace_batch(bad_batch)
            self.assertIn("atomic: 0 files written", str(ctx_atomic.exception))
            self.assertEqual(f1.read_text(encoding="utf-8"), "one\n")

            # Collects all failing edits across files in one atomic pass.
            f3 = d / "f3.txt"
            f3.write_text("three\n", encoding="utf-8")
            multi_bad_tr: list[dict[str, object]] = [
                {"path": str(f1), "old_text": "one", "new_text": "ONE"},
                {"path": str(f2), "old_text": "missing_2", "new_text": "TWO"},
                {"path": str(f3), "old_text": "missing_3", "new_text": "THREE"},
            ]
            with self.assertRaises(FastEditError) as ctx_multi_tr:
                run_text_replace_batch(multi_bad_tr)
            self.assertIn("edit #2:", str(ctx_multi_tr.exception))
            self.assertIn("edit #3:", str(ctx_multi_tr.exception))
            self.assertIn("atomic: 0 files written", str(ctx_multi_tr.exception))
            self.assertEqual(f1.read_text(encoding="utf-8"), "one\n")

            with _chdir(d):
                with self.assertRaises(FastEditError) as ctx_partial:
                    run_text_replace_batch(bad_batch, atomic=False)
                self.assertIn("already committed:", str(ctx_partial.exception))
                self.assertEqual(f1.read_text(encoding="utf-8"), "ONE\n")

    def test_symlink_preserved_and_undo_ring(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            target = d / "real.txt"
            link = d / "link.txt"
            target.write_text("hello world\n", encoding="utf-8")
            link.symlink_to(target)

            with tempfile.TemporaryDirectory() as sdir, _chdir(d):
                prev = os.environ.get("AAAH_STATE_DIR")
                os.environ["AAAH_STATE_DIR"] = sdir
                try:
                    self.assertEqual(state_dir(d), Path(sdir))
                    res = run_text_replace_batch(
                        [{"path": str(link), "old_text": "world", "new_text": "aaah"}],
                        mode="apply",
                    )
                    self.assertEqual(res["changed"], 1)
                    self.assertTrue(link.is_symlink())
                    self.assertEqual(target.read_text(encoding="utf-8"), "hello aaah\n")
                    self.assertFalse((d / ".aaah").exists())
                    entries = list_undo()
                    self.assertEqual(len(entries), 1)
                    restored = apply_undo()
                    self.assertEqual(restored, [str(target.resolve())])
                    self.assertEqual(target.read_text(encoding="utf-8"), "hello world\n")
                    self.assertEqual(list_undo(), [])

                    record_undo([(target, b"hello world\n")], cwd=d)
                    self.assertEqual(len(list_undo(cwd=d)), 1)
                finally:
                    if prev is None:
                        os.environ.pop("AAAH_STATE_DIR", None)
                    else:
                        os.environ["AAAH_STATE_DIR"] = prev

    def test_skip_verify_tasks_guards_assert_and_readonly_cmd(self) -> None:
        tasks: list[dict[str, object]] = [
            {"copy": {"dest": "a.txt", "content": "ok\n"}},
            {"shell": "printf x >> count", "changed_when": False},
            {"command": "printf hi", "changed_when": False, "register": "v_info"},
            {"assert": {"that": ["true"]}},
            {
                "block": [
                    {"assert": {"that": ["1 == 1"]}},
                    {"command": "true", "changed_when": False},
                ]
            },
        ]
        _skip_verify_tasks(tasks)
        self.assertNotIn("when", tasks[0])
        self.assertIs(tasks[1].get("when"), False)
        self.assertNotIn("when", tasks[2])
        self.assertIs(tasks[3].get("when"), False)
        nested = tasks[4]["block"]
        assert isinstance(nested, list)
        self.assertIs(nested[0].get("when"), False)
        self.assertIs(nested[1].get("when"), False)


    def test_verify_skips_copy_from_deleted_source(self) -> None:
        tasks: list[dict[str, object]] = [
            {"copy": {"src": "a.sh", "dest": "tools/a.sh", "mode": "0755"}},
            {"copy": {"src": str(Path.cwd() / "a.sh"), "dest": "tools/b.sh"}},
            {"file": {"path": "a.sh", "state": "absent"}},
        ]
        _skip_verify_tasks(tasks)
        self.assertIs(tasks[0].get("when"), False)
        self.assertIs(tasks[1].get("when"), False)
        self.assertNotIn("when", tasks[2])


class TestPatternLiterals(unittest.TestCase):
    def test_jinja_expressions_stay_templateable(self) -> None:
        self.assertFalse(
            _needs_literal_pattern("{{ pattern | default(omit) }}", False)
        )
        self.assertFalse(_needs_literal_pattern("{% if x %}a{% endif %}", False))
        self.assertTrue(_needs_literal_pattern("interface{}", False))
        self.assertTrue(_needs_literal_pattern("interface{}", True))

    def test_prepare_tasks_keeps_role_arg_templateable(self) -> None:
        tasks: list[dict[str, object]] = [
            {
                "ast_restructure": {
                    "pattern": "{{ pattern | default(omit) }}",
                    "goal": "{{ goal | default(omit) }}",
                }
            }
        ]
        out = _prepare_tasks(tasks)
        assert isinstance(out, list)
        args = out[0]["ast_restructure"]
        assert isinstance(args, dict)
        self.assertEqual(args["pattern"], "{{ pattern | default(omit) }}")
        self.assertNotEqual(
            type(args["pattern"]).__name__, "AnsibleUnsafeText"
        )

class TestEscapeRepair(unittest.TestCase):
    def test_task_level_default_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "d.txt"
            path.write_text("one\n", encoding="utf-8")
            res = run_text_replace_batch(
                [{"old_text": "one\n", "new_text": "two\n"}],
                mode="apply",
                default_path=str(path),
            )
            self.assertEqual(res["changed"], 1)
            self.assertEqual(path.read_text(encoding="utf-8"), "two\n")

    def test_double_escaped_newline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.toml"
            path.write_text("a = 1\n", encoding="utf-8")
            edits = [
                {
                    "path": str(path),
                    "old_text": "a = 1\\n",
                    "new_text": "b = 2\\n",
                }
            ]
            res = run_text_replace_batch(edits, mode="apply")
            self.assertEqual(res["changed"], 1)
            self.assertEqual(path.read_text(encoding="utf-8"), "b = 2\n")
            again = run_text_replace_batch(edits, mode="check")
            self.assertEqual(again["changed"], 0)


class TestYamlHint(unittest.TestCase):
    def test_hint_prints_once_for_stdin(self) -> None:
        from aaah.cli import _HINTED

        prev = _HINTED["done"]
        _HINTED["done"] = False
        buf = io.StringIO()
        try:
            with contextlib.redirect_stderr(buf):
                _print_yaml_hint(ValueError("x"), True)
                _print_yaml_hint(ValueError("x"), True)
                _print_yaml_hint(ValueError("x"), False)
        finally:
            _HINTED["done"] = prev
        self.assertEqual(buf.getvalue().count("hint:"), 1)


class TestIndentRepair(unittest.TestCase):
    def test_repair_uniform_missing_indent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.py"
            path.write_text(
                "def f():\n    x = 1\n    y = 2\n", encoding="utf-8"
            )
            edits = [
                {
                    "path": str(path),
                    "old_text": "x = 1\ny = 2\n",
                    "new_text": "x = 10\ny = 20\n",
                }
            ]
            res = run_text_replace_batch(edits, mode="apply")
            self.assertEqual(res["changed"], 1)
            self.assertEqual(
                path.read_text(encoding="utf-8"),
                "def f():\n    x = 10\n    y = 20\n",
            )
            # The verify pass reruns the same unshifted edit.
            again = run_text_replace_batch(edits, mode="check")
            self.assertEqual(again["changed"], 0)

    def test_repair_uniform_extra_indent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.py"
            path.write_text(
                "def f():\n    x = 1\n    y = 2\n", encoding="utf-8"
            )
            edits = [
                {
                    "path": str(path),
                    "old_text": "          x = 1\n          y = 2\n",
                    "new_text": "          x = 10\n          y = 20\n",
                }
            ]
            res = run_text_replace_batch(edits, mode="apply")
            self.assertEqual(res["changed"], 1)
            self.assertEqual(
                path.read_text(encoding="utf-8"),
                "def f():\n    x = 10\n    y = 20\n",
            )
            again = run_text_replace_batch(edits, mode="check")
            self.assertEqual(again["changed"], 0)

    def test_no_repair_when_shift_is_not_uniform(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.py"
            path.write_text(
                "def f():\n    if x:\n        return 1\n", encoding="utf-8"
            )
            with self.assertRaises(FastEditError):
                run_text_replace_batch(
                    [
                        {
                            "path": str(path),
                            "old_text": "if x:\nreturn 1\n",
                            "new_text": "if x:\nreturn 2\n",
                        }
                    ],
                    mode="apply",
                )
            self.assertIn("return 1", path.read_text(encoding="utf-8"))

    def test_no_repair_when_window_is_ambiguous(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.py"
            path.write_text(
                "def f():\n    x = 1\n    y = 2\n\n"
                "def g():\n    x = 1\n    y = 2\n",
                encoding="utf-8",
            )
            with self.assertRaises(FastEditError):
                run_text_replace_batch(
                    [
                        {
                            "path": str(path),
                            "old_text": "x = 1\ny = 2\n",
                            "new_text": "x = 10\ny = 20\n",
                        }
                    ],
                    mode="apply",
                )


    def test_replace_all_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.md"
            path.write_text("- [ ] one\n- [ ] two\n- [ ] three\n", encoding="utf-8")
            edits = [{"path": str(path), "old_text": "- [ ] ", "new_text": "- [x] ", "replace_all": True}]
            res1 = run_text_replace_batch(edits, mode="apply")
            self.assertEqual(res1["changed"], 1)
            self.assertEqual(path.read_text(encoding="utf-8"), "- [x] one\n- [x] two\n- [x] three\n")
            res2 = run_text_replace_batch(edits, mode="check")
            self.assertEqual(res2["changed"], 0)
            with self.assertRaises(FastEditError):
                run_text_replace_batch(
                    [{"path": str(path), "old_text": "missing", "new_text": "never_there", "replace_all": True}]
                )
            with self.assertRaises(FastEditError):
                run_text_replace_batch(
                    [{"path": str(path), "old_text": "- [x] ", "new_text": "- [ ] ", "replace_all": "yes"}]
                )


    def test_parse_jsonl_named_raw_blocks(self) -> None:
        from aaah.cli import _parse_jsonl

        src = (
            "<<< @shim\n"
            'public class A { String q = "\\""; }\n'
            ">>> @shim\n"
            "<<< @old\n"
            "    return err\n"
            ">>> @old\n"
            "<<< @new\n"
            '    return f"fail: {err}"\n'
            ">>> @new\n"
            '{"copy": {"dest": "A.java", "@content": "shim"}}\n'
            '{"text_replace": {"edits": [{"path": "a.py", "@old_text": "@old", "@new_text": "new"}]}}\n'
            '{"blockinfile": {"path": "cfg.ini", "@block": "new"}}\n'
        )
        tasks = _parse_jsonl(src)
        self.assertEqual(tasks[0]["copy"]["content"], 'public class A { String q = "\\""; }\n')
        edit = tasks[1]["text_replace"]["edits"][0]
        self.assertEqual(edit["old_text"], "    return err\n")
        self.assertEqual(edit["new_text"], '    return f"fail: {err}"\n')
        self.assertEqual(tasks[2]["blockinfile"]["block"], '    return f"fail: {err}"\n')
        with self.assertRaises(SystemExit) as cm_unclosed:
            _parse_jsonl("<<< @a\nhello\n")
        self.assertIn("unclosed block @a", str(cm_unclosed.exception))
        with self.assertRaises(SystemExit) as cm_unknown:
            _parse_jsonl('{"copy": {"dest": "a", "@content": "nope"}}\n')
        self.assertIn("unknown block ref @nope", str(cm_unknown.exception))
        with self.assertRaises(SystemExit) as cm_dup:
            _parse_jsonl("<<< @a\nx\n>>> @a\n<<< @a\ny\n>>> @a\n")
        self.assertIn("duplicate block @a", str(cm_dup.exception))
        with self.assertRaises(SystemExit) as cm_both:
            _parse_jsonl('<<< @a\nx\n>>> @a\n{"copy": {"dest": "f", "content": "x", "@content": "a"}}\n')
        self.assertIn("cannot set both content and @content", str(cm_both.exception))


    def test_parse_jsonl_pretty_multiline(self) -> None:
        from aaah.cli import _parse_jsonl

        src = (
            "{\n"
            '  "copy": {\n'
            '    "dest": "docs/note.md",\n'
            '    "content": "# Note\\n"\n'
            "  },\n"
            '  "register": "copied"\n'
            "}\n"
            '{"file": {"path": "old.txt", "state": "absent"}}\n'
        )
        tasks = _parse_jsonl(src)
        self.assertEqual(tasks[0]["copy"]["dest"], "docs/note.md")
        self.assertEqual(tasks[0]["copy"]["content"], "# Note\n")
        self.assertEqual(tasks[0]["register"], "copied")
        self.assertEqual(tasks[1]["file"]["state"], "absent")

        tasks = _parse_jsonl("<<< @b\nhi\n>>> @b\n{\n  \"copy\": {\"dest\": \"a.txt\", \"@content\": \"b\"}\n}\n")
        self.assertEqual(tasks[0]["copy"]["content"], "hi\n")

        with self.assertRaises(SystemExit) as cm:
            _parse_jsonl('{"copy": {"dest": "a", "content": "x"}} {"copy": {"dest": "b", "content": "y"}}\n')
        self.assertIn("invalid JSONL on line 1", str(cm.exception))

        with self.assertRaises(SystemExit) as cm:
            _parse_jsonl('{\n  "copy": {"dest": "a.txt"\n')
        self.assertIn("invalid JSONL on line 1", str(cm.exception))
        self.assertIn("near:", str(cm.exception))

        with self.assertRaises(SystemExit) as cm:
            _parse_jsonl('{\n  "copy": {"dest": "a.txt"\n<<< @b\nhi\n>>> @b\n')
        self.assertIn("raw block on line 3", str(cm.exception))


class TestAiderEdit(unittest.TestCase):
    def test_multi_file_consecutive_blocks_idempotent_and_undo(self) -> None:
        from aaah.fast import apply_undo, run_aider_edit_batch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "a.py"
            f2 = root / "b.py"
            f1.write_text("def f():\n    x = 1\n    y = 2\n    return x + y\n", encoding="utf-8")
            f2.write_text("val = 'old'\n", encoding="utf-8")

            blocks = (
                f"`{f1}`\n"
                "```python\n"
                "<<<<<<< SEARCH\n"
                "    x = 1\n"
                "=======\n"
                "    x = 10\n"
                ">>>>>>> REPLACE\n"
                "```\n"
                "<<<<<<<\n"
                "    y = 2\n"
                "=======\n"
                "    y = 20\n"
                ">>>>>>>\n"
                f"**{f2}**\n"
                "<<<<<<< SEARCH\n"
                "val = 'old'\n"
                "=======\n"
                "val = 'new'\n"
                ">>>>>>> REPLACE\n"
            )
            os.environ["AAAH_STATE_DIR"] = str(root / ".state")
            try:
                res1 = run_aider_edit_batch(blocks, mode="apply", show_diff=True)
                self.assertEqual(res1["changed"], 3)
                self.assertEqual(
                    f1.read_text(encoding="utf-8"),
                    "def f():\n    x = 10\n    y = 20\n    return x + y\n",
                )
                self.assertEqual(f2.read_text(encoding="utf-8"), "val = 'new'\n")

                res2 = run_aider_edit_batch(blocks, mode="check")
                self.assertEqual(res2["changed"], 0)

                restored = apply_undo(cwd=root)
                self.assertEqual(len(restored), 2)
                self.assertEqual(
                    f1.read_text(encoding="utf-8"),
                    "def f():\n    x = 1\n    y = 2\n    return x + y\n",
                )
                self.assertEqual(f2.read_text(encoding="utf-8"), "val = 'old'\n")
            finally:
                os.environ.pop("AAAH_STATE_DIR", None)

    def test_empty_search_create_and_empty_replace_delete(self) -> None:
        from aaah.fast import FastEditError, run_aider_edit_batch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            created = root / "sub" / "new.py"
            existing = root / "keep.py"
            existing.write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")

            blocks = (
                f"{created}\n"
                "<<<<<<< SEARCH\n"
                "=======\n"
                "x = 42\n"
                ">>>>>>> REPLACE\n"
                f"{existing}\n"
                "<<<<<<< SEARCH\n"
                "b = 2\n"
                "=======\n"
                ">>>>>>> REPLACE\n"
            )
            res1 = run_aider_edit_batch(blocks, mode="apply")
            self.assertEqual(res1["changed"], 2)
            self.assertEqual(created.read_text(encoding="utf-8"), "x = 42\n")
            self.assertEqual(existing.read_text(encoding="utf-8"), "a = 1\nc = 3\n")

            res2 = run_aider_edit_batch(blocks, mode="check")
            self.assertEqual(res2["changed"], 0)

            # Empty SEARCH on existing file with different content must fail.
            conflict = f"{created}\n<<<<<<< SEARCH\n=======\nx = 99\n>>>>>>> REPLACE\n"
            with self.assertRaises(FastEditError):
                run_aider_edit_batch(conflict, mode="apply")

    def test_crlf_preservation_and_no_trailing_newline_eof(self) -> None:
        from aaah.fast import run_aider_edit_batch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            crlf_file = root / "win.txt"
            crlf_file.write_bytes(b"line1\r\nline2\r\nline3\r\n")
            eof_file = root / "noeol.txt"
            eof_file.write_bytes(b"alpha\nbeta")

            blocks = (
                f"{crlf_file}\n"
                "<<<<<<< SEARCH\n"
                "line2\n"
                "=======\n"
                "LINE2\n"
                ">>>>>>> REPLACE\n"
                f"{eof_file}\n"
                "<<<<<<< SEARCH\n"
                "beta\n"
                "=======\n"
                "BETA\n"
                ">>>>>>> REPLACE\n"
            )
            res1 = run_aider_edit_batch(blocks, mode="apply")
            self.assertEqual(res1["changed"], 2)
            self.assertEqual(crlf_file.read_bytes(), b"line1\r\nLINE2\r\nline3\r\n")
            self.assertEqual(eof_file.read_bytes(), b"alpha\nBETA")

            res2 = run_aider_edit_batch(blocks, mode="check")
            self.assertEqual(res2["changed"], 0)

    def test_error_cases_and_atomic_validation_rollback(self) -> None:
        from aaah.fast import FastEditError, run_aider_edit_batch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "ok.py"
            f2 = root / "bad.py"
            f1.write_text("a = 1\na = 1\n", encoding="utf-8")
            f2.write_text("x = 1\n", encoding="utf-8")

            # Missing file path before first block fails.
            with self.assertRaises(FastEditError):
                run_aider_edit_batch("<<<<<<< SEARCH\na = 1\n=======\na = 2\n>>>>>>> REPLACE\n")

            # Unbalanced marker fails cleanly.
            with self.assertRaises(FastEditError):
                run_aider_edit_batch(f"{f1}\n<<<<<<< SEARCH\na = 1\n=======\n=======\n>>>>>>> REPLACE\n")

            # Ambiguous hunk fails (no guessing).
            with self.assertRaises(FastEditError):
                run_aider_edit_batch(f"{f1}\n<<<<<<< SEARCH\na = 1\n=======\na = 2\n>>>>>>> REPLACE\n")

            # Atomic syntax validation rollback.
            f1.write_text("a = 1\n", encoding="utf-8")
            bad = (
                f"{f1}\n<<<<<<< SEARCH\na = 1\n=======\na = 2\n>>>>>>> REPLACE\n"
                f"{f2}\n<<<<<<< SEARCH\nx = 1\n=======\ndef broken(:\n>>>>>>> REPLACE\n"
            )
            # Default atomic=True rolls back on syntax failure without writing f1.
            with self.assertRaises(FastEditError):
                run_aider_edit_batch(bad, mode="apply")
            self.assertEqual(f1.read_text(encoding="utf-8"), "a = 1\n")

            # Collects all failing blocks across files and hints on mid-line match.
            doc = root / "guide.md"
            doc.write_text("intro line\nalpha beta gamma\n", encoding="utf-8")
            multi_bad = (
                f"{f1}\n<<<<<<< SEARCH\na = 1\n=======\na = 2\n>>>>>>> REPLACE\n"
                f"{f2}\n<<<<<<< SEARCH\nmissing = 9\n=======\nmissing = 10\n>>>>>>> REPLACE\n"
                f"{doc}\n<<<<<<< SEARCH\nbeta\n=======\nBETA\n>>>>>>> REPLACE\n"
            )
            with self.assertRaises(FastEditError) as ctx_multi:
                run_aider_edit_batch(multi_bad, mode="apply")
            err_msg = str(ctx_multi.exception)
            self.assertIn("block #2:", err_msg)
            self.assertIn("block #3:", err_msg)
            self.assertIn("matched as mid-line substring on L2", err_msg)
            self.assertIn("atomic: 0 files written", err_msg)
            self.assertEqual(f1.read_text(encoding="utf-8"), "a = 1\n")


class TestDeleteAndMove(unittest.TestCase):
    CHUNK = "def g():\n    a = 1\n    return a\n\n\n"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"AAAH_STATE_DIR": str(self.root / ".state")})
        env.start()
        self.addCleanup(env.stop)

    def _file(self, name: str, text: str) -> Path:
        path = self.root / name
        path.write_bytes(text.encode("utf-8"))
        return path

    @staticmethod
    def _block(path: Path, old: str, new: str) -> str:
        return f"{path}\n<<<<<<< SEARCH\n{old}=======\n{new}>>>>>>> REPLACE\n"

    def test_delete_with_missing_text_fails_loudly(self) -> None:
        from aaah.fast import run_aider_edit_batch

        for name, text in (("lf", "b = 2\nc = 3\n"), ("crlf", "b = 2\r\nc = 3\r\n"), ("eof", "b = 2\nc = 3")):
            with self.subTest(name):
                path = self._file(f"{name}.txt", text)
                with self.assertRaisesRegex(FastEditError, "there 0 times"):
                    run_aider_edit_batch(self._block(path, "b = 9\n", ""))
                with self.assertRaisesRegex(FastEditError, "there 0 times"):
                    run_text_replace_batch([{"path": str(path), "old_text": "b = 9\n", "new_text": ""}])
                self.assertEqual(path.read_bytes(), text.encode("utf-8"))

    def test_finished_delete_is_still_a_no_op(self) -> None:
        from aaah.fast import run_aider_edit_batch

        cases = {
            "lf": ("a = 1\nb = 2\nc = 3\n", "b = 2\n"),
            "crlf": ("a = 1\r\nb = 2\r\nc = 3\r\n", "b = 2\n"),
            "eof": ("a = 1\nb = 2", "b = 2\n"),
            "indent": ("a = 1\n    b = 2\n    d = 4\nc = 3\n", "b = 2\nd = 4\n"),
            "sibling": ("b = 2\nif c:\n    b = 2\n", "if c:\n    b = 2\n"),
        }
        for name, (text, old) in cases.items():
            with self.subTest(name):
                path = self._file(f"{name}.txt", text)
                blocks = self._block(path, old, "")
                self.assertEqual(run_aider_edit_batch(blocks)["changed"], 1)
                after = path.read_bytes()
                self.assertEqual(run_aider_edit_batch(blocks, mode="check")["changed"], 0)
                self.assertEqual(run_aider_edit_batch(blocks)["changed"], 0)
                self.assertEqual(path.read_bytes(), after)

    def test_move_with_typo_does_not_duplicate_code(self) -> None:
        from aaah.fast import run_aider_edit_batch

        src = self._file("src.py", self.CHUNK + "X = 1\n")
        dst = self._file("dst.py", "Y = 1\n")
        paste = self._block(dst, "Y = 1\n", self.CHUNK + "Y = 1\n")
        with self.assertRaises(FastEditError):
            run_aider_edit_batch(self._block(src, self.CHUNK.replace("a = 1", "a = 2"), "") + paste)
        self.assertEqual(dst.read_text(encoding="utf-8"), "Y = 1\n")

        good = self._block(src, self.CHUNK, "") + paste
        self.assertEqual(run_aider_edit_batch(good)["changed"], 2)
        self.assertEqual(run_aider_edit_batch(good)["changed"], 0)

    def _replace(self, path: Path, old: str, new: str, **extra: object) -> int:
        edit = {"path": str(path), "old_text": old, "new_text": new, **extra}
        return run_text_replace_batch([edit])["changed"]

    def test_typo_fails_when_new_text_is_elsewhere(self) -> None:
        from aaah.fast import run_aider_edit_batch

        for name, text in (("lf", "a = 1\nreturn x\n"), ("eof", "a = 1\nreturn x"), ("indent", "a = 1\n  return x\n")):
            with self.subTest(name):
                path = self._file(f"{name}.txt", text)
                with self.assertRaisesRegex(FastEditError, "there 0 times"):
                    run_aider_edit_batch(self._block(path, "a = 9\n", "return x\n"))
                with self.assertRaisesRegex(FastEditError, "there 0 times"):
                    self._replace(path, "a = 9\n", "return x\n")
                self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_finished_replace_is_a_no_op_until_undo(self) -> None:
        from aaah.fast import apply_undo

        path = self._file("a.txt", "a = 1\nreturn x\n")
        self.assertEqual(self._replace(path, "a = 1\n", "return x\n"), 1)
        self.assertEqual(self._replace(path, "a = 1\n", "return x\n"), 0)
        apply_undo()
        self.assertEqual(self._replace(path, "a = 1\n", "return x\n"), 1)

    def test_stale_text_is_not_a_finished_edit(self) -> None:
        from aaah.fast import run_aider_edit_batch

        path = self._file("a.txt", "a\nb\nc\n")
        self.assertEqual(self._replace(path, "b\n", "B\n"), 1)
        with self.assertRaises(FastEditError):
            self._replace(path, "a\nb\nc\n", "")
        # The same must hold for two blocks that overlap in one batch.
        path = self._file("b.txt", "a\nb\nc\n")
        with self.assertRaises(FastEditError):
            run_aider_edit_batch(self._block(path, "b\n", "B\n") + self._block(path, "a\nb\nc\n", ""))
        self.assertEqual(path.read_text(encoding="utf-8"), "a\nb\nc\n")

    def test_expanding_edit_with_new_text_elsewhere(self) -> None:
        path = self._file("a.txt", "foo\nfoobar\n")
        with self.assertRaisesRegex(FastEditError, "there 2 times"):
            self._replace(path, "foo", "foobar")
        self.assertEqual(self._replace(path, "foo", "foobar", replace_all=True), 1)
        self.assertEqual(path.read_text(encoding="utf-8"), "foobar\nfoobar\n")
        self.assertEqual(self._replace(path, "foo", "foobar", replace_all=True), 0)

    def test_insert_before_last_line_without_eol_is_idempotent(self) -> None:
        path = self._file("a.txt", "b")
        self.assertEqual(self._replace(path, "b\n", "a\nb\n"), 1)
        self.assertEqual(self._replace(path, "b\n", "a\nb\n"), 0)
        self.assertEqual(path.read_text(encoding="utf-8"), "a\nb")

    def test_same_file_move_is_idempotent(self) -> None:
        from aaah.fast import list_undo, run_aider_edit_batch

        path = self._file("m.py", "class A:\n    pass\n\n\n" + self.CHUNK + "X = 1\n")
        edits = [(self.CHUNK, ""), ("class A:\n", self.CHUNK + "class A:\n")]
        blocks = "".join(self._block(path, old, new) for old, new in edits)
        json_edits = [{"path": str(path), "old_text": o, "new_text": n} for o, n in edits]
        self.assertEqual(run_aider_edit_batch(blocks)["changed"], 2)
        after = path.read_bytes()
        for mode in ("check", "apply"):
            for atomic in (True, False):
                res = run_aider_edit_batch(blocks, mode=mode, atomic=atomic)
                self.assertEqual((res["changed"], res["files"]), (0, []))
                res = run_text_replace_batch(json_edits, mode=mode, atomic=atomic)
                self.assertEqual((res["changed"], res["files"]), (0, []))
        self.assertEqual(path.read_bytes(), after)
        self.assertEqual(len(list_undo()), 1)


class TestJsTsValidationAndFormat(unittest.TestCase):
    def test_js_prewrite_syntax_validation(self) -> None:
        if not shutil.which("node"):
            self.skipTest("node not installed")
        with tempfile.TemporaryDirectory() as tmp:
            js_f = Path(tmp) / "app.js"
            js_f.write_text("const x = 1;\n", encoding="utf-8")
            with self.assertRaises(FastEditError) as ctx:
                run_text_replace_batch(
                    [{"path": str(js_f), "old_text": "const x = 1;", "new_text": "const x = ("}]
                )
            self.assertIn("validate failed", str(ctx.exception))
            self.assertEqual(js_f.read_text(encoding="utf-8"), "const x = 1;\n")

            res = run_text_replace_batch(
                [{"path": str(js_f), "old_text": "const x = 1;", "new_text": "const x = 2;"}]
            )
            self.assertEqual(res["changed"], 1)
            self.assertEqual(js_f.read_text(encoding="utf-8"), "const x = 2;\n")

    def test_find_js_format_cmd_lockfiles_justfile_and_missing(self) -> None:
        from unittest.mock import patch

        def all_tools(name: str) -> str:
            return f"/usr/bin/{name}"

        cases = [
            (None, ["npm", "run", "format", "--"]),
            ("pnpm-lock.yaml", ["pnpm", "run", "format", "--"]),
            ("yarn.lock", ["yarn", "format"]),
            ("bun.lock", ["bun", "run", "format", "--"]),
            ("bun.lockb", ["bun", "run", "format", "--"]),
        ]
        for lockfile, expected in cases:
            with tempfile.TemporaryDirectory() as tmp:
                cwd = Path(tmp)
                (cwd / "package.json").write_text(
                    '{"scripts": {"format": "prettier --write"}}\n', encoding="utf-8"
                )
                if lockfile is not None:
                    (cwd / lockfile).write_text("", encoding="utf-8")
                with patch("shutil.which", side_effect=all_tools):
                    self.assertEqual(find_js_format_cmd(cwd), expected)

        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "justfile").write_text(
                "format *files:\n    prettier --write {{files}}\n", encoding="utf-8"
            )
            with patch("shutil.which", side_effect=all_tools):
                self.assertEqual(find_js_format_cmd(cwd), ["just", "format"])

        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "justfile").write_text('format := "prettier"\n', encoding="utf-8")
            with patch("shutil.which", side_effect=all_tools):
                self.assertIsNone(find_js_format_cmd(cwd))

        with tempfile.TemporaryDirectory() as tmp, patch("shutil.which", side_effect=all_tools):
            self.assertIsNone(find_js_format_cmd(Path(tmp)))


if __name__ == "__main__":
    unittest.main()

