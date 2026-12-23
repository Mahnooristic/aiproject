"""Exports one section as a weekly grid (XLSX with merged cells for multi-slot classes, or CSV). Used for the
Excel / CSV round-trip tests and available to the app for "download my timetable"."""
from __future__ import annotations

import csv
import io

from .models import SectionTimetable


def _text(lec) -> str:
    return "\n".join(x for x in (lec.subject_raw, lec.room, lec.faculty.raw if lec.faculty else None) if x)


def _grid(section: SectionTimetable, slots, title: str | None) -> tuple[list[list[str]], list[tuple[int, int, int, int]]]:
    teaching = [s for s in slots if not s.is_break]
    header = ["Day"] + [f"{s.start} - {s.end}" for s in teaching]
    pad = [""] * len(teaching)
    top = ([[title] + pad] if title else []) + [[f"Class Timetable: {section.heading_raw or section.section_id}"] + pad]
    rows, merges = top + [header], []
    col_of = {s.index: i + 1 for i, s in enumerate(teaching)}
    for r, day in enumerate(section.days, start=len(top) + 1):
        row = [day] + [""] * len(teaching)
        for lec in (x for x in section.lectures if x.day == day):
            cols = [col_of[i] for i in lec.slot_indices if i in col_of]
            row[cols[0]] = _text(lec)
            if len(cols) > 1:
                merges.append((r, cols[0], r, cols[-1]))
        rows.append(row)
    return rows, merges


def to_xlsx(section: SectionTimetable, slots, title: str | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment

    rows, merges = _grid(section, slots, title)
    wb = Workbook()
    ws = wb.active
    ws.title = section.section_id[:31]
    for row in rows:
        ws.append(row)
    for r0, c0, r1, c1 in merges:
        ws.merge_cells(start_row=r0 + 1, start_column=c0 + 1, end_row=r1 + 1, end_column=c1 + 1)
    for row in ws.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_csv(section: SectionTimetable, slots, title: str | None = None) -> bytes:
    """CSV cannot merge cells: a multi-slot class is written in each slot it covers (the importer re-joins
    identical adjacent lab cells)."""
    rows, merges = _grid(section, slots, title)
    for r0, c0, _, c1 in merges:
        for c in range(c0 + 1, c1 + 1):
            rows[r0][c] = rows[r0][c0]
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerows(rows)
    return buf.getvalue().encode("utf-8")
