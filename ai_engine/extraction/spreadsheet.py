"""Modules 3 (Excel extraction) and 4 (CSV extraction).

Spreadsheets already are grids: openpyxl (XLSX, including merged cells, so a two-slot lab stays one cell),
xlrd (legacy XLS, merged cells via formatting info) and pandas (CSV). The time axis and the weekday axis are
found in either orientation; each cell's text is split into subject / room / teacher by line breaks or
" - ", " | ", " / " separators.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Any, Optional

from ..classification.indicators import _CUI_SECTION, SINGLE_TIME, TIME_RANGE, parse_time_range, school_time
from .layout import Cell, Column, PageGrid, Row, _day_of
from .normalize import class_label, find_section
from .sources import TextLine

_SEPARATORS = re.compile(r"\s*\n\s*|\s+[-–|]\s+|\s+/\s+")


@dataclass
class Sheet:
    name: str
    values: list[list[Optional[str]]]
    merges: list[tuple[int, int, int, int]] = field(default_factory=list)  # r0, c0, r1, c1 inclusive


def _text(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.strftime("%H:%M") if v.year <= 1900 or (v.hour or v.minute) else v.strftime("%Y-%m-%d")
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).replace("\r", "")
    return s.strip() or None


def read_sheets(kind: str, data: bytes) -> list[Sheet]:
    if kind == "xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), data_only=True)  # not read-only: merged ranges are needed
        out = []
        for ws in wb.worksheets[:10]:
            rows = [[_text(c.value) for c in row] for row in ws.iter_rows(max_row=500, max_col=40)]
            merges = [(r.min_row - 1, r.min_col - 1, r.max_row - 1, r.max_col - 1) for r in ws.merged_cells.ranges]
            out.append(Sheet(ws.title, rows, merges))
        return out
    if kind == "xls":
        import xlrd

        try:
            book = xlrd.open_workbook(file_contents=data, formatting_info=True)
        except NotImplementedError:
            book = xlrd.open_workbook(file_contents=data)
        out = []
        for sh in book.sheets()[:10]:
            rows = []
            for r in range(min(sh.nrows, 500)):
                row = []
                for c in range(min(sh.ncols, 40)):
                    cell = sh.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        y, mo, d, hh, mi, _ = xlrd.xldate_as_tuple(cell.value, book.datemode)
                        row.append(f"{hh:02d}:{mi:02d}" if y == 0 else f"{y:04d}-{mo:02d}-{d:02d}")
                    else:
                        row.append(_text(cell.value) if cell.ctype != xlrd.XL_CELL_EMPTY else None)
                rows.append(row)
            merges = [(rlo, clo, rhi - 1, chi - 1) for rlo, rhi, clo, chi in getattr(sh, "merged_cells", [])]
            out.append(Sheet(sh.name, rows, merges))
        return out
    import pandas as pd

    from ..classification.extract import _decode_text

    text = _decode_text(data)
    df = pd.read_csv(io.StringIO(text), header=None, dtype=str, keep_default_na=False, sep=None, engine="python")
    return [Sheet("csv", [[(v.strip() or None) if isinstance(v, str) else None for v in row] for row in df.values.tolist()])]


def _time_of(s: Optional[str]) -> Optional[tuple[int, Optional[int]]]:
    if not s:
        return None
    m = TIME_RANGE.search(s)
    if m:
        r = parse_time_range(m.group(1), m.group(2))
        return (r[0], r[1]) if r else None
    m2 = SINGLE_TIME.fullmatch(s.strip())
    if m2:
        return school_time(m2.group(1)), None
    return None


def _transpose(sheet: Sheet) -> Sheet:
    width = max((len(r) for r in sheet.values), default=0)
    vals = [[row[c] if c < len(row) else None for row in sheet.values] for c in range(width)]
    return Sheet(sheet.name, vals, [(c0, r0, c1, r1) for r0, c0, r1, c1 in sheet.merges])


def _grid(sheet: Sheet, page: int) -> Optional[tuple[PageGrid, list[str]]]:
    vals = sheet.values
    header_r = None
    for r, row in enumerate(vals[:40]):
        if sum(1 for v in row if _time_of(v)) >= 2:
            header_r = r
            break
    if header_r is None:
        return None
    header = vals[header_r]
    times = [(c, _time_of(v), v) for c, v in enumerate(header) if _time_of(v)]
    warnings = []
    columns, n = [], 0
    for i, (c, (s, e), label) in enumerate(times):
        is_break = "break" in (label or "").lower()
        if e is None:  # header gives start times only: a slot ends where the next one starts
            if i + 1 < len(times):
                e = times[i + 1][1][0]
            else:
                durations = [b[1][0] - a[1][0] for a, b in zip(times, times[1:])]
                e = s + (sorted(durations)[len(durations) // 2] if durations else 60)
                warnings.append(f"end of the last slot ({label}) is not printed; assumed the usual slot length")
        if not is_break:
            n += 1
        columns.append(Column(c, float(c), float(c + 1), None if is_break else n, s, e, is_break, label or ""))
    day_col = None
    for c in range(len(header)):
        if sum(1 for row in vals[header_r + 1:] if c < len(row) and row[c] and _day_of(TextLine(row[c], 0, 0, 0, 0))) >= 2:
            day_col = c
            break
    if day_col is None:
        return None
    rows, cells = [], []
    covered: set[tuple[int, int]] = set()
    for r in range(header_r + 1, len(vals)):
        row = vals[r]
        if day_col >= len(row) or not row[day_col]:
            continue
        day = _day_of(TextLine(row[day_col], 0, 0, 0, 0))
        if not day:
            continue
        rows.append(Row(day, float(r), float(r + 1)))
        for col in columns:
            c = col.index
            if (r, c) in covered or c >= len(row):
                continue
            merge = next(((r0, c0, r1, c1) for r0, c0, r1, c1 in sheet.merges if r0 <= r <= r1 and c0 <= c <= c1), None)
            span = [col]
            if merge:
                span = [k for k in columns if merge[1] <= k.index <= merge[3]]
                covered |= {(r, k.index) for k in span}
            text = row[merge[1]] if merge and merge[1] < len(row) else row[c]
            if not text or text.strip().lower() == "break":
                continue
            parts = [p for p in _SEPARATORS.split(text) if p.strip()]
            lines = [TextLine(p.strip(), float(c), float(r) + i * 0.1, float(span[-1].index + 1), float(r) + i * 0.1 + 0.08)
                     for i, p in enumerate(parts)]
            cells.append(Cell(day, float(span[0].index), float(r), float(span[-1].index + 1), float(r + 1), span, lines))
    if not rows:
        return None
    heading = []
    for row in vals[:header_r + 1]:
        for v in row:
            if v and _CUI_SECTION.search(v):
                # the full heading with a group label / enrolment ("BAG-FA23-7 Agro(10)") when it parses
                heading.append(find_section(v[_CUI_SECTION.search(v).start():]) or _CUI_SECTION.search(v).group(0))
    if not heading and (label := class_label([v for row in vals[:header_r + 1] for v in row if v])):
        heading.append(label)
    return PageGrid(columns, rows, cells, float(header_r), "cells", warnings), heading


def sheet_grids(kind: str, data: bytes) -> list[tuple[int, Sheet, PageGrid, list[str]]]:
    out = []
    for i, sheet in enumerate(read_sheets(kind, data)):
        g = _grid(sheet, i + 1) or _grid(_transpose(sheet), i + 1)
        if g:
            out.append((i + 1, sheet, g[0], g[1]))
    return out
