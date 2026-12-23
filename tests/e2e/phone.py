"""Drives the real Kotlin share importer + reminder engine (DeviceHarness.kt) for the end-to-end tests."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

KHI = ZoneInfo("Asia/Karachi")


def karachi(s: str) -> int:
    """'2026-12-14 09:30' in Karachi -> epoch milliseconds."""
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=KHI).timestamp() * 1000)


def local(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).astimezone(KHI).strftime("%A %H:%M")


@dataclass
class Alarm:
    id: int
    at: int
    user: str
    key: str
    subject: str
    class_start: str

    @property
    def when(self) -> str:  # "Monday 09:30" in Karachi
        return local(self.at)


class Phone:
    def __init__(self, classpath: str, root: Path):
        self.cp, self.root = classpath, root
        self.state = str(root / "reminders")

    def _run(self, *args: str) -> list[list[str]]:
        r = subprocess.run(["java", "-Djava.awt.headless=true", "-cp", self.cp, "pk.edu.smarttimetable.e2e.DeviceHarnessKt",
                            *args], capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        return [line.split("\t") for line in r.stdout.splitlines() if line and not line.startswith("Picked up")]

    def share_from_whatsapp(self, *files: Path) -> tuple[list[dict], list[dict]]:
        """Android "Share with" from WhatsApp: the importer copies each file into the app's private storage."""
        out = self._run("share", str(self.root / "shared_incoming"), *map(str, files))
        acc = [dict(zip(("path", "name", "kind", "sha256", "source_app"), x[1:])) for x in out if x[0] == "ACCEPTED"]
        rej = [dict(zip(("code", "name", "message"), x[1:])) for x in out if x[0] == "REJECTED"]
        return acc, rej

    @staticmethod
    def _alarms(out) -> list[Alarm]:
        return [Alarm(int(x[1]), int(x[2]), x[3], x[4], x[5], x[6]) for x in out if x[0] == "ALARM"]

    def sync(self, user: str, plan: dict, now_ms: int, denied: bool = False) -> tuple[dict, list[Alarm]]:
        """The app gives `GET /reminders/plan` to the reminder engine (the MethodChannel `sync` call)."""
        f = self.root / "plan.txt"
        items = plan["reminders"] if plan["enabled"] else []
        f.write_text("".join(urlencode({k: "" if v is None else v for k, v in it.items()}) + "\n" for it in items))
        out = self._run("sync", self.state, user, str(f), str(now_ms), *(["denied"] if denied else []))
        s = next(x for x in out if x[0] == "SYNC")
        res = dict(zip(("total", "scheduled", "kept", "cancelled", "blocked", "merged", "invalid"), map(int, s[1:])))
        res["cancelled_ids"] = [int(x[1]) for x in out if x[0] == "CANCEL"]
        return res, self._alarms(out)

    def fire(self, alarm_id: int, now_ms: int, denied: bool = False) -> tuple[str, list[dict], list[Alarm]]:
        out = self._run("fire", self.state, str(alarm_id), str(now_ms), *(["denied"] if denied else []))
        notes = [dict(zip(("id", "channel", "title", "text", "session_id"), x[1:])) for x in out if x[0] == "NOTIFY"]
        for n in notes:
            n["text"] = n["text"].replace("\\n", "\n")
        return next(x[1] for x in out if x[0] == "OUTCOME"), notes, self._alarms(out)

    def reboot(self, now_ms: int) -> list[Alarm]:
        return self._alarms(self._run("reboot", self.state, str(now_ms)))

    def sign_out(self, user: str) -> list[Alarm]:
        return self._alarms(self._run("cancel", self.state, user))
