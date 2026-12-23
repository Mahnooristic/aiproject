"""Document classification and validation (Phase 04): is this file really a university timetable?"""
from .pipeline import ValidationPipeline, classify_file
from .report import ENGINE_VERSION, STEPS, ValidationReport

__all__ = ["ENGINE_VERSION", "STEPS", "ValidationPipeline", "ValidationReport", "classify_file"]
