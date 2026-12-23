"""The supported formats, MIME types, size limit and error codes exist in three languages plus the Android
manifest. This test reads the actual source files and fails when any of them drifts from the backend."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from app.core.config import Settings
from app.modules.uploads import validation

ROOT = Path(__file__).resolve().parents[2]
KOTLIN = (ROOT / "mobile_app/android/app/src/main/kotlin/pk/edu/smarttimetable/share/ShareRules.kt").read_text()
DART = (ROOT / "mobile_app/packages/sta_core/lib/src/uploads/uploads.dart").read_text()
MANIFEST = ROOT / "mobile_app/android/app/src/main/AndroidManifest.xml"
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


def _kotlin_map_keys(name: str) -> set[str]:
    body = re.search(rf"val {name}: Map<String, Kind> = mapOf\((.*?)\n    \)", KOTLIN, re.S).group(1)
    return set(re.findall(r'"([^"]+)" to Kind\.', body))


def test_size_limit_is_the_same_everywhere():
    backend = Settings.model_fields["max_upload_mb"].default * 1024 * 1024
    kotlin = re.search(r"const val MAX_BYTES: Long = (\d+)L \* 1024 \* 1024", KOTLIN).group(1)
    dart = re.search(r"static const int maxBytes = (\d+) \* 1024 \* 1024;", DART).group(1)
    assert backend == int(kotlin) * 2**20 == int(dart) * 2**20 == 25 * 2**20


def test_extensions_are_the_same_everywhere():
    backend = set(validation.SUPPORTED_EXTENSIONS)
    dart = set(re.findall(r"'(\w+)': '\w+',", DART.split("extensions = {")[1].split("};")[0]))
    assert backend == _kotlin_map_keys("SUPPORTED_EXTENSIONS") == dart == {"pdf", "xls", "xlsx", "csv", "jpg", "jpeg", "png"}


def test_mime_types_are_the_same_in_backend_kotlin_and_manifest():
    backend = set(validation.ACCEPTED_MIME)
    kotlin = _kotlin_map_keys("ACCEPTED_MIME")
    assert backend == kotlin
    root = ET.parse(MANIFEST).getroot()
    filters = root.find("application/activity").findall("intent-filter")
    share_filters = [f for f in filters if f.find("action").get(f"{ANDROID_NS}name") in (
        "android.intent.action.SEND", "android.intent.action.SEND_MULTIPLE", "android.intent.action.VIEW")]
    assert len(share_filters) == 3
    for f in share_filters:
        mimes = {d.get(f"{ANDROID_NS}mimeType") for d in f.findall("data") if d.get(f"{ANDROID_NS}mimeType")}
        assert mimes == backend, f.find("action").get(f"{ANDROID_NS}name")
    view = next(f for f in share_filters if f.find("action").get(f"{ANDROID_NS}name").endswith("VIEW"))
    assert {d.get(f"{ANDROID_NS}scheme") for d in view.findall("data")} - {None} == {"content"}
    # no broad types that would put the app in the share sheet for everything
    all_mimes = {d.get(f"{ANDROID_NS}mimeType") for f in share_filters for d in f.findall("data")}
    assert not ({"*/*", "text/plain", "application/octet-stream", "image/*"} & all_mimes)


def test_generic_mime_lists_match():
    kotlin = set(re.findall(r'"([^"]*)"', re.search(r"val GENERIC_MIME = setOf\((.*?)\)", KOTLIN).group(1)))
    assert kotlin == validation.GENERIC_MIME


def test_every_android_rejection_code_has_a_user_message_in_the_app():
    kotlin_codes = set(re.findall(r'ShareRejection\(\s*"(\w+)"', KOTLIN))
    assert kotlin_codes >= {"unsupported_file_type", "content_mismatch", "file_too_large", "empty_file",
                            "file_unreadable", "unsafe_source", "no_space", "not_a_file", "too_many_files"}
    dart_codes = set(re.findall(r"'(\w+)'(?: \|\| '\w+')* =>", DART))
    # Codes the app shows the Kotlin message for directly (no network involved) need no Dart text.
    shown_verbatim = {"unsafe_source", "no_space", "not_a_file"}
    assert kotlin_codes - shown_verbatim <= dart_codes, kotlin_codes - shown_verbatim - dart_codes


def test_backend_error_codes_have_user_messages():
    backend_codes = set(re.findall(r'FileRejected\(\s*"(\w+)"', (ROOT / "ai_engine/classification/filecheck.py").read_text()))
    backend_codes |= {"file_too_large", "integrity_mismatch", "too_many_files"}
    dart_codes = set(re.findall(r"'(\w+)'(?: \|\| '\w+')* =>", DART))
    assert backend_codes <= dart_codes, backend_codes - dart_codes


def test_invalid_file_wording_and_validation_steps_match_between_server_and_app():
    from ai_engine.classification import STEPS
    from app.modules.uploads.schemas import INVALID_MESSAGE, INVALID_TITLE

    title = re.search(r"static const invalidTitle = '([^']+)';", DART).group(1)
    message = re.search(r"static const invalidMessage =\s*'([^']+)';", DART).group(1)
    assert title == INVALID_TITLE == "Invalid Timetable File"
    assert message == INVALID_MESSAGE == ("This file cannot be used to generate your timetable. "
                                          "Please share your official university timetable.")
    dart_steps = re.findall(r"\('(\w+)', '([^']+)'\),", DART.split("static const steps")[1].split("];")[0])
    assert dart_steps == [(k, n) for k, n in STEPS]
