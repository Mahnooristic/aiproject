# Real-device test plan (Phase 10)

**Status: NOT PERFORMED.** No test of this project has run on an Android phone or emulator. The development environment has:
- no Android SDK, no Flutter engine and no APK (see [`BUILD_APK.md`](BUILD_APK.md));
- no device.

This table is for the first person who installs the APK. Until it is filled in, every item below is **"requires real-device verification"** in [`FINAL_AUDIT.md`](FINAL_AUDIT.md).

## What the automated tests already cover, and what only a phone can show
| Area | Covered without a phone (executed) | Only a phone can show |
|---|---|---|
| Share With / WhatsApp | Kotlin `ShareImporter` with WhatsApp's content provider and MIME types (JUnit); end-to-end: WhatsApp file → importer → upload → validation → extraction → timetable (`tests/e2e`) | the app appears in WhatsApp's share sheet; WhatsApp's real URI grants; Drive downloading on demand |
| Notifications | Kotlin reminder engine: timing, labs, duplicates, permission denied, exact text (JUnit + end-to-end harness) | the notification appears; sound and vibration; the Android 13 permission dialog; exact-alarm setting |
| Reboot recovery | engine `rescheduleAll` after Android forgot all alarms (JUnit + end-to-end) | `BOOT_COMPLETED` delivered on this phone; manufacturer battery restrictions |
| Login persistence | session store and restore logic (Dart tests); widget tests written (not run) | encrypted storage on this phone; app killed and restarted |
| Timetable display | layout logic (Dart tests); widget tests written (not run) | real rendering, fonts, small screens, dark mode |

## Setup
1. Build and install: [`BUILD_APK.md`](BUILD_APK.md) §3–§5. Write down the phone model, Android version and app build.
2. Backend: running, with an empty test database (`python backend/scripts/create_indexes.py`). For USB: `adb reverse tcp:8000 tcp:8000`.
3. On WhatsApp, send yourself these files:
   - the real `ai_engine/datasets/CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf`;
   - V-3 as `.xlsx` (`python -c "from tests.timetables import versions_docs as v; open('v3.xlsx','wb').write(v.v3_bytes())"`);
   - from `ai_engine/datasets/negative/`: `assignment_programming_fundamentals.pdf`, `sales_report.xlsx`, `contacts.csv` and `random_landscape_photo.jpg`;
   - a broken PDF (`head -c 20000 <V-4>.pdf > broken.pdf`).
4. For the detailed share cases (Drive, Gallery, multiple files, cancel, offline), also run [`ANDROID_SHARE_TEST_PLAN.md`](ANDROID_SHARE_TEST_PLAN.md).

## A. Install and login
| # | Step | Expected | Result |
|---|---|---|---|
| A1 | `adb install -r app-release.apk`; open from the launcher | icon (blue sheet + clock), splash, onboarding | |
| A2 | Register as student (BCS, FA25, section B), enter the e-mail code | dashboard "No timetable yet" | |
| A3 | Swipe the app away, reopen | still signed in (no login screen) | |
| A4 | Reboot the phone, open the app | still signed in | |
| A5 | Settings → Log out → reopen | login screen; this account's reminders are removed from the phone | |

## B. Notification permission
| # | Step | Expected | Result |
|---|---|---|---|
| B1 | Dashboard card "Allow notifications" → Allow (Android 13+) | system dialog, then the card disappears | |
| B2 | Settings → Lecture reminders → Send a test notification | "Test notification" appears in the status bar (channel "Lecture reminders") | |
| B3 | Android Settings → Apps → Smart Timetable AI → Notifications off; back in the app | Settings: "Notifications are not allowed, so no reminder can be shown." | |
| B4 | Turn notifications on again, return to the app | reminders scheduled again (count shown) | |
| B5 | Android 14: Settings shows "Allow exact timing" → allow "Alarms & reminders" | the hint disappears | |

## C. Share With and timetable (student)
| # | Step | Expected | Result |
|---|---|---|---|
| C1 | WhatsApp → the V-4 PDF → Share | "Smart Timetable AI" is in the share sheet | |
| C2 | Choose it | receive screen "from WhatsApp", Upload | |
| C3 | Upload | progress; steps: Validation ✓, AI processing ✓, Preview; "Timetable verified" | |
| C4 | Continue | class BCS-FA25-3B matched; review shows Monday 10:00–13:00 Database Systems-Lab as ONE card | |
| C5 | Confirm | dashboard: V-4, today's classes, next lecture with countdown | |
| C6 | Timetable tab: Monday–Friday tabs, open the lab | one continuous card 10:00–13:00; details show reminder 09:30 | |
| C7 | Share the `.xlsx` and `.csv` samples | received as Excel / CSV; then rejected as not timetables (C9) | |

## D. Reminders
| # | Step | Expected | Result |
|---|---|---|---|
| D1 | Settings → Lecture reminders | "14 lecture reminders scheduled", next one shown | |
| D2 | Wait for a reminder (or set the phone's time to 5 min before one, e.g. Monday 09:25 Asia/Karachi) | at 09:30: "Upcoming Lecture / Your Database Systems-Lab starts in 30 minutes. / Room: CS LAB-2 \| Time: 10:00 AM" | |
| D3 | Same lab | no second notification at 11:00 | |
| D4 | Tap the notification | the app opens the lab's details | |
| D5 | Turn the phone off before a reminder, on after the class started | no late notification for that class; next reminders still arrive | |
| D6 | Reboot (phone on), wait for the next reminder | it arrives (rescheduled after boot) | |
| D7 | Change the phone's time zone to another country | reminders still at the Karachi class time | |

## E. Invalid files and versions
| # | Step | Expected | Result |
|---|---|---|---|
| E1 | Share the assignment PDF, the general Excel, the CSV, the photo | each: "Invalid Timetable File …"; dashboard unchanged; still 14 reminders | |
| E2 | Share the broken PDF | refused: "This PDF looks incomplete or damaged…"; nothing changed | |
| E3 | New account (FA26 section A): share V-3, confirm; share V-4 | "New Timetable Version Detected" with the differences | |
| E4 | Cancel | still V-3 | |
| E5 | Share V-4 again → Replace Timetable | V-4 active, V-3 in Version history as archived; reminders updated | |

## F. Faculty
| # | Step | Expected | Result |
|---|---|---|---|
| F1 | Register as faculty "Muhammad Amjad", share V-4 | asked which "Muhammad Amjad" (ES or MATH) | |
| F2 | Choose MATH, confirm | Faculty dashboard: teaching schedule with sections; reminders scheduled | |

## Record
| Phone | Android | App build | Date | Tester | Passed / failed rows |
|---|---|---|---|---|---|
| | | | | | |
