# Phase 01: Project foundation report

## Deliverables

| # | Task | Where | Status |
|---|---|---|---|
| 1 | Inspect supplied project files | the master prompt and the previous delivery (v1.0.1) were reviewed; the v1.0.1 features will move into this structure phase by phase | done |
| 2 | Inspect the COMSATS 80-page PDF | `ai_engine/inspection/dataset.py` → `docs/DATASET_INSPECTION.md` | done, tested |
| 3 | Clean directory structure | `mobile_app/ backend/ ai_engine/ database/ docs/ tests/` | done |
| 4 | Flutter and Dart configuration | `mobile_app/pubspec.yaml`, `analysis_options.yaml`, `config/*.json`, `android/` | written; Dart parts tested (see below) |
| 5 | FastAPI configuration | `backend/app/main.py`, `core/` | done, tested |
| 6 | MongoDB Atlas connection | `database/connection.py`, `MONGODB_URI` | done, tested on a real MongoDB 8.0.23 |
| 7 | Redis and Celery | `backend/app/workers/celery_app.py`, `services/infra.py`, compose `redis` + `worker` | done, tested on a real Redis + Celery worker |
| 8 | Environment variables | `.env.example` (no secrets), `config/development.env`, `config/production.env` | done, tested |
| 9 | Docker Compose | `docker-compose.yml`, `backend/Dockerfile` | `docker compose config` valid; images **not built** (no Docker daemon here) |
| 10 | Logging and error handling | `core/logging.py`, `core/middleware.py`, `core/errors.py` | done, tested |
| 11 | Health-check endpoints | `/health`, `/health/ready`, `/health/info`, `/system/db-selftest` | done, tested |
| 12 | Database connection utilities | `database/` (MongoManager, Repository, ensure_schema, redact_uri) | done, tested |
| 13 | Pydantic base models | `database/base_model.py`, `ai_engine/models.py`, `backend/app/schemas/common.py` | done, tested |
| 14 | Common API response structures | `ApiResponse[T]`, `ErrorBody`, `Page[T]`; Dart mirror in `sta_core` | done, tested on both sides |
| 15 | Frontend API client | `mobile_app/lib/core/network/api_client.dart` (Dio) + `sta_core` | written; core logic tested |
| 16 | Riverpod | `providers.dart`, `app_config.dart`, `system_status_controller.dart` | written, not compiled |
| 17 | GoRouter | `core/router/app_router.dart` | written, not compiled |
| 18 | Material 3 theme | `core/theme/app_theme.dart` (light/dark, seed colour, lecture/lab colours) | written, not compiled |
| 19 | Development and production configuration | backend `APP_ENV` profiles; mobile `config/development.json` / `production.json` | done; backend tested, mobile `sta_core` tested |
| 20 | README setup instructions | `README.md` | done |

## Tests run in the build environment

**External software installed for this phase:** a real **MongoDB 8.0.23** server and the **Dart SDK 3.14.3**, both from conda-forge, plus **Redis 7** (preinstalled). The Flutter SDK, Docker daemon and Android SDK could not be installed here.

### Python: `pytest` (with `TEST_MONGODB_URI=mongodb://127.0.0.1:27017`, `TEST_REDIS_URL=redis://127.0.0.1:6379/15`)
*(First delivery: 49 passed.)* **After the strict verification: 60 passed, 0 failed** with all real services (replica set, standalone, Redis, Celery worker, Dart contract). Without them: 40 passed, 20 skipped. Full details in `PHASE_01_VERIFICATION.md`.

| File | Tests | Covers |
|---|---|---|
| `tests/database/test_mongodb_real.py` | 8 | **Real MongoDB:** ping and server info; insert → read → update → delete with raw-document checks; protected fields (`_id`, `user_id`, `created_at`) cannot be changed; find, count, sort, skip/limit; owner-scope isolation (cannot read, update, delete or widen to another user's document); idempotent schema creation; unique and TTL indexes; a `$jsonSchema` validator rejecting a bad document; duplicate key raises `DuplicateDocument`; 100 concurrent inserts |
| `tests/backend/test_api_integration.py` | 5 | **Real services:** `/health/ready` = ready with MongoDB latency; CRUD self-test through the API; self-test forbidden in production; Redis reported ok, and down for a dead URL; **a real Celery worker** started on Redis runs `system.ping` → `pong` |
| `tests/backend/test_app.py` | 11 | Envelope shape; request-id generation, propagation and sanitising; 404 and 405 envelopes; 422 validation details; `AppError` → 409 envelope; unhandled exception → 500 without leaking internals and with the request id; readiness 503 without a database; info; docs hidden in production; startup refuses a bad config; startup refuses an unreachable required MongoDB; JSON log format |
| `tests/backend/test_config.py` | 16 | Profiles; `check()` lists every problem; valid production config; CORS parsing; weak and placeholder JWT secrets rejected; 4,000 generated secrets accepted; `.env.example` complete and secret-free; **the real `.env.example` file parses**; `.env` values parse; profile files parse; real environment variables override `.env` |
| `tests/database/test_database_unit.py` | 6 | URI redaction; Atlas `+srv` → TLS; model ↔ document round trip; owner scope cannot be overridden; actionable connect errors (missing, invalid scheme, unreachable) |
| `tests/ai_engine/test_dataset_inspection.py` | 3 | Real PDF: 80 pages, Fall-2026, V-4, 2026-10-05, COMSATS Vehari, SHA-256; 80 unique sections incl. BCS-FA26-1A…BCS-SP25-4B; grid and text layer on all pages; slot header; base-model validation |

### Manual end-to-end checks
- `uvicorn` started from a real `.env` in the **production** profile against the real MongoDB and Redis: ready, MongoDB 0.7 ms, Redis 2.6 ms; `/docs` → 404; diagnostics → 403; JSON log lines with request ids.
- `backend/scripts/check_mongodb.py`: full CRUD round trip on the real MongoDB (exit 0); clear failure message for an unreachable server (exit 1).
- `backend/scripts/generate_secret.py`: creates `.env` from the template and writes a valid secret.
- `docker compose config`: valid, with services api, worker, redis, and mongo in the `local-db` profile.

### Dart: real Dart SDK 3.14.3
- `mobile_app/packages/sta_core`: `dart analyze --fatal-infos` → **No issues found**; `dart run test/sta_core_test.dart` → **13 passed**. Covers environment parsing (production requires HTTPS), envelope parsing with payloads copied from the live backend, `ApiException` mapping, health models and request ids.
- Flutter app sources (`lib/`, `test/`): all files **parse** with the Dart parser. The real analyzer ran with `sta_core` resolved; every error it reported came from the unavailable `flutter`, `riverpod`, `dio` and `go_router` packages, and none involved the project's own code. **Not compiled and not run.**

### Bugs found and fixed by these tests during Phase 01
1. An unhandled exception produced a 500 without the `X-Request-ID` header and with `request_id: "-"`. The middleware now answers with the 500 envelope itself.
2. A MongoDB URI without a `mongodb://` scheme was treated as a hostname, giving a misleading error. It is now rejected as invalid.
3. A real `.env` with empty `CORS_ORIGINS=` crashed pydantic-settings (it parses lists as JSON). Fixed, and the real template file is now loaded in tests.

## Tests that need external software (run on your computer)

| What | Needs | Command |
|---|---|---|
| MongoDB integration tests against **Atlas** | Atlas test user / cluster | `TEST_MONGODB_URI="mongodb+srv://…" pytest -m mongodb` |
| Atlas connectivity | Atlas | `python backend/scripts/check_mongodb.py` |
| Flutter analysis and widget tests (3 tests in `mobile_app/test/widget_test.dart`) | Flutter 3.27+ | `cd mobile_app && flutter analyze && flutter test` |
| Running the app / building an APK | Flutter + Android SDK 35 + JDK 17 | `flutter run --dart-define-from-file=config/development.json` |
| Docker images and stack | Docker | `docker compose up --build` then `curl localhost:8000/health/ready` |

**No APK has been built.** The Flutter app has not been compiled in this environment.

## Exit criteria
All Phase 01 tests that can run here pass: 60 Python (including the live frontend↔backend contract), 16 Dart unit tests, and 14 Dart contract checks. See `PHASE_01_VERIFICATION.md`. Phase 02 (authentication and profiles) has not been started.
