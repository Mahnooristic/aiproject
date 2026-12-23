"""An INDEPENDENT reference extraction of the COMSATS timetable, used only to check the real extractor on all 80
pages. It shares no code with ai_engine.extraction: a different library (pdfplumber), a different table algorithm
(pdfplumber's line-based TableFinder, which returns merged cells), fields separated by font size only, and the
lab rule re-implemented from the requirement ("a lab over two consecutive slots is one record").
"""
from __future__ import annotations

import re
from pathlib import Path

import pdfplumber

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
_TIME = re.compile(r"(\d{1,2}):(\d{2})\s*(AM|PM)?\s*-\s*(\d{1,2}):(\d{2})\s*(AM|PM)")


def _to24(h: int, m: int, ap: str) -> str:
    if ap == "PM" and h != 12:
        h += 12
    return f"{h:02d}:{m:02d}"


def _header_time(text: str) -> tuple[str, str] | None:
    m = _TIME.search(text)
    if not m:
        return None
    h1, m1, ap1, h2, m2, ap2 = m.groups()
    h1, h2 = int(h1), int(h2)
    if ap1 is None:  # "8:30 - 10:00 AM", "1:00 - 1:30 PM"
        ap1 = ap2 if h1 <= h2 or h1 == 12 else ("AM" if ap2 == "PM" else ap2)
    return _to24(h1, int(m1), ap1), _to24(h2, int(m2), ap2)


def _fields(crop) -> list[str]:
    """Text of a cell split into fields by font size (subject, room and teacher use different sizes)."""
    groups: list[tuple[float, list[str]]] = []
    for line in crop.extract_text_lines(return_chars=True):
        size = round(sum(c["size"] for c in line["chars"]) / len(line["chars"]), 1)
        if groups and abs(groups[-1][0] - size) < 0.25:
            groups[-1][1].append(line["text"])
        else:
            groups.append((size, [line["text"]]))
    return [" ".join(" ".join(t).split()) for _, t in groups]


def extract(path: str | Path) -> dict[int, list[tuple]]:
    """{page: [(day, start, end, subject, room, teacher), ...]} with split labs joined."""
    out: dict[int, list[tuple]] = {}
    with pdfplumber.open(path) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            tables = page.find_tables({"vertical_strategy": "lines", "horizontal_strategy": "lines"})
            table = max(tables, key=lambda t: len(t.cells))
            rows = table.rows
            header = next(r for r in rows if sum(1 for c in r.cells if c and _header_time(page.crop(c).extract_text() or "")) >= 2)
            columns = []  # (x0, x1, start, end, is_break)
            for c in header.cells:
                if c is None:
                    continue
                text = page.crop(c).extract_text() or ""
                t = _header_time(text)
                if t:
                    columns.append((c[0], c[2], t[0], t[1], "Break" in text))
            records = []
            for r in rows:
                if r is header or r.cells[0] is None:
                    continue
                label = (page.crop(r.cells[0]).extract_text() or "").replace("\n", "")
                day = next((d for d in DAY_NAMES if d.lower() in (label.lower(), label[::-1].lower())), None)
                if not day:
                    continue
                cells = []
                for c in r.cells[1:]:
                    if c is None:
                        continue
                    span = [col for col in columns if c[0] - 1 <= (col[0] + col[1]) / 2 <= c[2] + 1]
                    if not span or any(col[4] for col in span):
                        continue  # the break column
                    f = _fields(page.crop(c))
                    if not f:
                        continue
                    subject = f[0]
                    room = f[1] if len(f) >= 3 else None
                    teacher = f[-1] if len(f) >= 2 else None
                    cells.append([day, span[0][2], span[-1][3], subject, room, teacher])
                cells.sort(key=lambda x: x[1])
                for rec in cells:  # lab over two consecutive slots in two identical cells -> one record
                    prev = records[-1] if records else None
                    if (prev and prev[0] == rec[0] and prev[2] == rec[1] and prev[3:] == rec[3:]
                            and re.search(r"(?i)(^|[\s\-/(])lab(?![a-z])", rec[3])):
                        prev[2] = rec[2]
                    else:
                        records.append(rec)
            out[pno] = [tuple(x) for x in records]
    return out
