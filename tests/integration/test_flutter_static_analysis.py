"""Phase 08: the Flutter app (lib + test) passes static analysis by the real Dart analyzer against the Flutter
3.50.3 framework sources (see mobile_app/tool/offline_analysis). Skipped when those sources are not present.

Analysis only: it proves the app type-checks against Flutter and its dependencies; it does not run widget tests
or build an APK (no Flutter engine is available here)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "mobile_app"
SRC = Path(os.environ.get("FLUTTER_SRC", "/opt/flutter-src"))
DART = os.environ.get("DART_BIN", "dart")
ALLOWED = re.compile(r"'package:flutter/material\.dart' is deprecated")  # kept for Flutter 3.35+ support


@pytest.mark.skipif(not (SRC / "index.txt").exists() or not (SRC / "sky_engine" / "lib" / "_embedder.yaml").exists(),
                    reason="Flutter framework sources not fetched (mobile_app/tool/offline_analysis/fetch_sources.sh)")
def test_flutter_app_has_no_analysis_errors_or_warnings():
    env = {**os.environ, "FLUTTER_SRC": str(SRC)}
    gen = subprocess.run([sys.executable, str(APP / "tool/offline_analysis/make_config.py"), str(APP)],
                         capture_output=True, text=True, env=env, timeout=120)
    assert gen.returncode == 0, gen.stderr
    assert "MISSING" not in gen.stdout or gen.stdout.strip().endswith("['win32']"), gen.stdout
    res = subprocess.run([DART, "analyze", "lib", "test"], cwd=APP, capture_output=True, text=True, timeout=900)
    lines = [ln.strip() for ln in res.stdout.splitlines() if re.match(r"^\s*(error|warning|info) - ", ln)]
    assert lines, res.stdout[-2000:]  # the analyzer really ran and reported its usual findings
    problems = [ln for ln in lines if not (ln.startswith("info") and ALLOWED.search(ln))]
    assert problems == [], "\n".join(problems)
    analysed = {ln.split(" - ")[1].split(":")[0] for ln in lines}
    for screen in ("lib/features/dashboard/dashboard_screen.dart", "lib/features/timetable/schedule_screens.dart",
                   "lib/features/timetable/replace_screen.dart", "lib/features/assistant/assistant_screen.dart",
                   "test/app_flow_test.dart"):
        assert screen in analysed, screen
