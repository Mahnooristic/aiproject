# Smart Timetable AI

An AI-powered app for university timetables, with an Android client (Flutter) and a Python backend (FastAPI, MongoDB Atlas, Redis/Celery). Students and faculty share the official timetable file with the app. It extracts their own classes into an independent personal timetable and reminds them 30 minutes before every lecture.

> **Current state: Phase 10, final delivery.** All phases are integrated: FastAPI backend, AI engine, MongoDB and the Flutter / Kotlin Android app.
>
> **Tested end to end:**
> - **Journeys:** the complete student and faculty journeys, from a WhatsApp share through the real Kotlin share importer to the 30-minute reminders scheduled by the real Kotlin reminder engine.
> - **Invalid documents:** rejected, with the active timetable kept.
> - **Versions:** V-3 → V-4 (Cancel, then Replace).
> - **Isolation:** between users.
> - **Labs:** one reminder per lab.
> - **Security:** a sweep over every route.
>
> **Results (23 December 2026):** Python 552 passed, 2 skipped (this run includes the Kotlin suites, live Dart tests and Flutter static analysis). Latest fixes: [`docs/FIXES_2026-12-23.md`](docs/FIXES_2026-12-23.md).
>
> **Not done:** **no APK has been built and nothing has been tested on a real Android device**; the Flutter widget tests have not been run. See [`docs/FINAL_AUDIT.md`](docs/FINAL_AUDIT.md) (feature status), [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md), [`docs/BUILD_APK.md`](docs/BUILD_APK.md) and [`docs/REAL_DEVICE_TEST_PLAN.md`](docs/REAL_DEVICE_TEST_PLAN.md).

```
smart_timetable_ai/
├── mobile_app/     Flutter app + packages/sta_core (pure-Dart core)
├── backend/        FastAPI app, Celery worker, scripts, Dockerfile
├── ai_engine/      classification (04), extraction (05), matching (06), datasets, the 80-page COMSATS PDF
├── database/       MongoDB connection, base models, repository, indexes
├── docs/           ARCHITECTURE.md, phase reports and verifications, EXTRACTION_EVALUATION.md, openapi.json
├── tests/          backend/, database/, ai_engine/, auth/, uploads/, timetables/, integration/
├── config/         development.env / production.env profiles
├── docker-compose.yml   .env.example   pyproject.toml
```

## Deliverables
| What | Where |
|---|---|
| Flutter app (23 screens) | `mobile_app/lib`, `mobile_app/packages/sta_core` (pure-Dart client and logic) |
| Android native Kotlin (share intent, local lecture reminders, boot rescheduling) | `mobile_app/android/app/src/main/kotlin` |
| FastAPI backend | `backend/app` |
| AI engine (classification, extraction, matching, versions) | `ai_engine` |
| MongoDB models, validators, indexes | `database/`, `backend/app/modules/*/models.py`; `python backend/scripts/create_indexes.py` |
| Docker Compose, `.env.example` | `docker-compose.yml`, `backend/Dockerfile`, `.env.example`, `config/*.env` |
| API documentation | [`docs/API.md`](docs/API.md), [`docs/openapi.json`](docs/openapi.json), `/docs` in development |
| Architecture | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| Automated tests and reports | `tests/`, `mobile_app/android/app/src/test`, `mobile_app/packages/sta_core/test`, `mobile_app/test`; [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md), `docs/test-results/` |
| APK build instructions | [`docs/BUILD_APK.md`](docs/BUILD_APK.md); CI: `.github/workflows/ci.yml` |
| Feature status and known limitations | [`docs/FINAL_AUDIT.md`](docs/FINAL_AUDIT.md), [`docs/PHASE_10_REPORT.md`](docs/PHASE_10_REPORT.md) §5 |

## 1. Prerequisites

| For | Install |
|---|---|
| Backend | Python 3.11+ (3.13 tested), or Docker Desktop |
| Database | A MongoDB Atlas cluster (free M0 is fine), or a local MongoDB 7/8 |
| Background jobs | Redis 7 (included in Docker Compose) |
| Mobile app | Flutter 3.35+, Android Studio (SDK 35), JDK 17 |
| Image text recognition | Tesseract OCR 5 (`apt install tesseract-ocr`, macOS `brew install tesseract`, Windows: UB-Mannheim installer); included in the Docker image |

## 2. Configure the environment

```bash
cp .env.example .env
python backend/scripts/generate_secret.py   # fills JWT_SECRET with a random value (placeholders are rejected)
```
Then edit `.env`:
- `MONGODB_URI`: your Atlas connection string (see section 3), or `mongodb://localhost:27017`
- `MONGODB_DB`: e.g. `smart_timetable`
- `REDIS_URL` and `CELERY_ENABLED=true`: only if you run Redis (Docker Compose sets `REDIS_URL` for you)

Profiles: `APP_ENV=development` gives readable logs and `/docs`. `APP_ENV=production` gives JSON logs, hides `/docs`, refuses weak secrets and `*` CORS, and disables diagnostics. Suggested values for each profile are in `config/development.env` and `config/production.env`.

## 3. Connect MongoDB Atlas

1. https://cloud.mongodb.com → **Create** a cluster (M0 free; choose a region near you, e.g. Mumbai for Pakistan).
2. **Database Access → Add New Database User** with a password and the role *Read and write to any database*. Optionally also give it `dbAdmin` on your database so it can update schema validators.
3. **Network Access → Add IP Address**: your PC's IP (and your server's IP later).
4. **Connect → Drivers → Python**: copy the `mongodb+srv://…` string, put the password in, and paste it into `.env` as `MONGODB_URI`. If the password contains `@ : / ? #`, URL-encode it.
5. Verify:
   ```bash
   pip install -r backend/requirements.txt
   python backend/scripts/check_mongodb.py
   ```
   Expected output: `connected …`, then `insert ok`, `read ok`, `update ok`, `delete ok`, `MongoDB is ready.` If it fails, the message names the likely cause: URI, password or IP allow-list.

## 4. Run the backend

**Docker (recommended):**
```bash
docker compose up --build -d                       # api + worker + redis, using MONGODB_URI from .env (Atlas)
docker compose --profile local-db up --build -d    # additionally a local MongoDB container
#   (for the local container set MONGODB_URI=mongodb://mongo:27017/?replicaSet=rs0 in .env)
```

**Python:**
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r backend/requirements-dev.txt
cd backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
# optional worker (needs Redis):  celery -A app.workers.celery_app worker --loglevel=info
```

**Check it:**
| URL | Expect |
|---|---|
| `GET /health` | `{"success": true, "data": {"status": "alive"}, …}` |
| `GET /health/ready` | `status: ready`, MongoDB `ok`. Returns 503 `not_ready` if MongoDB is down |
| `GET /health/info` | version, environment, database connected |
| `POST /system/db-selftest` | insert → read → update → delete on your database (development only; 403 in production) |
| `/docs` | Swagger UI (development): every `/auth/*` and `/users/*` endpoint |

## 5. Run the tests

```bash
pip install -r backend/requirements-dev.txt
pytest                                    # unit tests; real-service tests are skipped with a reason
```
Integration tests against **real** services (use a test database user / cluster). Each MongoDB test uses its own temporary `sta_p0N_*` database and drops it afterwards:

| Variable | Enables |
|---|---|
| `TEST_MONGODB_URI` | MongoDB CRUD, indexes, validators, isolation and **transactions** (an Atlas URI, or a local replica set, e.g. `mongodb://localhost:27017/?replicaSet=rs0`). On a standalone server the transaction tests skip with a reason |
| `TEST_REDIS_URL` | Redis readiness and a real Celery worker round trip (e.g. `redis://localhost:6379/15`) |
| `DART_BIN` (or `dart` on PATH) + `TEST_MONGODB_URI` | **frontend↔backend contract**: starts real API servers and runs the app's Dart decoding layer against them |
| `TEST_MONGODB_STANDALONE_URI` | optional: checks that a standalone server refuses transactions clearly |

```bash
TEST_MONGODB_URI="mongodb+srv://…" TEST_REDIS_URL="redis://localhost:6379/15" pytest
pytest -m mongodb                         # only tests that need MongoDB
```
Windows PowerShell: `$env:TEST_MONGODB_URI="mongodb+srv://…"; pytest`.

End-to-end journeys and the security sweep (`tests/e2e`, Phase 10) also need a JDK 17 and the Kotlin compiler jars of Gradle 8.14 (`GRADLE_LIB=/path/to/gradle-8.14.3/lib`); they run the real Kotlin share importer and reminder engine against the backend. Without them they skip with a reason. The full list of suites and the last results: [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md).

Pure-Dart core of the mobile app (Dart SDK only, no Flutter needed):
```bash
cd mobile_app/packages/sta_core && dart pub get && dart analyze && dart run test/sta_core_test.dart
STA_API_URL=http://localhost:8000 dart run test/backend_contract_test.dart     # against your running backend
```

## 6. Authentication (Phase 02)

| Endpoint | Purpose |
|---|---|
| `POST /auth/register/student` · `POST /auth/register/faculty` | create an account (a 6-digit code is emailed) |
| `POST /auth/verify-email` · `POST /auth/resend-verification` | confirm the university email (verify returns no account data) |
| `POST /auth/login` | username or email + password, `remember_me` (30-day vs 24-hour session) |
| `POST /auth/quick-start` | students: name, batch, program, roll number, section and a 6-digit PIN (chosen the first time, required afterwards; 5 wrong PINs lock sign-in for 15 minutes) |
| `PUT /users/me/pin` | change the PIN. Forgotten: `python backend/scripts/reset_pin.py FA26-BCS-007` |
| `POST /auth/refresh` · `POST /auth/logout` | rotate tokens · end this or all sessions |
| `POST /auth/forgot-password` · `POST /auth/reset-password` | reset with an emailed 6-digit code |
| `GET/PUT/DELETE /users/me` · `PUT /users/me/password` | profile, edit, delete account, change password |

Emails: `EMAIL_BACKEND=console` prints codes in the API log (development), `file` writes them to `EMAIL_OUTBOX_DIR`, and `smtp` sends real mail (required in production). Restrict sign-ups to your university with `ALLOWED_EMAIL_DOMAINS=cuivehari.edu.pk`.

Run the app's auth layer against your running backend (Dart SDK only):
```bash
# backend started with EMAIL_BACKEND=file EMAIL_OUTBOX_DIR=/tmp/outbox ACCESS_TOKEN_TTL_SECONDS=5
cd mobile_app/packages/sta_core
STA_API_URL=http://localhost:8000 STA_OUTBOX_DIR=/tmp/outbox STA_ACCESS_TTL=5 dart run test/auth_contract_test.dart
```

## 7. Share a timetable (Phase 03)

| Endpoint | Purpose |
|---|---|
| `POST /uploads` | multipart `file` (one file, ≤ `MAX_UPLOAD_MB`, default 25) + optional `source`, `source_app`, `client_sha256`. 201 = stored, 200 = duplicate of this user's earlier upload |
| `GET /uploads` · `GET /uploads/{upload_id}` | the user's uploads (newest first) · one upload's status |
| `POST /uploads/{upload_id}/cancel` | cancel before processing; the stored file is deleted |

The type is detected from the file's **content** and must agree with the name and the MIME type the phone reports. Damaged files and zip bombs are refused, and rejected files are never stored. Only a verified account can upload: the token, verification and rate limit are checked before the body is read, and the body size is capped while it streams in. Content lives in GridFS (`upload_files`) with `metadata.user_id`; account deletion removes it. `preview` and `confirm` follow with extraction.

On the phone: share → Smart Timetable AI → "Shared file" screen → Upload → progress → Processing. Signed out: the file is kept privately, the app opens Login, and the upload resumes after login. Several files: up to 5 are received and the user picks one.

```bash
cd mobile_app/android && ./run_jvm_tests.sh          # Kotlin share core + JUnit (JDK only; or ./gradlew :app:testDebugUnitTest)
cd mobile_app/packages/sta_core && dart run test/uploads_test.dart
# the app's upload path against your running backend (EMAIL_BACKEND=file, ACCESS_TOKEN_TTL_SECONDS=5):
python -m tests.uploads.write_samples /tmp/sta-samples   # from the repo root (real files incl. the 80-page PDF)
STA_API_URL=http://localhost:8000 STA_OUTBOX_DIR=/tmp/outbox STA_SAMPLES_DIR=/tmp/sta-samples dart run test/upload_contract_test.dart
```
Device tests: `docs/ANDROID_SHARE_TEST_PLAN.md` (manual matrix) and `mobile_app/tool/share_intent_smoke.sh` (adb).

## 8. Document validation (Phase 04)

Right after an upload the server checks whether the file really is a university timetable: MIME type, integrity, text extraction (OCR for photos), table detection, document classification, timetable indicators, semester/version, batches/sections, confidence, decision. The app follows it with `GET /uploads/{id}` (`status`: `validating` → `validated` | `needs_review` | `invalid`, or `failed` when the check itself could not run) and offers **Retry** through `POST /uploads/{id}/validate`.

```bash
python -m ai_engine.classification.evaluate     # re-runs every dataset file -> docs/CLASSIFICATION_EVALUATION.md
python -m ai_engine.datasets.build_datasets     # rebuilds the datasets (byte-for-byte reproducible)
python -c "from ai_engine.classification import classify_file as c; r=c(open('some.pdf','rb').read(),'some.pdf'); print(r.decision, r.confidence, r.reason)"
```
Validation runs on the Celery worker when `CELERY_ENABLED=true`, otherwise inside the API process. An invalid or uncertain file never replaces a timetable, deletes versions, cancels reminders or touches another user's data.

## 8b. Timetable extraction (Phase 05)

A valid timetable is read in the same background job: `validated` → `processing` (14 modules, progress in `extraction_progress`) → `extracted`. `GET /uploads/{id}/preview?section=BCS-FA26-1A` returns the sections and the classes of one section. The result is stored once per file content in `extracted_timetables` and reused when someone shares the same file.

```bash
python -m ai_engine.extraction.evaluate --quick   # accuracy vs the original PDF -> docs/EXTRACTION_EVALUATION.md (full run: ~9 min)
python -c "from ai_engine.extraction import extract_file as x; r=x(open('timetable.pdf','rb').read(),'timetable.pdf'); print(r.stats)"
```

## 8c. Personal timetable (Phase 06)

```text
GET  /timetables/match?upload_id=…        which section / printed name is yours (matched | needs_confirmation | not_found)
POST /timetables/drafts {upload_id, keys?}  generate your timetable for review (keys = your choice when asked)
PATCH /timetables/{id}/sessions/{sid}       correct subject, room or teacher of a class (draft only)
POST /timetables/{id}/confirm | /cancel     activate it (the previous one is kept as superseded) or drop it
GET  /timetables/active?day=Monday          your active timetable: weekly, or one day
```

## 8d. Versions (Phase 07)

```text
GET  /timetables/version-check?upload_id=…  how a shared file relates to YOUR active timetable
GET  /timetables/{id}/comparison            old and new version, differences in your classes
POST /timetables/{id}/confirm {switch_semester?, accept_older?, accept_unknown?}   Replace Timetable
POST /timetables/{id}/keep | /cancel        Keep Current | Cancel
GET  /timetables/history | /timetables/versions | /dashboard | /reminders
```

## 8e. Dashboard, notifications, assistant (Phase 08)

```text
GET  /dashboard            next class (UTC starts_at / ends_at), today's classes, version, server_time
GET  /notifications        upcoming reminders + timetable events, from your own records
POST /assistant/ask        {"question": "When are my labs?"}: answered only from your active timetable
```

Static analysis of the Flutter app without pub.dev / the Flutter SDK: `mobile_app/tool/offline_analysis/README.md`.

## 8f. Lecture reminders (Phase 09)

```text
GET  /reminders/plan          what this phone schedules: one reminder per class (stable key, lead time, time zone)
GET  /reminders/preferences   {"enabled": true, "lead_minutes": 30, "lead_choices": [5, 10, 15, 20, 30, 45, 60]}
PUT  /reminders/preferences   {"enabled": false} / {"lead_minutes": 15}  (changes only your reminders)
```

On the phone the Kotlin engine (`android/app/src/main/kotlin/.../reminders`) schedules them with AlarmManager. Check it without Android Studio:

```bash
bash mobile_app/android/run_jvm_tests.sh          # JUnit: share core + reminder engine (needs JDK + Kotlin jars)
bash mobile_app/android/tool/android_compile_check.sh   # type-check all Android Kotlin (needs android.jar API 34)
```

## 9. Run the mobile app

```bash
cd mobile_app
./tool/bootstrap_android.sh        # Windows: powershell -File tool\bootstrap_android.ps1
flutter pub get
flutter analyze
flutter test
flutter run --dart-define-from-file=config/development.json          # emulator → http://10.0.2.2:8000
flutter build apk --release --dart-define-from-file=config/production.json   # set your https API URL first
```
The bootstrap script (optional since Phase 10, which added the icons and the Gradle wrapper) copies `local.properties` and the debug / profile manifests from a fresh `flutter create`, without touching the project sources.

**In the app:**
- **First run:** onboarding → role selection → registration or login → email verification → dashboard.
- **Notifications:** permission is asked on the dashboard after verification (with an explanation first), or from Settings. Lecture reminders are scheduled as soon as a timetable is confirmed.
- **Physical phone over USB:** run `adb reverse tcp:8000 tcp:8000` and use `API_BASE_URL=http://localhost:8000`.

Full instructions, release signing and CI: [`docs/BUILD_APK.md`](docs/BUILD_APK.md). **No APK has been built in the development environment of this project.**

## 10. Status

Final: [`docs/FINAL_AUDIT.md`](docs/FINAL_AUDIT.md) (every feature: implemented / tested / needs credentials / needs a device), [`docs/PHASE_10_REPORT.md`](docs/PHASE_10_REPORT.md) (integration, end-to-end journeys, fixes, known limitations), [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md). See [`docs/PHASE_09_REPORT.md`](docs/PHASE_09_REPORT.md) for Phase 09 (local lecture reminders: timing, labs, duplicates, reboot, time zones, permissions, per-user replacement; the assistant's required questions and isolation), [`docs/PHASE_08_REPORT.md`](docs/PHASE_08_REPORT.md) for Phase 08 (the 23 screens, dashboards, timetable views, upload workflow, assistant, offline static analysis), [`docs/PHASE_07_REPORT.md`](docs/PHASE_07_REPORT.md) for Phase 07 (version detection, replacement workflow, atomic per-user activation), [`docs/PHASE_06_REPORT.md`](docs/PHASE_06_REPORT.md) for Phase 06 (student and faculty matching, review and activation, isolation), [`docs/PHASE_05_REPORT.md`](docs/PHASE_05_REPORT.md) for Phase 05 (extraction engine: modules, accuracy against the original document, background job, preview, limitations), [`docs/PHASE_04_REPORT.md`](docs/PHASE_04_REPORT.md) for Phase 04 (classification and validation: pipeline, datasets, evaluation, safety tests, limitations), [`docs/PHASE_03_REPORT.md`](docs/PHASE_03_REPORT.md) for Phase 03 (share intent and uploads: files, features, tests, MongoDB, integration, security, and what still needs a device), [`docs/PHASE_02_VERIFICATION.md`](docs/PHASE_02_VERIFICATION.md) for the strict Phase 02 verification (bugs found and fixed, 139 tests), [`docs/PHASE_02_REPORT.md`](docs/PHASE_02_REPORT.md) for Phase 02 (files, features, every test and its result, MongoDB operations, frontend-backend integration, security, limitations) and [`docs/PHASE_01_VERIFICATION.md`](docs/PHASE_01_VERIFICATION.md) for the strict Phase 01 verification: files, features, every test executed and its result, MongoDB operations, frontend-backend integration, security checks and remaining limitations. [`docs/PHASE_01_REPORT.md`](docs/PHASE_01_REPORT.md) maps each Phase 01 task to its implementation.
