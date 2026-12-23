"""File validation (no server, no database)."""
import io
import zipfile

import pytest

from app.modules.uploads.validation import FileRejected, check_file, sanitize_filename

from . import samples


def run(data: bytes, name: str, mime: str | None = None):
    return check_file(io.BytesIO(data), len(data), filename=name, declared_mime=mime)


@pytest.mark.parametrize("key", list(samples.ALL))
def test_every_supported_format_is_accepted(key):
    name, factory, kind, mime = samples.ALL[key]
    r = run(factory(), name, mime)
    assert r.kind == kind


@pytest.mark.parametrize("mime", [None, "", "application/octet-stream", "*/*"])
def test_generic_or_missing_mime_falls_back_to_content(mime):
    assert run(samples.png(), "photo.png", mime).kind == "png"
    assert run(samples.csv(), "export.csv", "text/plain" if mime else mime).kind == "csv"


def test_name_without_extension_uses_content():
    assert run(samples.jpeg(), "IMG-20261212-WA0001", "image/jpeg").kind == "jpeg"
    assert run(samples.pdf(), "document", None).kind == "pdf"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_csv_encodings(encoding):
    assert run(samples.csv(encoding), "t.csv", "text/csv").kind == "csv"


def test_xls_named_xlsx_is_accepted_as_what_it_is():
    assert run(samples.xls(), "export.xlsx", None).kind == "xls"
    assert run(samples.xlsx(), "export.xls", "application/vnd.ms-excel").kind == "xlsx"


@pytest.mark.parametrize("data,name,mime,code", [
    (samples.windows_exe(), "timetable.pdf", "application/pdf", "content_mismatch"),  # disguised executable
    (samples.jpeg(), "timetable.pdf", "application/pdf", "content_mismatch"),
    (samples.pdf(), "timetable.png", "image/png", "content_mismatch"),
    (samples.pdf(), "timetable.pdf", "image/png", "content_mismatch"),  # MIME contradicts the content
    (samples.docx_like(), "timetable.xlsx", None, "content_mismatch"),  # Word file renamed
    (samples.windows_exe(), "setup.exe", "application/x-msdownload", "unsupported_file_type"),
    (b"hello", "notes.txt", "text/plain", "unsupported_file_type"),
    (samples.pdf(), "book.epub", "application/epub+zip", "unsupported_file_type"),
    (samples.png(), "x.png", "video/mp4", "unsupported_file_type"),
    (bytes(range(256)) * 10, "data.csv", "text/csv", "content_mismatch"),  # binary called CSV
    (b"", "empty.pdf", "application/pdf", "empty_file"),
], ids=lambda v: v if isinstance(v, str) else f"{len(v)}-bytes" if isinstance(v, bytes) else str(v))
def test_rejections(data, name, mime, code):
    with pytest.raises(FileRejected) as e:
        run(data, name, mime)
    assert e.value.code == code


@pytest.mark.parametrize("damage", ["pdf_truncated", "png_truncated", "jpeg_truncated", "xlsx_truncated",
                                    "xls_header"])
def test_damaged_files_are_rejected(damage):
    if damage == "pdf_truncated":
        data, name = samples.pdf()[: 300_000], "t.pdf"
    elif damage == "png_truncated":
        data, name = samples.png()[:-40], "t.png"
    elif damage == "jpeg_truncated":
        full = samples.jpeg()
        data, name = full[: len(full) // 2], "t.jpg"
    elif damage == "xlsx_truncated":
        full = samples.xlsx()
        data, name = full[: len(full) - 200], "t.xlsx"
    else:
        full = bytearray(samples.xls())
        full[28:30] = b"\x00\x00"  # byte-order mark of the OLE2 header
        data, name = bytes(full), "t.xls"
    with pytest.raises(FileRejected) as e:
        run(data, name)
    assert e.value.code == "corrupt_file" and e.value.status == 422


def test_zip_bomb_is_refused_without_decompressing():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr("xl/worksheets/sheet1.xml", b"0" * (60 * 2**20))  # 60 MiB of zeros -> ~60 KiB compressed
    data = buf.getvalue()
    assert len(data) < 200_000
    with pytest.raises(FileRejected) as e:
        run(data, "bomb.xlsx")
    assert e.value.code == "corrupt_file"


@pytest.mark.parametrize("raw,expected", [
    ("../../etc/passwd.pdf", "passwd.pdf"),
    ("C:\\Users\\a\\Desktop\\tt.xlsx", "tt.xlsx"),
    ("  Time\u200btable\u202e.pdf  ", "Timetable.pdf"),  # zero-width + right-to-left override removed
    ("tt\x00\x07.csv", "tt.csv"),
    ("", "shared-file"),
    ("....", "shared-file"),
    ("Cafe\u0301.pdf", "Caf\u00e9.pdf"),  # NFC
])
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_sanitize_keeps_extension_when_truncating():
    out = sanitize_filename("a" * 400 + ".xlsx")
    assert len(out) == 150 and out.endswith(".xlsx")
