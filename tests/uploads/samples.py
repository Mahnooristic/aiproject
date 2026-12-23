"""Real files of every supported format, generated with the libraries that produce them in practice
(Excel exporters, cameras, scanners). Nothing here is a hand-faked byte pattern except where a test
deliberately builds a damaged or disguised file."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATASET_PDF = ROOT / "ai_engine" / "datasets" / "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"

TIMETABLE_ROWS = [
    ["Day", "Time", "Course", "Room", "Section"],
    ["Monday", "08:00-09:30", "Programming Fundamentals", "CS-Lab-1", "BCS-1A"],
    ["Monday", "09:30-11:00", "Calculus and Analytical Geometry", "Room 12", "BCS-1A"],
    ["Tuesday", "11:00-12:30", "Applied Physics", "Room 7", "BCS-1A"],
]


def pdf() -> bytes:
    return DATASET_PDF.read_bytes()


def small_pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "Timetable Fall 2026 - BCS-1A")
    c.showPage()
    c.save()
    return buf.getvalue()


def xlsx() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    for row in TIMETABLE_ROWS:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def xls() -> bytes:
    import xlwt

    wb = xlwt.Workbook()
    ws = wb.add_sheet("Timetable")
    for r, row in enumerate(TIMETABLE_ROWS):
        for c, v in enumerate(row):
            ws.write(r, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv(encoding: str = "utf-8") -> bytes:
    text = "\r\n".join(",".join(r) for r in TIMETABLE_ROWS) + "\r\n"
    if encoding == "utf-16":
        return text.encode("utf-16")  # with BOM, as Excel's "Unicode text" export
    if encoding == "utf-8-sig":
        return text.encode("utf-8-sig")
    return text.encode(encoding)


def jpeg(size=(1200, 900), seed: int = 0) -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", size, (255, 255, 255))
    d = ImageDraw.Draw(img)
    for i in range(0, size[1], 60):
        d.line([(0, i), (size[0], i)], fill=(0, 0, 0), width=2)
    d.text((20 + seed, 20), "Timetable photo", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def png(size=(800, 600), seed: int = 0) -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", size, (250, 250, 250))
    ImageDraw.Draw(img).rectangle([10 + seed, 10, 200, 100], outline=(0, 0, 0), width=3)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def docx_like() -> bytes:
    """A Word document (zip without xl/workbook.xml): the classic 'renamed to .xlsx' case."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


def windows_exe() -> bytes:
    return b"MZ\x90\x00\x03\x00\x00\x00" + bytes(4096)


ALL = {  # name -> (filename, bytes factory, expected file_type, declared MIME as Android reports it)
    "pdf": ("CUI_Timetable_RV-4.pdf", pdf, "pdf", "application/pdf"),
    "xlsx": ("timetable.xlsx", xlsx, "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "xls": ("timetable.xls", xls, "xls", "application/vnd.ms-excel"),
    "csv": ("timetable.csv", csv, "csv", "text/comma-separated-values"),
    "jpg": ("IMG-20261212-WA0001.jpg", jpeg, "jpeg", "image/jpeg"),
    "jpeg": ("scan.jpeg", jpeg, "jpeg", "image/jpeg"),
    "png": ("Screenshot_2026-12-12.png", png, "png", "image/png"),
}
