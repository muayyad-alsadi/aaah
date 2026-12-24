"""The aider_edit engine: skip and capture with `...<name>?`, paste, and move.

The chunks of a file are disjoint: no two chunks share a line. An agent lists them from
head to tail, and each one is matched with the file as it is before the task. They are
applied from tail to head. If the first one were applied first, it would move the lines
below it, and the places and line numbers of the next chunks would be wrong.

Matches are counted in the valid range of a chunk, not in the file. The range starts
after the chunks above it, and ends before the chunks below it. If there is one way to
put the chunks in the file, the patch must not fail. This is lesson 10 in
docs/rationale.md, a core decision. Do not change it.

The contract is in goals/aider_edit_v2/facts.md, and the reasons are in docs/traps.md.
"""

from __future__ import annotations

import difflib
import itertools
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aaah.fast import (
    _closest_window_hint,
    _indent_transform,
    _repair_indent,
    _stripped_hit,
    format_diff,
    validate_and_write,
)
from aaah.match import (
    Finder,
    ManyPlaces,
    Mark,
    Place,
    Span,
    Text,
    later_end,
    mark_of,
    spans_of,
)
from aaah.records import (
    DONE,
    STALE,
    FastEditError,
    FileRecord,
    FileWrite,
    State,
    TaskRecords,
    edit_key,
)

_PLACE = re.compile(r"(.+?):L?(\d+)(?::\d+)?(?:-L?(\d+))?:?")
_LAZY = re.compile(
    r"^\s*(#|//|--|;|/\*|<!--)\s*(\.\.\.|…)"
    r"|^\s*(#|//|--|;|/\*|<!--).*(\.\.\.|…)\s*(\*/|-->)?$"
    r"|^\s*…\s*$"
)
_OPEN = ("<<<<<<< SEARCH", "<<<<<<<")
_CLOSE = (">>>>>>> REPLACE", ">>>>>>>")
_BAD_PATH = "aider_edit: line {}: invalid file path {!r}. Write only the file path on this line"
_UNCLOSED = "aider_edit: unclosed chunk opened at line {}. End it with >>>>>>> REPLACE"
DELETED = "deleted"
MIN_CUT = 20  # characters in a SEARCH line that is cut with no '...'
APPLIED = (
    "chunk already applied, and the file changed since. "
    "Remove the chunk; to apply it again, add a line to SEARCH"
)


# ---------- parse ----------


def _clean_path(line: str) -> str:
    s = line.strip()
    if s.startswith("### "):
        s = s[4:].strip()
    if s.lower().startswith("file:"):
        s = s[5:].strip()
    if len(s) >= 4 and s.startswith("**") and s.endswith("**"):
        s = s[2:-2].strip()
    if len(s) >= 2 and s.startswith("`") and s.endswith("`"):
        s = s[1:-1].strip()
    return s


def _lines(text: str) -> list[str]:
    """Split at newlines only. A form feed or U+2028 is a part of its line."""
    parts = text.split("\n")
    return parts[:-1] if parts[-1] == "" else parts


@dataclass
class Chunk:
    idx: int
    label: str  # the path, with no line numbers
    at: tuple[int, int | None] | None
    search: list[str]
    replace: list[str]
    path: Path
    key: str
    inherited_from: int = 0
    state: State = None
    done: bool = False
    place: Place | None = None
    ways: list[Span] = field(default_factory=list)  # all matches in the file
    by_range: bool = False  # more than one match in the file, but one in the valid range
    equal: list[Span] = field(default_factory=list)  # then the other matches
    moved_from: str = ""  # line range that missed, when the chunk had one unique match
    last_skip: str = ""  # the note of the last skip
    later: str = ""  # what to do if the agent wanted a later end
    captures: dict[str, Capture] = field(default_factory=dict)
    bare: list[list[str] | str] = field(default_factory=list)
    skipped: bool = False  # a bare skip that this chunk does not paste
    cut: dict[int, str] = field(default_factory=dict)  # SEARCH lines cut with no '...'
    cut_kept: set[int] = field(default_factory=set)  # cut lines kept unchanged in REPLACE
    out: list[str] = field(default_factory=list)

    def error(self, text: str) -> FastEditError:
        return FastEditError(f"chunk #{self.idx}: {self.label}: {text}")

    @property
    def range_key(self) -> str:
        return f"{self.key}-range"

    @property
    def keys(self) -> list[str]:
        """The IDs for the record: the edit, and that the file had equal text elsewhere."""
        return [self.key, self.range_key] if self.by_range else [self.key]


def _split_place(raw: str) -> tuple[str, tuple[int, int | None] | None]:
    found = None if Path(raw).exists() else _PLACE.fullmatch(raw)
    if not found:
        return raw, None
    return found[1], (int(found[2]), int(found[3]) if found[3] else None)


def parse_chunks(blocks: object) -> list[Chunk]:
    """Parse SEARCH/REPLACE chunks with a path line above them."""
    if not isinstance(blocks, str) or not blocks.strip():
        raise FastEditError("aider_edit: blocks is empty. Put the chunks in @blocks")
    found: list[Chunk] = []
    state = "outside"
    raw_path = ""
    explicit = False
    opened = 0
    search: list[str] = []
    replace: list[str] = []
    for lineno, raw in enumerate(_lines(blocks), start=1):
        line = raw.removesuffix("\r")
        st = line.strip()
        if state == "outside":
            if not st or st.startswith("```"):
                continue
            if st in _OPEN:
                if not raw_path:
                    raise FastEditError(
                        f"aider_edit: line {lineno}: put the file path on the "
                        "line before <<<<<<< SEARCH"
                    )
                state, opened, search, replace = "search", lineno, [], []
            elif st == "=======" or st in _CLOSE:
                raise FastEditError(
                    f"aider_edit: line {lineno}: unexpected {st!r} outside chunk "
                    "(use text_replace edits for files containing conflict markers)"
                )
            else:
                raw_path = _clean_path(line)
                if not raw_path:
                    raise FastEditError(_BAD_PATH.format(lineno, line))
                explicit = True
            continue
        if st in _OPEN or (st in _CLOSE and state == "search") or (st == "=======" and state == "replace"):
            raise FastEditError(
                f"aider_edit: line {lineno}: unbalanced {st!r} inside {state.upper()} "
                f"opened at line {opened} (use text_replace edits for files "
                "containing conflict markers)"
            )
        if st == "=======":
            state = "replace"
        elif st in _CLOSE:
            label, at = _split_place(raw_path)
            key = edit_key("\n".join(search), "\n".join(replace), at)
            inherited_from = 0 if explicit else len(found)
            chunk = Chunk(
                len(found) + 1,
                label,
                at,
                search,
                replace,
                Path(label).resolve(),
                key,
                inherited_from=inherited_from,
            )
            if not search and at is not None:
                raise chunk.error(
                    f"a new file cannot have line numbers. If the name is {raw_path!r}, use copy"
                )
            found.append(chunk)
            raw_path, explicit, state = label, False, "outside"
        else:
            (search if state == "search" else replace).append(line)
    if state != "outside":
        raise FastEditError(_UNCLOSED.format(opened))
    if not found:
        raise FastEditError("aider_edit: no chunks. Write the path, then <<<<<<< SEARCH")
    return found


# ---------- files ----------


class Source:
    """A file before the task, as lines with no line endings."""

    def __init__(self, path: Path, label: str, records: TaskRecords) -> None:
        self.path = path
        self.label = label
        if path.exists() and not path.is_file():
            raise FastEditError(f"{label} is not a file. Write the path of a file")
        self.data: bytes | None = path.read_bytes() if path.exists() else None
        raw = (self.data or b"").decode("utf-8", "surrogateescape")
        self.eol = "\r\n" if "\r\n" in raw else "\n"
        self.final_eol = not raw or raw.endswith("\n")
        self.ends: list[str] = []
        lines: list[str] = []
        for line in _lines(raw):
            body = line.removesuffix("\r") if self.eol == "\r\n" else line
            lines.append(body)
            self.ends.append("\r\n" if body != line else "\n")
        if lines and not self.final_eol:
            self.ends[-1] = ""
        self.text = Text(lines)
        self.record: FileRecord = records.file(path, self.data)

    @property
    def lines(self) -> list[str]:
        return self.text.lines

    def joined(self, span: Span | None = None) -> str:
        return "".join(f"{line}\n" for line in (self.lines[slice(*span)] if span else self.lines))

    def build(self, edits: list[Chunk]) -> bytes:
        """Apply the chunks from the last line to the first."""
        pairs = list(zip(self.lines, self.ends, strict=True))
        spans: list[tuple[Span, list[str]]] = []
        for b in edits:
            if b.place is None:
                continue
            first, end, head, tail = _trimmed_span(self.lines, b)
            spans.append(((first, end), b.out[head : len(b.out) - tail]))
        for (first, end), new in sorted(spans, key=lambda pair: pair[0], reverse=True):
            fresh = [(line, self.eol) for line in new]
            if end == len(pairs) and fresh:
                if first > 0 and not pairs[first - 1][1]:
                    pairs[first - 1] = (pairs[first - 1][0], self.eol)
                fresh = [(line, eol or self.eol) for line, eol in fresh]
                if not self.final_eol:
                    fresh[-1] = (fresh[-1][0], "")
            pairs[first:end] = fresh
        return "".join(line + eol for line, eol in pairs).encode("utf-8", "surrogateescape")


def _trimmed_span(lines: list[str], chunk: Chunk) -> tuple[int, int, int, int]:
    """Return (first, end, head, tail) trimming unchanged literal boundary lines outside skips."""
    place = chunk.place
    if place is None:
        return 0, 0, 0, 0
    first, end = place.span
    old = lines[first:end]
    new = chunk.out
    max_head = min(len(old), len(new))
    max_tail = max_head
    if place.skips:
        max_head = min(max_head, place.skips[0][0] - first)
        max_tail = min(max_tail, end - place.skips[-1][1])
    head = 0
    while head < max_head and old[head] == new[head]:
        head += 1
    tail = 0
    limit = min(max_tail, min(len(old), len(new)) - head)
    while tail < limit and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    return first + head, end - tail, head, tail


@dataclass
class Capture:
    chunk: Chunk
    text: list[str] | str  # whole lines, or the rest of a line
    indent: str  # of the mark in SEARCH
    note: str
    kept: bool = False
    moved: bool = False


def _ranges(chunks: list[Chunk], size: int) -> dict[int, list[Span]]:
    """Return the valid range of each chunk of a file.

    A chunk starts after the chunks above it, and ends before the chunks below it. So the
    range starts at the first line where the chunks above can end, and it ends at the last
    line where the chunks below can start. The chunks below come first, from tail to head.
    """
    highs: dict[int, int] = {}
    high = size
    for chunk in reversed(chunks):
        highs[chunk.idx] = high
        if chunk.ways:
            high = max((a for a, b in chunk.ways if b <= high), default=-1)
    if high < 0:  # not listed from head to tail: use only the lines that are not taken
        taken = sorted(b.place.span for b in chunks if b.place)
        edges = [0, *(x for span in taken for x in span), size]
        gaps = [(a, b) for a, b in zip(edges[::2], edges[1::2], strict=True) if a < b]
        return {chunk.idx: gaps for chunk in chunks}
    low = 0
    found: dict[int, list[Span]] = {}
    for chunk in chunks:
        found[chunk.idx] = [(low, highs[chunk.idx])]
        if chunk.ways:
            low = min(b for a, b in chunk.ways if a >= low)
    return found


def _closest(lines: list[str], wanted: str, start: int = 0) -> str:
    if start >= len(lines):
        return "The file ends before them" if start else "The file is empty"
    want = wanted.strip()
    best, score = start, -1.0
    matcher = difflib.SequenceMatcher(None, "", want, autojunk=False)
    for i in range(start, len(lines)):
        matcher.set_seq1(lines[i].strip())
        if matcher.real_quick_ratio() > score and matcher.quick_ratio() > score:
            ratio = matcher.ratio()
            if ratio > score:
                best, score = i, ratio
    return f"Closest to {want[:40]!r}: L{best + 1} {lines[best].strip()[:60]!r}"


def _is_ellipsis(line: str) -> bool:
    return line.strip() == "..."


def _count(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _file_line(place: Place, i: int) -> int:
    """Return the file line of SEARCH line i."""
    return next(s + d for s, part in zip(place.starts, place.parts, strict=True) for d, k in enumerate(part) if k == i)


# ---------- one group of files ----------


class Group:
    """Files that share a name: all of them are ready before one of them is written."""

    def __init__(self, chunks: list[Chunk], sources: dict[Path, Source], records: TaskRecords) -> None:
        self.chunks = chunks
        self.sources = sources
        self.records = records
        self.captures: dict[str, list[Capture]] = {}
        self.bare_notes: list[tuple[Chunk, str, bool]] = []
        self.notes: list[str] = []

    def plan(self) -> dict[Path, bytes]:
        """Return the new bytes of each file that has a chunk to apply."""
        self._locate_all()
        self._each(self._build)
        self._check_overlap()
        self._check_loose()
        self._check_unused()
        out: dict[Path, bytes] = {}
        for path, source in self.sources.items():
            todo = [b for b in self.chunks if b.path == path and not b.done]
            if not todo:
                continue
            if source.data is None:
                body = "".join(f"{line}\n" for line in todo[0].out)
                out[path] = body.encode("utf-8", "surrogateescape")
            else:
                out[path] = source.build(todo)
        self._write_notes()
        return out

    def _each(self, step: Callable[[Chunk], None]) -> None:
        """Run a step for all chunks, and report all errors together."""
        failed: dict[int, FastEditError] = {}
        for chunk in self.chunks:
            try:
                step(chunk)
            except FastEditError as exc:  # noqa: PERF203
                failed[chunk.idx] = exc
        self._report(failed)

    def _report(self, failed: dict[int, FastEditError]) -> None:
        errors: list[str] = []
        for chunk in self.chunks:
            if chunk.idx in failed:
                text = str(failed[chunk.idx])
                errors.append(text if text.startswith("chunk #") else str(chunk.error(text)))
        if errors:
            raise FastEditError("\n\n".join(errors))

    # ---------- find the place ----------

    def _locate_all(self) -> None:
        """Place the chunks that are clear in the file, then the others in their range."""
        failed: dict[int, FastEditError] = {}
        todo = self.chunks
        free: dict[int, list[Span]] = {}
        while todo:
            count = len(todo)
            for chunk in todo:
                failed.pop(chunk.idx, None)
                try:
                    self._locate(chunk, free.get(chunk.idx))
                except FastEditError as exc:
                    failed[chunk.idx] = exc
            todo = [b for b in self.chunks if b.idx in failed]
            if free and len(todo) == count:
                break
            for path, source in self.sources.items():
                free |= _ranges([b for b in self.chunks if b.path == path], len(source.lines))
        self._capture_all(failed)
        self._report(failed)

    def _capture_all(self, failed: dict[int, FastEditError]) -> None:
        for chunk in self.chunks:
            if chunk.place is not None:
                try:
                    self._capture(chunk, self.sources[chunk.path], chunk.place)
                except FastEditError as exc:
                    failed[chunk.idx] = exc

    @staticmethod
    def _choose(
        chunk: Chunk, finder: Finder, free: list[Span] | None
    ) -> tuple[Place | None, FastEditError | None]:
        """Look in the file. If there is more than one match, look in the valid range."""
        try:
            return finder.choose(chunk.label), None
        except FastEditError as exc:
            if free is None:
                return None, exc
            if chunk.at is not None:
                try:
                    place = finder.choose_in(chunk.label, free)
                except FastEditError:
                    return None, exc
                if place is not None:
                    first, last = chunk.at[0], chunk.at[1]
                    finder.moved_from = f"L{first}" + ("" if last is None else f"-{last}")
                    return place, None
                return None, exc
            if not isinstance(exc, ManyPlaces):
                return None, exc
        try:
            return finder.choose_in(chunk.label, free), None
        except FastEditError as exc:
            return None, exc

    def _locate(self, chunk: Chunk, free: list[Span] | None) -> None:
        source = self.sources[chunk.path]
        chunk.state = source.record.state(chunk.key)
        # An equal text can be at another place, so "it is still there" is not proof.
        chunk.by_range = source.record.state(chunk.range_key) is not None
        one_of_many = chunk.at is not None or chunk.by_range
        if chunk.state == DONE:
            chunk.done = True
            return
        if not chunk.search:
            self._locate_new(chunk, source)
            return
        if source.data is None:
            raise chunk.error("file does not exist (use empty SEARCH chunk or copy to create)")
        stale = chunk.state == STALE
        in_check = stale and source.record.same_run
        if in_check and one_of_many:
            chunk.done = True
            return
        has_mark = any(mark_of(line) for line in chunk.search)
        if not has_mark:
            self._fix_indent(chunk, source, free or [])
        finder = Finder(source.text, chunk.search, chunk.at)
        place, problem = self._choose(chunk, finder, free)
        if place is None and problem is None:
            finder, place, problem, has_mark = self._locate_fallback(
                chunk, source, finder, free, has_mark=has_mark, stale=stale
            )
        chunk.ways = [place.span] if place else [p.span for p in finder.places]
        if stale and one_of_many and (place is not None or problem is not None):
            raise chunk.error(APPLIED)
        if place is None:
            if stale:
                gone = problem is None and (in_check or not chunk.replace)
                if gone or (chunk.replace and self._replace_is_there(chunk, source)):
                    chunk.done = True
                    return
                if problem is None:
                    raise chunk.error(APPLIED)
            raise problem or self._not_found(chunk, source, finder, has_mark)
        if finder.by_range:
            chunk.by_range = True
            chunk.equal = [p.span for p in finder.places]
        if finder.moved_from:
            chunk.moved_from = finder.moved_from
        for i, line in chunk.cut.items():
            if line in chunk.replace:
                full = source.lines[_file_line(place, i)]
                chunk.replace = [full if ln == line else ln for ln in chunk.replace]
                chunk.cut_kept.add(i)
        chunk.place = place

    def _locate_fallback(
        self,
        chunk: Chunk,
        source: Source,
        finder: Finder,
        free: list[Span] | None,
        *,
        has_mark: bool,
        stale: bool,
    ) -> tuple[Finder, Place | None, FastEditError | None, bool]:
        place: Place | None = None
        problem: FastEditError | None = None
        if not finder.framed and self._trim_noop_edges(chunk):
            has_mark = any(mark_of(line) for line in chunk.search)
            if not has_mark:
                self._fix_indent(chunk, source, free or [])
            finder = Finder(source.text, chunk.search, chunk.at)
            place, problem = self._choose(chunk, finder, free)
        if place is not None or problem is not None or not finder.framed or stale:
            return finder, place, problem, has_mark
        if has_mark and self._fix_mark_indent(chunk, source, free):
            finder = Finder(source.text, chunk.search, chunk.at)
            place, problem = self._choose(chunk, finder, free)
        if place is None and problem is None and self._fix_trailing_space(chunk, source, free):
            finder = Finder(source.text, chunk.search, chunk.at)
            place, problem = self._choose(chunk, finder, free)
        if place is None and problem is None:
            finder, place, problem = self._cut_lines(chunk, source, finder, free)
        return finder, place, problem, has_mark

    @staticmethod
    def _cut_lines(
        chunk: Chunk, source: Source, finder: Finder, free: list[Span] | None
    ) -> tuple[Finder, Place | None, FastEditError | None]:
        """Match a long SEARCH line by its start, as if it ended with '...'."""
        cut = {
            i: line
            for i, line in enumerate(chunk.search)
            if mark_of(line) is None and line not in source.text
        }
        if not cut or any(len(line.strip()) < MIN_CUT for line in cut.values()):
            return finder, None, None
        search = [f"{ln}...{DELETED}" if i in cut else ln for i, ln in enumerate(chunk.search)]
        other = Finder(source.text, search, chunk.at)
        place, problem = Group._choose(chunk, other, free)
        if place is None and problem is None:
            return finder, None, None
        chunk.search, chunk.cut = search, cut
        return other, place, problem

    def _locate_new(self, chunk: Chunk, source: Source) -> None:
        if source.data is None:
            return
        same_text = source.lines == chunk.replace and source.final_eol
        if same_text or (chunk.state == STALE and source.record.same_run):
            chunk.done = True
            return
        raise chunk.error("file already exists; provide SEARCH lines to edit it")

    def _edge_mark_used_elsewhere(self, chunk: Chunk, edge: int, mark: Mark) -> bool:
        s_idx = len(chunk.search) - 1 if edge == -1 else 0
        r_idx = len(chunk.replace) - 1 if edge == -1 else 0
        if mark.name:
            for other in self.chunks:
                for i, ln in enumerate(other.search):
                    if other is chunk and i == s_idx:
                        continue
                    if (m := mark_of(ln)) and m.name == mark.name:
                        return True
                for i, ln in enumerate(other.replace):
                    if other is chunk and i == r_idx:
                        continue
                    if (m := mark_of(ln)) and m.name == mark.name:
                        return True
            return False
        for i, ln in enumerate(chunk.search):
            if i != s_idx and (m := mark_of(ln)) and not m.name and m.whole:
                return True
        return any(
            i != r_idx and (m := mark_of(ln)) and not m.name and m.whole
            for i, ln in enumerate(chunk.replace)
        )

    def _trim_noop_edges(self, chunk: Chunk) -> bool:
        """Trim identical leading/trailing whole-line '...' marks that are no-ops."""
        trimmed = False
        while len(chunk.search) > 1 and len(chunk.replace) > 1:
            changed = False
            for edge in (-1, 0):
                line = chunk.search[edge]
                if line != chunk.replace[edge]:
                    continue
                mark = mark_of(line)
                if mark is None or not mark.whole or mark.name == DELETED:
                    continue
                if self._edge_mark_used_elsewhere(chunk, edge, mark):
                    continue
                chunk.search.pop(edge)
                chunk.replace.pop(edge)
                trimmed = changed = True
                break
            if not changed:
                break
        return trimmed

    def _fix_trailing_space(self, chunk: Chunk, source: Source, free: list[Span] | None) -> bool:
        """Match uniquely ignoring trailing spaces/tabs, preserving them on unchanged lines."""
        rstripped_text = Text([ln.rstrip(" \t") for ln in source.lines])
        rstripped_search = [
            ln if (m := mark_of(ln)) and m.whole else ln.rstrip(" \t") for ln in chunk.search
        ]
        sf = Finder(rstripped_text, rstripped_search, chunk.at)
        place, _ = Group._choose(chunk, sf, free)
        if place is None:
            return False
        updated_search = list(chunk.search)
        replacements: dict[str, str] = {}
        changed = False
        for start, part in zip(place.starts, place.parts, strict=True):
            for d, i in enumerate(part):
                old_line = chunk.search[i]
                actual = source.lines[start + d]
                if mark_of(old_line) is None and old_line != actual:
                    updated_search[i] = actual
                    replacements[old_line] = actual
                    changed = True
        if not changed:
            return False
        chunk.search = updated_search
        chunk.replace = [replacements.get(ln, ln) for ln in chunk.replace]
        self.notes.append(
            f"{chunk.label}:{place.first + 1}-{place.end}: matched ignoring trailing spaces. "
            "Wrong? 'aaah undo'"
        )
        return True

    @staticmethod
    def _fix_mark_indent(chunk: Chunk, source: Source, free: list[Span] | None) -> bool:
        """Repair a uniform indent shift (or spaces <-> tabs) on a chunk containing '...' marks."""
        stripped_text = Text([ln.lstrip(" \t") for ln in source.lines])
        stripped_search = [
            ln if (m := mark_of(ln)) and m.whole else ln.lstrip(" \t") for ln in chunk.search
        ]
        sf = Finder(stripped_text, stripped_search, chunk.at)
        place, _ = Group._choose(chunk, sf, free)
        if place is None:
            return False
        pairs: list[tuple[str, str]] = []
        for start, part in zip(place.starts, place.parts, strict=True):
            for d, i in enumerate(part):
                old_line = chunk.search[i]
                if not old_line.strip():
                    continue
                actual = source.lines[start + d]
                old_ind = old_line[: len(old_line) - len(old_line.lstrip(" \t"))]
                new_ind = actual[: len(actual) - len(actual.lstrip(" \t"))]
                pairs.append((old_ind, new_ind))
        transform = _indent_transform(pairs)
        if transform is None:
            return False

        def shift(lines: list[str], *, plain: frozenset[int] = frozenset()) -> list[str] | None:
            out: list[str] = []
            for idx, ln in enumerate(lines):
                if not ln.strip():
                    out.append(ln)
                    continue
                m = mark_of(ln)
                if m is not None and m.whole and not m.before and idx not in plain:
                    out.append(ln)
                    continue
                mapped = transform(ln)
                if mapped is None:
                    return None
                out.append(mapped)
            return out

        new_search = shift(chunk.search, plain=place.plain)
        new_replace = shift(chunk.replace)
        if new_search is None or new_replace is None:
            return False
        chunk.search, chunk.replace = new_search, new_replace
        return True

    @staticmethod
    def _fix_indent(chunk: Chunk, source: Source, free: list[Span]) -> None:
        """Correct the indentation of a plain chunk, when all lines have the same shift."""
        if next(spans_of(source.text, chunk.search, lambda _m: False), None) is not None:
            return
        old, new = ("".join(f"{ln}\n" for ln in part) for part in (chunk.search, chunk.replace))
        fixed = _repair_indent(source.joined(), old, new)
        if fixed is None and len(free) == 1:
            fixed = _repair_indent(source.joined(free[0]), old, new)
            if fixed is not None:
                chunk.by_range = True
                bare = Text([line.strip() for line in source.lines])
                chunk.equal = list(spans_of(bare, [ln.strip() for ln in chunk.search], lambda _m: False))
        if fixed is not None:
            chunk.search, chunk.replace = (_lines(part) for part in fixed)

    def _replace_is_there(self, chunk: Chunk, source: Source) -> bool:
        names = self._names_in_search()
        bare = any((m := mark_of(ln)) and not m.name for ln in chunk.search)

        def wild(mark: Mark) -> bool:
            return mark.name in names or (not mark.name and bare)

        if next(spans_of(source.text, chunk.replace, wild), None) is not None:
            return True
        if any(mark_of(line) for line in chunk.search):
            return False
        new = [f"{line}\n" for line in chunk.replace]
        return _stripped_hit(source.joined(), new) is not None

    def _names_in_search(self) -> set[str]:
        return {m.name for b in self.chunks for ln in b.search if (m := mark_of(ln)) and m.name}

    def _not_found(
        self, chunk: Chunk, source: Source, finder: Finder, has_mark: bool
    ) -> FastEditError:
        if not finder.framed:
            return chunk.error("write a line before and after each '...'")
        if any(_LAZY.match(line) for line in chunk.search):
            return chunk.error("SEARCH not found. To skip lines, write only '...' on the line")
        missing = [ln for ln in chunk.search if ln not in source.text and mark_of(ln) is None]
        earlier = [b for b in self.chunks[: self.chunks.index(chunk)] if b.path == chunk.path]
        if any(ln.strip() and ln in b.replace for ln in missing for b in earlier):
            return chunk.error(
                "SEARCH not found. It quotes an earlier chunk, but SEARCH sees the file "
                "before this task. Quote the old text, or join the chunks"
            )
        if has_mark:
            if len(finder.parts) > 1 and finder.part_starts[0]:
                first = finder.part_starts[0][0]
                last = chunk.search[finder.parts[-1][-1]]
                return chunk.error(
                    f"the first lines match at L{first + 1}, but the last lines are not below "
                    f"them. {_closest(source.lines, last, first + 1)}"
                )
            return chunk.error(f"SEARCH not found. {_closest(source.lines, chunk.search[0])}")
        if len(chunk.search) == 1 and (needle := chunk.search[0]):
            for i, line in enumerate(source.lines, start=1):
                if needle in line:
                    return chunk.error(
                        f"SEARCH is a part of L{i}. Write the full line, or use text_replace"
                    )
        old = "".join(f"{line}\n" for line in chunk.search)
        hint = _closest_window_hint(source.joined(), old)
        new = "".join(f"{line}\n" for line in chunk.replace)
        is_new = new and f"\n{new}" not in f"\n{old}"  # a part of SEARCH proves nothing
        if is_new and next(spans_of(source.text, chunk.replace, lambda _m: False), None):
            hint += (
                "\n(the new text is already in the file; "
                "if this edit is done, remove it from the batch)"
            )
        if not has_mark and len(chunk.search) >= 10:
            hint += "\n(tip: for long chunks, keep first and last lines and skip the middle with '...')"
        inherited = (
            f" (inherited path from chunk #{chunk.inherited_from}; "
            "add the file path above this chunk if it belongs to another file)"
            if chunk.inherited_from
            else ""
        )
        return chunk.error(f"SEARCH not found.{inherited}{hint}")

    def _capture(self, chunk: Chunk, source: Source, place: Place) -> None:
        taken: list[tuple[int, Mark, list[str] | str, str]] = []
        for start, part in zip(place.starts, place.parts, strict=True):
            for d, i in enumerate(part):
                line, mark = source.lines[start + d], mark_of(chunk.search[i])
                if mark and i not in place.plain and line != chunk.search[i]:
                    if i in chunk.cut:
                        if i in chunk.cut_kept:
                            self.notes.append(
                                f"{chunk.label}:{start + d + 1} matched by its start, kept the "
                                "rest of the line. Wrong? 'aaah undo'"
                            )
                        else:
                            self.notes.append(
                                f"{chunk.label}:{start + d + 1} matched by its start, accepted for "
                                "now. Next time, end a cut line with ..."
                            )
                        continue
                    rest = line[len(mark.before) :]
                    taken.append((i, mark, rest, f"{start + d + 1}: {_count(len(rest), 'character')}"))
        marks = [
            (i, m)
            for i, ln in enumerate(chunk.search)
            if i not in place.plain and (m := mark_of(ln)) and m.whole
        ]
        for (first, end), (i, mark) in zip(place.skips, marks, strict=True):
            real = next((q for q in range(first, end) if _is_ellipsis(source.lines[q])), None)
            if not mark.name and real is not None:
                if chunk.state == STALE and self._replace_is_there(chunk, source):
                    chunk.done, chunk.place = True, None
                    return
                raise chunk.error(
                    f"'...' skips L{first + 1}-{end}, and L{real + 1} is a real '...'. "
                    "Name the skip: '...body' to paste it, '...deleted' to delete it"
                )
            note = f"{first + 1}-{end}: {_count(end - first, 'line')}"
            taken.append((i, mark, source.lines[first:end], note))
            chunk.last_skip = note
        self._find_later_end(chunk, source, place)
        for _, mark, text, note in sorted(taken, key=lambda t: t[0]):
            if not mark.name:
                chunk.bare.append(text)
                self.bare_notes.append((chunk, note, False))
            elif mark.name == DELETED:
                self._note_skip(chunk, DELETED, note, "deleted")
            elif mark.name in chunk.captures:
                raise chunk.error(f"'...{mark.name}' is captured 2 times. Use another name")
            else:
                cap = Capture(chunk, text, mark.before, note)
                chunk.captures[mark.name] = cap
                self.captures.setdefault(mark.name, []).append(cap)

    def _find_later_end(self, chunk: Chunk, source: Source, place: Place) -> None:
        """A chunk ends at the first match. If there is a later one, give its path."""
        if not place.skips or (chunk.at and chunk.at[1]):
            return
        below = [
            c.place.first
            for c in self.chunks
            if c.place and c.path == chunk.path and c.place.first >= place.end
        ]
        end = later_end(source.text, chunk.search, place, min(below, default=len(source.lines)))
        if end is not None:
            chunk.later = f". Later end? 'aaah undo', use {chunk.label}:{place.first + 1}-{end}"

    def _note_skip(self, chunk: Chunk, name: str, note: str, what: str) -> None:
        later = chunk.later if chunk.later and note == chunk.last_skip else ". Wrong? 'aaah undo'"
        where, count = note.split(": ", 1)
        self.notes.append(f"{chunk.label}:{where}: '...{name}' {what} {count}{later}")

    def _check_overlap(self) -> None:
        errors: list[str] = []
        for path, source in self.sources.items():
            placed: list[tuple[Span, Span, Chunk]] = []
            for b in self.chunks:
                if b.path != path or b.place is None or b.done:
                    continue
                first, end, head, tail = _trimmed_span(source.lines, b)
                if first == end and len(b.out) - head - tail == 0:
                    continue
                placed.append(((first, end), b.place.span, b))
            placed.sort(key=lambda item: (item[0], item[2].idx))
            for (span, raw_one, one), (other, raw_two, two) in itertools.pairwise(placed):
                if span[1] <= other[0] and span != other:
                    continue
                (a, x), (b, y) = sorted(((one.idx, raw_one), (two.idx, raw_two)))
                errors.append(
                    f"{source.label}: chunks #{a} (L{x[0] + 1}-{x[1]}) and #{b} "
                    f"(L{y[0] + 1}-{y[1]}) overlap. Write them as one chunk"
                )
            new = [b for b in self.chunks if b.path == path and not b.search and not b.done]
            if len(new) > 1:
                errors.append(
                    f"{source.label}: chunks #{new[0].idx} and #{new[1].idx} create the same "
                    "file. Write them as one chunk"
                )
        if errors:
            raise FastEditError("\n\n".join(errors))

    # ---------- build REPLACE ----------

    def _resolve_capture(self, chunk: Chunk, name: str) -> Capture | None:
        """Resolve a capture name locally in this chunk first, then across the batch."""
        own = chunk.captures.get(name)
        if own is not None:
            return own
        caps = self.captures.get(name)
        if not caps:
            return None
        if len(caps) == 1:
            return caps[0]
        external = [
            c
            for c in caps
            if not any((m := mark_of(ln)) and m.name == name for ln in c.chunk.replace)
        ]
        if len(external) == 1:
            return external[0]
        raise chunk.error(f"'...{name}' is captured {len(caps)} times. Use another name")

    def _build(self, chunk: Chunk) -> None:
        marks = [mark_of(line) for line in chunk.replace]
        if chunk.done:
            for mark in marks:
                if mark and mark.name and mark.name in self.captures:
                    cap = self._resolve_capture(chunk, mark.name)
                    if cap is not None:
                        if cap.chunk is chunk:
                            cap.kept = True
                        else:
                            cap.moved = True
            return
        if self._is_already_moved(chunk, marks):
            chunk.done = True
            return
        kinds = {isinstance(text, list) for text in chunk.bare}
        pasted = [m is not None and not m.name and m.whole in kinds for m in marks]
        if len(chunk.bare) > 1 and any(pasted):
            raise chunk.error(
                f"{len(chunk.bare)} '...' in SEARCH. Name the ones you paste: "
                "'...a', '...b'; name the others '...deleted'"
            )
        chunk.skipped = bool(chunk.bare) and not any(pasted)
        if any(pasted):
            self.bare_notes = [(b, n, k or b is chunk) for b, n, k in self.bare_notes]
        for i, mark in enumerate(marks):
            if mark is not None and mark.name in self.captures:
                self._paste_name(chunk, i, mark)
            elif mark is not None and pasted[i]:
                text = chunk.bare[0]
                if isinstance(text, list):
                    self._check_lost(chunk, i, chunk, "")
                    chunk.out += text
                else:
                    chunk.out.append(mark.before + text)
            else:
                chunk.out.append(chunk.replace[i])
        self._check_again(chunk)

    def _is_already_moved(self, chunk: Chunk, marks: list[Mark | None]) -> bool:
        """The chunk with the capture is done. This one must then be done too."""
        captured_before = {
            m.name for b in self.chunks if b.done for ln in b.search if (m := mark_of(ln)) and m.name
        }
        lost = [
            m.name for m in marks
            if m and m.name in captured_before and m.name not in self.captures and m.name != DELETED
        ]
        if not lost:
            return False
        source = self.sources[chunk.path]
        if chunk.state in (DONE, STALE) and (
            next(spans_of(source.text, chunk.replace, lambda m: m.name in lost), None) is not None
        ):
            return True
        raise chunk.error(
            f"'...{lost[0]}' was already moved, but it is not here. "
            "Run 'aaah undo', then send the batch again"
        )

    def _paste_name(self, chunk: Chunk, i: int, mark: Mark) -> None:
        cap = self._resolve_capture(chunk, mark.name)
        if cap is None:
            return
        if isinstance(cap.text, list) != mark.whole:
            how = (
                "is whole lines; write it alone on a line"
                if isinstance(cap.text, list)
                else "is the rest of a line; write it after the start of that line"
            )
            raise chunk.error(f"'...{mark.name}' {how}")
        if cap.chunk is chunk:
            cap.kept = True
        else:
            cap.moved = True
        if isinstance(cap.text, str):
            chunk.out.append(mark.before + cap.text)
            return
        self._check_lost(chunk, i, cap.chunk, mark.name)
        chunk.out += self._indent(chunk, mark, cap.text, cap.indent)

    def _indent(self, chunk: Chunk, mark: Mark, lines: list[str], was: str) -> list[str]:
        """Put the first captured line at the column of the mark."""
        to = mark.before
        first = next((ln for ln in lines if ln.strip()), None)
        if first is None or not to or to == was:
            return lines
        have = first[: len(first) - len(first.lstrip(" \t"))]
        if have == to:
            return lines
        if have and set(have) != set(to):
            kind = "tabs" if "\t" in have else "spaces"
            raise chunk.error(
                f"'...{mark.name}' holds lines that start with {kind}. "
                "Indent the mark in the same way, or write the lines"
            )
        self.notes.append(
            f"{chunk.label}: '...{mark.name}' indented from {len(have)} to {len(to)}. "
            "Wrong? 'aaah undo'"
        )
        return [
            to + ln[len(have) :] if ln.strip() and ln.startswith(have) else ln for ln in lines
        ]

    def _check_lost(self, chunk: Chunk, i: int, source: Chunk, name: str) -> None:
        """A capture has only the skipped lines, so guard moves and bare '...' against loss."""
        search = source.search
        plain = source.place.plain if source.place else frozenset()
        edges = [
            k for k, ln in enumerate(search) if k not in plain and (m := mark_of(ln)) and m.whole
        ]
        at = next(k for k in edges if (m := mark_of(search[k])) and m.name == name)
        low = max((k + 1 for k in edges if k < at), default=0)
        high = min((k for k in edges if k > at), default=len(search))
        before = chunk.replace[i - 1] if i else None
        after = chunk.replace[i + 1] if i + 1 < len(chunk.replace) else None
        for side, near, where in ((search[low:at], before, "before"), (search[at + 1 : high], after, "after")):
            if any(ln in chunk.replace or (source is not chunk and ln in source.replace) for ln in side):
                continue
            if near is not None and near.strip() and near not in chunk.search:
                continue
            line = (side[-1] if where == "before" else side[0]).strip()
            if source is chunk and name:
                what = repr(line) if len(side) == 1 else _count(len(side), "line")
                self.notes.append(
                    f"{chunk.label}: deleted {what} {where} '...{name}'. Wrong? 'aaah undo'"
                )
                continue
            text = f"{line!r} would be lost. Write it, or a new line, {where} '...{name}' in REPLACE"
            if not name:
                text += ". For a real '...', use '...deleted' in SEARCH"
            raise chunk.error(text)

    def _check_again(self, chunk: Chunk) -> None:
        """Stop an edit that would be made a second time."""
        place = chunk.place
        if place is None or chunk.search == chunk.replace:
            return
        names = {m.name for ln in chunk.replace if (m := mark_of(ln)) and m.name in self.captures}
        if any(
            (cap := self._resolve_capture(chunk, n)) is not None
            and cap.chunk is not chunk
            and cap.chunk.path == chunk.path
            for n in names
        ):
            return  # a move in one file: the same bytes come out
        captures = bool(chunk.bare) or bool(chunk.captures)
        result = Text(chunk.out)
        if next(spans_of(result, chunk.search, lambda _m: captures), None) is None:
            return
        source = self.sources[chunk.path]
        own = {n for n in names if n in chunk.captures}
        if names - own:
            there = next(spans_of(source.text, chunk.out, lambda _m: False), None)
        else:
            there = next(
                (
                    (s, e)
                    for s, e in spans_of(
                        source.text,
                        chunk.replace,
                        lambda m: m.name in own or (not m.name and bool(chunk.bare)),
                    )
                    if s < place.end and e > place.first
                ),
                None,
            )
        if there is None:
            return
        if chunk.state in (DONE, STALE):
            chunk.done, chunk.out = True, []
            return
        raise chunk.error(
            f"REPLACE is already at L{there[0] + 1}. "
            "Remove the chunk; to add it again, add a line to SEARCH"
        )

    # ---------- text that could be lost ----------

    def _check_loose(self) -> None:
        """Look at each `...` in REPLACE that nothing captured."""
        errors: list[str] = []
        skipped = [b for b in self.chunks if b.skipped]
        for chunk in self.chunks:
            if chunk.done:
                continue
            bare_prefix = [m.before for ln in chunk.search if (m := mark_of(ln))]
            for line in chunk.replace:
                mark = mark_of(line)
                if mark and mark.name == DELETED and self._deletes():
                    errors.append(str(chunk.error("'...deleted' cannot be pasted. Use another name")))
                    break
                if line in chunk.search or (mark and mark.name in self.captures):
                    continue
                if mark and mark.name and (
                    chunk.skipped or (mark.whole and self._moved_from(chunk, skipped))
                ):
                    errors.append(str(chunk.error(
                        f"'...{mark.name}' is not captured. Name the skip '...{mark.name}' in "
                        "SEARCH too, or '...deleted' to delete it"
                    )))
                    break
                if mark and not mark.name and not chunk.skipped and any(
                    isinstance(text, list) == mark.whole for text in chunk.bare
                ):
                    continue  # it is the paste
                is_bare = mark is not None and not mark.name
                like = is_bare and mark is not None and (
                    mark.whole or any(p and mark.before.startswith(p) for p in bare_prefix)
                    or any(ln.startswith(mark.before) for ln in chunk.search)
                )
                alone = is_bare and mark is not None and mark.whole
                if not alone and not (chunk.search and (like or _LAZY.match(line))):
                    continue
                if mark is not None and mark.whole and (gone := self._moved_from(chunk, skipped)):
                    errors.append(str(chunk.error(
                        f"this chunk did not capture '...', and {gone.label} would lose its "
                        "skipped text. Use '...body' in both places to move it, or "
                        "'...deleted' in SEARCH to delete it"
                    )))
                    break
                if chunk.search:
                    self.notes.append(
                        f"{chunk.label}: wrote {line.strip()!r} as text. "
                        "To paste, capture it with '...name' in SEARCH"
                    )
        if errors:
            raise FastEditError("\n\n".join(errors))

    def _deletes(self) -> bool:
        return any(
            (m := mark_of(ln)) is not None and m.name == DELETED for b in self.chunks for ln in b.search
        )

    @staticmethod
    def _moved_from(chunk: Chunk, skipped: list[Chunk]) -> Chunk | None:
        """Return the chunk that lost a skip, if this chunk has the line next to the skip."""
        for other in skipped:
            whole = [i for i, ln in enumerate(other.search) if (m := mark_of(ln)) and m.whole]
            if other is chunk or not whole:
                continue
            near = (other.search[whole[0] - 1], other.search[whole[-1] + 1])
            if any(ln.strip() and ln in chunk.replace and ln not in chunk.search for ln in near):
                return other
        return None

    def _check_unused(self) -> None:
        errors = [
            str(cap.chunk.error(
                f"'...{name}' is never pasted. Write it in a REPLACE, "
                "or use '...deleted' in SEARCH to delete it"
            ))
            for name, caps in self.captures.items()
            for cap in caps
            if not (cap.kept or cap.moved)
        ]
        if errors:
            raise FastEditError("\n\n".join(errors))

    def _write_notes(self) -> None:
        for chunk in self.chunks:
            if chunk.moved_from and chunk.place and not chunk.done:
                span = chunk.place.span
                self.notes.append(
                    f"{chunk.label}:{span[0] + 1}-{span[1]}: matched outside {chunk.moved_from} "
                    "(only match). Wrong? 'aaah undo'"
                )
            if chunk.by_range and chunk.place and not chunk.done and not chunk.place.skips:
                span = chunk.place.span
                others = sorted({s for s in chunk.equal if s != span})
                also = ", ".join(f"{chunk.label}:{a + 1}-{z}" for a, z in others[:5])
                self.notes.append(
                    f"chunk #{chunk.idx} changed {chunk.label}:{span[0] + 1}-{span[1]}. collision "
                    f"with {also}{' ...' if len(others) > 5 else ''}. "
                    "Option: 'aaah undo', edit and go again"
                )
        for chunk, note, kept in self.bare_notes:
            if not chunk.done:
                self._note_skip(chunk, "", note, "kept" if kept else "deleted")
        for name, caps in self.captures.items():
            for cap in caps:
                self._note_skip(cap.chunk, name, cap.note, "kept" if cap.kept else "moved")


# ---------- the task ----------


def _groups(chunks: list[Chunk], *, atomic: bool) -> list[list[Chunk]]:
    """With atomic=False, files that share a name are one group."""
    if atomic:
        return [chunks]
    root: dict[Path, Path] = {b.path: b.path for b in chunks}

    def top(path: Path) -> Path:
        while root[path] != path:
            path = root[path]
        return path

    external: set[str] = set()
    for chunk in chunks:
        s_names = {
            m.name for ln in chunk.search if (m := mark_of(ln)) and m.name and m.name != DELETED
        }
        r_names = {
            m.name for ln in chunk.replace if (m := mark_of(ln)) and m.name and m.name != DELETED
        }
        external |= r_names - s_names
    owner: dict[str, Path] = {}
    for chunk in chunks:
        for line in (*chunk.search, *chunk.replace):
            mark = mark_of(line)
            if mark and mark.name in external:
                root[top(chunk.path)] = top(owner.setdefault(mark.name, chunk.path))
    found: dict[Path, list[Chunk]] = {}
    for chunk in chunks:
        found.setdefault(top(chunk.path), []).append(chunk)
    return list(found.values())


def run_aider_edit_batch(
    blocks: str,
    *,
    mode: str = "apply",
    validate: str | bool | None = None,
    autofix: bool = False,
    atomic: bool = True,
    show_diff: bool = False,
) -> dict[str, Any]:
    """Apply SEARCH/REPLACE chunks: match, validate, save the record, then write."""
    if mode not in ("check", "apply"):
        raise FastEditError("aider_edit: invalid mode. Use 'apply' or 'check'")
    records = TaskRecords(check=(mode == "check"))
    result: dict[str, Any] = {"changed": 0, "files": [], "diffs": [], "notes": []}
    try:
        for group_chunks in _groups(parse_chunks(blocks), atomic=atomic):
            _run_group(group_chunks, records, result, validate, autofix, show_diff)
    except FastEditError as exc:
        files = ", ".join(result["files"])
        raise FastEditError(
            f"{exc}\n"
            + (f"already written: {files}. " if files else "0 files written. ")
            + "Correct the chunks and send the task again"
        ) from exc
    records.save_done()
    if mode == "check":
        result["files"], result["notes"] = [], []
    return result


def _run_group(
    chunks: list[Chunk],
    records: TaskRecords,
    result: dict[str, Any],
    validate: str | bool | None,
    autofix: bool,
    show_diff: bool,
) -> None:
    sources: dict[Path, Source] = {}
    for chunk in chunks:
        if chunk.path not in sources:
            sources[chunk.path] = Source(chunk.path, chunk.label, records)
    group = Group(chunks, sources, records)
    planned = group.plan()
    for chunk in chunks:
        if chunk.done:
            for key in chunk.keys:
                records.mark_done(chunk.path, key)

    writes: list[FileWrite] = []
    errors: list[str] = []
    for path, data in planned.items():
        source = sources[path]
        if data == source.data:
            continue
        try:
            final = validate_and_write(
                path, data, validate=validate, autofix=autofix, raw_path=source.label, apply=False
            )
        except FastEditError as exc:
            errors.append(str(exc))
            continue
        if final == source.data:
            continue
        keys = [key for b in chunks if b.path == path for key in b.keys]
        writes.append(FileWrite(path, source.data, final, keys))
    if errors:
        raise FastEditError("\n\n".join(errors))

    # A stop in the middle of a move must leave two copies, and never none.
    loses = {cap.chunk.path for caps in group.captures.values() for cap in caps if cap.moved}
    writes.sort(key=lambda w: w.path in loses)
    records.commit(writes)
    for write in writes:
        label = sources[write.path].label
        result["files"].append(label)
        for chunk in chunks:
            if chunk.path == write.path and not chunk.done:
                place = chunk.place
                old = sources[write.path].lines[place.first : place.end] if place else None
                result["changed"] += old != chunk.out
        new = write.new or b""
        if show_diff and (diff := format_diff(label, write.old or b"", new)):
            result["diffs"].append(diff)
    if writes:
        result["notes"] += group.notes

