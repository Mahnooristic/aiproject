# Phase 05 — AI timetable extraction engine

**Bottom line.** A shared file that Phase 04 confirms as a valid timetable is now read, in the same background job, into validated structured JSON:
- sections, days and time slots;
- every class with subject, teacher, room, class type, source page and confidence;
- a lab printed over two slots is **one** record.

On the supplied 80-page COMSATS Vehari PDF (**V-4**; you approved V-4 instead of V-3), the digital extraction matches:
- a hand transcription of 7 pages: **75 of 75** records, in every field;
- an independent second extractor on **all 80 pages**: **856 of 856** records.

It reads the 80 pages in about 0.8 s. Scans and photos go through OCR and are less accurate (§3).

**Not verified, and not claimed:**
- **The Flutter app is not compiled and no APK exists.** There is no Flutter SDK or Android SDK here. The new screens parse with the Dart formatter, and 4 new widget tests are written but have not been run.
- **PaddleOCR, PP-StructureV3, Table Transformer and Qwen-VL were not used.** Their model downloads are blocked here (huggingface, bcebos and modelscope are unreachable) and there is no GPU. They exist only as optional adapters, which are **untested**. The working engine is PyMuPDF / pdfplumber / openpyxl / xlrd / pandas, plus OpenCV geometry and tesseract 5.3.4 OCR.
- The Docker image was not rebuilt; there is no Docker daemon. Its requirements file was updated.

## Status by part
| Part | Status |
|---|---|
| 14 modules in `ai_engine/extraction` (classification → PDF → Excel → CSV → image preprocessing → OCR → layout → table structure → understanding → faculty → sections → normalisation → validation → JSON) | **Implemented and tested** |
| Digital PDF text layer, OCR only for image-only pages and images | **Implemented and tested** (scanned PDF and photos included) |
| COMSATS layout: headings, group labels, enrolment, home rooms, Mon–Fri, slots, break column, merged cells, labs, 2-hour classes, empty periods | **Implemented and tested on all 80 pages** |
| Lab consolidation: merged cell → one record; identical adjacent lab cells → one record; never across the break | **Implemented and tested** (152 two-slot labs, 0 duplicates) |
| "Do not invent missing values" | **Tested**: a missing room or teacher is `null` with a warning |
| Background job (no blocking), per-module progress, `processing` → `extracted`, failures → `failed` with `failed_stage` | **Implemented and tested** (in-process and real Celery worker) |
| `GET /uploads/{id}/preview` (all sections, one section), owner-only | **Implemented and tested** |
| Shared result per file content, released with the last referencing account | **Implemented and tested** |
| Dart client: summary, extraction progress, preview models, `getPreview` | **Implemented and tested** (unit and live) |
| Flutter: extraction progress, summary card, preview screen with section picker | **Implemented, not compiled** |

## 1. Files created
| Area | Files |
|---|---|
| Engine | `ai_engine/extraction/{__init__,models,sources,layout,normalize,understanding,spreadsheet,validate,pipeline,adapters,export,evaluate}.py` |
| Backend | `backend/app/modules/uploads/extraction.py` (the `extracted_timetables` repository, summary, release) |
| Flutter | `mobile_app/lib/features/preview/preview_screen.dart` |
| Tests | `tests/ai_engine/test_extraction.py` (28), `tests/ai_engine/gold/comsats_v4_pages.json`, `tests/ai_engine/reference_pdfplumber.py`, `tests/uploads/test_extraction_api.py` (11), `mobile_app/packages/sta_core/test/extraction_test.dart` (5) |
| Docs | `docs/EXTRACTION_EVALUATION.md` (generated), this report |

## 2. Files modified
| File | Change |
|---|---|
| `uploads/processing.py` | Extraction chained after a valid validation (`extract()`), progress, cached reuse, failure stage; `is_activatable` / `ensure_activatable` allow validated / processing / extracted only with decision valid, and an extracted result must have passed its checks |
| `uploads/models.py`, `schemas.py`, `router.py`, `service.py` | Upload fields `extraction_id`, `extraction`, `extraction_progress`, `extraction_error`, `failed_stage`; `ExtractionOut`, `PreviewOut`; preview endpoint; cancel releases the result |
| `auth/service.py` | Account deletion releases extraction results only that user referenced |
| `database/indexes.py` | `extracted_timetables` validator and indexes; `uploads.extraction_id` index and validator fields |
| `core/config.py`, `.env.example` | `EXTRACTION_ENABLED`, `EXTRACTION_TIMEOUT_SECONDS` (1500) |
| `workers/celery_app.py` | Task time limit 1800 s (an 80-page scan takes ~9 min of OCR) |
| `backend/requirements.txt` | `pdfplumber`, `pandas`; optional engines listed as comments |
| sta_core `uploads.dart`, `api_session.dart`, `route_policy.dart` | Extraction models, preview models, `getPreview`, `/preview` route, 30-minute polling limit |
| Flutter `share_screens.dart`, `app_router.dart` | 14-module progress, summary card, "View the timetable", extraction failure text |
| Phase 04 tests (`test_uploads_api.py`, `test_validation_api.py`), contract tests | A valid upload now ends `extracted`, not `validated` (the lifecycle continues), plus new preview assertions |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/openapi.json` (20 paths) | Usage, flow, API |

## 3. Accuracy (measured; full detail in `docs/EXTRACTION_EVALUATION.md`)
| Input | Reference | Result |
|---|---|---|
| Digital PDF, 80 pages | Hand transcription of pages 1, 7, 15, 23, 44, 52, 76 (read from the rendered page images) | **75/75** records identical in day, start, end, subject, room, teacher, type and annotations; section id, enrolment and home rooms identical on all 7 pages |
| Digital PDF, 80 pages | Independent pdfplumber TableFinder extractor (`tests/ai_engine/reference_pdfplumber.py`, separate field split and lab rule) | **856/856** records identical |
| 80 pages rendered at 200 dpi → image path (OCR) | Digital result of the same page | Records found 856/856, plus 1 extra record. Exact match: time 99.9 %, subject 95.6 %, room 94.2 %, teacher 95.1 %, class type 99.4 %. Headings 80/80. 6.5 s per page |
| Image-only scanned PDF (pages 1, 23, 52) | Digital | 37/37 found; subject, room and teacher each 94.6 % exact |
| Phone photo (tilted, noisy), sideways photo, screenshot | Digital | All classes found and all times right. Subject exact: 87.5 % (phone photo), 100 % (sideways photo), 75 % (screenshot) |
| XLSX and CSV (all 80 sections exported and re-read) | Digital | **80/80** sections identical for each format |
| Personal XLSX / CSV / XLS datasets | Printed content | 13 classes each; the lab printed in two cells becomes one record |

Notes on the digital PDF:
- It has 856 records: 178 labs (152 two-slot labs recorded once: 132 from merged cells, 20 joined from identical split cells), 141 two-hour (extended) classes, 150 teachers and 45 rooms.
- Validation passed with 0 errors.

The OCR errors are real character misreads, for example "kills" for "Skills", "Anmed" for "Ahmed", and a room glued to the subject.

## 4–6. Tests executed / passed / failed
| Suite | Executed | Passed | Failed |
|---|---|---|---|
| Full Python suite (real MongoDB 8.0.23 replica set and standalone, Redis, real Celery worker, Dart contract runs) | 344 | **344** | 0 |
| of which new: engine `test_extraction.py` | 28 | 28 | 0 |
| of which new: API `test_extraction_api.py` | 11 | 11 | 0 |
| Dart sta_core unit: `sta_core_test` 24, `uploads_test` 17, `extraction_test` 5 | 46 | 46 | 0 |
| Live Dart upload contract (in the Python suite), now with extraction and preview | in suite | ✓ | 0 |
| Kotlin JVM tests (unchanged Android code) | 21 | 21 | 0 |
| Flutter widget tests (4 new) | not run (no Flutter SDK) | — | — |
| Static: pyflakes, compileall, `dart analyze` (no issues), `dart format` (sta_core) | — | clean | — |

During one full run, the Dart **auth** contract test failed once: a verification email was not yet in the outbox while the 9-minute OCR evaluation was using both CPUs. It passed alone and in the next full run (344/344). This looks like a timing sensitivity under heavy load in that existing test. I did not change it.

The v1.0.1 project at `/home/claude/smart-timetable-ai` is unchanged (verified with `diff -rq`).

## 7. MongoDB operations verified
- Claim → validated → processing → extracted. Every write is filtered by id, owner, status and attempt, so a cancel between the two stages stores nothing.
- `extracted_timetables` documents use `_id = sha256:engine_version`. They are written idempotently with `$setOnInsert`, and the validator is applied.
- A second user sharing the same file reuses the stored result (`reused: true`, one document).
- Account deletion: the result stays while another user's upload references it, and is deleted with the last reference.

## 8. Frontend–backend integration
- The live Dart contract test uploads the real PDF. It then:
  - follows validation and extraction to `extracted`;
  - reads the summary (80 sections, 856 classes, 152 two-slot labs);
  - opens the preview (80 sections, the slots, and BCS-FA26-1A with one Friday lab from 13:30 to 16:30);
  - checks a group-label section with a space in its id ("BAG-FA23-7 Soil S"), an unknown section (404) and another user (404).
- The Celery test runs validation and extraction in a separate worker process; the API process runs nothing.

## 9. Security and isolation
- The preview is owner-only (another user gets 404; no token gets 401).
- Shared results hold no user id. They are reachable only through the user's own upload of identical bytes.
- An invalid file is never extracted.
- Extraction cannot change the Phase 04 verdict. A result that fails its own checks is not activatable.

## 10. Known limitations (honest)
1. **Heavy models not used.** As stated at the top, PaddleOCR, PP-StructureV3, Table Transformer and Qwen-VL could not be loaded here. `adapters.py` uses them only if they are installed, and that path is untested.
2. **OCR accuracy** is about 95 % per field on clean 200-dpi scans, and lower on poor photos (screenshot subjects 75 %). OCR records carry lower confidence and the app says to check them. Each confidence is the mean tesseract word confidence of the cell.
3. **Two-hour classes ("2Hrs", "2H", "2Cr")** keep the printed slot time, with a warning. The PDF does not say how the extra time is placed, so it is not invented.
4. **Identical adjacent non-lab cells** (Fahm-e-Quran-I on pages 44, 46, 67, 68 and 70) stay as two records with a warning. Only labs are joined, as specified.
5. **OCR corrections are narrow and specific to this kind of document:**
   - "-ll" → "-II";
   - a teacher-name word starting with lowercase "l" → "I";
   - "UI" → "Ul";
   - mixed-case "cSs-5" → "CS-5";
   - lowercase noise after a section heading is dropped;
   - a glued group label ("SoilS") is split.
   Unit tests check that they leave clean text unchanged.
6. **Other layouts.** Tested: the COMSATS grid, personal spreadsheets (days down or across), a 24-hour CSV, and another university's compact PDF (the room stays inside the subject text, as printed). Unusual layouts may need new rules.
7. **Performance.** OCR runs at about 6.5 s per page on 2 CPUs, so an 80-page scan takes about 9 minutes in the background (the timeout is 25 minutes). Digital PDFs take about a second.
8. **No device or APK testing.** The Flutter screens are not compiled, and Android sharing from real apps is still untested on a device (see Phase 03).

Phase 06 has not been started.
