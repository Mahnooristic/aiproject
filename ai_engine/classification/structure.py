"""Pipeline step 4: table detection.

A timetable is a table whose two axes are weekdays and class times. This module looks for exactly that,
using the positions of text tokens, so it works the same for PDF text lines, spreadsheet cells and OCR lines,
in both orientations (days down the side and times across the top, or the transpose).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .extract import Document, Page, Token
from .indicators import SINGLE_TIME, TIME_RANGE, parse_time_range, school_time, weekday_of


@dataclass
class Matrix:
    days: list[str]
    slots: int
    orientation: str  # "days_rows" | "days_columns"


def _token_day(t: Token) -> Optional[str]:
    words = t.text.split()
    return weekday_of(words[0], True) if len(words) == 1 else None


def _token_time(t: Token) -> Optional[int]:
    m = TIME_RANGE.search(t.text)
    if m:
        r = parse_time_range(m.group(1), m.group(2))
        return r[0] if r else None
    s = t.text.strip()
    if len(s) <= 9:
        m2 = SINGLE_TIME.fullmatch(s)
        if m2:
            return school_time(m2.group(1))
    return None


def _clusters(items: list[tuple[float, object]], tol: float) -> list[list[object]]:
    items = sorted(items, key=lambda i: i[0])
    out: list[list[object]] = []
    last = None
    for pos, obj in items:
        if last is None or pos - last > tol:
            out.append([])
        out[-1].append((pos, obj))
        last = pos
    return [[o for _, o in c] for c in out]


def page_matrix(page: Page) -> Optional[Matrix]:
    days = [(t, d) for t in page.tokens if (d := _token_day(t))]
    times = [(t, v) for t in page.tokens if (v := _token_time(t)) is not None]
    if len({d for _, d in days}) < 3 or len({v for _, v in times}) < 2:
        return None
    cells = page.source == "cells"
    tol_x = 0.5 if cells else max(page.width * 0.03, 6)
    tol_y = 0.5 if cells else max(page.height * 0.03, 6)
    best: Optional[Matrix] = None

    def consider(day_axis_pos, day_spread, time_axis_pos, time_spread, before_days, before_times, orient):
        nonlocal best
        for dc in _clusters([(day_axis_pos(t), (t, d)) for t, d in days], tol_x if orient == "days_rows" else tol_y):
            distinct_days = {d for _, d in dc}
            if len(distinct_days) < 3 or len({round(day_spread(t)) for t, _ in dc}) < 3:
                continue
            for tc in _clusters([(time_axis_pos(t), (t, v)) for t, v in times], tol_y if orient == "days_rows" else tol_x):
                distinct_times = {v for _, v in tc}
                if len(distinct_times) < 2 or len({round(time_spread(t)) for t, _ in tc}) < 2:
                    continue
                # the time header must sit before the first day, the day labels before the first time
                if not (before_times(tc, dc) and before_days(dc, tc)):
                    continue
                m = Matrix(sorted(distinct_days, key=["monday", "tuesday", "wednesday", "thursday", "friday",
                                                      "saturday", "sunday"].index), len(distinct_times), orient)
                if best is None or (len(m.days), m.slots) > (len(best.days), best.slots):
                    best = m

    # days stacked in a column, times along a row above them
    consider(lambda t: t.cx, lambda t: t.cy, lambda t: t.cy, lambda t: t.cx,
             lambda dc, tc: min(t.cx for t, _ in dc) < max(t.cx for t, _ in tc),
             lambda tc, dc: min(t.cy for t, _ in tc) < min(t.cy for t, _ in dc), "days_rows")
    # days along a row, times stacked in a column on the left
    consider(lambda t: t.cy, lambda t: t.cx, lambda t: t.cx, lambda t: t.cy,
             lambda dc, tc: min(t.cy for t, _ in dc) < max(t.cy for t, _ in tc),
             lambda tc, dc: min(t.cx for t, _ in tc) < min(t.cx for t, _ in dc), "days_columns")
    return best


def time_axis(page: Page) -> int:
    """Largest number of distinct class times lined up in one row or column (a timetable header)."""
    times = [(t, v) for t in page.tokens if (v := _token_time(t)) is not None]
    if not times:
        return 0
    cells = page.source == "cells"
    tol_x = 0.5 if cells else max(page.width * 0.03, 6)
    tol_y = 0.5 if cells else max(page.height * 0.03, 6)
    best = 0
    for key, tol in ((lambda t: t.cy, tol_y), (lambda t: t.cx, tol_x)):
        for c in _clusters([(key(t), (t, v)) for t, v in times], tol):
            best = max(best, len({v for _, v in c}))
    return best


def has_grid(page: Page) -> bool:
    return page.v_lines >= 4 and page.h_lines >= 4


@dataclass
class TableFindings:
    matrix_pages: int
    grid_pages: int
    grid_time_axis_pages: int
    days_on_axis: list[str]
    slots_on_axis: int

    @property
    def kind(self) -> str:
        if self.matrix_pages:
            return "day_time_matrix"
        return "grid" if self.grid_pages else "none"


def detect_tables(doc: Document) -> TableFindings:
    matrix_pages = grid_pages = grid_time = 0
    days: set[str] = set()
    slots = 0
    for p in doc.pages:
        m = page_matrix(p)
        if m:
            matrix_pages += 1
            days |= set(m.days)
            slots = max(slots, m.slots)
        if has_grid(p):
            grid_pages += 1
            ta = time_axis(p)
            if ta >= 3:
                grid_time += 1
                slots = max(slots, ta)
    order = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    return TableFindings(matrix_pages, grid_pages, grid_time, sorted(days, key=order.index), slots)
