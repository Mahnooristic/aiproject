# Phase 01: strict verification report

Verification date: 2026-12-12. Every result below comes from commands run in the build environment against **real services**: a MongoDB 8.0.23 single-node replica set (port 27017), a MongoDB 8.0.23 standalone (port 27018), Redis 7, a real Celery worker, real `uvicorn` servers and the Dart SDK 3.14.3. No mocks, stubs or in-memory databases are used anywhere in Phase 01's code or tests.

## 1. Files created (Phase 01 repository, 4,330 lines, plus the dataset PDF)

| Area | Files |
|---|---|
| Root | `README.md`, `.env.example`, `.gitignore`, `docker-compose.yml`, `pyproject.toml`, `config/development.env`, `config/production.env` |
| backend | `app/main.py`; `app/core/{config,logging,middleware,errors}.py`; `app/schemas/common.py`; `app/routers/health.py`; `app/services/infra.py`; `app/workers/celery_app.py`; `scripts/{check_mongodb,generate_secret}.py`; `Dockerfile`; `requirements.txt`; `requirements-dev.txt` |
| database | `__init__.py`, `connection.py`, `base_model.py`, `repository.py`, `indexes.py`, `transactions.py` |
| ai_engine | `__init__.py`, `models.py`, `inspection/dataset.py`, `datasets/CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf` (identical to the upload, SHA-256 `363aa102…0fc09`) |
| mobile_app | `pubspec.yaml`, `analysis_options.yaml`, `config/{development,production}.json`; `lib/main.dart`, `lib/app.dart`; `lib/core/config/app_config.dart`; `lib/core/network/{api_client,providers}.dart`; `lib/core/router/app_router.dart`; `lib/core/theme/app_theme.dart`; `lib/features/{splash/splash_screen,home/home_screen,system/system_status_controller,system/system_status_screen}.dart`; `lib/shared/widgets/{status_chip,not_found_screen}.dart`; `test/widget_test.dart`; `tool/bootstrap_android.{sh,ps1}`; Android: `app/build.gradle.kts`, `settings.gradle.kts`, `build.gradle.kts`, `gradle.properties`, `gradle-wrapper.properties`, `AndroidManifest.xml`, `MainActivity.kt`, `styles.xml`, `network_security_config.xml` |
| mobile_app/packages/sta_core | `pubspec.yaml`, `analysis_options.yaml`, `lib/sta_core.dart`, `lib/src/{api_decode,api_envelope,api_exception,environment,health,request_id}.dart`, `test/{_harness,sta_core_test,backend_contract_test}.dart` |
| tests | `conftest.py`; `backend/{test_app,test_config,test_api_integration}.py`; `database/{test_database_unit,test_mongodb_real,test_transactions_real}.py`; `ai_engine/test_dataset_inspection.py`; `integration/test_frontend_backend_contract.py` |
| docs | `ARCHITECTURE.md`, `DATASET_INSPECTION.md` (generated from the PDF), `PHASE_01_REPORT.md`, `PHASE_01_VERIFICATION.md` |

## 2. Files modified during this verification (compared with the first Phase 01 delivery)

| File | Change | Why |
|---|---|---|
| `backend/app/core/config.py` | `API_PREFIX` default `"/api/v1"` → `""` | **The master prompt specifies unprefixed paths** (`/auth/login`, `/uploads`, `/timetable/me`, …). With the prefix, later phases would not have matched the spec |
| `backend/app/routers/health.py` | `/health/info` hides the database host and name in production; Celery check uses the app's own `REDIS_URL` | Information disclosure; wrong broker |
| `backend/app/services/infra.py` | Celery readiness uses a probe app bound to the configured broker | `control.ping(connection=…)` listens for replies on the default broker and always reported 0 workers (found by a new test) |
| `database/transactions.py` (new), `database/repository.py`, `database/__init__.py` | `run_in_transaction()`, `supports_transactions()`, and a `session=` parameter on every repository method | The master prompt requires atomic timetable replacement; this is the foundation for it |
| `docker-compose.yml`, `.env.example`, `config/development.env`, `README.md` | Local MongoDB container runs as replica set `rs0` (auto-initiated by the healthcheck); URIs use `?replicaSet=rs0` | Transactions do not work on a standalone server. Atlas is always a replica set |
| `mobile_app/packages/sta_core/lib/src/api_decode.dart` (new), `lib/sta_core.dart`, `api_exception.dart` | `decodeApiResponse()` is the single response decoder; explicit `methodNotAllowed` kind for 405 | So the integration test exercises the exact decoding the app uses |
| `mobile_app/lib/core/network/api_client.dart` | Dio client now calls `decodeApiResponse()` and only does transport | Same reason |
| `sta_core/lib/src/{api_envelope,environment,health}.dart` | `dart format` only (no logic change) | Formatting |
| `sta_core/test/_harness.dart` (new), `sta_core_test.dart`, `backend_contract_test.dart` (new) | Shared harness; decoder tests; live contract test | Integration verification |
| `tests/backend/test_app.py`, `test_api_integration.py`, `tests/database/test_database_unit.py`, `test_transactions_real.py` (new), `tests/integration/` (new) | New regression and integration tests (below) | |
| `docs/*` | Updated to match | |

The previous project (v1.0.1, `smart-timetable-ai/`) was **not modified**: it is byte-identical to its delivered ZIP, and its suite still gives **77 passed, 4 skipped**.

## 3. Features implemented (Phase 01 scope)

| Master prompt / Phase 01 item | Implementation | Verified by |
|---|---|---|
| Structure `mobile_app/ backend/ ai_engine/ database/ docs/ tests/` | as specified | inventory above |
| FastAPI + Pydantic + Uvicorn | `create_app()` factory, lifespan, routers | `test_app.py`, live servers |
| MongoDB Atlas via environment, PyMongo Async | `MongoManager` (`mongodb+srv` → TLS, timeouts, retryWrites, redacted URI, startup ping) | real-server tests, `check_mongodb.py` |
| Database validation, indexes | `ensure_schema()` (idempotent; `$jsonSchema` strict; unique and TTL) | `test_schema_indexes_validator_and_ttl` (server rejects a bad document) |
| Atomic operations / transactions | `run_in_transaction()` with majority read and write concern | `test_transactions_real.py` on a replica set; refusal path on a standalone |
| User-level isolation (foundation) | `OwnedModel.user_id`; repository `scope` merged into every query; cannot be widened | `test_owner_scope_isolation`, `test_scope_cannot_be_overridden` |
| Redis + Celery | Celery app (`system.ping`), Redis and Celery readiness | real worker round trip, real readiness |
| Environment variables, development and production profiles | pydantic-settings; `Settings.check()` lists every problem; profile files | `test_config.py` (16 tests, incl. loading the real `.env.example`) |
| Logging and error handling | JSON or text logs with request ids; `AppError` hierarchy; 422 details; 500 without leaks | `test_app.py`, production smoke run |
| Health checks | `/health`, `/health/ready` (200 / 503), `/health/info`, `/system/db-selftest` (development only) | Python and Dart contract tests |
| Common response structure | `ApiResponse[T]` / `ErrorBody` / `Page[T]`; Dart mirror `ApiResponse<T>` | both sides, and live |
| Frontend API client, Riverpod, GoRouter, Material 3 theme | `ApiClient` (Dio) → `decodeApiResponse`; providers; router; `AppTheme` | decoding: Dart tests + live contract; Flutter layer: parse + partial analysis only |
| Flutter dev/prod configuration | `--dart-define-from-file=config/<env>.json`; production requires HTTPS | `sta_core_test.dart` |
| Inspect the original 80-page PDF | `ai_engine.inspection.dataset` → `docs/DATASET_INSPECTION.md` | `test_dataset_inspection.py` |
| Docker Compose | api, worker, redis, mongo (`local-db` profile, replica set) | `docker compose config` only |

## 4–6. Tests executed / passed / failed

| Suite | Command | Executed | Passed | Failed | Skipped |
|---|---|---|---|---|---|
| Python, all real services | `TEST_MONGODB_URI=…?replicaSet=rs0 TEST_MONGODB_STANDALONE_URI=… TEST_REDIS_URL=… DART_BIN=… pytest` | 60 | **60** | **0** | 0 |
| Python, no external services | `pytest` | 60 | 40 | 0 | 20 (each names the variable it needs) |
| Python, pointed at the standalone server | `TEST_MONGODB_URI=mongodb://…:27018 pytest` | 58 | 54 | 0 | 4 (transaction tests skip with "needs a replica set") |
| Dart `sta_core` unit | `dart run test/sta_core_test.dart` | 16 | **16** | 0 | — |
| Dart ↔ live backend, database up | inside `test_frontend_backend_contract.py` | 7 | **7** | 0 | — |
| Dart ↔ live backend, database down | same | 7 | **7** | 0 | — |
| Static | `pyflakes`, `compileall`, `dart analyze --fatal-infos` (sta_core), `docker compose config` | — | clean | 0 | — |
| Previous project v1.0.1 | `pytest` in `smart-timetable-ai/backend` | 81 | 77 | 0 | 4 (need `TEST_MONGODB_URI`) |

Python tests per file (60): dataset inspection 3 · API integration 5 · app 14 · config 16 · database unit 7 · MongoDB real 8 · transactions real 5 · frontend↔backend contract 2.

**Failures found during verification, all fixed** (none fixed by weakening a test or adding fake data):
1. Celery readiness always reported 0 workers. The probe used the default broker; it now uses the configured `REDIS_URL` (real worker test).
2. The contract test compared Dart `Set`s by identity, which always fails. This was a test bug; it now compares contents. The backend response was correct.
3. Earlier, in the first Phase 01 build: the 500 response lost its request id; a URI without a scheme gave a misleading error; a real `.env` with empty list values crashed. All covered by regression tests.

## 7. MongoDB operations verified (real MongoDB 8.0.23)

| Operation | Test |
|---|---|
| Connect, ping with latency, `server_info` | `test_connection_ping_and_server_info` |
| Insert (raw document checked in the collection) | `test_crud_insert_read_update_delete` |
| Read by id | same |
| Update (`$set`, `updated_at` advances, read back from the server) | same |
| Delete (twice: `True`, then `False`), document gone | same |
| find / count / sort / skip / limit | `test_find_count_sort_paginate` |
| Protected fields (`_id`, `user_id`, `created_at`) not updatable | `test_protected_fields_cannot_be_updated` |
| Unique index → `DuplicateDocument` | `test_unique_index_duplicate` |
| TTL index present; `$jsonSchema` validator rejects a bad document | `test_schema_indexes_validator_and_ttl` |
| 100 concurrent inserts, scoped counts | `test_concurrent_writes` |
| Transaction commit (two collections) | `test_commit_applies_all_writes` |
| Transaction rollback on error (pointer unchanged, no new version) | `test_failure_rolls_back_every_write` |
| Isolation: uncommitted writes invisible outside the transaction | `test_uncommitted_writes_are_invisible_outside_the_transaction` |
| Standalone server refuses transactions with a clear error | `test_standalone_server_refuses_transactions_clearly` |
| Full CRUD through the HTTP API | `test_db_selftest_crud_through_api`, Dart contract test |
| Script against the configured `.env` | `python backend/scripts/check_mongodb.py` (exit 0; exit 1 with a clear reason when unreachable) |
| Clean-up | every test database (`sta_p01_*`) dropped; none left on either server |

**Not verified here:** MongoDB Atlas itself (no Atlas credentials in this environment). The code uses the same driver path, and `mongodb+srv` TLS is covered by a unit test. Run `TEST_MONGODB_URI="mongodb+srv://…" pytest -m mongodb` to verify it on your cluster.

## 8. Frontend–backend integration verified

- **Verified live:** `tests/integration/test_frontend_backend_contract.py` starts real `uvicorn` servers and runs `sta_core/test/backend_contract_test.dart` over real HTTP. Responses are decoded with **`decodeApiResponse()`, the same function the Flutter `ApiClient` calls**; only the transport differs (dart:io vs Dio). Both scenarios pass:
  - **Database up (7 tests):** liveness; request-id round trip (header and envelope); `ServerInfo`; readiness `ready` with MongoDB latency; real CRUD self-test; 404 → `ApiException(notFound)` with request id; 405 → `methodNotAllowed`; unsafe request id replaced.
  - **Database down (7 tests):** readiness returns 503 but the app can still read and display the `not_ready` body; the self-test maps to `ApiException(server, service_unavailable)` with a request id.
- **Not verified:** the Dio transport, the Riverpod providers and the widgets have **not been compiled or run** (no Flutter SDK). Every Flutter file parses. The analyzer, with `sta_core` resolved, attributes 0 errors to project code; all 275 reported errors come from the unavailable `flutter`, `riverpod`, `dio` and `go_router` packages. Three widget tests are written (`mobile_app/test/widget_test.dart`) for `flutter test`.

## 9. Security and user-isolation checks

| Check | Result |
|---|---|
| Secrets in the repository | none (scanned). `.env.example` has empty `JWT_SECRET` and `MONGODB_URI` without credentials (tested) |
| Weak or placeholder `JWT_SECRET` | rejected in production at startup (tested); 4,000 generated secrets accepted |
| MongoDB URI in logs and `/health/info` | password redacted (tested). In production, host and database name are hidden from `/health/info` (tested) |
| Production hardening | `/docs` and `/openapi.json` disabled, diagnostics endpoint 403, `*` CORS refused, JSON logs (tested + smoke run) |
| Error responses | no stack traces or internal messages (`test_validation_app_error_and_unhandled_errors`) |
| Request-id header injection | unsafe ids replaced (Python and Dart tests) |
| Repository owner scope | another user's documents cannot be read, updated, deleted or matched by widening the filter (real MongoDB) |
| Protected fields | `user_id` / `_id` / `created_at` cannot be changed through `update` |
| Mobile transport | HTTPS required for production builds (tested); cleartext only to `10.0.2.2` / `localhost`; no secrets in the app |
| Docker | API runs as non-root user `app`; MongoDB port bound to 127.0.0.1 |
| **Not yet applicable** | Authentication, JWT ownership checks, rate limiting and upload validation belong to later phases (02, 03). The `/system/db-selftest` endpoint is unauthenticated **in development only** |

## 10. Remaining limitations

1. **The Flutter app has not been compiled and no APK has been built.** The Flutter SDK cannot be downloaded in this environment. Expect possible small API-version fixes on first `flutter analyze` (e.g. `CardThemeData` requires a recent Flutter; the pubspec requires ≥ 3.27).
2. **Docker images were not built or started** (no Docker daemon). Only `docker compose config` was validated.
3. **MongoDB Atlas was not contacted**; local MongoDB 8.0.23 (a replica set, like Atlas) was used.
4. Product features (auth, extraction, matching, versions, share intent, notifications, assistant) are **not part of Phase 01**. They exist in the separate v1.0.1 code and will be rebuilt in this structure phase by phase.
5. The dataset is **V-4 dated 2026-10-05**; the master prompt describes V-3 dated 2026-09-21.

**Verdict:** every Phase 01 item that can be executed here has been executed against real services and passes. The items in this section are the only unverified parts. Phase 02 has not been started.
