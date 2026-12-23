# Phase 04 — Document classification and validation

**Bottom line.** Every shared file now goes through a ten-step validation pipeline before it can be used. Only a document that really is a university class timetable is marked **valid**. Unrelated files are **invalid**, shown with the required "Invalid Timetable File" wording and a specific reason. Anything in between is **uncertain** and is never activated automatically.

Tested against real services: the supplied 80-page COMSATS PDF, 29 dataset files (positive, negative and ambiguous), real MongoDB 8.0.23 (replica set and standalone), Redis, a real Celery worker, real HTTP, Dart and tesseract OCR 5.3.4.

**Not verified:**
- The Flutter screens have not been compiled; there is no Flutter SDK here.
- The Docker image change (adding tesseract) has not been built; there is no Docker daemon.
- The negative and ambiguous datasets are synthetic. Real-world files may reveal cases they don't cover (§10).

Phase 03's strict verification was not done: you asked for Phase 04 directly.

## Status by part
| Part | Status |
|---|---|
| Ten-step pipeline `ai_engine/classification` (MIME → integrity → text → tables → classification → indicators → semester/version → batch/section → confidence → decision) | **Implemented and tested** |
| PDF text and OCR of scanned pages, XLS/XLSX/CSV cells, image OCR (incl. rotated labels and sideways photos) | **Implemented and tested** (tesseract present here) |
| Datasets: real positive plus derived files; synthetic negatives (assignments, book, invoice, fee challan, result card, article, general Excel, random images, unrelated CSV, academic calendar); ambiguous files | **Built and tested**, reproducible byte-for-byte |
| Backend: validation starts after upload, live progress, retry, cancel-wins, stale-run recovery, Celery or in-process | **Implemented and tested** (real worker included) |
| Critical safety: invalid or uncertain documents change nothing else | **Tested** with a whole-database snapshot; the activation gate is tested |
| Dart client: validation model, statuses, exact wording, retry, polling | **Implemented and tested** (unit tests plus 20 live scenarios) |
| Flutter: validation progress, success, invalid document, uncertain, failed, Retry | **Implemented, not compiled**. Parses, and partial analysis shows no unresolved app-defined names; 3 widget tests written, not run |
| Docker image with tesseract | **Written, not built** |

## 1. Files created
| Area | Files |
|---|---|
| AI engine | `ai_engine/classification/{__init__,report,filecheck,extract,structure,indicators,classifier,pipeline,evaluate}.py` (`filecheck.py` moved from `backend/app/modules/uploads/validation.py`, which now re-exports it) |
| Datasets | `ai_engine/datasets/build_datasets.py`, `ai_engine/datasets/__init__.py`, `ai_engine/datasets/manifest.json`, `ai_engine/datasets/positive/` (10 files), `negative/` (15), `ambiguous/` (5) |
| Backend | `backend/app/modules/uploads/processing.py` (claim, run, dispatcher, activation gate) |
| Tests | `tests/ai_engine/test_classification.py` (69), `tests/uploads/test_validation_api.py` (22) |
| Docs | `docs/PHASE_04_REPORT.md`, `docs/CLASSIFICATION_EVALUATION.md` (generated) |

## 2. Files modified
| File | Change |
|---|---|
| `backend/app/modules/uploads/models.py` | Statuses `validating`, `validated`, `needs_review` (plus existing ones); `validation`, `validation_progress`, `validation_attempts`, `validation_started_at` / `_finished_at`, `validation_error` |
| `backend/app/modules/uploads/schemas.py` | `ValidationOut` (decision, confidence, activatable, title, message, reason, evidence, steps, semester, version, date, institution, sections …), progress, exact `INVALID_TITLE` / `INVALID_MESSAGE` |
| `backend/app/modules/uploads/router.py` | Validation starts after upload; duplicate of a never-finished check restarts it; **`POST /uploads/{id}/validate`** (retry, 20/h) |
| `backend/app/modules/uploads/validation.py` | Re-exports the AI engine's file check |
| `backend/app/main.py` | `ValidationDispatcher` on `app.state`; drains in-process validations on shutdown |
| `backend/app/workers/celery_app.py` | `uploads.validate` task; `sender_for(broker)` so the API sends to its own configured Redis |
| `backend/app/core/config.py`, `.env.example` | `OCR_ENABLED`, `VALIDATION_CONCURRENCY`, `VALIDATION_TIMEOUT_SECONDS` |
| `database/indexes.py` | `uploads` validator: new statuses, `validation`, `validation_attempts` |
| `backend/requirements.txt`, `requirements-dev.txt`, `backend/Dockerfile` | openpyxl, xlrd, Pillow, numpy, opencv-headless, pytesseract; reportlab/xlwt for datasets; `tesseract-ocr` in the image |
| sta_core: `uploads/uploads.dart`, `api_session.dart` | `UploadStatus` with wire names, `ValidationInfo`, `ValidationProgress`, `ValidationCopy` (exact texts, 10 steps), `validateUpload`, `waitForValidation` |
| sta_core tests: `uploads_test.dart`, `upload_contract_test.dart` | Validation parsing; live: verified timetable with progress, fee challan refused plus retry, ambiguous needs review, re-check rules |
| Flutter: `features/share/share_screens.dart`, `features/home/home_screen.dart`, `test/widget_test.dart` | Validation screen (progress, success, invalid, uncertain, failed, Retry, Share another file, Discard); status labels; 3 widget tests |
| `tests/uploads/test_uploads_api.py`, `conftest.py`, `write_samples.py`, `tests/integration/*` | New uploads start as `validating` (intended Phase 04 change, see §6); `settle()` waits for background validation; contract and cross-language checks extended |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/openapi.json` (19 paths) | Usage, validation flow, API |

## 3. Features implemented — the pipeline
| # | Step | What it does |
|---|---|---|
| 1 | MIME validation | Extension, reported MIME and content signature must agree (Phase 03 rules, now part of the engine) |
| 2 | File integrity | Structural checks plus **actually opening** the file (PyMuPDF / openpyxl / xlrd / Pillow). Password-protected PDFs, damaged bodies, decompression bombs and tiny images are refused |
| 3 | Text extraction | PDF text lines with positions (scanned pages are OCR'd, max 5); spreadsheet cells as (column, row); images by tesseract, with orientation correction and a rotated pass for vertical weekday labels |
| 4 | Table detection | Finds a table whose two axes are **weekdays and class times**, from token positions in both orientations; also drawn or detected grid lines |
| 5 | Document classification | Weighted evidence for assignment, book, invoice, fee challan, result card, exam date sheet, academic calendar, general spreadsheet, image without text, unrelated document |
| 6 | Timetable indicators | Weekdays (incl. reversed rotated text and abbreviations), time slots (AM/PM inference, plausibility), subjects, course codes, rooms/labs, teachers, institution, "timetable" headings |
| 7 | Semester / version | "Fall-2026", "Revised 'V-4" / "Version 3" / "RV-5", document date, institution and campus, title. The file name is used only to fill a missing version, and is marked `version_source: filename` |
| 8 | Batch / section | CUI sections (BCS-FA26-1A …), programs, batches; generic "Section A", "BSCS 3rd semester". Registration numbers are kept apart |
| 9 | Confidence | Explainable points (weekdays 0.20, time slots 0.20, weekday×time table 0.20, subjects 0.10, rooms, teachers, institution, heading, sections) minus a penalty for another document type |
| 10 | Decision | **valid** needs confidence ≥ 0.75 **and** ≥ 3 weekdays, ≥ 2 time slots, a table structure, academic content (subjects, or teachers and rooms) and no strong other-type evidence. **invalid** below 0.40 or a clear other type. Otherwise **uncertain**. Every decision carries a reason |

Each step reports `passed / warning / failed / skipped` with a detail line and timing. After a failure in steps 1–2 nothing more is read from the file. The pipeline itself has no database access.

**Lifecycle.** After `POST /uploads` the upload is claimed atomically and moves to `validating`. Each step writes progress, and the result is written only while the upload is still in the same attempt, so a cancel or newer retry always wins. The outcomes:
- `validated`: valid.
- `needs_review`: uncertain.
- `invalid`.
- `failed`: the check itself broke (server problem or timeout). This is never a verdict on the file and can always be retried.

A validation abandoned for more than 10 minutes can be reclaimed. With `CELERY_ENABLED` the worker runs it; otherwise it runs in the API process (2 at a time by default).

**Critical safety.** An invalid or uncertain document never replaces an active timetable, deletes versions, cancels reminders or touches another user's data:
- Validation writes only to its own upload document, matched by id, owner and attempt.
- `ensure_activatable()` is the single gate for the timetable phase: only `validated` with decision `valid` passes.
- The safety test seeds an active timetable (V-3), versions and scheduled reminders for two users. It then uploads an invalid challan, an uncertain schedule, a random image and a stock CSV, retries and cancels one, and compares a full snapshot of every collection. Everything except those uploads is byte-identical.

**Frontend.**
- **Progress:** the ten steps tick off live.
- **Success:** institution, semester, version, date, sections and confidence; it states that nothing was changed yet.
- **Invalid:** exactly "Invalid Timetable File" / "This file cannot be used to generate your timetable. Please share your official university timetable." plus **Reason:**, Details (evidence and step results), **Retry**, Share another file, and Discard.
- **Uncertain:** reason, Retry, Share another file; "this file was not used".
- **Failed:** Retry.

## 4–6. Tests executed / passed / failed
| Suite | Executed | Passed | Failed | Skipped |
|---|---|---|---|---|
| Python, all real services (replica set, standalone, Redis + Celery worker, Dart, tesseract) | 305 | **305** | 0 | 0 |
| … of which Phase 04 (engine 69, validation API 22, cross-language 1) | 92 | **92** | 0 | 0 |
| Python uploads + auth + database on the **standalone** MongoDB | 185 | **179** | 0 | 6 (replica-set-only and Redis tests) |
| Python, no external services | 305 | 166 | 0 | 139 (need MongoDB / Redis / Dart) |
| Dart unit (sta_core 24 + uploads 17) · Kotlin JUnit 21 | 62 | **62** | 0 | — |
| Dart live contracts: health 7+7, auth 17, **uploads 20** (incl. 4 Phase 04) | 51 | **51** | 0 | — |
| Static: pyflakes, compileall, `dart analyze --fatal-infos`, `dart format`, compose parses | — | clean | 0 | — |
| Flutter widget tests (10) · Flutter build · Docker build | **not run** (no Flutter SDK, no Docker daemon) | — | — | — |

**Evaluation** ([`CLASSIFICATION_EVALUATION.md`](CLASSIFICATION_EVALUATION.md), regenerated by a script):

| Set | valid | uncertain | invalid |
|---|---|---|---|
| Positive (11: full PDF, page extracts, screenshot, noisy phone photo, sideways photo, XLSX, CSV, XLS, another university's layout, 24-hour CSV) | **11** | 0 | 0 |
| Negative (15: 2 assignments incl. a scan, book, invoice, fee challan, result card, news article, sales XLSX, budget XLS, contacts CSV, stock CSV, landscape photo, shapes image, chat screenshot, academic calendar) | 0 | 0 | **15** |
| Ambiguous (5: exam date sheet, office meeting schedule, bus timetable, blank template, blurred photo) | **0** | 3 | 2 |

All **80 pages** of the real timetable are also valid one by one. The adversarial negatives (fee challan and result card) carry COMSATS, Fall 2026, a registration number and course codes, and are still invalid.

**Tests also cover:** empty, truncated, damaged-body and password-protected PDFs; Word documents (also renamed .xlsx); text files; an executable renamed .pdf; a tiny image; an empty spreadsheet. All are invalid with the right failing step and no further reading. Also covered: OCR switched off (an image becomes uncertain, never accepted or rejected); the version from the file name only when the content has none; datasets rebuilt byte-for-byte; time, weekday, version, semester, date and section units.

**Failures found while building, and fixed:**
1. **Celery misrouting (real bug):** the API sent tasks through the Celery app configured from the process environment, not the app's `REDIS_URL`. In the test, tasks went to Redis DB 0 while the worker listened on DB 15, so validations would silently never run. Fixed with `sender_for(settings.redis_url)`; covered by the real-worker test.
2. **Generality gaps found by harder cases I added:**
   - Abbreviated days were missed in spreadsheets: rows were fed as whole lines. Cells are now read one by one.
   - A sideways photo was misread: orientation is now chosen by readable-word count.
   - 5 of the 80 single pages (agriculture, English, education sections) were only uncertain, because their subjects weren't in the word list. The academic-content rule now also accepts teachers plus rooms.
   - Image weekday labels were printed vertically: rotated OCR words are mapped back to page coordinates.
3. The page title picked the footer; it now prefers the heading that carries the semester and revision.
4. Test-side corrections: the snapshot excluded GridFS file records but not their chunks; a lost worker log; the expected cleanup count. Phase 03 tests now expect `validating` instead of `received`: validation deliberately starts at once. A race-prone `POST`-vs-`GET` comparison now waits for validation.

## 7. MongoDB operations verified (real MongoDB 8.0.23)
- **Claim:** atomic `find_one_and_update` (allowed statuses, or `validating` older than 10 min) with `$inc validation_attempts`.
- **Progress:** per-step `update_one` filtered by `_id + user_id + status + attempt`.
- **Result:** conditional `find_one_and_update`; a late result after a cancel or newer retry matches nothing and is dropped (tested).
- **Failure:** the `failed` write is conditional too.
- Owner-scoped GridFS reads; validator accepts the new statuses and the `validation` object.
- The whole-database snapshot (every collection, GridFS included) proves validation writes nothing outside its own upload.
- Duplicate of a checked file: no second run, `validation_attempts` stays 1.
- The Celery worker connects with its own client and writes the same documents.

## 8. Frontend–backend integration verified
The live contract runs `ApiSession` (the app's client) over real HTTP:
- the real timetable is verified with forward-only live progress, Fall 2026, V-4, 2026-10-05, 79 sections and the 10 step keys;
- a fee challan is refused with the exact title and message and a "This looks like a fee challan" reason, then Retry gives the same verdict on attempt 2;
- an ambiguous schedule comes back `needsReview` and not activatable;
- re-checking a validated upload is refused, and another user gets 404.

The Python side then audits MongoDB, and `test_cross_language_rules.py` keeps the wording and step list identical between server and app. The Flutter widgets are **not** exercised; they were not compiled.

## 9. Security and user-isolation checks
- **Ownership:** retry, status and cancel are owner-scoped (404 otherwise), and validation reads only the owner's GridFS file.
- **Safety:** the whole-database snapshot test (§3); `ensure_activatable` rejects everything but `validated`/`valid`; the app also refuses to treat a stray `activatable: true` on a non-valid result as activatable.
- **Hostile files:** decompression bombs, zip bombs (from Phase 03) and encrypted PDFs; page, OCR and row/column caps; a 180 s time limit; CPU work off the event loop with bounded concurrency.
- **Conservative failures:** a server failure is `failed`, never `invalid`; without OCR an image is `uncertain`, never accepted.
- **No filename trust:** the file name never decides the type or validity.

## 10. Remaining limitations
1. **Flutter screens not compiled, widget tests not run, no APK; Docker image with tesseract not built.** Run `flutter analyze`, `flutter test` and `docker compose build` on your machine.
2. **Synthetic negatives.** Thresholds were checked against my own generated files plus the real timetable. Real assignments, challans or other universities' timetables may need tuning. Every decision is explainable, and `evaluate.py` re-runs the whole set.
3. **Uncertain means not used.** There is no "use it anyway" override; the master prompt allows "request clarification or reject safely", and user confirmation fits the extraction-preview phase.
4. **Borderline cases.** A headless 24-hour CSV timetable scores 0.76, just over the threshold. Exam date sheets and bus or meeting schedules are deliberately not accepted. OCR quality limits photos: the blurred photo is rejected with "share a sharper photo".
5. **Sections:** two COMSATS pages share the identifier BAG-FA23-7 (Agro / Soil Science), so 79 unique identifiers are reported. Extraction must keep the suffix.
6. **Languages:** English only (tesseract `eng`); Urdu timetables are not supported yet.
7. **Recovery:** if the API process stops mid-validation, the upload is reclaimable only after 10 minutes, via Retry.

Phase 05 has not been started.
