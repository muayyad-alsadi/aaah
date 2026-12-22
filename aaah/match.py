"""Find the place of an Aider SEARCH chunk that can skip text with `...` or `...name`.

This is a patch tool: it compares lines of text, and it knows nothing about code. It has no
idea of a function, a language, or indentation, and it must stay so (lesson 10 in
docs/rationale.md). A chunk begins where its first lines match. A skip ends at the first
match of the lines after it.
"""

from __future__ import annotations

import bisect
import itertools
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from aaah.records import FastEditError

MAX_PLAIN_MARKS = 10
Span = tuple[int, int]
_MARK = re.compile(r"^(.*?)\.\.\.([A-Za-z_][A-Za-z0-9_]*)?$")


class ManyPlaces(FastEditError):
    """The chunk matches at two or more places. The places of other chunks can settle it."""


@dataclass(frozen=True)
class Mark:
    """`...` or `...name`, at the end of a line or alone on it."""

    before: str
    name: str

    @property
    def whole(self) -> bool:
        return not self.before.strip()


def mark_of(line: str) -> Mark | None:
    found = _MARK.match(line.rstrip())
    return Mark(found[1], found[2] or "") if found else None


class Text:
    """The lines of a file, with an index for fast search."""

    def __init__(self, lines: list[str]) -> None:
        self.lines = lines
        self._index: dict[str, list[int]] = {}
        for i, line in enumerate(lines):
            self._index.setdefault(line, []).append(i)

    def __contains__(self, line: str) -> bool:
        return line in self._index

    def at(self, line: str) -> list[int]:
        return self._index.get(line, [])

    def find(self, part: list[str], marks: list[Mark | None]) -> list[int]:
        """Return each start of a run of lines. A mark stands for the rest of its line."""
        size = len(part)
        plain = [k for k in range(size) if marks[k] is None]
        if plain:
            k = min(plain, key=lambda n: len(self.at(part[n])))
            starts = [i - k for i in self.at(part[k])]
        else:
            starts = list(range(len(self.lines)))
        last = len(self.lines) - size
        return [
            i
            for i in starts
            if 0 <= i <= last
            and all(
                self.lines[i + k] == part[k]
                or ((m := marks[k]) is not None and self.lines[i + k].startswith(m.before))
                for k in range(size)
            )
        ]


@dataclass(frozen=True)
class Place:
    """One way to read a SEARCH chunk at one place."""

    starts: tuple[int, ...]  # file line of each part
    parts: tuple[tuple[int, ...], ...]  # SEARCH lines of each part
    plain: frozenset[int]  # SEARCH lines with a mark that is plain text

    @property
    def first(self) -> int:
        return self.starts[0]

    @property
    def end(self) -> int:
        return self.starts[-1] + len(self.parts[-1])

    @property
    def span(self) -> tuple[int, int]:
        return self.first, self.end

    @property
    def skips(self) -> list[tuple[int, int]]:
        return [
            (self.starts[i] + len(self.parts[i]), self.starts[i + 1])
            for i in range(len(self.parts) - 1)
        ]


class Finder:
    """All places of one SEARCH chunk in one file."""

    def __init__(self, text: Text, search: list[str], at: tuple[int, int | None] | None) -> None:
        self.text = text
        self.search = search
        self.at = at
        self.marks = [mark_of(line) for line in search]
        self.whole = [i for i, m in enumerate(self.marks) if m is not None and m.whole]
        self.framed = True  # there is a line before and after each skip
        self.by_range = False  # more than one match in the file, but one in the valid range
        self.moved_from = ""  # line range that missed, when the file had only one match
        self.parts: list[tuple[int, ...]] = []
        self.part_starts: list[list[int]] = []
        self.levels: list[list[Place]] = []  # the places, for each way to read the marks

    @property
    def places(self) -> list[Place]:
        return [p for level in self.levels for p in level]

    def _readings(self) -> Iterator[list[Place]]:
        """Yield the places for each way to read the marks, most plain text first."""
        maybe_plain = [i for i in self.whole if self.search[i] in self.text]
        if len(maybe_plain) > MAX_PLAIN_MARKS:
            raise FastEditError(
                f"{len(maybe_plain)} '...' lines are also in the file. Write smaller chunks"
            )
        for count in range(len(maybe_plain), -1, -1):
            yield [
                place
                for plain in itertools.combinations(maybe_plain, count)
                for place in self._read(frozenset(plain))
            ]

    def _read(self, plain: frozenset[int]) -> list[Place]:
        parts: list[tuple[int, ...]] = []
        part: list[int] = []
        for i in range(len(self.search)):
            if i in self.whole and i not in plain:
                parts.append(tuple(part))
                part = []
            else:
                part.append(i)
        parts.append(tuple(part))
        framed = all(parts)
        if not plain:
            self.framed = framed
        if not framed:
            return []
        starts = [
            self.text.find(
                [self.search[i] for i in p], [None if i in plain else self.marks[i] for i in p]
            )
            for p in parts
        ]
        if not plain:
            self.parts, self.part_starts = parts, starts
        ways = (self._first_matches(starts, parts, first) for first in starts[0])
        # With no match below one line, there is also none below a later line.
        return [Place(w, tuple(parts), plain) for w in itertools.takewhile(bool, ways) if w]

    @staticmethod
    def _first_matches(
        starts: list[list[int]], parts: list[tuple[int, ...]], first: int
    ) -> tuple[int, ...] | None:
        """Put each part at its first match below the part before it."""
        way = [first]
        for n in range(1, len(parts)):
            k = bisect.bisect_left(starts[n], way[-1] + len(parts[n - 1]))
            if k == len(starts[n]):
                return None
            way.append(starts[n][k])
        return tuple(way)

    # ---------- choose ----------

    def choose(self, label: str) -> Place | None:
        """Return the only match in the file, or None if the chunk is not there."""
        self.levels = list(self._readings())
        if self.at is not None:
            return self._choose_at(label, self.at) if self.places else None
        return self._pick(label, self.levels)

    def choose_in(self, label: str, free: list[Span]) -> Place | None:
        """Return the only match in the valid range: the lines that no other chunk needs.

        Two matches in the file are not an error. Two matches in this range are an error.
        This is lesson 10 in docs/rationale.md, a core decision. Do not change it.
        """
        place = self._pick(
            label,
            [
                [p for p in level if any(a <= p.first and p.end <= b for a, b in free)]
                for level in self.levels
            ],
        )
        self.by_range = place is not None
        return place

    @staticmethod
    def _pick(label: str, levels: list[list[Place]]) -> Place | None:
        best = next((level for level in levels if level), None)
        if best is None:
            return None
        found = best[0]
        others = [p for p in best if p.span != found.span]
        for level in levels:
            if level is not best:
                others += [p for p in level if p.first >= found.end or p.end <= found.first]
        if not others:
            return found
        places = [found, *others]
        count = len({p.span for p in places})
        more = " ..." if count > 5 else ""
        raise ManyPlaces(
            f"{count} matches. Write the path as one of: {_paths(label, places)}{more}"
        )

    def _choose_at(self, label: str, at: tuple[int, int | None]) -> Place:
        first, last = at[0] - 1, at[1]
        for place in self.places:
            if place.first == first and last in (None, place.end):
                return place
        if last is not None and self.parts and first in self.part_starts[0]:
            end = last - len(self.parts[-1])
            starts = [*self.part_starts[:-1], [i for i in self.part_starts[-1] if i == end]]
            way = self._first_matches(starts, self.parts, first)
            if way is not None:
                return Place(way, tuple(self.parts), frozenset())
        if last is not None:
            picked = self._pick(
                label,
                [
                    [p for p in level if first <= p.first and p.end <= last]
                    for level in self.levels
                ],
            )
            if picked is not None:
                return picked
        where = f"L{first + 1}" + ("" if last is None else f"-{last}")
        try:
            only = self._pick(label, self.levels)
        except ManyPlaces:
            only = None
        if only is not None:
            self.moved_from = where
            return only
        raise FastEditError(
            f"SEARCH is not at {where}. Write the path as one of: {_paths(label, self.places)}"
        )


def later_end(text: Text, search: list[str], place: Place, limit: int) -> int | None:
    """Return the next end that the same last lines can give, above line `limit`."""
    last = place.parts[-1]
    marks = [None if i in place.plain else mark_of(search[i]) for i in last]
    for start in text.find([search[i] for i in last], marks):
        if start > place.starts[-1]:
            return start + len(last) if start + len(last) <= limit else None
    return None


def _paths(label: str, places: list[Place]) -> str:
    spans = sorted({p.span for p in places})[:5]
    return ", ".join(f"{label}:{first + 1}-{end}" for first, end in spans)


def spans_of(text: Text, lines: list[str], wild: Callable[[Mark], bool]) -> Iterator[tuple[int, int]]:
    """Yield the places of lines, where a wild mark stands for any text."""
    marks = [m if (m := mark_of(ln)) is not None and wild(m) else None for ln in lines]
    parts: list[list[int]] = [[]]
    for i, m in enumerate(marks):
        if m is not None and m.whole:
            parts.append([])
        else:
            parts[-1].append(i)
    parts = [p for p in parts if p]
    if not parts:
        yield 0, 0
        return
    starts = [text.find([lines[i] for i in p], [marks[i] for i in p]) for p in parts]
    for first in starts[0]:
        at = first + len(parts[0])
        for n in range(1, len(parts)):
            k = bisect.bisect_left(starts[n], at)
            if k == len(starts[n]):
                return
            at = starts[n][k] + len(parts[n])
        yield first, at
