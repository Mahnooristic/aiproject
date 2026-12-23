"""Basic file validation for shared files (pipeline steps 1-2).

The implementation lives in the AI engine (`ai_engine/classification/filecheck.py`) because the same checks
open every document classification; it is re-exported here so the upload API keeps one import path.
"""
from ai_engine.classification.filecheck import (
    ACCEPTED_MIME,
    CANONICAL_EXT,
    CANONICAL_MIME,
    GENERIC_MIME,
    SUPPORTED_EXTENSIONS,
    FileCheck,
    FileRejected,
    check_file,
    extension_of,
    sanitize_filename,
    sniff_kind,
)

__all__ = ["ACCEPTED_MIME", "CANONICAL_EXT", "CANONICAL_MIME", "GENERIC_MIME", "SUPPORTED_EXTENSIONS", "FileCheck",
           "FileRejected", "check_file", "extension_of", "sanitize_filename", "sniff_kind"]
