"""Modules 7 (layout detection) and 8 (table structure recognition).

From positioned text lines and ruling-line segments (vector lines of a digital PDF, or lines detected in an
image) this rebuilds the timetable grid:

* the header band (the row of the table that carries class times), its columns, slot numbers, times and the
  break column;
* one row per weekday (labels may be rotated);
* the cells of every row from the vertical rules that cross it, so a cell without an inner divider is
  recognised as MERGED (spanning several slot columns: a continuous lab or extended class).

When a page has no usable ruling lines, a positional fallback builds columns from the time labels and rows
from the weekday labels; merged cells are then inferred from text centred across a column boundary.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Optional

from ..classification.indicators import SINGLE_TIME, TIME_RANGE, parse_time_range, school_time, weekday_of
from .sources import PageInput, Segment, TextLine


@dataclass
class Column:
    index: int
    x0: float
    x1: float
    slot_index: Optional[int]  # printed slot number (1..n); None for the day column / break
    start: Optional[int] = None  # minutes since midnight
    end: Optional[int] = None
    is_break: bool = False
    label: str = ""

    @property
    def is_slot(self) -> bool:
        return self.start is not None and not self.is_break


@dataclass
class Row:
    day: str
    y0: float
    y1: float


@dataclass
class Cell:
    day: str
    x0: float
    y0: float
    x1: float
    y1: float
    columns: list[Column]
    lines: list[TextLine]

    @property
    def merged(self) -> bool:
        return len([c for c in self.columns if c.is_slot]) > 1


@dataclass
class PageGrid:
    columns: list[Column]
    rows: list[Row]
    cells: list[Cell]
    table_top: float
    method: str  # "ruled-grid" | "positional"
    warnings: list[str] = field(default_factory=list)

    @property
    def slot_columns(self) -> list[Column]:
        return [c for c in self.columns if c.is_slot]


def _cluster(values: list[float], tol: float) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(c) / len(c) for c in out]


def _coverage(segs: list[Segment], lo: float, hi: float, horizontal: bool) -> float:
    spans = sorted((s.x0, s.x1) if horizontal else (s.y0, s.y1) for s in segs)
    covered, cur0, cur1 = 0.0, None, None
    for a, b in spans:
        a, b = max(a, lo), min(b, hi)
        if b <= a:
            continue
        if cur1 is None or a > cur1:
            if cur1 is not None:
                covered += cur1 - cur0
            cur0, cur1 = a, b
        else:
            cur1 = max(cur1, b)
    if cur1 is not None:
        covered += cur1 - cur0
    return covered / max(hi - lo, 1e-6)


def _time_of(line: TextLine) -> Optional[tuple[int, int]]:
    m = TIME_RANGE.search(line.text)
    return parse_time_range(m.group(1), m.group(2)) if m else None


def _start_of(line: TextLine) -> Optional[int]:
    """A header cell that prints only the start time ("8:30", "10:00 AM")."""
    m = SINGLE_TIME.fullmatch(line.text.strip())
    return school_time(m.group(1)) if m else None


def _with_ends(starts: list[tuple[TextLine, int]]) -> list[tuple[TextLine, tuple[int, int]]]:
    """Slots of a header that prints start times only: each ends where the next begins, the last one has the usual
    length (same rule as for spreadsheets). Empty when the times do not increase."""
    values = [v for _, v in starts]
    if len(values) < 3 or any(b <= a for a, b in zip(values, values[1:])):
        return []
    gaps = sorted(b - a for a, b in zip(values, values[1:]))
    return [(ln, (v, n)) for (ln, v), n in zip(starts, values[1:] + [values[-1] + gaps[len(gaps) // 2]])]


_STARTS_ONLY = "the header prints start times only; each class is taken to end when the next slot starts"


def _day_of(line: TextLine) -> Optional[str]:
    words = line.text.split()
    if len(words) == 1:
        d = weekday_of(words[0], True)
        return d.capitalize() if d else None
    return None


def _inside(ln: TextLine, x0: float, y0: float, x1: float, y1: float) -> bool:
    return x0 < ln.cx < x1 and y0 < ln.cy < y1


def _header_columns(page: PageInput, xs: list[float], hy0: float, hy1: float,
                    starts: Optional[dict[int, tuple[int, int]]] = None) -> list[Column]:
    cols = []
    for i, (x0, x1) in enumerate(zip(xs, xs[1:])):
        texts = [ln for ln in page.lines if not ln.rotated and _inside(ln, x0, hy0, x1, hy1)]
        label = " ".join(t.text for t in sorted(texts, key=lambda t: (t.cy, t.cx)))
        times = [r for t in texts if (r := _time_of(t) or (starts or {}).get(id(t)))]
        number = next((int(t.text) for t in texts if re.fullmatch(r"\d{1,2}", t.text.strip())), None)
        is_break = "break" in label.lower()
        start, end = times[0] if times else (None, None)
        cols.append(Column(i, x0, x1, None if is_break else number, start, end, is_break, label))
    # columns with times but no printed number get positional numbers
    n = 0
    for c in cols:
        if c.is_slot:
            n += 1
            if c.slot_index is None:
                c.slot_index = n
    return cols


def detect_ruled(page: PageInput) -> Optional[PageGrid]:
    tol = 2.0 if page.source == "pdf-text" else max(4.0, page.height * 0.004)
    hs = [s for s in page.segments if not s.vertical and s.x1 - s.x0 > 8]
    vs = [s for s in page.segments if s.vertical and s.y1 - s.y0 > 8]
    if len(hs) < 4 or len(vs) < 4:
        return None
    longest = max(s.x1 - s.x0 for s in hs)
    wide = [s for s in hs if s.x1 - s.x0 >= longest * 0.3]
    tx0, tx1 = min(s.x0 for s in wide), max(s.x1 for s in wide)
    levels = []
    for y in _cluster([s.y0 for s in hs], tol):
        near = [s for s in hs if abs(s.y0 - y) <= tol]
        if _coverage(near, tx0, tx1, True) >= 0.45:
            levels.append(y)
    if len(levels) < 3:
        return None
    bands = list(zip(levels, levels[1:]))
    header = next(((a, b) for a, b in bands
                   if sum(1 for ln in page.lines if not ln.rotated and a < ln.cy < b and _time_of(ln)) >= 2), None)
    starts: dict[int, tuple[int, int]] = {}  # id(line) -> slot, when the header prints start times only
    if header is None:
        for a, b in bands:
            row = sorted(((ln, v) for ln in page.lines if not ln.rotated and a < ln.cy < b
                          and (v := _start_of(ln)) is not None), key=lambda x: x[0].cx)
            if slots_ := _with_ends(row):
                header, starts = (a, b), {id(ln): r for ln, r in slots_}
                break
    if header is None:
        return None
    hy0, hy1 = header

    def crossing(y0: float, y1: float) -> list[float]:
        xs = [s.x0 for s in vs if s.y0 <= y0 + tol + 1 and s.y1 >= y1 - tol - 1 and tx0 - tol <= s.x0 <= tx1 + tol]
        xs = _cluster(xs + [tx0, tx1], tol)
        return [x for x in xs if tx0 - tol <= x <= tx1 + tol]

    columns = _header_columns(page, crossing(hy0, hy1), hy0, hy1, starts)
    slots = [c for c in columns if c.is_slot]
    if len(slots) < 2:
        return None
    first_slot_x = min(c.x0 for c in columns if c.is_slot or c.is_break)
    rows, cells, warnings = [], [], [_STARTS_ONLY] if starts else []
    for y0, y1 in bands:
        if y0 < hy1 - tol:
            continue
        days = [d for ln in page.lines if _inside(ln, tx0 - tol, y0, first_slot_x + tol, y1) and (d := _day_of(ln))]
        if not days:
            if any(_inside(ln, first_slot_x, y0, tx1, y1) for ln in page.lines if not ln.rotated):
                warnings.append(f"a table row at y={y0:.0f} has text but no weekday label; it was skipped")
            continue
        day = days[0]
        rows.append(Row(day, y0, y1))
        xs = [x for x in crossing(y0, y1) if x >= first_slot_x - tol]
        for x0, x1 in zip(xs, xs[1:]):
            covered = [c for c in columns if (c.is_slot or c.is_break) and x0 - tol < (c.x0 + c.x1) / 2 < x1 + tol]
            if not covered:
                continue
            lines = [ln for ln in page.lines if not ln.rotated and _inside(ln, x0, y0, x1, y1)]
            cells.append(Cell(day, x0, y0, x1, y1, covered, lines))
    if not rows:
        return None
    # the table starts at the header band (rules above it, e.g. a title underline, are not part of the table)
    return PageGrid(columns, rows, cells, hy0, "ruled-grid", warnings)


def detect_positional(page: PageInput, *, infer_merged: bool = True) -> Optional[PageGrid]:
    """Fallback without ruling lines: columns from the time labels, rows from the weekday labels."""
    times = [(ln, r) for ln in page.lines if not ln.rotated and (r := _time_of(ln))]
    days = [(ln, d) for ln in page.lines if (d := _day_of(ln))]
    starts_only = not times
    if starts_only:
        single = [(ln, v) for ln in page.lines if not ln.rotated and (v := _start_of(ln)) is not None]
        rows_y = _cluster([ln.cy for ln, _ in single], max(page.height * 0.015, 4))
        for y in rows_y:
            row = sorted((x for x in single if abs(x[0].cy - y) <= max(page.height * 0.015, 4)), key=lambda x: x[0].cx)
            if times := _with_ends(row):
                break
    if len({r for _, r in times}) < 2 or len({d for _, d in days}) < 2:
        return None
    # the header row: the largest group of time labels sharing a line
    tol_y = max(page.height * 0.015, 4)
    rows_y = _cluster([ln.cy for ln, _ in times], tol_y)
    hy = max(rows_y, key=lambda y: sum(1 for ln, _ in times if abs(ln.cy - y) <= tol_y))
    head = sorted([(ln, r) for ln, r in times if abs(ln.cy - hy) <= tol_y], key=lambda x: x[0].cx)
    if len(head) < 2:  # e.g. the times run down the page: `detect` tries the other orientation
        return None
    centers = [ln.cx for ln, _ in head]
    bounds = [centers[0] - (centers[1] - centers[0]) / 2] + [(a + b) / 2 for a, b in zip(centers, centers[1:])] + \
             [centers[-1] + (centers[-1] - centers[-2]) / 2]
    columns = []
    n = 0
    for i, (ln, (s, e)) in enumerate(head):
        is_break = e - s <= 30 and "break" in " ".join(t.text.lower() for t in page.lines
                                                       if bounds[i] < t.cx < bounds[i + 1] and t.cy < hy + tol_y)
        if not is_break:
            n += 1
        columns.append(Column(i, bounds[i], bounds[i + 1], None if is_break else n, s, e, is_break, ln.text))
    day_rows = sorted(((ln, d) for ln, d in days if ln.cx < bounds[0] + (bounds[1] - bounds[0]) * 0.5),
                      key=lambda x: x[0].cy)
    if len(day_rows) < 2:
        return None
    header_bottom = max(ln.y1 for ln, _ in head)
    ys = [ln.cy for ln, _ in day_rows]
    edges = [header_bottom] + [(a + b) / 2 for a, b in zip(ys, ys[1:])] + [ys[-1] + (ys[-1] - ys[-2]) / 2]
    rows = [Row(d, edges[i], edges[i + 1]) for i, (_, d) in enumerate(day_rows)]
    cells = []
    for row in rows:
        body = [ln for ln in page.lines if not ln.rotated and row.y0 < ln.cy < row.y1 and ln.cx > bounds[0]
                and not _day_of(ln)]
        # group lines into blocks by column; a block centred on a boundary spans two columns
        for col in columns:
            if col.is_break:
                continue
            mine = [ln for ln in body if col.x0 <= ln.cx < col.x1]
            if not mine:
                continue
            width = col.x1 - col.x0
            spans = [col]
            for other in columns:
                if infer_merged and other is not col and not other.is_break and abs(other.x0 - col.x1) < 1 and \
                        any(ln.cx > col.x1 - width * 0.15 for ln in mine) and \
                        not any(other.x0 + width * 0.15 <= ln.cx < other.x1 for ln in body):
                    spans.append(other)
            cells.append(Cell(row.day, col.x0, row.y0, spans[-1].x1, row.y1, spans, mine))
    return PageGrid(columns, rows, cells, header_bottom, "positional",
                    ["no ruling lines: cells inferred from positions"] + ([_STARTS_ONLY] if starts_only else []))


def _turned(page: PageInput) -> tuple[PageInput, dict[int, TextLine]]:
    """The page mirrored along its diagonal (x <-> y), so days across the top become rows, and the original line of
    every mirrored one."""
    lines, original = [], {}
    for ln in page.lines:
        t = replace(ln, x0=ln.y0, y0=ln.x0, x1=ln.y1, y1=ln.x1)
        lines.append(t)
        original[id(t)] = ln
    segments = [Segment(s.y0, s.x0, s.y1, s.x1) for s in page.segments]
    return replace(page, width=page.height, height=page.width, lines=lines, segments=segments), original


def detect_days_on_top(page: PageInput) -> Optional[PageGrid]:
    """Timetables printed the other way round: weekdays across the top, class times down the side."""
    turned, original = _turned(page)
    grid = detect_ruled(turned) or detect_positional(turned, infer_merged=False)
    if grid is None:
        return None
    cells = [Cell(c.day, c.y0, c.x0, c.y1, c.x1, c.columns, [original[id(ln)] for ln in c.lines]) for c in grid.cells]
    top = min(ln.y0 for ln in page.lines if _day_of(ln))
    return PageGrid(grid.columns, grid.rows, cells, top, grid.method, grid.warnings)


def detect(page: PageInput) -> Optional[PageGrid]:
    found = detect_ruled(page) or detect_positional(page)
    return found if found and found.slot_columns else detect_days_on_top(page)
