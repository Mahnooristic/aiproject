# Phase 07 — Timetable version management

**Bottom line.**
- **Version metadata:** every shared timetable is now recorded in the uploading user's own version registry.
- **Detection:** a new document is compared with **that user's** active timetable and classified as one of:
  duplicate, same content under another name, new version, older version, different semester, unknown version or invalid file.
- **The filename never decides.** A file named "V-9" with the V-4 content is recognised as the same content.
- **Replacement workflow:** the app shows "New Timetable Version Detected", the current and the new version, and the differences in the user's classes, with **Replace Timetable / Keep Current / Cancel**.
- **Atomic activation:** Replace is **one MongoDB transaction** scoped to that user:
  1. archive the old timetable;
  2. activate the new one;
  3. replace the lecture records;
  4. update the dashboard;
  5. cancel the old reminders;
  6. schedule the new ones;
  7. record the decision in the history.
- **Tested:** a failure injected after **each** of the 7 steps leaves the old timetable, lectures, dashboard and reminders exactly as they were.

**Not verified, and not claimed:**
- **The Flutter screens are not compiled.** The 3 new widget tests (20 in total) have not been run, and **no APK exists**.
- **Reminders are records only:** they are created, cancelled and scheduled with their next fire time, but **delivery to the phone (push or local notifications) is not implemented yet.**
- **Only the V-4 PDF exists.** The "V-3", "Spring 2027" and unlabelled documents used in the tests are **constructed from V-4** (`tests/timetables/versions_docs.py`) with known differences, and exported as Excel files that print the semester and version in their title.

## Status by part
| Part | Status |
|---|---|
| Version metadata: filename, university, semester, version label, document date, upload timestamp, file hash, content fingerprint, validation status, user id, extraction reference | **Implemented and tested** (`timetable_versions`, one record per user and upload) |
| Detect duplicate, same content under another name, new, older, different semester, unknown, invalid; not by filename | **Implemented and tested** (unit and API) |
| Replacement workflow with the required texts, both versions, differences, and the 3 buttons | **Implemented and tested** (API); Flutter **written, not compiled** |
| Activation steps 1–7 only after confirmation | **Implemented and tested** |
| Absolute isolation (students, faculty, reminders) with the same PDF | **Tested** |
| Different semester: asked, never silently overwritten | **Tested** |
| Atomic replacement; a failure keeps the old timetable and reminders valid | **Tested at every step**; refused without transaction support |

## 1. Detection rules (`ai_engine/versioning.py`)
- **Content fingerprint:** a SHA-256 of the canonical sections and classes (section, day, times, subject, room, teacher, type). It does not depend on file bytes, filename, PDF producer, order or extraction confidence.
- **Personal fingerprint:** the same idea over one user's own classes.

**Detection order (the first rule that applies wins):**

| # | Kind | When | Replace allowed? |
|---|---|---|---|
| 1 | invalid | the upload is not a valid, extracted timetable | no |
| 2 | first | the user has no active timetable | yes |
| 3 | duplicate | identical file hash (shared again, any name) | no: Keep Current / Cancel only |
| 4 | same_content | different file, same content fingerprint and label (for example a re-saved PDF); also when the label is the same and **this user's** classes are identical | no |
| 5 | different_semester | both semesters known and different | only with `switch_semester` |
| 6 | unknown_version | a semester is missing | only with `accept_unknown` |
| 7 | new_version | higher version number, or, without numbers, a later printed date | yes |
| 7 | older_version | lower version number, or an earlier printed date | only with `accept_older` |
| 7 | unknown_version | same label but different content, or nothing comparable | only with `accept_unknown` |

- **Not from the filename:** a version found by the Phase 04 validator *from the filename* is ignored. The filename is only shown.
- **Differences** are reported only when both sides are structured personal timetables, which is always the case at the draft stage. Classes are paired by day, time and subject, then by day and time, then by subject (moved). The result lists added, removed, changed (field by field, old → new), moved and unchanged classes.
- **Example (exact, tested):** with the constructed V-3, V-4 reports 1 added class, 1 room change (CS-99 → the printed room), 1 class moved to another slot, and 9 classes unchanged.

## 2. Replacement and activation
- **The required texts** come from the server, e.g. for V-3 → V-4:

  > **New Timetable Version Detected**
  > Your current timetable is Fall 2026 V-3.
  > The new document appears to be Fall 2026 V-4.
  > If you continue, your personal timetable will be updated.
- **Buttons:**
  - **Replace Timetable** → `POST /timetables/{id}/confirm`, with a flag when the check requires one; the app asks a yes/no question first.
  - **Keep Current** → `POST /timetables/{id}/keep`; the draft becomes `declined` and the registry records `kept_current`.
  - **Cancel** → `POST /timetables/{id}/cancel`.
- **Re-check at confirm time:** the version check is computed again at confirm, against the active timetable as it is *then*.
- **The 7 steps** (`timetables/activation.py`) run in one transaction. Every filter includes the user's id:
  1. old active → `archived` (with reason replaced / semester_switch / older_restored / unknown_replaced, and `replaced_by`);
  2. draft → `active` (`replaces`);
  3. the user's `lectures` replaced with the new classes;
  4. the user's `dashboards` document updated (version, counts, revision + 1);
  5. the user's scheduled `reminders` → `cancelled` (reason `timetable_replaced`);
  6. new reminders: **one per class, 30 minutes before it starts**, with the next fire time in the configured time zone (Asia/Karachi). A two-slot lab is one class, so it gets one reminder.
  7. registry: the new upload `activated`, the old one `archived`.
- **Version history:** archived timetables keep their sessions unchanged, and `GET /timetables/history` lists them.
- **Without transactions** (standalone MongoDB), activation is refused with 503 and nothing changes. A partial activation is never possible.
- **Concurrency:** three simultaneous Replace requests give one 200 and two 409, with exactly one set of lectures and reminders. The unique "one active per user" index stays as a second safety net.

## 3. Files
| Created | |
|---|---|
| Engine | `ai_engine/versioning.py` |
| Backend | `backend/app/modules/timetables/versions.py` (registry, checks), `activation.py` (transaction, reminders, lectures, dashboard) |
| Dart | `mobile_app/packages/sta_core/lib/src/timetables/versions.dart` |
| Tests | `tests/ai_engine/test_versioning.py` (11), `tests/timetables/test_versions_api.py` (19), `tests/timetables/versions_docs.py` (constructed versions) |

| Modified | Change |
|---|---|
| `uploads/extraction.py`, `uploads/schemas.py` | Extraction summary carries `content_fingerprint` and `document_date` |
| `uploads/processing.py` | After each job the upload is recorded in the user's registry; this bookkeeping never changes the job's outcome |
| `timetables/models.py`, `schemas.py`, `service.py`, `router.py`, `backend/app/main.py` | Statuses `archived` / `declined`; version fields; comparison, Replace with flags, Keep Current, history, registry, `/dashboard`, `/reminders` |
| `database/indexes.py` | `reminders`, `dashboards` added; validators and indexes for `timetable_versions`, `lectures`, `reminders` (one scheduled reminder per class), `dashboards`; all four deleted with the account |
| Phase 06 test | A replaced timetable is now `archived` (was `superseded`); its scenario now uses a real V-3 → V-4 change |
| Phase 04 safety test | Its placeholder records are now valid documents; the registry records of the uploads under test are excluded from "nothing else changed", because recording invalid files is now required |
| sta_core `api_session.dart`, `timetables.dart`, `route_policy.dart`; Flutter `timetable_screens.dart`, `home_screen.dart`, `app_router.dart`, `test/widget_test.dart` | Version check, Replace flags, Keep Current, history, dashboard; decision card, history screen, dashboard on Home |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/openapi.json` (37 paths), live Dart contract test | Docs, API, live checks |

## 4–6. Tests executed / passed / failed
| Suite | Executed | Passed | Failed |
|---|---|---|---|
| Full Python suite (real MongoDB 8.0.23 replica set and standalone, Redis, Celery worker, live Dart contract runs) | 419 | **419** | 0 |
| of which new: `test_versioning.py` | 11 | 11 | 0 |
| of which new: `test_versions_api.py` | 19 | 19 | 0 |
| Dart sta_core unit: `sta_core_test` 24, `uploads_test` 17, `extraction_test` 5, `timetables_test` 5 | 51 | 51 | 0 |
| Kotlin JVM tests | 21 | 21 | 0 |
| Flutter widget tests (20) | not run (no Flutter SDK) | — | — |
| Static: pyflakes, compileall, `dart analyze` (no issues), `dart format` | — | clean | — |

The scenarios you asked for:

| Scenario | Test |
|---|---|
| Replacement | V-3 → V-4 with exact texts, differences, archive, lectures, reminders, dashboard, registry and history |
| Cancellation | Keep Current and Cancel leave lectures, reminders and dashboard byte-identical |
| Duplicates | Same bytes under another name (also the Phase 03 duplicate flag); a re-saved PDF with the same content; a misleading filename ("V-9" with V-4 content) |
| Older version | Refused without `accept_older`; with it, archived as `older_restored` |
| Different semester | Asked, refused without `switch_semester`; with it, Fall is archived with all its classes and still listed in the history |
| Unknown | An unlabelled document needs `accept_unknown` |
| Invalid | Reported as invalid, cannot be drafted, recorded in the registry |
| Isolation | Students A and B and a teacher, all on V-3 and all sharing the same V-4 PDF. A replaces; B's and the teacher's timetables, lectures, reminders and dashboard are byte-identical afterwards, and their own checks still say "new version" against their own V-3. Another user gets 404 for comparison, keep and confirm |
| Atomicity | A fault after each of the 7 steps: every collection of that user is unchanged and the draft is still a draft; afterwards the retry succeeds. No transactions → 503, nothing changed. Concurrent Replace → activated once |

The v1.0.1 project is unchanged (verified with `diff -rq`).

## 7. Known limitations
1. **Reminder delivery** (FCM or local notifications) is not implemented; reminders are scheduled records with `next_fire_at`. Times use the server's configured zone (`DEFAULT_TIMEZONE`, Asia/Karachi), not a per-user zone.
2. **No real V-3 document:** versions other than V-4 are constructed from it (see the top of this report). Real future editions may print version information differently. When nothing comparable is printed, the result is "unknown version" and the user decides.
3. **"Older" and "newer"** need a version number or a printed date. A label like "Revised" without a number is not ordered.
4. **The dashboard** is a stored per-user state plus today's classes and the next reminder; the app shows it on the Home card only, not on a full screen.
5. **No device or APK testing:** the Flutter screens are not compiled.

Phase 08 has not been started.
