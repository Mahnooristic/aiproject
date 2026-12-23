"""Writes real sample files of every supported format, for device testing (adb / manual) and for running
mobile_app/packages/sta_core/test/upload_contract_test.dart against your own backend.

    python -m tests.uploads.write_samples /tmp/sta-samples
"""
import sys
from pathlib import Path

from tests.uploads import samples


def write(out: Path) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    files = {  # simple names for device tests (tool/share_intent_smoke.sh)
        "timetable.pdf": samples.pdf(), "timetable.xlsx": samples.xlsx(), "timetable.xls": samples.xls(),
        "timetable.csv": samples.csv(), "photo.jpg": samples.jpeg(), "screenshot.png": samples.png(),
    }
    for name, factory, _, _ in samples.ALL.values():  # names the contract test uses
        files[name] = factory()
    files[samples.DATASET_PDF.name] = samples.pdf()
    files["setup.exe.pdf"] = samples.windows_exe()  # a disguised file the server must refuse
    from ai_engine.datasets.build_datasets import ROOT as DATASETS  # Phase 04 classification datasets

    for rel in ("negative/fee_challan_fall2026.pdf", "ambiguous/office_meeting_schedule.xlsx"):
        files[Path(rel).name] = (DATASETS / rel).read_bytes()
    for name, data in files.items():
        (out / name).write_bytes(data)
    return sorted(files)


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "sta-samples")
    names = write(target)
    print(f"wrote {len(names)} files to {target}")
