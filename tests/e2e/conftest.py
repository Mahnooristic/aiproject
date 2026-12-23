"""Phase 10 end-to-end fixtures: the full API on a fresh database of the REAL MongoDB (as Phases 02-09), plus
`phone`: the REAL Kotlin share importer and reminder engine (mobile_app/android, compiled once per session)
driven through tests/e2e/phone.py."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ..auth import conftest as _auth
from .phone import Phone

api = _auth.api
db = _auth.db

ROOT = Path(__file__).resolve().parents[2]
GRADLE_LIB = Path(os.environ.get("GRADLE_LIB", "/opt/gradle-8.14.3/lib"))


@pytest.fixture(scope="session")
def harness(tmp_path_factory):
    if not shutil.which("java") or not (GRADLE_LIB / "kotlin-stdlib-2.0.21.jar").exists():
        pytest.skip("JDK / Kotlin compiler jars not available")
    out = tmp_path_factory.mktemp("device_harness")
    r = subprocess.run(["bash", str(ROOT / "mobile_app/android/tool/build_device_harness.sh"), str(out)],
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    return f"{out}:{r.stdout.strip().splitlines()[-1]}"


@pytest.fixture
def phone(harness, tmp_path):
    """A fresh phone (its private share folder, reminder records and alarms)."""
    return Phone(harness, tmp_path)
