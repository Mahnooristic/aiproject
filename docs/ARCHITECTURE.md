# Architecture (Phase 01 foundation)

## Repository layout

```
smart_timetable_ai/
├── mobile_app/                 Flutter app (Android)
│   ├── lib/
│   │   ├── main.dart           validates build config, ProviderScope
│   │   ├── app.dart            MaterialApp.router (Material 3 light/dark)
│   │   ├── core/config/        APP_ENV / API_BASE_URL from --dart-define
│   │   ├── core/network/       Dio ApiClient (envelope unwrapping, X-Request-ID) + Riverpod providers
│   │   ├── core/router/        GoRouter (routes registry)
│   │   ├── core/theme/         Material 3 theme
│   │   ├── features/           splash, home, system status
│   │   └── shared/widgets/
│   ├── packages/sta_core/      pure-Dart core: environment, API envelope, decodeApiResponse(), ApiException, health models
│   ├── config/                 development.json / production.json (--dart-define-from-file)
│   ├── android/                Gradle (Kotlin DSL), manifest, MainActivity.kt, network security config
│   └── test/                   Flutter widget tests
├── backend/
│   ├── app/
│   │   ├── main.py             create_app(): logging, middleware, error handlers, lifespan (DB connect)
│   │   ├── core/               config (pydantic-settings), logging, middleware, errors
│   │   ├── schemas/common.py   ApiResponse[T], ErrorBody, Page[T], ApiSchema
│   │   ├── routers/health.py   /health, /health/ready, /health/info, /system/db-selftest
│   │   ├── services/infra.py   Redis ping, Celery worker ping
│   │   └── workers/celery_app.py  Celery app + system.ping task
│   ├── scripts/                check_mongodb.py, generate_secret.py
│   ├── Dockerfile              (build context = repository root)
│   └── requirements*.txt
├── ai_engine/
│   ├── models.py               Pydantic base models (TimeSlot, DocumentMeta, ExtractedSession, ...)
│   ├── inspection/dataset.py   structural survey of a timetable PDF
│   └── datasets/               CUI Central Timetable (Revised V-4) Fall-2026, 80 pages
├── database/
│   ├── connection.py           MongoManager (PyMongo Async, Atlas-ready, ping, redacted URI)
│   ├── base_model.py           MongoModel / OwnedModel (id ↔ _id, UTC timestamps)
│   ├── repository.py           generic CRUD with enforced owner scope (+ session= for transactions)
│   ├── transactions.py         run_in_transaction() (replica set / Atlas), supports_transactions()
│   └── indexes.py              collection names, index + $jsonSchema registry, ensure_schema()
├── tests/                      backend/, database/, ai_engine/
├── config/                     development.env / production.env profiles
├── docker-compose.yml  .env.example  pyproject.toml  README.md
```

## Runtime view

```mermaid
flowchart LR
    subgraph Phone["Android"]
        UI["Flutter UI<br/>GoRouter · Riverpod"] --> AC["ApiClient (Dio)<br/>X-Request-ID · envelope → ApiException"]
    end
    AC -- "HTTPS JSON" --> MW["RequestContextMiddleware<br/>request id · timing · access log · 500 envelope"]
    subgraph API["FastAPI (backend/app)"]
        MW --> R["Routers<br/>/health · /auth · /uploads · /timetable ..."]
        R --> REPO["database.Repository<br/>(owner-scoped CRUD)"]
        R -.-> AI["ai_engine<br/>(extraction in a later phase)"]
        EH["Error handlers<br/>AppError · validation · HTTP"] -.-> MW
    end
    REPO --> M[("MongoDB Atlas<br/>MONGODB_URI")]
    R --> RD[("Redis<br/>REDIS_URL")]
    RD --> W["Celery worker"]
```

## Conventions established in Phase 01

| Concern | Convention |
|---|---|
| Response shape | Every endpoint returns `{"success", "data", "error", "meta": {"request_id", "timestamp"}}`. Errors use `error.code` (snake_case), `error.message` and `error.details[{field, message, type}]` |
| Errors | Raise `AppError` subclasses (`NotFoundError` 404, `ConflictError` 409, `UnauthorizedError` 401, `ForbiddenError` 403, `ServiceUnavailableError` 503). Validation → 422 `validation_error`. Anything unhandled → 500 `internal_error` without internal details, plus the request id |
| Request ids | Clients may send `X-Request-ID` (8–64 safe chars). Otherwise one is generated. It is returned in the header, in `meta.request_id` and in every log line |
| Logging | JSON lines in production (`ts, level, logger, msg, request_id, …extras`), readable text in development. One access-log line per request. Health probes are only logged on failure |
| Configuration | Environment variables / `.env` via pydantic-settings. Real environment variables override `.env`. `Settings.check()` lists every problem at startup (missing `MONGODB_URI`, weak `JWT_SECRET`, Celery without Redis, `*` CORS in production) |
| Database ids | String UUID hex in `_id` (`MongoModel.id`), with timezone-aware UTC `created_at` / `updated_at` |
| Ownership | Personal documents extend `OwnedModel` (`user_id`). Repositories accept `scope={"user_id": …}`, which is merged into every query and cannot be overridden by the caller's filter |
| Schema | Collections, indexes and `$jsonSchema` validators are registered in `database/indexes.py` and applied idempotently at startup |
| Transactions | Multi-document changes (e.g. replacing a user's timetable) run inside `run_in_transaction()`. This needs a replica set: Atlas always has one, and the local Docker MongoDB runs as `rs0` |
| API paths | Unprefixed, exactly as in the master prompt (`/auth/...`, `/uploads`, `/timetable/me/...`). `API_PREFIX` exists only for deployments that need one |
| Response decoding (mobile) | `sta_core.decodeApiResponse()` is the only decoder; `ApiClient` (Dio) only transports. It is verified against a live backend by the contract test |
| Mobile config | `APP_ENV` and `API_BASE_URL` come from `--dart-define-from-file=config/<env>.json`. Production builds must use HTTPS. No secrets in the app |
| Mobile errors | The UI only handles `ApiException` (kind, code, message, requestId, details) from `sta_core` |

## Authentication (Phase 02)

```mermaid
sequenceDiagram
    participant App as Flutter app (sta_core ApiSession)
    participant API as FastAPI /auth, /users
    participant DB as MongoDB
    App->>API: POST /auth/login {login, password, remember_me}
    API->>DB: users (Argon2id verify) · refresh_tokens insert (sha256)
    API-->>App: access JWT (15 min, token_version) + refresh token (30 d / 24 h)
    App->>API: GET /users/me  (Bearer access)
    Note over App: access expires (or server says token_expired)
    App->>API: POST /auth/refresh {refresh}   (single flight)
    API->>DB: atomically mark used, issue a new token in the same family
    API-->>App: new access + new refresh
    Note over API: replay of a used refresh → revoke the whole family
```

| Rule | Where |
|---|---|
| Identity comes only from the JWT (`sub` + `token_version` + `role` checked against the account) | `core/deps.py::current_user` |
| Password change or reset → `token_version += 1` and all refresh tokens revoked | `modules/auth/service.py` |
| Registration and deletion are atomic (transaction, or compensation on a standalone server) | `service._atomic` |
| One routing policy for the app (signed out / unverified / verified) | `sta_core/lib/src/auth/route_policy.dart` |
| Tokens on the device: Keystore, persisted only with "Remember me" | `mobile_app/lib/core/auth/secure_token_store.dart` |

## Android share flow (Phase 03)

```mermaid
sequenceDiagram
    participant S as Sending app (WhatsApp / Files / Drive / Gallery)
    participant K as MainActivity + ShareImporter (Kotlin)
    participant F as Flutter (ShareController, screens)
    participant A as FastAPI /uploads
    participant M as MongoDB (uploads + GridFS)
    S->>K: ACTION_SEND / SEND_MULTIPLE / VIEW with content:// URI + temporary read grant
    K->>K: refuse file:// and own-app URIs; precheck name / MIME / size
    K->>K: stream copy to files/shared_incoming (0600), SHA-256, size cap, content sniffing
    K-->>F: EventChannel "batch" (or getPending after a cold start / login)
    F->>F: signed out -> Login, unverified -> Verify email, then receive screen
    F->>A: multipart POST /uploads (JWT, client_sha256), progress, cancel
    A->>A: auth + verified + rate limit BEFORE reading the body; body cap while streaming
    A->>A: content-based type check + integrity; per-user duplicate (SHA-256)
    A->>M: GridFS content (metadata.user_id) + uploads document (status "received")
    A-->>F: 201 (or 200 duplicate) -> processing screen polls GET /uploads/{id}
    F->>K: delete private copy
```

| Rule | Where |
|---|---|
| Formats, MIME types and the 25 MB limit are identical in backend, Kotlin, Dart and the manifest | `tests/integration/test_cross_language_rules.py` |
| The type comes from the content (magic bytes), never from the name or the reported MIME | `uploads/validation.py`, `ShareRules.kt` |
| Duplicate detection is per user and race-free (sparse unique `dedupe_key`) | `database/indexes.py`, `uploads/service.py` |
| Rejected files are never stored; cancel deletes the content; account deletion purges GridFS | `uploads/service.py`, `auth/service.delete_account` |
| Pending shared files survive logout and process death, but explicit logout discards them | `PendingShareStore`, `AuthController.logout` |

## Document validation (Phase 04)

```mermaid
flowchart LR
    U[POST /uploads] -->|claim, attempt n| V[validating]
    V -->|10 steps in ai_engine.classification| D{decision}
    D -->|valid| OK[validated<br/>activatable]
    D -->|uncertain| NR[needs_review<br/>never auto-activated]
    D -->|invalid| INV[invalid<br/>'Invalid Timetable File' + reason]
    V -->|server error / timeout| F[failed]
    F & NR & INV -->|POST /uploads/id/validate| V
    OK -.->|ensure_activatable: the only gate| T[timetable phase]
```

| Rule | Where |
|---|---|
| The pipeline is pure (bytes in, report out) and has no database access | `ai_engine/classification/pipeline.py` |
| Validation writes only its own upload, filtered by id + owner + attempt; a cancel or newer retry wins | `uploads/processing.py` |
| Only `validated` + decision `valid` can be activated | `processing.ensure_activatable` |
| Server failure is `failed` (retryable), never `invalid`; without OCR images are `needs_review` | `processing.run`, `classifier.decide` |
| Same wording and steps in server and app | `tests/integration/test_cross_language_rules.py` |

## Timetable extraction (Phase 05)

```mermaid
flowchart LR
    OK[validated] -->|same background job| P[processing]
    P -->|14 modules in ai_engine.extraction| R{result}
    R -->|stored once per sha256 + engine version| X[(extracted_timetables)]
    R --> E[extracted<br/>summary on the upload]
    P -->|engine error / timeout| F[failed<br/>failed_stage = extraction]
    E -->|GET /uploads/id/preview| APP[app preview]
```

| Module | Implementation |
|---|---|
| Classification | Phase 04 report reused (`classification=`), `ExtractionRefused` unless `valid` |
| PDF | PyMuPDF text layer + vector rules; pdfplumber edges as fallback; pages with < 25 characters go to OCR |
| Excel / CSV | openpyxl (merged ranges), xlrd (`formatting_info`), pandas (delimiter sniffing) |
| Image preprocessing | EXIF, upright detection (90/180/270), scale, Hough deskew + projection-profile deskew, normalise |
| OCR | tesseract (word boxes); PaddleOCR adapter if installed (untested) |
| Layout / table | ruled-grid detection (header band with times, weekday rows, verticals per row → merged cells); positional fallback |
| Understanding | per-cell fields (subject / room / teacher) from font size and spacing; lab = "Lab" in the subject; lab split over two cells joined only when subject, room and teacher are identical |
| Faculty / sections | title-aware teacher parsing (department in brackets); section heading parser (group labels, enrolment) |
| Validation | duplicates, times on the slot grid, consecutive slots, break crossing, overlaps, missing fields (warnings) |
| JSON | Pydantic `ExtractionResult` (round-tripped through its schema) |

| Rule | Where |
|---|---|
| The engine is pure (bytes in, `ExtractionResult` out) | `ai_engine/extraction/pipeline.py` |
| Missing room / teacher stay `null`, with a warning; nothing is invented | `understanding.cell_lecture` |
| A shared result holds no user data and is deleted when no upload references it | `uploads/extraction.py` |
| Extraction never changes the Phase 04 verdict; an extraction that fails its checks is not activatable | `processing.is_activatable` |

## Personal timetable matching (Phase 06)

```mermaid
flowchart LR
    X[(extracted_timetables<br/>shared, no user data)] -->|read only| M{match for THIS user}
    P[profile: programme, batch, section,<br/>registration no., department / full name, aliases] --> M
    M -->|matched| D[draft<br/>personal copy]
    M -->|needs_confirmation| C[user chooses among candidates] --> D
    M -->|not_found| N[message: what the timetable lists]
    D -->|edit subject / room / teacher| D
    D -->|confirm: one transaction| ACT[active<br/>previous active -> superseded]
    D -->|cancel| CAN[cancelled<br/>active unchanged]
```

| Rule | Where |
|---|---|
| Student: programme AND batch required; the section letter must be printed; several fits or a caveat means the user chooses | `ai_engine/matching/student.py` |
| Faculty: alias or exact normalised name (department breaks ties) is matched; similar names are only offered; employee id is not used | `ai_engine/matching/faculty.py`, `names.py` |
| A draft can only be built from the user's own extracted upload and from keys the matcher offered | `timetables/service.create_draft` |
| Every query is scoped by `user_id`; another user's timetable is a 404 | `timetables/service.py` |
| At most one active timetable per user: unique partial index plus a transaction for the swap | `database/indexes.py`, `service.confirm` |
| Edits change the personal copy only, never the shared extraction | `service.edit_session` |

## Timetable version management (Phase 07)

```mermaid
flowchart LR
    U[upload processed] --> REG[(timetable_versions<br/>per user: file, semester, version,<br/>date, hash, fingerprint, status)]
    D[draft] --> CHK{compare with THIS user's active}
    CHK -->|duplicate / same content| NO[Keep Current / Cancel only]
    CHK -->|new version| ASK[Replace / Keep Current / Cancel]
    CHK -->|older / different semester / unknown| ASK2[Replace needs an explicit flag]
    ASK --> TX
    ASK2 --> TX
    subgraph TX [one transaction, user_id-scoped]
      A1[archive old] --> A2[activate new] --> A3[lectures] --> A4[dashboard] --> A5[cancel old reminders] --> A6[schedule new] --> A7[registry]
    end
```

| Rule | Where |
|---|---|
| Content fingerprint = sections and classes; never the filename, bytes or confidence | `ai_engine/versioning.py` |
| Ordering: semester first, then version number, then printed date; otherwise "unknown" (never guessed) | `versioning.classify` |
| Activation needs transactions; any failure rolls back all 7 steps | `timetables/activation.py` |
| Every write is filtered by the user's id; another user's data is never read for a decision | `activation.py`, `versions.py` |
| One reminder per class, 30 minutes before; a two-slot lab is one class | `activation.reminder_docs` |

## Mobile app (Phase 08)

```mermaid
flowchart TB
    subgraph Shell [bottom navigation: StatefulShellRoute]
      H[Home: student / faculty dashboard] --- W[Timetable: Mon–Fri time grid]
      W --- AS[Assistant] --- N[Alerts] --- P[Profile]
    end
    H --> L[Lecture details]
    W --> L
    W --> D[Daily timetable]
    SH[Share from another app] --> UP[Upload] --> PR[Processing: validation, AI, version detection]
    PR -->|invalid| INV[Invalid document]
    PR --> PV[Extraction preview]
    PR --> M[Match] --> RV[Review / edit] --> RP[Version replacement: Replace / Keep / Cancel]
```

| Rule | Where |
|---|---|
| Screens hold no sample data: every value comes from the API through `sta_core` | `features/*`, `timetable_providers.dart` |
| View logic that matters is plain Dart and unit-tested (grid layout, countdown, upload stages) | `sta_core/lib/src/app/` |
| Shared loading / error / empty states and one lecture card everywhere | `shared/widgets/` |
| Countdowns use the server clock (`server_time`) | `dashboard_screen.dart` |
| A two-slot lab is one block on the grid (height = duration) | `layoutDay` in `schedule.dart` |

## Lecture reminders (Phase 09)

```mermaid
flowchart LR
    ACT[activation / lead-time change] -->|one record per consolidated class, per user| REM[(reminders)]
    REM --> PLAN[GET /reminders/plan]
    PLAN --> SYNC[ReminderSync - sta_core]
    SYNC -->|MethodChannel| ENG[ReminderEngine - Kotlin]
    ENG --> AM[AlarmManager]
    AM --> RCV[ReminderReceiver] --> ENG
    BOOT[boot / clock / time-zone change] --> RS[ReminderRescheduleReceiver] --> ENG
    ENG --> N[notification: channel lecture_reminders]
```

| Rule | Where |
|---|---|
| One reminder per consolidated class; back-to-back lab slots merged (server and phone) | `activation.reminder_sessions`, `ReminderMath.consolidate` |
| Times in the university time zone, never in the past, a started class is never announced | `ReminderMath.next`, `ReminderEngine.onAlarm` |
| A sync touches only the given user's records; sign-out cancels only that user's | `ReminderEngine.sync` / `cancelUser`, `ReminderSync` |
| Decisions are plain Kotlin (JVM-tested); Android code is a thin adapter | `ReminderCore.kt` / `AndroidReminders.kt` |

## End-to-end testing (Phase 10)

`tests/e2e` drives the real Kotlin share importer and reminder engine (`DeviceHarness.kt`, test code) against the real backend and MongoDB, so a single test crosses every layer: WhatsApp file → `ShareImporter` → `POST /uploads` → validation → extraction → matching → draft → confirm → `GET /reminders/plan` → `ReminderEngine` → alarm → notification. Only Android system services are stood in for.

## Planned phases
Delivered: 01 foundation · 02 authentication and profiles · 03 Android share intent and secure upload · 04 document classification and validation · 05 timetable extraction engine · 06 personal timetable matching · 07 timetable version management · 08 complete Flutter frontend · 09 lecture reminders and the assistant · 10 integration, end-to-end tests and final delivery.
Still to come: building the APK and verifying it on a real device (installation, share sheet, notifications, reboot, display): see `docs/BUILD_APK.md` and `docs/REAL_DEVICE_TEST_PLAN.md`.
