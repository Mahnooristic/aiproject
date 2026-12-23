# Phase 10 — Integration, testing and final delivery

**Bottom line.** All phases are integrated into one project: one backend, one AI engine, one database and one Android app.

**Tested end to end here:**
- **Both journeys:** the student journey and the faculty journey, ambiguous name included.
- **Invalid documents:** five kinds, all rejected; the active timetable is kept.
- **Versions:** the V-3 → V-4 workflow (Cancel, then Replace).
- **Isolation:** between students and a teacher.
- **Labs:** one reminder per lab, two reminders for two separate classes.
- **Security:** a sweep over every API route.

These tests chain the **real** pieces: the Kotlin share importer and the Kotlin reminder engine run against the FastAPI backend and the real MongoDB.

**Results:**

| Suite | Passed |
|---|---|
| Python | 475 / 475 |
| Kotlin JUnit | 39 / 39 |
| Dart | 66 / 66 |
| Android Kotlin compile check | OK |
| Flutter static analysis | 0 errors, 0 warnings |

**Not done, and not claimed:**
- **No APK was built.** The Android SDK, Flutter engine, Gradle and Maven hosts are all blocked in this environment (HTTP 403).
- **No real-device testing was performed.** No phone or emulator is available, and Docker has no daemon. Installing the app, the share sheet inside WhatsApp, real notifications, real reboots and the app's rendering are therefore **unverified**.
- **Flutter widget tests:** 39 written and type-checked, **not run**.

What a phone tester should do is in [`REAL_DEVICE_TEST_PLAN.md`](REAL_DEVICE_TEST_PLAN.md); how to build the APK is in [`BUILD_APK.md`](BUILD_APK.md); the feature status is in [`FINAL_AUDIT.md`](FINAL_AUDIT.md).

## 1. Integration errors found and fixed
| # | Problem | Effect | Fix |
|---|---|---|---|
| 1 | The manifest used `@mipmap/ic_launcher`, but the project had no icon of its own | A build worked only after `tool/bootstrap_android.sh`, which copies Flutter's default icon, so the app would have shown the Flutter logo. Building without that step would fail at resource linking. | original vector launcher icon: adaptive on Android 8+, layer-list on 7.x; `res/values/colors.xml` |
| 2 | Reminder notifications used the launcher icon as the status-bar icon | Android draws a coloured icon there as a white square | `res/drawable/ic_stat_reminder.xml` (white silhouette), looked up by name with the app icon as fallback |
| 3 | No Gradle wrapper in `android/` until the bootstrap script ran | `./gradlew` (Kotlin unit tests, CI) needed an extra step | `gradlew`, `gradlew.bat`, `gradle-wrapper.jar` generated offline from Gradle 8.14.3; the project keeps Gradle 8.10.2 |
| 4 | Release builds always used the debug key | not distributable | `key.properties` signing (debug key only when absent); keystores ignored by git |
| 5 | Indexes were created only at API start-up | no way to prepare or check a database before deploying | `backend/scripts/create_indexes.py` (idempotent, tested on the real MongoDB) |
| 6 | Outdated comment: desugaring "needed later by flutter_local_notifications" | misleading | now says what needs it: `java.time` for reminders on Android 7 |

None of these was a crash or a data error, and the integration checks below found no broken connection between the parts.

**Also checked, no problem found:**
- Every endpoint the app calls exists on the server with the same method, and every user-facing endpoint is used by the app (new test `test_client_server_endpoints.py`).
- Every private route rejects missing, forged and expired tokens, and every route with an id rejects other users (security sweep).

## 2. What was added
| File | Purpose |
|---|---|
| `tests/e2e/test_full_journeys.py` (12 tests) | the student, faculty, invalid-document, version, isolation and lab journeys |
| `tests/e2e/test_security_sweep.py` (4) | authentication on every route, ownership on every route with an id, sensitive-data scan, file refusal |
| `tests/e2e/phone.py`, `mobile_app/android/app/src/test/.../e2e/DeviceHarness.kt`, `android/tool/build_device_harness.sh` | drive the real Kotlin share importer and reminder engine from the end-to-end tests; only AlarmManager, NotificationManager and WhatsApp's content provider are stood in for |
| `tests/integration/test_client_server_endpoints.py` (2) | app ↔ server endpoint list |
| `tests/database/test_create_indexes_script.py` (1) | the index script |
| `backend/scripts/create_indexes.py`, `backend/scripts/export_api_docs.py` | index creation; `docs/API.md` and `docs/openapi.json` from the app |
| `.github/workflows/ci.yml` | backend tests and APK build on GitHub (never run) |
| `docs/BUILD_APK.md`, `docs/REAL_DEVICE_TEST_PLAN.md`, `docs/TEST_REPORT.md`, `docs/FINAL_AUDIT.md`, `docs/API.md`, `docs/test-results/` | final deliverable documents and raw test outputs |
| Android resources (icons, colors), `gradlew*`, `build.gradle.kts` signing | §1 |

## 3. The required workflows and where each step is verified
**Student** (`test_complete_student_journey`):

| Step | Verified by | Status |
|---|---|---|
| 1 Install application | — | **not performed (no APK, no device)** |
| 2 Register as student | API, real MongoDB | ✔ |
| 3 Grant notification permission | engine allowed / denied (`test_permission_denied_then_granted`) | ✔ logic; dialog needs a device |
| 4 Share from WhatsApp | real `ShareImporter`, WhatsApp content provider and MIME types | ✔ logic; WhatsApp's share sheet needs a device |
| 5 Receive through the Share Intent | private copy with sha256, `source_app=com.whatsapp`, uploaded with `source=share` | ✔ |
| 6 Validate | "Timetable verified", Fall 2026 V-4, Vehari | ✔ |
| 7 Extract | 80 sections, labs consolidated | ✔ |
| 8 Match | BCS-FA25-3B | ✔ |
| 9 Preview personal timetable | 14 classes, lab as one session; nothing personal before confirming | ✔ |
| 10 Confirm | active | ✔ |
| 11 Daily / weekly schedule | `/timetables/active` Monday–Friday, `/dashboard` Monday's classes | ✔ API; rendering needs a device |
| 12 Reminders | 14 alarms, lab once at 09:30, notification text, reboot | ✔ engine; delivery needs a device |

**Faculty** (`test_complete_faculty_journey_with_ambiguous_name`, `test_faculty_labs_get_one_reminder_each`):
- **Steps 1–10:** registration, sharing, faculty extraction, matching, **ambiguity resolved by the teacher's choice** (ES or MATH), preview with sections, confirmation, teaching schedule, reminders (labs once each).
- **Permission and install:** as above.

**Invalid documents, versions, isolation and labs:** see [`TEST_REPORT.md`](TEST_REPORT.md) §3.

## 4. Real-device testing
**Not performed.** None of these was tested on an actual phone:
- app installation;
- the "Share with" option;
- WhatsApp sharing;
- PDF / Excel / CSV reception;
- login persistence;
- notifications;
- reboot recovery;
- timetable display.

The plan for it is [`REAL_DEVICE_TEST_PLAN.md`](REAL_DEVICE_TEST_PLAN.md), with one row per check.

## 5. Known limitations (whole project)
1. **No APK, no device verification, Flutter widget tests not run.** See above. The first `flutter build apk` and `flutter test` are the first real compilation and run of the app. Layout or plugin problems that static analysis cannot see may still appear.
2. **Docker Compose not run** (no Docker daemon here). The services it starts were all run natively.
3. **External services** need your credentials:
   - MongoDB Atlas (tested on a local replica set only);
   - SMTP for e-mail codes (development prints them);
   - a release keystore;
   - a production HTTPS domain.
4. **OCR** of scans and photos is less accurate (about 95 % per field on clean scans, about 75 % on poor photos). The heavy models (PaddleOCR, Table Transformer, Qwen-VL) are optional adapters and untested.
5. **The assistant is rule-based**, not a language model. It answers only from the user's own timetable and says when it cannot.
6. **Reminders:**
   - Android 14 needs the user to allow "Alarms & reminders" for exact timing; otherwise reminders may arrive some minutes late.
   - A reminder missed while the phone was off is skipped.
   - Reminders repeat weekly while the timetable is active (the timetable has no end date).
   - The university time zone is one server setting (Asia/Karachi).
   - Sign-out removes this user's reminders; a session that merely expires keeps them.
7. **No server push (FCM).** Reminders are local alarms, which need no server, so the `device_tokens` collection is unused.
8. **Two-hour classes ("2Hrs")** keep the printed slot time, with a warning. **Identical adjacent non-lab cells** stay as two classes; only labs are merged.
9. **`package:flutter/material.dart`** is deprecated since Flutter 3.47 and kept for Flutter 3.35+ support (34 info notices).
10. **Faculty aliases** can be listed and removed through the API only (no screen).
11. **Static analysis versions:** the app was analysed against Flutter 3.50.3 with riverpod 2.6.1, go_router 14.8.1 and dio 5.11.1, not against versions resolved by `flutter pub get`.

## 6. Final verification
These checks ran on a **clean unzip of the delivered package**:

| Check | Result |
|---|---|
| Full Python suite | **475 passed**, 0 failed, 0 errors, 0 skipped (`docs/test-results/pytest-junit.xml` is that run) |
| pyflakes | clean |
| Kotlin JUnit | 39/39 |
| Android Kotlin compile check | OK |
| Dart sta_core | `dart analyze` clean, 66/66 |

**Also confirmed:**
- **Flutter static analysis:** 0 errors, 0 warnings, inside the suite (`test_flutter_static_analysis.py`).
- **v1.0.1 project:** unchanged (`diff -rq`).
- **API docs:** `docs/API.md` and `docs/openapi.json` regenerated: 45 operations.

The test IDs of `test_rejections` were made readable during this phase; the raw-byte IDs had made the JUnit file 5 MB.
