"""Builds the classification datasets (Phase 04).

    python -m ai_engine.datasets.build_datasets          # writes positive/ negative/ ambiguous/ + manifest.json

* POSITIVE: the supplied COMSATS Vehari Fall-2026 timetable (80 pages, real) and files derived from it
  (page extracts, a rendered screenshot, a simulated phone photo), plus personal timetables in XLSX/CSV/XLS
  built from the subjects, rooms and teachers of section BCS-FA26-1A.
* NEGATIVE (synthetic): assignments, a book, an invoice, a fee challan, a result card, an unrelated article,
  general Excel sheets, unrelated CSV files and random images. Several are deliberately adversarial: they
  carry the university name, the semester, course codes, a registration number, weekdays or times.
* AMBIGUOUS (synthetic): an exam date sheet, an office meeting schedule, a blank timetable template and a
  blurred photo of a timetable. They must never be accepted automatically.

Output is deterministic (fixed seeds, invariant PDFs), so the committed files can be rebuilt byte-for-byte.
"""
from __future__ import annotations

import csv
import io
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
SLOTS = ["8:30 - 10:00 AM", "10:00 - 11:30 AM", "11:30 AM - 1:00 PM", "1:30 - 3:00 PM", "3:00 - 4:30 PM",
         "4:30 - 6:00 PM"]
# Section BCS-FA26-1A subjects / rooms / teachers as printed on page 1 of the COMSATS timetable;
# the placement in the week is illustrative (a personal timetable a student might keep).
PERSONAL = {
    ("Monday", 0): "Pre Calculus I (Medical) | SE-1 | Dr. Muhammad Amjad",
    ("Monday", 1): "Exploring Quantitative Skills | CS LAB-5 | Faiza Shakoor",
    ("Monday", 3): "Programming Fundamentals | SE-3 | Dr. Rab Nawaz",
    ("Tuesday", 0): "Functional English | SE-2 | Iram Gul",
    ("Tuesday", 1): "Programming Fundamentals | CS-5 | Dr. Rab Nawaz",
    ("Tuesday", 2): "Application of ICT | CS-5 | Dr. Rehan Ashraf",
    ("Tuesday", 4): "Application of ICT Lab | CS LAB-1 | Mariam Fiaz",
    ("Wednesday", 0): "Pre Calculus I (Medical) | CS-5 | Dr. Muhammad Amjad",
    ("Wednesday", 1): "Fundamentals of Sociology | CS-3 | Dr. Zoobia Abbas",
    ("Wednesday", 3): "Exploring Quantitative Skills | CS-2 | Faiza Shakoor",
    ("Thursday", 0): "Functional English | CS-2 | Iram Gul",
    ("Thursday", 3): "Programming Fundamentals Lab | CS LAB-2 | Dr. Rab Nawaz",
    ("Thursday", 4): "Programming Fundamentals Lab | CS LAB-2 | Dr. Rab Nawaz",
    ("Friday", 1): "Application of ICT | CS-4 | Dr. Rehan Ashraf",
}


# ------------------------------------------------------------------ helpers

def _pdf(paint, pages: int = 1, size=None) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=size or A4, invariant=1)
    for i in range(pages):
        paint(c, i)
        c.showPage()
    c.save()
    return buf.getvalue()


def _lines(c, x: float, y: float, lines: list[str], size: int = 11, lead: float = 15, font: str = "Helvetica"):
    c.setFont(font, size)
    for ln in lines:
        if ln.startswith("# "):
            c.setFont("Helvetica-Bold", size + 3)
            c.drawString(x, y, ln[2:])
            c.setFont(font, size)
        else:
            c.drawString(x, y, ln)
        y -= lead
    return y


def _render(pdf_bytes: bytes, page: int = 0, dpi: int = 120):
    import pymupdf
    from PIL import Image

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    pix = doc.load_page(page).get_pixmap(dpi=dpi)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _img_bytes(img, fmt: str, **kw) -> bytes:
    buf = io.BytesIO()
    img.save(buf, fmt, **kw)
    return buf.getvalue()


def _xlsx(rows: list[list], title: str = "Sheet1") -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = title
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return _strip_zip_dates(buf.getvalue())


def _strip_zip_dates(data: bytes) -> bytes:
    """openpyxl stamps the current time into docProps/core.xml and zip entries; fix both for reproducibility."""
    import re
    import zipfile

    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            content = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                content = re.sub(rb"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", b"2026-12-01T00:00:00Z", content)
            zi = zipfile.ZipInfo(info.filename, date_time=(2026, 12, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, content)
    return out.getvalue()


def _xls(rows: list[list], title: str = "Sheet1") -> bytes:
    import xlwt

    wb = xlwt.Workbook()
    ws = wb.add_sheet(title)
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v is not None:
                ws.write(r, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _csv(rows: list[list]) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerows(rows)
    return buf.getvalue().encode("utf-8")


# ------------------------------------------------------------------ positive (derived from the real PDF)

def positive() -> dict[str, tuple[bytes, str]]:
    import pymupdf
    from PIL import Image, ImageFilter

    src = pymupdf.open(SOURCE)
    out = {}

    def extract_pages(first: int, last: int) -> bytes:
        d = pymupdf.open()
        d.insert_pdf(src, from_page=first, to_page=last)
        d.set_metadata({})
        return d.tobytes(garbage=3, deflate=True, no_new_id=True)

    out["comsats_bcs_fa26_1a_page.pdf"] = (extract_pages(0, 0), "Page 1 of the real COMSATS timetable (section BCS-FA26-1A)")
    out["comsats_bse_section_pages.pdf"] = (extract_pages(20, 30), "Pages 21-31 (all BSE sections) of the real timetable")
    page = _render(SOURCE.read_bytes(), 0, dpi=110)
    out["comsats_page_screenshot.png"] = (_img_bytes(page, "PNG"), "Page 1 rendered as a phone screenshot (110 dpi)")
    rnd = random.Random(4)
    photo = _render(SOURCE.read_bytes(), 6, dpi=140).rotate(1.5, expand=True, fillcolor=(235, 232, 225))
    px = photo.load()
    for _ in range(photo.width * photo.height // 40):  # sensor noise
        x, y = rnd.randrange(photo.width), rnd.randrange(photo.height)
        v = rnd.randint(-40, 40)
        r, g, b = px[x, y]
        px[x, y] = (max(0, min(255, r + v)), max(0, min(255, g + v)), max(0, min(255, b + v)))
    photo = photo.filter(ImageFilter.GaussianBlur(0.6))
    out["comsats_page_phone_photo.jpg"] = (_img_bytes(photo, "JPEG", quality=70),
                                           "Page 7 (BCS-SP25-4A) as a slightly tilted, noisy phone photo")
    del Image

    header = ["Day / Time"] + SLOTS
    grid = [header] + [[d] + [PERSONAL.get((d, i), "").replace(" | ", " - ") for i in range(len(SLOTS))] for d in DAYS]
    title_rows = [["COMSATS University Islamabad, Vehari Campus"], ["Class Timetable Fall-2026 (V-4) - BCS-FA26-1A"], []]
    out["personal_timetable_bcs_fa26_1a.xlsx"] = (_xlsx(title_rows + grid, "Timetable"),
                                                   "Personal weekly timetable (days down, time slots across)")
    out["personal_timetable_bcs_fa26_1a.csv"] = (_csv(grid), "The same timetable as CSV, without any heading")
    transposed = [["Time"] + DAYS] + [[s] + [PERSONAL.get((d, i), "").replace(" | ", " / ") for d in DAYS]
                                      for i, s in enumerate(SLOTS)]
    out["timetable_days_as_columns.xls"] = (_xls([["Time Table Fall 2026 BCS-FA26-1A"], []] + transposed, "TT"),
                                           "Legacy Excel with days as columns and times down the side")
    sideways = _render(SOURCE.read_bytes(), 40, dpi=120).rotate(90, expand=True)
    out["comsats_page_sideways_photo.jpg"] = (_img_bytes(sideways, "JPEG", quality=75),
                                              "Page 41 (BAF-FA24-5) photographed sideways (rotated 90 degrees)")

    # A different university and layout, to check the engine is not tied to the COMSATS format.
    def other(c, i):
        from reportlab.lib.pagesizes import landscape, A4

        w, h = landscape(A4)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(40, h - 40, "University of the Punjab - Department of Physics")
        c.drawString(40, h - 60, "Class Schedule, Spring 2027 (Revision 2)   BS Physics 3rd Semester, Section B")
        times = ["08:00-09:00", "09:00-10:00", "10:00-11:00", "11:00-12:00", "12:00-13:00", "14:00-15:00"]
        days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
        subjects = ["Mechanics PHY-201 (Room 12)", "Linear Algebra MTH-205 (Room 4)", "Electronics Lab (Lab 2)",
                    "Thermodynamics PHY-210 (Room 12)", "Islamic Studies HUM-110 (Hall A)", "Waves & Optics PHY-220"]
        x0, y0, cw, rh = 40, h - 110, 125, 62
        c.setFont("Helvetica-Bold", 9)
        for j, t in enumerate(times):
            c.drawString(x0 + 70 + j * cw, y0, t)
        for k, d in enumerate(days):
            y = y0 - 30 - k * rh
            c.setFont("Helvetica-Bold", 10)
            c.drawString(x0, y, d)
            c.setFont("Helvetica", 7)
            for j in range(len(times)):
                if (j + k) % 3 != 2:
                    c.drawString(x0 + 70 + j * cw, y, subjects[(j + 2 * k) % len(subjects)][:30])
                    c.drawString(x0 + 70 + j * cw, y - 10, ["Dr. Saima", "Prof. Ahmed", "Mr. Bilal"][(j + k) % 3])
        for j in range(len(times) + 1):
            c.line(x0 + 65 + j * cw, y0 + 15, x0 + 65 + j * cw, y0 - 20 - len(days) * rh)
        for k in range(len(days) + 2):
            c.line(x0 - 5, y0 + 15 - (0 if k == 0 else 20 + (k - 1) * rh), x0 + 65 + len(times) * cw,
                   y0 + 15 - (0 if k == 0 else 20 + (k - 1) * rh))

    from reportlab.lib.pagesizes import landscape as _ls, A4 as _A4
    out["other_university_class_schedule.pdf"] = (_pdf(other, size=_ls(_A4)),
                                                  "Another university's class schedule (abbreviated days, 24-hour times)")
    abbrev = [["Period", "08:00-08:50", "09:00-09:50", "10:00-10:50", "11:00-11:50", "13:00-13:50"],
              ["Mon", "CSC-211 Data Structures", "MTH-231 Probability", "", "CSC-213 Digital Logic (Lab 3)", ""],
              ["Tue", "", "CSC-211 Data Structures", "ENG-102 Technical Writing", "", "CSC-215 Databases"],
              ["Wed", "MTH-231 Probability", "", "CSC-213 Digital Logic", "CSC-215 Databases (Lab 1)", ""],
              ["Thu", "CSC-211 Data Structures (Lab 2)", "", "ENG-102 Technical Writing", "", "MTH-231 Probability"],
              ["Fri", "", "CSC-215 Databases", "", "CSC-213 Digital Logic", ""],
              ["Sat", "Quran Studies", "", "", "", ""]]
    out["timetable_24h_abbreviations.csv"] = (_csv(abbrev), "CSV with 3-letter days, 24-hour periods and course codes")
    return out


# ------------------------------------------------------------------ negative (synthetic)

def negative() -> dict[str, tuple[bytes, str]]:
    out = {}

    assignment = [
        "# COMSATS University Islamabad, Vehari Campus",
        "Department of Computer Science",
        "",
        "# Assignment 2 - Programming Fundamentals (CSC101)",
        "Class: BCS-FA26-1A        Instructor: Dr. Rab Nawaz        Total Marks: 20",
        "Due date: Monday, 19-Oct-2026 before 11:59 PM (submit on the course portal)",
        "",
        "Instructions:",
        "1. Attempt all questions. Plagiarism will result in zero marks.",
        "2. Submit a single PDF containing your code and screenshots of the output.",
        "",
        "Question 1 (5 marks): Write a program that reads ten integers and prints their average.",
        "Question 2 (5 marks): Explain the difference between a while loop and a do-while loop.",
        "Question 3 (10 marks): Write a function that checks whether a string is a palindrome.",
        "Late submissions will not be accepted after the deadline. CLO-2, CLO-3.",
    ]
    out["assignment_programming_fundamentals.pdf"] = (
        _pdf(lambda c, i: _lines(c, 60, 780, assignment)),
        "Assignment with the university name, a section, a course code, a teacher, a weekday and a time")
    out["assignment_scan.jpg"] = (
        _img_bytes(_render(_pdf(lambda c, i: _lines(c, 60, 780, assignment[3:])), dpi=110), "JPEG", quality=80),
        "Photo/scan of an assignment sheet (OCR)")

    def book(c, i):
        if i == 0:
            _lines(c, 70, 760, ["# Introduction to Algorithms: A Gentle Approach", "Second Edition", "",
                                "Published by Example Academic Press", "ISBN 978-0-00-000000-2",
                                "Copyright (c) 2026. All rights reserved.", "", "# Contents",
                                "Preface .......... vii", "Chapter 1  Getting Started .......... 1",
                                "Chapter 2  Sorting .......... 23", "Chapter 3  Graphs .......... 61",
                                "Bibliography .......... 301", "Index .......... 309"])
        else:
            prose = ("An algorithm is a finite sequence of well-defined steps that transforms an input into an output. "
                     "In this chapter we study how the running time of an algorithm grows with the size of its input, "
                     "and why asymptotic notation is a convenient language for comparing different approaches. ")
            words = (prose * 6).split()
            lines, cur = [], ""
            for w in words:
                if len(cur) + len(w) > 92:
                    lines.append(cur)
                    cur = w
                else:
                    cur = (cur + " " + w).strip()
            _lines(c, 70, 760, [f"# Chapter {i}  Section {i}.1"] + lines[:40] + [f"{i * 20 + 1}"], size=10, lead=14)
    out["book_introduction_to_algorithms.pdf"] = (_pdf(book, pages=8), "Eight pages of a textbook")

    invoice = ["# INVOICE", "Invoice No: INV-1042          Date: 02-Dec-2026", "Bill To: Vehari Stationery Mart",
               "Ship To: Main Bazaar, Vehari", "", "Item                         Qty    Unit Price      Amount",
               "A4 paper (box)                 10       2,400.00   24,000.00",
               "Whiteboard markers (pack)       5         850.00    4,250.00",
               "Printer toner                   2       9,500.00   19,000.00", "",
               "Subtotal: 47,250.00", "Sales Tax (18%): 8,505.00", "Total Due: 55,755.00",
               "Payment terms: 30 days. Please pay by bank transfer."]
    out["invoice_stationery.pdf"] = (_pdf(lambda c, i: _lines(c, 60, 780, invoice)), "Supplier invoice")

    challan = ["# COMSATS University Islamabad - Vehari Campus", "# FEE CHALLAN  (Bank Copy)",
               "Semester: Fall 2026            Challan No: 2026-118734", "Registration No: SP25-BCS-001",
               "Student: Ayesha Noor           Program: BCS   Section: A", "", "Tuition Fee .............. 98,000",
               "Library / Lab Fee ........... 6,500", "Student Activity Fund ....... 2,000",
               "Total Payable .............. 106,500", "", "Due Date: 15-Sep-2026 (late fee Rs. 3,000 after due date)",
               "Payable at any branch of Habib Bank Limited, Account No: 0123-4567-8910-11", "PSID: 1001-2026-118734",
               "Depositor signature: ____________      Bank Officer: ____________",
               "Bank Copy / Student Copy / University Copy"]
    out["fee_challan_fall2026.pdf"] = (_pdf(lambda c, i: _lines(c, 50, 790, challan)),
                                       "COMSATS fee challan for Fall 2026 (university, semester, registration number)")

    result = ["# COMSATS University Islamabad, Vehari Campus", "# Result Card - Spring 2026",
              "Registration No: SP25-BCS-001     Name: Ayesha Noor     Program: BCS", "",
              "Course Code   Course Title                        Credit Hours   Marks Obtained   Grade",
              "CSC101        Programming Fundamentals                 4              86            A",
              "MTH104        Calculus and Analytical Geometry         3              74            B+",
              "HUM100        Functional English                       3              81            A-",
              "CSC141        Application of ICT                       3              90            A", "",
              "Semester GPA: 3.71        CGPA: 3.71        Quality Points: 48.2", "Result: Pass"]
    out["result_card_spring2026.pdf"] = (_pdf(lambda c, i: _lines(c, 40, 790, result, size=10)),
                                         "Result card with courses, credit hours and grades")

    article = ["# Monsoon rains expected across Punjab this week",
               "Forecasters expect heavy rainfall in several districts, including Multan, Vehari and Bahawalpur.",
               "Farmers have been advised to delay irrigation and to protect harvested cotton from moisture.",
               "The Meteorological Department said temperatures would fall by four to six degrees.",
               "Residents of low-lying areas were asked to stay alert for urban flooding warnings.",
               "Officials said drainage work in the city centre had been completed ahead of the season.",
               "Traffic police announced diversions near the main market during the clean-up operation."] * 3
    out["unrelated_news_article.pdf"] = (_pdf(lambda c, i: _lines(c, 50, 790, article, size=10, lead=14)),
                                         "News article (unrelated PDF)")

    rnd = random.Random(7)
    sales = [["Region", "Product", "Month", "Units", "Revenue"]] + [
        [rnd.choice(["North", "South", "East", "West"]), rnd.choice(["Laptop", "Phone", "Tablet", "Monitor"]),
         m, rnd.randint(10, 400), round(rnd.uniform(1e4, 9e5), 2)] for m in
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun"] for _ in range(8)]
    out["sales_report.xlsx"] = (_xlsx(sales, "Sales"), "General Excel sheet: sales by region")
    budget = [["Category", "January", "February", "March", "Total"]] + [
        [c, a, b, d, a + b + d] for c, a, b, d in
        [("Rent", 45000, 45000, 45000), ("Electricity", 9800, 11200, 8700), ("Groceries", 32000, 29500, 31800),
         ("Transport", 8000, 8500, 7900), ("Internet", 3500, 3500, 3500), ("Savings", 20000, 15000, 25000)]]
    out["household_budget.xls"] = (_xls(budget, "Budget"), "General legacy Excel sheet: household budget")
    contacts = [["Name", "Email", "Phone", "City"]] + [
        [f"Person {i}", f"person{i}@example.com", f"0300-{1000000 + i * 7919}", rnd.choice(["Vehari", "Multan", "Lahore"])]
        for i in range(40)]
    out["contacts.csv"] = (_csv(contacts), "Unrelated CSV: contact list")
    price, rows = 100.0, [["Date", "Open", "High", "Low", "Close", "Volume"]]
    for d in range(1, 31):
        o = price
        price = round(price * (1 + rnd.uniform(-0.03, 0.03)), 2)
        rows.append([f"2026-11-{d:02d}", o, max(o, price) + 1.2, min(o, price) - 1.1, price, rnd.randint(100_000, 900_000)])
    out["stock_prices.csv"] = (_csv(rows), "Unrelated CSV: daily stock prices")

    from PIL import Image, ImageDraw

    img = Image.new("RGB", (1600, 1100))
    d = ImageDraw.Draw(img)
    for y in range(1100):  # sky
        d.line([(0, y), (1600, y)], fill=(90 + y // 12, 150 + y // 20, 230 - y // 10))
    d.ellipse([1200, 120, 1380, 300], fill=(255, 220, 120))
    for k, col in enumerate([(70, 120, 60), (50, 100, 45), (35, 80, 35)]):
        pts = [(x, 700 + k * 120 + int(60 * __import__("math").sin(x / (180 + 40 * k) + k))) for x in range(0, 1601, 20)]
        d.polygon(pts + [(1600, 1100), (0, 1100)], fill=col)
    px = img.load()
    for _ in range(120000):
        x, y = rnd.randrange(1600), rnd.randrange(1100)
        r, g, b = px[x, y]
        v = rnd.randint(-25, 25)
        px[x, y] = (max(0, min(255, r + v)), max(0, min(255, g + v)), max(0, min(255, b + v)))
    out["random_landscape_photo.jpg"] = (_img_bytes(img, "JPEG", quality=85), "Random photo (landscape), no text")
    pat = Image.new("RGB", (1200, 900), (245, 245, 245))
    d = ImageDraw.Draw(pat)
    for _ in range(60):
        x, y = rnd.randrange(1100), rnd.randrange(800)
        d.rectangle([x, y, x + rnd.randint(20, 200), y + rnd.randint(20, 200)],
                    outline=(rnd.randrange(255), rnd.randrange(255), rnd.randrange(255)), width=4)
    out["random_shapes.png"] = (_img_bytes(pat, "PNG"), "Random image with drawn rectangles (a grid-like picture)")
    calendar = ["# COMSATS University Islamabad - Academic Calendar Fall 2026", "",
                "Event                                   Date",
                "Commencement of classes                 Monday, 07-Sep-2026",
                "Last date for course withdrawal         Friday, 16-Oct-2026",
                "Mid-term examinations                   Monday, 26-Oct-2026 to Friday, 30-Oct-2026",
                "Quaid-e-Azam Day (holiday)              Friday, 25-Dec-2026",
                "Final-term examinations                 Monday, 11-Jan-2027 to Friday, 22-Jan-2027",
                "Result notification                     Monday, 08-Feb-2027"]
    out["academic_calendar_fall2026.pdf"] = (_pdf(lambda c, i: _lines(c, 40, 790, calendar, size=10)),
                                             "Academic calendar: university, semester and weekdays, but no class times")
    chat = ["Ali: Are you coming to the canteen?", "Sara: yes in 10 minutes", "Ali: bring my charger please",
            "Sara: ok. did you finish the lab report?", "Ali: almost, will send it tonight",
            "Sara: great, see you soon", "Ali: also tell Hamza about the cricket match on Sunday"]
    shot = _render(_pdf(lambda c, i: _lines(c, 40, 760, chat, size=14, lead=26), size=(420, 820)), dpi=150)
    out["chat_screenshot.png"] = (_img_bytes(shot, "PNG"), "Screenshot of a chat (text, but no timetable)")
    return out


# ------------------------------------------------------------------ ambiguous (synthetic)

def ambiguous() -> dict[str, tuple[bytes, str]]:
    from PIL import ImageFilter

    out = {}
    sheet = ["# COMSATS University Islamabad, Vehari Campus", "# Final Term Examination Date Sheet - Fall 2026", "",
             "Day         Date           Time                 Course",
             "Monday      11-Jan-2027    09:00 - 12:00        CSC101 Programming Fundamentals",
             "Tuesday     12-Jan-2027    09:00 - 12:00        MTH104 Calculus and Analytical Geometry",
             "Wednesday   13-Jan-2027    14:00 - 17:00        HUM100 Functional English",
             "Thursday    14-Jan-2027    09:00 - 12:00        CSC141 Application of ICT",
             "Friday      15-Jan-2027    14:00 - 17:00        SSC101 Fundamentals of Sociology", "",
             "Students must reach the examination hall 15 minutes before the paper starts."]
    out["exam_datesheet_fall2026.pdf"] = (_pdf(lambda c, i: _lines(c, 40, 790, sheet, size=10)),
                                          "Exam date sheet: weekdays, times and courses, but not a class timetable")
    meetings = [["Weekly schedule", "", "", "", "", ""], ["", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
                ["09:00 - 10:00", "Team stand-up", "Team stand-up", "Team stand-up", "Team stand-up", "Team stand-up"],
                ["11:00 - 12:00", "Client call", "", "Design review", "", "Client call"],
                ["15:00 - 16:00", "", "Planning (Room 3)", "", "Retrospective (Room 3)", ""]]
    out["office_meeting_schedule.xlsx"] = (_xlsx(meetings, "Schedule"),
                                           "A weekly office schedule: weekday × time table, but nothing academic")
    template = [["", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]] + [[s, "TBA", "TBA", "TBA", "TBA", "TBA"]
                                                                                  for s in SLOTS[:4]]
    out["blank_timetable_template.csv"] = (_csv(template), "An empty timetable template (no subjects, rooms or sections)")
    bus = ["# COMSATS University Islamabad, Vehari Campus", "# Transport Timetable - Fall 2026 (University buses)", "",
           "Route              Monday       Tuesday      Wednesday    Thursday     Friday",
           "City Chowk         07:30-08:10  07:30-08:10  07:30-08:10  07:30-08:10  07:30-08:10",
           "Railway Road       07:40-08:20  07:40-08:20  07:40-08:20  07:40-08:20  07:40-08:20",
           "Burewala Stop      07:15-08:15  07:15-08:15  07:15-08:15  07:15-08:15  07:15-08:15",
           "Return (all)       16:45-17:30  16:45-17:30  16:45-17:30  16:45-17:30  14:00-14:45", "",
           "Students must carry their university card. Bus stops: see the transport office notice board."]
    out["university_bus_timetable.pdf"] = (_pdf(lambda c, i: _lines(c, 30, 790, bus, size=9)),
                                           "University bus timetable: weekdays, times and 'timetable', but no classes")
    blurry = _render(SOURCE.read_bytes(), 1, dpi=38).filter(ImageFilter.GaussianBlur(1.2))
    blurry = blurry.resize((blurry.width * 3, blurry.height * 3))
    out["blurry_timetable_photo.jpg"] = (_img_bytes(blurry, "JPEG", quality=45),
                                         "A badly blurred, low-resolution photo of a timetable page")
    return out


EXPECTED = {"positive": ["valid"], "negative": ["invalid"], "ambiguous": ["uncertain", "invalid"]}


def build(out_dir: Path = ROOT) -> list[dict]:
    out_dir = Path(out_dir)
    manifest = [{"file": SOURCE.name, "set": "positive", "expected": ["valid"], "synthetic": False,
                 "description": "The supplied COMSATS Vehari Centralized Timetable Fall-2026 (V-4), 80 pages"}]
    for name, fn in (("positive", positive), ("negative", negative), ("ambiguous", ambiguous)):
        folder = out_dir / name
        folder.mkdir(parents=True, exist_ok=True)
        for fname, (data, desc) in fn().items():
            (folder / fname).write_bytes(data)
            manifest.append({"file": f"{name}/{fname}", "set": name, "expected": EXPECTED[name],
                             "synthetic": name != "positive" or fname.startswith("personal") or fname.startswith("timetable_"),
                             "description": desc})
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    m = build()
    print(f"wrote {len(m) - 1} files + manifest.json ({sum(1 for x in m if x['set'] == 'negative')} negative, "
          f"{sum(1 for x in m if x['set'] == 'positive')} positive, {sum(1 for x in m if x['set'] == 'ambiguous')} ambiguous)")
