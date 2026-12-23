# Phase 03 — Android "Share with" and secure upload

**Bottom line.** The backend upload API, the Android share core logic and the app's upload client are implemented and tested against real services: MongoDB 8.0.23 (replica set and standalone), GridFS, Redis, real `uvicorn` servers, the Dart SDK, and the Kotlin 2.0.21 compiler with JUnit 4.13.2.

**Device status: not tested on a device.** The Android activity glue and the Flutter screens are written but **have not been compiled, and they have not run on an emulator or a phone**. This environment has no Flutter SDK, no Android SDK and no device, and the Maven and Google repositories are blocked. Sharing from WhatsApp, Files, Drive and Gallery, logged in and logged out, is therefore **not verified**. The manual test matrix in [`ANDROID_SHARE_TEST_PLAN.md`](ANDROID_SHARE_TEST_PLAN.md) must be run on a real phone before this feature can be called complete. No APK was built.

## Status by part
| Part | Status |
|---|---|
| `POST /uploads`, `GET /uploads`, `GET /uploads/{id}`, `POST /uploads/{id}/cancel`; `uploads` collection; GridFS storage | **Implemented and tested** (real MongoDB, real HTTP) |
| File validation: type from content, integrity, zip-bomb guard, name sanitising | **Implemented and tested** |
| Kotlin share core (`ShareRules`, `UriSafety`, `ShareImporter`, `PendingShareStore`): MIME and extension rules, URI safety, secure size-capped copy with SHA-256, duplicate pending copies, multi-file policy, persistence, cleanup | **Implemented and tested** (compiled with kotlinc 2.0.21, 21 JUnit tests on a JVM) |
| Kotlin Android glue (`MainActivity`, `AndroidShareIntents`, `AndroidContentSource`) and manifest intent filters | **Implemented, not compiled** (needs `android.jar`). Parsed and type-checked against the core: every remaining error is an unresolved Android or Flutter symbol. Manifest is well-formed and checked against the backend's MIME list |
| Dart upload client (`ApiSession.uploadSharedFile`, progress, cancel, refresh-and-resend), share inbox state, pending-share routing | **Implemented and tested** (16 unit tests + 17 live scenarios against a real backend) |
| Flutter screens: receive, upload with progress, failure states, processing navigation; Home card; login resume | **Implemented, not compiled** (no Flutter SDK). Parse check passes; partial analysis shows only unresolved-Flutter cascades. 3 new widget tests written, not run |
| Behaviour with WhatsApp, Files, Drive, Gallery on Android, logged in and out | **Not tested.** Externally dependent (device); see the test plan |

## 1. Files created
| Area | Files |
|---|---|
| Backend | `backend/app/modules/uploads/{__init__,models,schemas,validation,storage,service,router}.py`, `backend/app/core/bodylimit.py` |
| Android (Kotlin) | `android/app/src/main/kotlin/pk/edu/smarttimetable/share/{ShareRules,ShareImporter,AndroidShareIntents}.kt`, `res/values/strings.xml`, `android/app/src/test/kotlin/.../share/ShareCoreTest.kt`, `android/run_jvm_tests.sh` |
| sta_core (Dart) | `lib/src/uploads/uploads.dart`, `test/uploads_test.dart`, `test/upload_contract_test.dart` |
| Flutter | `lib/core/share/share_channel.dart`, `lib/features/share/{share_controller,share_screens}.dart`, `tool/share_intent_smoke.sh` |
| Tests (Python) | `tests/uploads/{__init__,conftest,samples,write_samples,test_validation_unit,test_uploads_api}.py`, `tests/integration/test_cross_language_rules.py` |
| Docs | `docs/PHASE_03_REPORT.md`, `docs/ANDROID_SHARE_TEST_PLAN.md` |

## 2. Files modified
| File | Change |
|---|---|
| `backend/app/main.py` | Uploads router; `BodyLimitMiddleware` (1 MiB for JSON routes, `MAX_UPLOAD_MB` + 256 KiB envelope for `/uploads`) |
| `backend/app/core/config.py` | `max_upload_mb` bounded 1–100 |
| `backend/app/modules/auth/service.py` | Account deletion also purges the user's GridFS content (inside the same transaction) |
| `database/indexes.py` | `uploads` indexes + `$jsonSchema` validator; owner index on `upload_files.files`; `uploads` added to personal collections |
| `backend/requirements-dev.txt` | `openpyxl`, `xlwt`, `Pillow` (generate real test files) |
| `android/app/src/main/AndroidManifest.xml` | `SEND`, `SEND_MULTIPLE` and `VIEW` (`content://` only) intent filters with the 17 accepted MIME types |
| `android/app/src/main/kotlin/.../MainActivity.kt` | Share entry point, method and event channels, background copy, re-import guards |
| `android/app/build.gradle.kts` | `testImplementation("junit:junit:4.13.2")` |
| `sta_core`: `http/transport.dart`, `api_session.dart`, `api_exception.dart`, `auth/route_policy.dart`, `sta_core.dart`, `test/support/io_transport.dart` | Multipart upload contract (progress, cancel); shared token handling for JSON and uploads; 413/415/cancelled kinds; pending-share routing; real streaming `dart:io` upload |
| Flutter: `app.dart`, `core/router/app_router.dart`, `core/network/dio_transport.dart`, `features/auth/auth_controller.dart`, `features/home/home_screen.dart`, `pubspec.yaml`, `test/widget_test.dart` | Routes and share navigation; Dio multipart upload; logout discards pending files; Home share card and recent uploads; Flutter ≥ 3.35 (`RadioGroup`); widget tests |
| `tests/integration/test_frontend_backend_contract.py` | Live upload contract plus MongoDB/GridFS verification |
| `docs/ARCHITECTURE.md`, `README.md`, `.env.example`, `docs/openapi.json` (18 paths) | Share flow diagram and rules; usage; size-limit coupling note |

Phase 01 and Phase 02 behaviour is unchanged; all their tests still pass. The v1.0.1 project is untouched.

## 3. Features implemented
**Android (Kotlin).**
- **Intents:** `ACTION_SEND`, `ACTION_SEND_MULTIPLE` and `ACTION_VIEW` filters with the exact accepted MIME list: PDF, XLS (5 aliases), XLSX, CSV (5 aliases), JPEG (3), PNG. No `*/*`, `text/plain` or `octet-stream`, so the app does not appear for unrelated shares.
- **content:// handling:**
  - URIs are collected from `EXTRA_STREAM`, `ClipData` (which carries the grant) and `data`.
  - `file://` and this app's own providers are refused **before opening**, so a malicious sender cannot make the app upload its own private files.
  - Display name and size come from `OpenableColumns`.
  - The provider's MIME type is preferred over wildcard intent types.
- **URI permissions:** the temporary grant lasts only as long as the activity, so the bytes are copied immediately on a background executor.
- **Secure copy:**
  - Destination is `files/shared_incoming/<random-32-hex>.<ext>` with owner-only permissions.
  - The copy goes to a `.part` file, is `fsync`ed, then renamed.
  - SHA-256 is computed while copying.
  - The type is sniffed from the first 8 KiB.
  - Names are sanitised for display only; storage uses generated ids.
- **Large files:**
  - A declared size over 25 MB is refused without opening the stream.
  - A provider that reports no size, or a wrong one, is stopped while copying at 25 MB, and the partial copy is removed.
  - Free space is checked first (16 MB margin).
- **Duplicates:** sharing the same bytes again while a copy is still pending reuses that copy. The server detects duplicates per user after upload.
- **Multiple files:** up to 5 are received and the user chooses one timetable, with a message about any extra files. One upload runs at a time.
- **Pending files:**
  - They persist across logout and process death.
  - Expiry is 72 h, with at most 10 files.
  - Orphan and stale `.part` files are cleaned up.
  - Explicit logout or account deletion discards them, so they never reach the next account on the phone.
- **Robustness:** re-launch from Recents and configuration changes never import the same share twice.

**Workflow.** Share → app opens → Kotlin copy → the inbox gets the file (event, or `getPending` after a cold start) → routing decides:
- **Signed out:** Login, with onboarding skipped; registration stays reachable.
- **Unverified:** Verify email.
- **Signed in and verified:** the receive screen, so the upload resumes right after login.

Upload then streams the file with progress, cancel and retry. On 201 the app goes to the processing screen, which polls `GET /uploads/{id}`. On 200 it shows "Already uploaded", and the private copy is deleted. **The app never monitors WhatsApp or other apps**: no background service and no storage permission.

**Backend.**
- **Order of checks:** `POST /uploads` checks the JWT, email verification and rate limit (30/h per user) **before reading the body**.
- **Body handling:** exactly one file part; the size cap applies with or without `Content-Length`.
- **Validation:** see §9.
- **Integrity:** the server compares its SHA-256 with `client_sha256`.
- **Duplicates:** per-user detection through a sparse unique `dedupe_key`, so concurrent identical uploads store one copy.
- **Storage:** content in GridFS with `metadata.user_id`; metadata in `uploads` with status `received`.
- **Ownership:** everything is owner-scoped, and other users' uploads answer 404.
- **Cancel:** removes the content and keeps the metadata; re-sharing creates a new upload.

`preview` and `confirm` belong to the extraction phase. In Phase 03 every upload stays `received`, and the processing screen says so.

**Flutter.** Screens:
- **Receive:** one file, or a choice among several; refusal reasons; "Receiving file…" during copying.
- **Upload:** progress in % and MB, cancel, and failure states.
- **Failure states:**
  - Unusable files (type, damage, size) offer Discard, not Retry.
  - Network, timeout, server, rate-limit, cancel and checksum failures offer "Try again".
  - Session end shows "log in again, your file is kept".
- **Processing:** status timeline and cancel.
- **Home:** pending-files card, how to share, recent uploads.

## 4–6. Tests executed / passed / failed
| Suite | Executed | Passed | Failed | Skipped |
|---|---|---|---|---|
| Python, all real services (replica set, standalone URI, Redis, Dart) | 213 | **213** | 0 | 0 |
| … of which Phase 03 | 74 | **74** | 0 | 0 |
| Python uploads + auth + database on the **standalone** MongoDB as primary DB | 163 | **158** | 0 | 5 (replica-set-only and Redis tests, each with its reason) |
| Python, no external services | 213 | 95 | 0 | 118 (need MongoDB / Redis / Dart) |
| Kotlin share core, JUnit on a JVM (`run_jvm_tests.sh`, `-Werror` compile) | 21 | **21** | 0 | — |
| Dart `sta_core` unit: existing + uploads | 24 + 16 | **40** | 0 | — |
| Dart live contracts: health up/down, auth, **uploads** | 7 + 7 + 17 + 17 | **48** | 0 | — |
| Static: pyflakes, compileall, `dart analyze --fatal-infos`, `dart format --set-exit-if-changed` (sta_core), manifest/strings XML, compose, shell `bash -n` | — | clean | 0 | — |
| Flutter widget tests (7, 3 new) · `flutter analyze` · Android build · APK | **not run** (no Flutter or Android SDK) | — | — | — |
| Device tests (WhatsApp, Files, Drive, Gallery × logged in / out) | **not run** (no device) | — | — | — |

Phase 03 Python tests by file: validation unit 42 · upload API on real MongoDB 25 · cross-language rules 6 · live upload contract 1 (17 Dart scenarios + MongoDB/GridFS assertions).

**What the tests cover:**
- **Formats:** all 7 extensions, using real files: the 80-page CUI timetable PDF (598,478 bytes, byte-exact GridFS round trip and chunk count), openpyxl XLSX, xlwt XLS, CSV in 4 encodings, Pillow JPEG and PNG.
- **Disguised and damaged files:** an executable named `.pdf`, a Word file named `.xlsx`, a binary named `.csv`, truncated PDF/PNG/JPEG/XLSX, a damaged OLE2 header, a 60 MiB zip bomb, and empty files.
- **Size limit:** exactly 25 MiB accepted; 25 MiB + 1 refused with `Content-Length`; a 45 MiB **chunked** upload stopped while streaming (the test proves the server stopped reading early); the same over real TCP from Dart; the phone refuses before any network traffic.
- **Duplicates:** same user returns 200 with the existing upload; another user gets a separate copy; 6 concurrent identical uploads leave 1 document, 1 GridFS file and no orphan chunks.
- **Ownership:** 404 for another user's upload and cancel, an empty list, and a client-supplied `user_id` ignored; also unauthenticated, unverified, rate limit, form errors and `too_many_files`.
- **Cancel:** content deleted, idempotent, re-share allowed, not cancellable after extraction (409).
- **Account deletion:** uploads and GridFS content gone, the other user intact.
- **Live app path:** progress is monotonic and reaches the total; mid-upload cancel stores nothing and keeps the local copy; transparent token refresh; the logged-out → login → resume flow; unverified accounts are refused.
- **Kotlin:** formats from content, URI safety (`file://`, own provider, other schemes), oversize declared, hidden and lying sizes, expired grant and missing file leave nothing behind, pending duplicates, the 7 → 5 multi-file cut with a message, persistence after "process death", cleanup (TTL, orphans, stale `.part`, max 10), path traversal in delete, owner-only POSIX permissions, and the channel map keys.

**Failures found during Phase 03 and fixed:**
1. `FormData` is not an async context manager in Starlette 1.7: every upload returned 500. Fixed with `try/finally: await form.close()`.
2. Starlette wraps multipart parser errors in `HTTPException`, so "too many files" lost its specific code. It is now caught and mapped.
3. The create response reported microsecond timestamps while MongoDB stores milliseconds, so `POST` and `GET` disagreed. Timestamps are now truncated before storing.
4. **Body-limit middleware bug:** after replacing an interrupted upload's response with the 413, it still forwarded the original body message, which violates the ASGI protocol. This only surfaced once the streaming test was made to prove the server stopped early. It now uses an explicit "replaced" state.
5. Test-side corrections: a Kotlin cleanup count that was mis-specified in the test, a contract harness sample name, and pyflakes hygiene.
6. Design correction from review: a pending share first redirected away from Home as well, which would trap a user who wants to upload later. It now resumes only from splash and auth screens.

## 7. MongoDB operations verified (real MongoDB 8.0.23)
- GridFS `upload_from_stream_with_id` with owner metadata; byte-exact reads; chunk counts; deletes leave no chunks.
- Sparse unique index on `dedupe_key` (race-free duplicates, verified with 6 concurrent requests); `$unset` on cancel frees it.
- Atomic `find_one_and_update` for cancel (status precondition).
- Compensation: content is deleted when inserting the metadata fails or loses the race.
- `$jsonSchema` validator for `uploads` (statuses, file types, SHA-256 pattern, size > 0).
- Account deletion: `uploads` + `upload_files.files` + `upload_files.chunks` inside the deletion transaction (replica set) or sequentially (standalone, tested).
- The contract test's final audit shows GridFS holds exactly the content of active uploads, with nothing from refused, oversized or cancelled uploads.

## 8. Frontend–backend integration verified
`test_upload_flow_of_the_app_against_live_backend` starts a real backend, hands files to `ApiSession.uploadSharedFile` exactly as the Kotlin core does (private copy plus SHA-256), streams them over real HTTP, and then audits MongoDB and GridFS (17 scenarios, all pass). The Dio transport, platform channels, Android activity and Flutter widgets are **not** covered: they have not been compiled. Format and limit consistency across backend, Kotlin, Dart and the manifest is enforced by `test_cross_language_rules.py`, which demonstrably fails when one side changes.

## 9. Security and user-isolation checks
- **Ownership:** `user_id` comes only from the JWT; another user's upload looks exactly like a missing one (404); duplicates never cross accounts.
- **Upload gate:** authentication, email verification and rate limit are checked before the body is read; body caps apply while streaming (1 MiB for JSON routes).
- **File trust:** the type comes from the content; damaged files are refused; zip bombs are refused without decompressing; rejected files are never stored; names are display-only and sanitised (path parts, control and bidi characters); storage uses generated ids.
- **Android:**
  - Only `content://` from other apps is accepted, and nothing is read from `file://` or this app's own providers.
  - Copies are private (`0600`, app-internal storage), deleted after upload, discard or expiry.
  - Logout discards pending files, so there is no cross-account hand-over.
  - No storage permission and no background observation.
- **Labels:** `source_app` is a sanitised label from Android's referrer, never used for security decisions.

## 10. Remaining limitations
1. **Not device-tested, not compiled, no APK.** Run `flutter analyze`, `flutter test`, `./gradlew :app:testDebugUnitTest` and the full [device test plan](ANDROID_SHARE_TEST_PLAN.md) on a physical phone, with WhatsApp, Files, Google Drive and Gallery, logged in and logged out. Emulator results alone are not sufficient. Expect small API fixes on the first compile.
2. **Timetable classification is not done yet.** Any well-formed file of a supported type is accepted at this stage and stays `received`. Rejecting assignments, invoices, etc. ("Invalid Timetable File") belongs to the extraction phase.
3. **Exact-bytes duplicates only.** WhatsApp recompresses photos, so the same timetable photo sent twice may not match. Version-level detection (same V-4) needs extraction.
4. **Uploads run while the app process lives** (no WorkManager background upload). If Android kills the app mid-upload, the private copy remains and the user taps "Try again".
5. **Strict MIME filters.** Apps that label a supported file only as `application/octet-stream` or `text/plain` will not show Smart Timetable AI in their share sheet. This is deliberate; listing those types would put the app in every share sheet. Device testing will show whether any common app needs an addition.
6. **Coupled size limit.** `MAX_UPLOAD_MB` must match the app's 25 MB constant (enforced by tests). Raising it needs an app update.
7. **Minimum Flutter is now 3.35** (`RadioGroup`).

Phase 04 has not been started.
