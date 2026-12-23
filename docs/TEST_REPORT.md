# Test report (final, Phase 10)

**Date:** 2026-12-13.

**Environment:**
- Linux, Python 3.13.
- MongoDB 8.0.23: a single-node replica set plus a standalone server.
- Redis 7, Celery, Dart 3.14.3, JDK 17, Kotlin 2.0.21.
- Flutter 3.50.3 **sources** (no engine), Android API 34 **stubs** (no SDK).

**Raw outputs** are in [`test-results/`](test-results/):
- `pytest-junit.xml`: every Python test with its time;
- `kotlin-junit.txt`, `android-compile-check.txt`, `dart-sta_core.txt`, `flutter-analyze.txt`.

## 1. Summary
| Suite | How it runs | Executed | Passed | Failed | Skipped |
|---|---|---|---|---|---|
| Python (all layers, real MongoDB / Redis / Celery) | `pytest` | **475** | **475** | 0 | 0 |
| Kotlin share + reminder cores (JUnit 4, plain JVM) | `android/run_jvm_tests.sh` | 39 | 39 | 0 | 0 |
| Android Kotlin compile check (`-Werror`, Android API 34 + Flutter channel sources) | `android/tool/android_compile_check.sh` | 1 | 1 | 0 | 0 |
| Dart `sta_core` (API client, auth, uploads, timetables, app logic, reminders) | `dart run test/*_test.dart` | 66 | 66 | 0 | 0 |
| Flutter static analysis (`lib` + `test`, against the Flutter 3.50.3 framework) | `dart analyze` | — | 0 errors, 0 warnings | — | — |
| Flutter widget tests | `flutter test` | **0: not runnable here** (no Flutter engine); 39 written and type-checked | — | — | — |
| Android device tests | phone | **0: not performed** ([REAL_DEVICE_TEST_PLAN.md](REAL_DEVICE_TEST_PLAN.md)) | — | — | — |

**About the 34 analyzer notices:** these are informational deprecations of `package:flutter/material.dart`, one per file. It was deprecated in Flutter 3.47, and the app keeps it on purpose so it still builds with Flutter 3.35+.

**Live services in the suite:**
- the Dart client runs against live `uvicorn` servers, one with MongoDB up and one with it down (`tests/integration/test_frontend_backend_contract.py`, Phases 01–09);
- validation and extraction run on a real Celery worker process (`test_validation_on_a_real_celery_worker`, `test_extraction_on_a_real_celery_worker`).

## 2. Python tests by area
| Directory | Tests | What |
|---|---|---|
| `tests/ai_engine` | 143 | classification, extraction (real 80-page V-4 PDF, scans, photos, Excel, CSV), matching, version detection |
| `tests/auth` | 76 | registration, e-mail codes, login, JWT expiry, refresh rotation and reuse, password policy and hashing, rate limits, roles, profile isolation |
| `tests/backend` | 37 | app factory, configuration and secret rules, health, errors |
| `tests/database` | 21 | models, validators, indexes, transactions on the replica set, the index-creation script |
| `tests/uploads` | 100 | upload API, file validation, background validation and extraction |
| `tests/timetables` | 62 | matching, drafts, editing, confirmation, versions, lectures, reminders, dashboard, notifications, assistant |
| `tests/integration` | 20 | Dart client ↔ live server, cross-language rules, Flutter static analysis, Android Kotlin compile and JUnit, client ↔ server endpoint list |
| **`tests/e2e`** (Phase 10) | 16 | complete journeys and the security sweep (§3) |

## 3. Phase 10 end-to-end tests (`tests/e2e`)
These chain the **real** Kotlin share importer and reminder engine (through `DeviceHarness.kt`) with the **real** backend on MongoDB:

**WhatsApp file → ShareImporter → upload → validation → extraction → matching → preview → confirm → schedule → `GET /reminders/plan` → ReminderEngine → alarms → alarm fires → notification text → reboot.**

Only Android's own services are stood in for: AlarmManager, NotificationManager, the permission dialog and WhatsApp's content provider.

| Requirement | Test | Result |
|---|---|---|
| Student journey, steps 2–12 | `test_complete_student_journey`: BCS-FA25-3B, 14 classes, lab Monday 10:00–13:00 as one session, one alarm at Monday 09:30, the exact notification text, reboot reschedules all 14 | passed |
| Permission denied / granted | `test_permission_denied_then_granted` | passed |
| Faculty journey with an ambiguous name | `test_complete_faculty_journey_with_ambiguous_name`: "Muhammad Amjad", ES or MATH, the teacher chooses, the alias is remembered | passed |
| Faculty labs | `test_faculty_labs_get_one_reminder_each` (Rab Nawaz) | passed |
| Invalid documents: assignment PDF, general Excel, unrelated CSV, random image, corrupted PDF | `test_invalid_documents_are_rejected_and_the_active_timetable_is_kept` (×5): rejected, "Invalid Timetable File" notification, active timetable / lectures / reminders / dashboard byte-identical, phone alarms identical | passed |
| Version workflow | `test_version_workflow_v3_v4_cancel_then_replace`: V-3 active → V-4 compared → Cancel → V-3 still active → V-4 again → Replace → V-4 active, V-3 archived, lectures updated, A's old reminders cancelled (server and phone), B's records and alarms identical | passed |
| User isolation | `test_users_are_isolated`: A, B and a teacher have separate timetables; updating A leaves B and the teacher identical; updating the teacher leaves A and B identical; no-token and cross-user requests refused | passed |
| Labs vs separate classes | `test_labs_one_reminder_separate_classes_two`: the lab gets 09:30 only; Functional English 08:30 and Programming Fundamentals 10:00 get 08:00 and 09:30 | passed |
| Security sweep | `test_every_private_route_requires_a_valid_token` (every route from the OpenAPI schema; no token, forged, expired, empty); `test_no_route_serves_another_users_resources` (every route with an id); `test_no_response_exposes_secrets_and_secrets_are_hashed`; `test_disguised_and_oversized_files_are_refused` | passed |

## 4. Security requirements → tests
| Requirement | Tests |
|---|---|
| JWT expiration | `auth/test_sessions.py::test_access_token_expiration`, `::test_refresh_token_expiry`, `auth/test_security_unit.py` (expired, future, other secret, other issuer), e2e sweep (expired token on every route) |
| Refresh token rotation | `auth/test_sessions.py::test_refresh_rotation`, `::test_refresh_reuse_revokes_the_family`, `::test_logout_all_devices` |
| Password security | Argon2id (`test_security_unit.py::test_argon2id_hash_and_verify`); policy (`auth/test_registration.py`, `test_hardening.py`); reset codes hashed and single-use; e2e: hash in DB starts with `$argon2id$`, no password in any response |
| Unauthorized access | `auth/test_sessions.py::test_unauthorized_access`, `::test_role_claim_must_match_account`, e2e sweep (all routes) |
| File validation | `uploads/test_uploads_api.py`, `uploads/test_validation_api.py` (disguised, oversized, empty, corrupt, unsupported, 15 unrelated documents), Kotlin `ShareRulesTest`, e2e sweep |
| User ownership | `auth/test_profile_isolation.py`, `timetables/test_timetables_api.py::test_cross_user_isolation`, `test_versions_api.py` (isolation), `test_reminders_api.py`, `test_assistant_phase09.py`, e2e sweep (every route with an id) |
| Rate limiting | `auth/test_sessions.py::test_rate_limit_on_login`, `auth/test_hardening.py::test_rate_limit_shared_through_redis` (real Redis) |
| Sensitive data exposure | e2e `test_no_response_exposes_secrets_and_secrets_are_hashed` (hashes, codes, storage paths, connection strings, stack traces); SMTP failure does not leak (`test_hardening.py`); the URI is printed redacted (`database` tests) |

## 5. How to re-run
```bash
# services: MongoDB replica set on 27017, standalone on 27018 (optional), Redis
TEST_MONGODB_URI="mongodb://127.0.0.1:27017/?replicaSet=rs0" TEST_MONGODB_STANDALONE_URI="mongodb://127.0.0.1:27018" \
TEST_REDIS_URL=redis://127.0.0.1:6379/15 DART_BIN=dart python -m pytest -q --junitxml=docs/test-results/pytest-junit.xml
bash mobile_app/android/run_jvm_tests.sh
bash mobile_app/android/tool/android_compile_check.sh        # needs ANDROID_JAR (API 34) + Flutter sources
(cd mobile_app/packages/sta_core && for t in sta_core uploads extraction timetables app reminders; do dart run test/${t}_test.dart; done)
(cd mobile_app && flutter analyze && flutter test)            # on a machine with Flutter
```
Tests that need a tool not present (JDK, Kotlin jars, Android stubs, Flutter sources, Dart) **skip** and say why; none skipped in this run.
