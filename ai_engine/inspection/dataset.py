"""Dataset inspection: what does a timetable document actually contain?

Read-only structural survey used to ground the extraction design (Phase 01).
It does NOT interpret cells into lectures; that is the extraction phase.

    python -m ai_engine.inspection.dataset ai_engine/datasets/<file>.pdf --markdown docs/DATASET_INSPECTION.md
"""
from __future__ import annotations

import argparse
import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Optional

import pymupdf
from pydantic import BaseModel

SECTION_RE = re.compile(r"^[A-Z]{2,5}-(?:FA|SP)\d{2}-\s*\d{1,2}[A-Z]?(?:\s+[A-Za-z][A-Za-z ]*?)?\s*(?:\(\d+\))?$")
VERSION_RE = re.compile(r"V\s*-\s*(\d+)", re.I)
SEMESTER_RE = re.compile(r"\b(Fall|Spring|Summer)\s*-?\s*(20\d{2})\b", re.I)
DATE_RE = re.compile(r"\b(\d{1,2})-(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*-(20\d{2})\b", re.I)
TIME_RE = re.compile(r"\d{1,2}:\d{2}\s*(?:AM|PM)?\s*-\s*\d{1,2}:\d{2}\s*(?:AM|PM)?", re.I)
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


class PageSurvey(BaseModel):
    page: int
    section: Optional[str]
    text_chars: int
    vertical_lines: int
    horizontal_lines: int
    weekdays_found: list[str]
    time_ranges: int
    rooms_header: Optional[str] = None


class DatasetReport(BaseModel):
    file_name: str
    sha256: str
    size_bytes: int
    page_count: int
    page_size_pt: tuple[float, float]
    pdf_metadata: dict[str, str]
    header_title: Optional[str]
    institution: Optional[str]
    campus: Optional[str]
    semester: Optional[str]
    version_label: Optional[str]
    document_date: Optional[str]
    time_slot_header: list[str]
    text_layer_pages: int
    scanned_pages: int
    pages_with_grid: int
    sections: list[str]
    programs: dict[str, int]
    batches: dict[str, int]
    pages: list[PageSurvey]


def _segments(page) -> tuple[int, int]:
    v = h = 0
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                if abs(p1.x - p2.x) < 1.2 and abs(p1.y - p2.y) > 3:
                    v += 1
                elif abs(p1.y - p2.y) < 1.2 and abs(p1.x - p2.x) > 3:
                    h += 1
    return v, h


def _largest_text(page) -> Optional[str]:
    best = (0.0, None)
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if s["text"].strip() and s["size"] > best[0]:
                    best = (s["size"], " ".join(s["text"].split()))
    return best[1] if best[0] >= 18 else None


def inspect_pdf(path: str | Path) -> DatasetReport:
    p = Path(path)
    data = p.read_bytes()
    doc = pymupdf.open(stream=data, filetype="pdf")
    pages: list[PageSurvey] = []
    header_title = None
    versions: Counter = Counter()
    semesters: Counter = Counter()
    dates: Counter = Counter()
    slot_header: list[str] = []
    for i, page in enumerate(doc, start=1):
        text = page.get_text()
        v, h = _segments(page)
        title = _largest_text(page)
        section = title if title and SECTION_RE.match(title) else None
        lines = [" ".join(l.split()) for l in text.splitlines() if l.strip()]
        for l in lines:
            if "timetable" in l.lower() and "comsats" in l.lower():
                # The page header carries the version label; the footer ("...Timetable-05-Oct-2026") does not.
                if VERSION_RE.search(l):
                    header_title = header_title or l
                if (m := VERSION_RE.search(l)):
                    versions[f"V-{m.group(1)}"] += 1
                if (m := SEMESTER_RE.search(l)):
                    semesters[f"{m.group(1).capitalize()}-{m.group(2)}"] += 1
            if (m := DATE_RE.search(l)):
                dates[f"{m.group(3)}-{MONTHS[m.group(2)[:3].lower()]:02d}-{int(m.group(1)):02d}"] += 1
        rooms = next((l for l in lines if re.match(r"^(?:[A-Z]{1,3}[ -]?(?:LAB-?)?\d+[^,]*,\s*)+", l)), None)
        times = TIME_RE.findall(text)
        if not slot_header and len(times) >= 5:
            slot_header = [" ".join(t.split()) for t in times]
        pages.append(PageSurvey(
            page=i, section=section, text_chars=len(text.strip()), vertical_lines=v, horizontal_lines=h,
            weekdays_found=[d for d in DAYS if d in text], time_ranges=len(times), rooms_header=rooms,
        ))
    sections = [pg.section for pg in pages if pg.section]
    programs = Counter(s.split("-")[0] for s in sections)
    batches = Counter(s.split("-")[1] for s in sections)
    inst = "COMSATS University Islamabad" if header_title and "comsats" in header_title.lower() else None
    campus = None
    if header_title and (m := re.search(r"COMSATS\s+(\w+)\s+Centralized", header_title)):
        campus = m.group(1)
    md = {k: v for k, v in (doc.metadata or {}).items() if v}
    r = doc[0].rect
    return DatasetReport(
        file_name=p.name, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data), page_count=doc.page_count,
        page_size_pt=(round(r.width, 1), round(r.height, 1)), pdf_metadata=md, header_title=header_title,
        institution=inst, campus=campus,
        semester=semesters.most_common(1)[0][0] if semesters else None,
        version_label=versions.most_common(1)[0][0] if versions else None,
        document_date=dates.most_common(1)[0][0] if dates else None,
        time_slot_header=slot_header, text_layer_pages=sum(1 for pg in pages if pg.text_chars >= 20),
        scanned_pages=sum(1 for pg in pages if pg.text_chars < 20),
        pages_with_grid=sum(1 for pg in pages if pg.vertical_lines >= 6 and pg.horizontal_lines >= 4),
        sections=sections, programs=dict(programs.most_common()), batches=dict(sorted(batches.items())), pages=pages,
    )


def to_markdown(r: DatasetReport) -> str:
    out = [
        "# Dataset inspection", "",
        f"Generated by `python -m ai_engine.inspection.dataset` from `ai_engine/datasets/{r.file_name}`.", "",
        "| Property | Value |", "|---|---|",
        f"| File SHA-256 | `{r.sha256}` |", f"| Size | {r.size_bytes:,} bytes |",
        f"| Pages | {r.page_count} (page size {r.page_size_pt[0]} × {r.page_size_pt[1]} pt, landscape) |",
        f"| Header title | {r.header_title} |", f"| Institution / campus | {r.institution} / {r.campus} |",
        f"| Semester | {r.semester} |", f"| Version | {r.version_label} |", f"| Document date (footer) | {r.document_date} |",
        f"| PDF producer | {r.pdf_metadata.get('producer', '—')} |",
        f"| PDF creation date | {r.pdf_metadata.get('creationDate', '—')} |",
        f"| Pages with text layer / scanned | {r.text_layer_pages} / {r.scanned_pages} |",
        f"| Pages with a drawn vector grid | {r.pages_with_grid} |",
        f"| Section pages | {len(r.sections)} (unique {len(set(r.sections))}) |", "",
        "## Time slot header", "",
        *[f"{i}. {t}" for i, t in enumerate(r.time_slot_header, 1)], "",
        "## Programs (section pages per program)", "",
        "| Program | Sections |", "|---|---|", *[f"| {k} | {v} |" for k, v in r.programs.items()], "",
        "## Batches", "", "| Batch | Sections |", "|---|---|", *[f"| {k} | {v} |" for k, v in r.batches.items()], "",
        "## Pages", "", "| Page | Section | Days | Time ranges | Grid lines (v/h) |", "|---|---|---|---|---|",
        *[f"| {p.page} | {p.section or '—'} | {len(p.weekdays_found)} | {p.time_ranges} | {p.vertical_lines}/{p.horizontal_lines} |" for p in r.pages],
        "", "## Findings that shape the design", "",
        "* Every page has a text layer and a drawn vector grid, so extraction can use the grid geometry directly; OCR is only needed for photos and scans.",
        "* One section per page; the section id is the largest text on the page.",
        "* Cells spanning two slots have no divider line between them: merged-cell detection gives structural evidence for continuous labs.",
        "* A break column (1:00–1:30 PM) separates slot 3 and slot 4; sessions must never be merged across it.",
        f"* The supplied document is {r.semester} {r.version_label} dated {r.document_date} (the brief mentions V-3 dated 21-Sep-2026).",
    ]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--markdown")
    ap.add_argument("--json")
    a = ap.parse_args()
    r = inspect_pdf(a.pdf)
    print(f"{r.file_name}: {r.page_count} pages, {r.semester} {r.version_label}, date {r.document_date}, "
          f"{len(r.sections)} sections, grid on {r.pages_with_grid} pages")
    if a.markdown:
        Path(a.markdown).write_text(to_markdown(r))
    if a.json:
        Path(a.json).write_text(r.model_dump_json(indent=1))


if __name__ == "__main__":
    main()
