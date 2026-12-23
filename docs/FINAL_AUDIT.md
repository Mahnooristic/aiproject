# Final audit: feature-by-feature status

**Status values:**
- **Implemented + tested:** the code exists and automated tests executed it in this environment.
- **Partially implemented:** part of it exists; the row says which part is missing.
- **Not implemented**
- **Requires external credentials:** works only with an account or secret this environment does not have.
- **Requires real-device verification:** cannot be proven without an Android phone. Every mobile item carries this, because **no APK was built and no device test was performed.**

Test evidence: [`TEST_REPORT.md`](TEST_REPORT.md).

**This project is not "100% complete".** The backend, AI engine and database are implemented and tested end to end. The Android app is implemented and statically verified, but it has never been compiled to an APK, run, or tested on a phone.

## 1. Backend, AI engine, database
| Feature | Status | Evidence / note |
|---|---|---|
| Student registration, e-mail verification | Implemented + tested | `tests/auth`; e2e journeys |
| Faculty registration | Implemented + tested | `tests/auth`; e2e faculty journey |
| Login, JWT access tokens (15 min), refresh rotation, reuse detection, logout / all devices | Implemented + tested | `tests/auth/test_sessions.py`, e2e sweep |
| Password security (Argon2id, policy, hashed single-use reset codes) | Implemented + tested | `test_security_unit.py`, `test_hardening.py`, e2e sweep |
| Rate limiting (Redis-shared) | Implemented + tested | `test_rate_limit_on_login`, `test_rate_limit_shared_through_redis` |
| E-mail delivery of codes | Implemented; **requires external credentials** | SMTP backend implemented and its failure handling tested. Real delivery needs an SMTP account; development prints codes to the log. |
| Upload API (PDF, XLSX, XLS, CSV, JPG, PNG; 25 MB; dedupe; cancel) | Implemented + tested | `tests/uploads`, e2e |
| File validation (type by content, disguised, corrupt, oversize, empty) | Implemented + tested | `tests/uploads`, e2e invalid documents, sweep |
| Document classification (COMSATS timetable vs other documents) | Implemented + tested | 15 unrelated real documents rejected; `docs/CLASSIFICATION_EVALUATION.md` |
| Timetable extraction (digital PDF / Excel / CSV) | Implemented + tested | real 80-page V-4: 80 sections; `docs/EXTRACTION_EVALUATION.md` |
| Extraction of scans and photos (OCR) | Implemented + tested, **lower accuracy** | tesseract about 95 % per field on clean scans, about 75 % on poor photos (Phase 05). The heavy models (PaddleOCR, Table Transformer, Qwen-VL) are **not used**: optional adapters, untested. |
| Two-slot lab consolidation | Implemented + tested | extraction tests; e2e: lab 10:00–13:00 = one session |
| Background processing (Celery + Redis) | Implemented + tested | real Celery worker tests (validation, extraction) |
| Student matching (department / program, batch, section) | Implemented + tested | `tests/ai_engine/test_matching.py`, e2e |
| Faculty matching, ambiguous names, remembered choice (alias) | Implemented + tested | e2e "Muhammad Amjad" (ES or MATH) |
| Personal preview, editing, confirmation (atomic activation) | Implemented + tested | `tests/timetables`, e2e |
| Version detection, comparison, Replace / Keep / Cancel | Implemented + tested | `test_versions_api.py`, e2e V-3 → V-4 |
| Per-user lectures, reminders, dashboard; isolation | Implemented + tested | e2e isolation, sweep, version workflow |
| Notification feed API | Implemented + tested | `test_dashboard_assistant.py` |
| Reminder plan and preferences API | Implemented + tested | `test_reminders_api.py`, e2e |
| Timetable assistant | Implemented + tested (**rule-based**) | answers only from the user's timetable. No language model is used; an LLM would need an external API key and is **not implemented**. |
| MongoDB models, JSON-schema validators, indexes, transactions | Implemented + tested | real MongoDB 8 replica set |
| Index creation script | Implemented + tested | `backend/scripts/create_indexes.py`, `tests/database/test_create_indexes_script.py` |
| MongoDB Atlas | Implemented; **requires external credentials** | tested on a local replica set, not on Atlas |
| Docker Compose (API, worker, Redis, optional MongoDB) | Implemented; **not run** | no Docker daemon or image downloads here |
| API documentation | Implemented | `docs/API.md` and `docs/openapi.json` generated from the app; `/docs` in development |
| Production deployment (HTTPS domain, secrets) | **Requires external credentials / infrastructure** | `config/production.env`, `.env.example`; secrets are refused if missing or placeholders |
| Push notifications from the server (FCM) | **Not implemented** | reminders are **local** alarms on the phone (no server push needed). FCM would need Firebase credentials. |

## 2. Android app
| Feature | Status | Evidence / note |
|---|---|---|
| Flutter app: 23 screens, navigation, dashboards, daily / weekly views, upload workflow, version screens, notifications, settings, help, assistant | Implemented; **requires real-device verification** | type-checked against Flutter 3.50.3 (0 errors, 0 warnings); logic in `sta_core` (66 Dart tests); 39 widget tests written but **not run** |
| Android Share Intent (Share with / Open with: PDF, Excel, CSV, images; WhatsApp, Drive, Gallery) | Implemented + JVM-tested; **requires real-device verification** | Kotlin `ShareImporter` JUnit tests; e2e from a WhatsApp-style content source to the timetable; manifest filters |
| Login persistence (encrypted storage, session restore) | Implemented; **requires real-device verification** | session logic in `sta_core` tests; widget test written (not run) |
| Notification permission (Android 13+) | Implemented; **requires real-device verification** | engine behaviour when denied: JUnit + e2e |
| Local lecture reminders (AlarmManager, channel, one per class, labs once, 30 min, time zone, past classes, duplicates, IDs) | Implemented + JVM-tested; **requires real-device verification** | 18 JUnit tests; e2e with the real server plan; Android code type-checked against API 34 |
| Reboot recovery (BOOT_COMPLETED, time and time-zone changes, app update) | Implemented + JVM-tested; **requires real-device verification** | `rescheduleAll` tested; receivers type-checked and declared |
| Exact alarms on Android 12+ | Implemented (falls back to inexact); **requires real-device verification** | Settings offers "Allow exact timing" |
| Tapping a reminder opens the lecture | Implemented; **requires real-device verification** | widget test written (not run) |
| Launcher and notification icons | Implemented; **requires real-device verification** | vector resources added in Phase 10 (before, the bootstrap script supplied Flutter's default icon) |
| APK | **Not built** | no Android SDK or Flutter engine here; [`BUILD_APK.md`](BUILD_APK.md) and the CI workflow (`.github/workflows/ci.yml`, never run) |
| Release signing | Implemented (configuration); **requires external credentials** | `key.properties` and your keystore; otherwise debug-signed |
| Real-device test pass | **Not performed** | [`REAL_DEVICE_TEST_PLAN.md`](REAL_DEVICE_TEST_PLAN.md) |

## 3. Deliverables
| Deliverable | Where |
|---|---|
| Flutter source | `mobile_app/lib`, `mobile_app/test`, `mobile_app/packages/sta_core` |
| FastAPI backend | `backend/app` |
| AI engine source | `ai_engine` |
| MongoDB models | `database/`, `backend/app/modules/*/models.py` |
| Index creation | `backend/scripts/create_indexes.py` (and automatically at API start-up) |
| Android native Kotlin | `mobile_app/android/app/src/main/kotlin` (share intent, reminders, MainActivity) |
| Local notifications | `.../reminders/ReminderCore.kt`, `AndroidReminders.kt` |
| Docker Compose | `docker-compose.yml`, `backend/Dockerfile` |
| `.env.example` | repository root (`config/*.env` for profiles) |
| README | `README.md` |
| API documentation | `docs/API.md`, `docs/openapi.json` |
| Architecture | `docs/ARCHITECTURE.md` |
| Automated tests | `tests/` (Python), `mobile_app/android/app/src/test` (Kotlin), `mobile_app/packages/sta_core/test` (Dart), `mobile_app/test` (Flutter widget tests) |
| Test reports | `docs/TEST_REPORT.md`, `docs/test-results/`, `docs/PHASE_*_REPORT.md` |
| APK build instructions | `docs/BUILD_APK.md` |
| Known limitations | `docs/PHASE_10_REPORT.md` §5 |
