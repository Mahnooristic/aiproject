"""Phase 09: the Android side of lecture reminders.

* The Kotlin reminder core's JUnit tests run on a plain JVM (timing, two-slot labs, duplicates, replacement,
  per-user isolation, permission denial, reboot recovery, time zones, past classes).
* All of the app's Android Kotlin type-checks against the real Android API 34 and the real Flutter channel
  sources (tool/android_compile_check.sh). Compile check only: no APK is built.
* Dart, Kotlin, the manifest and the backend agree on channel names, methods, receivers and lead times.
Skipped where the JDK / Kotlin compiler / Android stubs are not available."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "mobile_app/android"
KT = ANDROID / "app/src/main/kotlin/pk/edu/smarttimetable"
GRADLE_LIB = Path(os.environ.get("GRADLE_LIB", "/opt/gradle-8.14.3/lib"))
ANDROID_JAR = Path(os.environ.get("ANDROID_JAR", "/opt/android-stubs/ap/android-34/android.jar"))
FLUTTER_SRC = Path(os.environ.get("FLUTTER_SRC_REPO", "/opt/flutter-src/flutter"))

needs_jvm = pytest.mark.skipif(not shutil.which("java") or not (GRADLE_LIB / "kotlin-stdlib-2.0.21.jar").exists(),
                               reason="JDK / Kotlin compiler jars not available")


@needs_jvm
def test_kotlin_reminder_core_junit_suite_passes():
    r = subprocess.run(["bash", str(ANDROID / "run_jvm_tests.sh")], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0 and re.search(r"OK \((\d+) tests\)", r.stdout), r.stdout[-3000:] + r.stderr[-2000:]
    assert int(re.search(r"OK \((\d+) tests\)", r.stdout).group(1)) >= 39  # 21 share + 18 reminder tests


@needs_jvm
@pytest.mark.skipif(not ANDROID_JAR.exists() or not (FLUTTER_SRC / "engine/src/flutter/shell/platform/android/io/flutter"
                                                       "/plugin/common/MethodChannel.java").exists(),
                    reason="android.jar stubs / Flutter channel sources not fetched")
def test_android_kotlin_type_checks_against_android_api_and_flutter_channels():
    env = {**os.environ, "ANDROID_JAR": str(ANDROID_JAR), "FLUTTER_SRC": str(FLUTTER_SRC)}
    r = subprocess.run(["bash", str(ANDROID / "tool/android_compile_check.sh")], capture_output=True, text=True,
                       timeout=600, env=env)
    assert r.returncode == 0 and "OK:" in r.stdout, r.stdout[-3000:] + r.stderr[-2000:]


def test_channel_methods_match_between_dart_and_kotlin():
    main = (KT / "MainActivity.kt").read_text()
    dart = (ROOT / "mobile_app/lib/core/reminders/reminder_channel.dart").read_text()
    assert "MethodChannel(messenger, \"pk.edu.smarttimetable/reminders\")" in main
    assert "MethodChannel('pk.edu.smarttimetable/reminders')" in dart
    handled = set(re.findall(r'^\s+"(\w+)" ->', main.split("fun remindersChannel", 1)[1].split("private fun openSettings")[0],
                             re.M))
    called = set(re.findall(r"_call<[^>]+>\('(\w+)'", dart))
    assert called and called <= handled, called - handled
    assert 'invokeMethod("opened"' in main and "call.method == 'opened'" in dart
    for key in ("user_id", "enabled", "reminders", "lead"):
        assert f"'{key}'" in dart and f'"{key}"' in main


def test_plan_keys_sent_by_the_server_are_the_ones_kotlin_reads():
    from app.modules.reminders.router import ReminderPlanItemOut

    core = (KT / "reminders/ReminderCore.kt").read_text()
    read = set(re.findall(r'm\["(\w+)"\]', core))
    assert read <= set(ReminderPlanItemOut.model_fields), read - set(ReminderPlanItemOut.model_fields)
    assert {"key", "class_day", "class_start", "class_end", "lead_minutes", "timezone", "subject", "room"} <= read


def test_receivers_and_permissions_are_declared():
    manifest = (ANDROID / "app/src/main/AndroidManifest.xml").read_text()
    android = (KT / "reminders/AndroidReminders.kt").read_text()
    for cls in ("ReminderReceiver", "ReminderRescheduleReceiver"):
        assert f"class {cls} : BroadcastReceiver()" in android and f'android:name=".reminders.{cls}"' in manifest
    assert '<receiver android:name=".reminders.ReminderReceiver" android:exported="false"' in manifest
    for p in ("POST_NOTIFICATIONS", "SCHEDULE_EXACT_ALARM", "RECEIVE_BOOT_COMPLETED"):
        assert f"android.permission.{p}" in manifest
    for action in ("BOOT_COMPLETED", "MY_PACKAGE_REPLACED", "TIME_SET", "TIMEZONE_CHANGED"):
        assert f"android.intent.action.{action}" in manifest
    assert "SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED" in manifest


def test_lead_times_and_message_wording_agree():
    from app.modules.reminders.service import DEFAULT_LEAD, LEAD_CHOICES

    dart = (ROOT / "mobile_app/packages/sta_core/lib/src/reminders/reminders.dart").read_text()
    choices = [int(x) for x in re.search(r"defaultChoices = \[([\d, ]+)\]", dart).group(1).split(",")]
    assert tuple(choices) == LEAD_CHOICES and DEFAULT_LEAD == 30
    core = (KT / "reminders/ReminderCore.kt").read_text()
    assert 'const val TITLE = "Upcoming Lecture"' in core
    assert '"Your ${item.subject}$kind starts in $minutes.\\nRoom: ${item.room ?: "not printed"} | Time: $time"' in core
