"""Pipeline steps 1-2 for shared timetable files: MIME validation and file integrity (since Phase 03).

This layer answers "is this really a readable PDF / XLS / XLSX / CSV / JPEG / PNG file?". It never trusts
the file name or the MIME type the phone reports: the type is detected from the content (magic bytes)
and must agree with both. Deciding whether the document is actually a *timetable* is the AI engine's job
(Phase 04); this module only guarantees that whatever reaches it is a well-formed file of a supported type.

All functions are pure (they take a seekable binary file) so they are unit-testable without a server.
"""
from __future__ import annotations

import re
import unicodedata
import zipfile
from dataclasses import dataclass
from typing import BinaryIO, Optional

# Single source of truth for the supported formats (mirrored in sta_core and the Kotlin share core;
# tests/integration/test_cross_language_rules.py keeps the three in sync).
SUPPORTED_EXTENSIONS: dict[str, str] = {  # extension -> file kind
    "pdf": "pdf", "xls": "xls", "xlsx": "xlsx", "csv": "csv", "jpg": "jpeg", "jpeg": "jpeg", "png": "png",
}
CANONICAL_MIME: dict[str, str] = {
    "pdf": "application/pdf",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
    "jpeg": "image/jpeg",
    "png": "image/png",
}
# MIME types senders actually use for each kind (WhatsApp, Files, Drive, Gallery, Excel exporters ...).
ACCEPTED_MIME: dict[str, str] = {
    "application/pdf": "pdf", "application/x-pdf": "pdf",
    "application/vnd.ms-excel": "xls", "application/msexcel": "xls", "application/x-msexcel": "xls",
    "application/x-excel": "xls", "application/excel": "xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/csv": "csv", "text/comma-separated-values": "csv", "application/csv": "csv", "text/x-csv": "csv",
    "application/x-csv": "csv",
    "image/jpeg": "jpeg", "image/jpg": "jpeg", "image/pjpeg": "jpeg",
    "image/png": "png",
}
# Declared types that carry no information: content detection decides.
GENERIC_MIME = {"", "application/octet-stream", "binary/octet-stream", "application/unknown", "*/*",
                "text/plain"}  # some apps label CSV as text/plain

_OLE2 = bytes.fromhex("D0CF11E0A1B11AE1")
_PNG = b"\x89PNG\r\n\x1a\n"
_ZIP_LIMIT_ENTRIES = 10_000
_ZIP_LIMIT_UNCOMPRESSED = 300 * 1024 * 1024  # zip-bomb guard: declared total size of all entries
_ZIP_LIMIT_RATIO = 200  # declared uncompressed / compressed, per entry


class FileRejected(Exception):
    """A file that must not be stored. `code` and `status` map onto the API error envelope."""

    def __init__(self, code: str, message: str, status: int) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class FileCheck:
    kind: str  # pdf | xls | xlsx | csv | jpeg | png
    mime_type: str  # canonical MIME for the kind
    extension: str  # extension used for the stored name


def sanitize_filename(name: Optional[str], kind: Optional[str] = None, max_len: int = 150) -> str:
    """Display name only (files are stored under generated ids, never under this name).

    Drops any directory part (``../../x.pdf`` -> ``x.pdf``, ``C:\\a\\b.pdf`` -> ``b.pdf``), control and
    bidi-override characters, normalises Unicode (NFC) and bounds the length while keeping the extension.
    """
    raw = (name or "").replace("\\", "/").split("/")[-1]
    raw = unicodedata.normalize("NFC", raw)
    raw = "".join(ch for ch in raw if unicodedata.category(ch)[0] != "C")  # Cc, Cf (bidi), Cs, Co, Cn
    raw = re.sub(r"\s+", " ", raw).strip(" .")
    if not raw:
        raw = "shared-file" + (f".{CANONICAL_EXT[kind]}" if kind else "")
    if len(raw) > max_len:
        stem, dot, ext = raw.rpartition(".")
        if dot and 0 < len(ext) <= 5:
            raw = stem[: max_len - len(ext) - 1].rstrip() + "." + ext
        else:
            raw = raw[:max_len]
    return raw


CANONICAL_EXT = {"pdf": "pdf", "xls": "xls", "xlsx": "xlsx", "csv": "csv", "jpeg": "jpg", "png": "png"}


# A dot inside a title is not an extension: "Timetable V-4. Fall 2026", "BCS timetable v1.2".
_EXTENSION = re.compile(r"(?!v?\d+$)[a-z0-9]{1,8}")


def extension_of(name: str) -> str:
    stem, dot, ext = name.rpartition(".")
    ext = ext.lower()
    return ext if dot and stem and _EXTENSION.fullmatch(ext) else ""


def _read_at(f: BinaryIO, offset: int, n: int) -> bytes:
    f.seek(offset)
    return f.read(n)


def sniff_kind(head: bytes) -> Optional[str]:
    """File kind from the first bytes, or None when the content is not a supported binary format.
    CSV has no signature: it is recognised by `_check_csv` when nothing else matches."""
    if head[:1024].find(b"%PDF-") != -1:
        return "pdf"
    if head.startswith(_PNG):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(_OLE2):
        return "xls"
    if head.startswith(b"PK\x03\x04"):
        return "zip"  # XLSX if the archive has a workbook (checked below)
    return None


def _check_pdf(f: BinaryIO, size: int) -> None:
    tail = _read_at(f, max(0, size - 2048), 2048)
    # Senders and scanner apps often append bytes after the end marker or leave it out. Such a file still opens in
    # every PDF viewer, so it is only refused when its pages really cannot be read (e.g. a half-finished download).
    if b"%%EOF" not in tail and not _pdf_is_readable(f):
        raise FileRejected("corrupt_file", "This PDF looks incomplete or damaged (no end-of-file marker). "
                                           "Please share the original file again.", 422)


def _pdf_is_readable(f: BinaryIO) -> bool:
    """The document opens (repaired if necessary) and no page has lost its content."""
    import pymupdf

    f.seek(0)
    try:
        with pymupdf.open(stream=f.read(), filetype="pdf") as doc:
            if doc.needs_pass:
                return True  # complete but protected: the next step says so
            return doc.page_count > 0 and all(p.get_contents() and p.read_contents().strip() for p in doc)
    except Exception:
        return False


def _check_png(f: BinaryIO, size: int) -> None:
    head = _read_at(f, 0, 33)
    if len(head) < 33 or head[12:16] != b"IHDR":
        raise FileRejected("corrupt_file", "This PNG image is damaged.", 422)
    if b"IEND" not in _read_at(f, max(0, size - 64), 64):
        raise FileRejected("corrupt_file", "This PNG image is incomplete.", 422)


def _check_jpeg(f: BinaryIO, size: int) -> None:
    # EOI must exist near the end; phones may append trailers (e.g. motion photos), so search the tail.
    if size < 128 or b"\xff\xd9" not in _read_at(f, max(0, size - 65536), 65536):
        raise FileRejected("corrupt_file", "This JPEG image is incomplete or damaged.", 422)


def _check_xls(f: BinaryIO, size: int) -> None:
    head = _read_at(f, 0, 512)
    if size < 1536 or len(head) < 512:
        raise FileRejected("corrupt_file", "This Excel (.xls) file is damaged.", 422)
    byte_order = head[28:30]
    sector_shift = int.from_bytes(head[30:32], "little")
    if byte_order != b"\xfe\xff" or sector_shift not in (9, 12):
        raise FileRejected("corrupt_file", "This Excel (.xls) file is damaged.", 422)


def _check_xlsx(f: BinaryIO) -> None:
    f.seek(0)
    try:
        with zipfile.ZipFile(f) as z:
            infos = z.infolist()
            names = {i.filename for i in infos}
            if len(infos) > _ZIP_LIMIT_ENTRIES:
                raise FileRejected("corrupt_file", "This spreadsheet has an unusual structure and was refused.", 422)
            total = 0
            for i in infos:
                total += i.file_size
                if i.compress_size and i.file_size / i.compress_size > _ZIP_LIMIT_RATIO and i.file_size > 10 * 2**20:
                    raise FileRejected("corrupt_file", "This spreadsheet has an unusual structure and was refused.",
                                       422)
            if total > _ZIP_LIMIT_UNCOMPRESSED:
                raise FileRejected("corrupt_file", "This spreadsheet is too large when unpacked.", 422)
    except zipfile.BadZipFile:
        raise FileRejected("corrupt_file", "This Excel (.xlsx) file is damaged.", 422) from None
    if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
        # A zip archive, .docx, .pptx ... renamed to .xlsx
        raise FileRejected("content_mismatch", "This file is not an Excel workbook.", 415)


def _check_csv(f: BinaryIO, size: int) -> bool:
    """True when the content is plausible CSV text (UTF-8 / UTF-16 with BOM / Windows-1252)."""
    sample = _read_at(f, 0, min(size, 65536))
    if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = sample[: len(sample) // 2 * 2].decode("utf-16", errors="replace")  # BOM gives the byte order
    else:
        if b"\x00" in sample:
            return False
        try:
            text = sample.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            if e.start >= len(sample) - 3:  # multi-byte character cut by the sample boundary
                text = sample[: e.start].decode("utf-8-sig")
            else:
                text = sample.decode("cp1252", errors="replace")
    printable = sum(ch.isprintable() or ch in "\r\n\t" for ch in text)
    if not text.strip() or printable / max(len(text), 1) < 0.95:
        return False
    lines = [ln for ln in text.splitlines()[:20] if ln.strip()]
    return any(d in ln for ln in lines for d in (",", ";", "\t"))


def check_file(f: BinaryIO, size: int, *, filename: str, declared_mime: Optional[str]) -> FileCheck:
    """Validates one uploaded file. Raises FileRejected with a user-facing message."""
    if size <= 0:
        raise FileRejected("empty_file", "The shared file is empty.", 400)
    ext = extension_of(filename)
    declared = (declared_mime or "").split(";")[0].strip().lower()
    ext_kind = SUPPORTED_EXTENSIONS.get(ext)
    mime_kind = ACCEPTED_MIME.get(declared)
    unsupported = FileRejected(
        "unsupported_file_type",
        "This file type is not supported. Share a PDF, Excel (XLS/XLSX), CSV, JPG or PNG timetable.", 415)
    if ext and ext_kind is None:
        raise unsupported
    if declared not in GENERIC_MIME and mime_kind is None:
        raise unsupported

    sniffed = sniff_kind(_read_at(f, 0, 2048))
    if sniffed == "zip":
        _check_xlsx(f)
        kind = "xlsx"
    elif sniffed is None:
        if not _check_csv(f, size):
            raise unsupported if not (ext_kind or mime_kind) else FileRejected(
                "content_mismatch", "The file's content does not match its type. "
                                    "Share the original timetable file.", 415)
        kind = "csv"
    else:
        kind = sniffed

    for claimed in (ext_kind, mime_kind):
        # e.g. an .exe or a JPEG renamed to timetable.pdf; a .xls that is really .xlsx is a common
        # export mistake and is accepted as what it really is.
        if claimed and claimed != kind and {claimed, kind} != {"xls", "xlsx"}:
            raise FileRejected("content_mismatch", f"This file is named or labelled as {claimed.upper()} but "
                                                   f"its content is {kind.upper()}. Share the original file.", 415)

    {"pdf": lambda: _check_pdf(f, size), "png": lambda: _check_png(f, size), "jpeg": lambda: _check_jpeg(f, size),
     "xls": lambda: _check_xls(f, size), "xlsx": lambda: None, "csv": lambda: None}[kind]()
    f.seek(0)
    return FileCheck(kind=kind, mime_type=CANONICAL_MIME[kind], extension=CANONICAL_EXT[kind])
