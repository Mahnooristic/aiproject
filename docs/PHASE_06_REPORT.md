# Phase 06 — Personal timetable matching

**Bottom line.** After a timetable file has been validated and read (Phases 04–05), the app now matches it to the signed-in user, generates their personal timetable for review, and activates it only when they confirm.
- **Students** are matched to their section by programme, batch and section letter, checked against the registration number and the department. On the real 80-section COMSATS V-4 timetable, a matching profile finds **every one of the 80 sections**. Batch alone never matches.
- **Faculty** are matched to the teacher name(s) printed in the timetable, using normalised names, RapidFuzz, a character-trigram similarity, the department and aliases they confirmed earlier. Every uniquely printed teacher (more than 140 names) is matched from their own name. Similar names are only *offered*, never chosen automatically.
- **Isolation:** every personal timetable is a separate record owned by one user. The shared extraction is read but never changed. Another user's timetable answers 404.

**Not verified, and not claimed:** the Flutter screens are **not compiled**, the 5 new widget tests have **not been run**, and **no APK exists** (no Flutter or Android SDK here).

## Status by part
| Part | Status |
|---|---|
| Student matching (registration number, department, programme, batch, section) with useful no-match messages | **Implemented and tested** on all 80 real sections |
| Faculty matching (full name, department, confirmed aliases, normalised names, RapidFuzz, trigram embedding) | **Implemented and tested** on all real teacher names, plus constructed cases |
| Confirmation when several names or sections fit; never a guess | **Implemented and tested** |
| Personal timetable: daily and weekly schedule, subject, teacher, room, time, class type | **Implemented and tested** |
| Review before activation: confirm, edit (subject, room, teacher), cancel; active unchanged until confirm | **Implemented and tested** |
| User isolation and ownership checks; one active timetable per user enforced by the database | **Implemented and tested** |
| A two-slot lab is one session | **Tested** for students and faculty |
| Dart client and Flutter screens (match, review with edit dialog, active timetable, Home entry) | Dart **tested** (unit and live); Flutter **written, not compiled** |

## 1. How matching decides
**Students** (`ai_engine/matching/student.py`):
- **Matched:**
  - the profile's programme and batch exist in the timetable, the profile's section letter (or group label such as "Agro") is printed for exactly one section, and the registration number agrees; or
  - the profile has no letter and the timetable prints exactly one, unlettered section for that programme and batch.
- **Needs confirmation:**
  - several sections fit (for example no letter in the profile, or the group labels Agro / Soil S);
  - the profile says "A" but the timetable prints the batch without letters;
  - the registration number disagrees with the profile (for example FA25-BCS vs SP25).
  The user can choose only among the offered sections.
- **Not found:** the message says what the timetable *does* list. For example: "This timetable has no section C for BCS SP25. It lists BCS-SP25-4A, BCS-SP25-4B. If your section changed, update it in your profile."
- The department is a consistency check, for programmes whose department is certain. A mismatch gives a warning; it never blocks a match.

**Faculty** (`ai_engine/matching/faculty.py`, `names.py`):
- **Normalisation** removes titles (Dr, Prof, Mr, Ms, Engr), punctuation, case and spacing, and the bracketed or unbracketed department code. It unifies common spellings (Mohammad / Muhammed / Mohd → Muhammad, Yaseen → Yasin, Javeed → Javed and others) and the particles in "Zain Ul Abidin" / "Zain-ul-Abidin".
- **Similarity** (0–100) combines RapidFuzz token-sort, RapidFuzz token-set and the cosine of a character-trigram vector. Rare trigrams count more. A one-letter name in the timetable may stand for a full name ("M." = Muhammad?), which counts as *likely*, not certain.
- **Embeddings:** I implemented these as local character-trigram vectors. **No neural embedding model is used**, because model downloads are blocked here. The trigram vectors help with spelling variants; neural embeddings would add little for short personal names.
- **Matched:**
  - an alias the teacher confirmed before; or
  - exactly one printed name equal to the registered name after normalisation; or
  - several equal names where the department identifies one.
  In every case, no other printed name may be within one or two letters of it.
- **Needs confirmation:**
  - spelling variants and typos ("Rab Nawaaz");
  - initials ("Muhammad Imran Saeed" vs printed "M. Imran Saeed");
  - partial names ("Muhammad Imran" offers Dr. Muhammad Imran Khan and Dr. Muhammad Imran Qureshi);
  - same-name teachers the department cannot tell apart.
  A department mismatch lowers a candidate's rank but does not hide it. A teacher may tick several printed spellings of their own name. They are saved as aliases when the timetable is confirmed.
- **Not found** below 82 % similarity, with a message on how to fix the registered name.
- **The employee id is not a matching key.** The timetable does not print it, and the matcher has no parameter for it (a test checks this).

**A real ambiguous case:** the V-4 timetable prints two different teachers as "Dr. Muhammad Amjad", one in ES and one in Math. With department Mathematics the match is automatic. With any other department, or none, the user is asked to choose.

## 2. Personal timetable and lifecycle
- `POST /timetables/drafts` copies the matched sessions from the shared extraction into a `user_timetables` document owned by the user, with status `draft`. It refuses keys the matcher did not offer, and uploads that are not the user's own.
- For teachers, the same class taught to several sections at the same time is one session listing the sections, and overlapping classes are flagged.
- A lab over two slots is already one record in the extraction and stays one session. A test checks that no two consecutive sessions form one lab.
- **Review:**
  - The subject, room and teacher of a class can be edited. An empty room or teacher means "not printed".
  - Day and time cannot be edited, because they come from the official timetable.
  - Each edit keeps the original value, and editing back removes the mark.
- **Confirm** re-checks the upload's activation gate (Phases 04–05). In one transaction, the user's previous active timetable becomes `superseded` and the draft becomes `active`.
- **Cancel** marks the draft `cancelled`; the active timetable is unchanged.
- Creating a new draft cancels the user's older draft; it never touches the active one.
- A unique partial index guarantees at most one active timetable per user, even under races.
- `GET /timetables/active?day=Friday` returns the daily schedule; without `day` it returns the weekly one.

## 3. Files
| Created | |
|---|---|
| Engine | `ai_engine/matching/{__init__,models,departments,names,student,faculty,personal}.py` |
| Backend | `backend/app/modules/timetables/{__init__,models,schemas,service,router}.py` |
| Flutter | `mobile_app/lib/features/timetable/timetable_screens.dart` (match, review / active timetable, edit dialog) |
| Dart | `mobile_app/packages/sta_core/lib/src/timetables/timetables.dart`, `test/timetables_test.dart` |
| Tests | `tests/ai_engine/test_matching.py` (32), `tests/timetables/test_timetables_api.py` (12) |

| Modified | Change |
|---|---|
| `ai_engine/extraction/normalize.py`, `models.py` | **Bug fix found while matching:** "Nazish Malik HUM" and "Sadia Yaseen cs" kept the department inside the name. Unbracketed department codes are now split off. Engine version → `extractor-1.1`, so stored results are re-extracted |
| `database/indexes.py` | `user_timetables` and `faculty_aliases` validators and indexes (one active per user); both added to the personal collections deleted with the account |
| `backend/app/main.py`, `requirements.txt` | Router; `rapidfuzz==3.14.7` |
| sta_core `api_session.dart`, `route_policy.dart`, `sta_core.dart` | `getMatch`, `createDraft`, `getTimetable`, `getActiveTimetable`, `editSession`, `confirmTimetable`, `cancelTimetable`; routes `/match`, `/review`, `/timetable` |
| Flutter `share_screens.dart`, `home_screen.dart`, `app_router.dart`, `test/widget_test.dart` | "Create my timetable" after extraction; "My timetable" on Home; routes; 5 widget tests |
| `tests/integration/test_frontend_backend_contract.py`, `upload_contract_test.dart` | Live: match, draft, edit, cross-user 404s, confirm, active by day |
| `uploads/processing.py`, `tests/uploads/conftest.py` | `ValidationDispatcher.drain()` hardened (see the note below §4–6); the test helper waits at most 600 s |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/openapi.json` (30 paths) | Usage, flow, API |

## 4–6. Tests executed / passed / failed
| Suite | Executed | Passed | Failed |
|---|---|---|---|
| Full Python suite (real MongoDB 8.0.23 replica set and standalone, Redis, Celery worker, live Dart contract runs) | 388 | **388** | 0 |
| of which new: matching engine (`test_matching.py`) | 32 | 32 | 0 |
| of which new: timetable API (`test_timetables_api.py`) | 12 | 12 | 0 |
| Dart sta_core unit: `sta_core_test` 24, `uploads_test` 17, `extraction_test` 5, `timetables_test` 4 | 50 | 50 | 0 |
| Kotlin JVM tests | 21 | 21 | 0 |
| Flutter widget tests (5 new, 18 in total) | not run (no Flutter SDK) | — | — |
| Static: pyflakes, compileall, `dart analyze` (no issues), `dart format` | — | clean | — |

The cases you asked to test:

| Asked for | Covered by |
|---|---|
| Different sections | All 80 real sections each matched from their own profile; three students on one file get BCS-FA26-1B, BSE-FA25-3 and BCS-FA23-7D |
| Different batches | BCS section A in six batches gives six different sections; same batch with another programme |
| Faculty spelling variations | Titles, case, punctuation, Mohammad / Muhammad, Yasin / Yaseen, Javed / Javeed, Zain-ul-Abidin all match; typos and initials are offered, not chosen |
| Ambiguous names | The two real "Dr. Muhammad Amjad"; partial "Muhammad Imran"; constructed near-identical names "Ali Raza" / "Ali Razza" |
| No match | Students: missing section, batch or programme. Teachers: "John Smith", single first names. A draft is refused with the same message |
| Cross-user isolation | Another user gets 404 for get, edit, confirm and cancel, and cannot match or draft from someone else's upload; B's records are unchanged byte-for-byte after A confirms; lists show only one's own |
| Consolidated labs | One session per two-slot lab (152 merged and joined labs in the real data, the 20 joined from split cells included); never two consecutive sessions that are one lab |

Lifecycle checks:
- The active timetable stays the same through draft, edit and cancel.
- A newer draft cancels the older one.
- Confirm supersedes the previous active timetable.
- The database rejects a second active timetable.
- Confirm re-checks the activation gate.
- Account deletion removes the user's timetables and aliases.

**One hang, not reproduced.**
- In the first full run from a clean unzip, the suite hung in an existing Phase 04 test (`test_cancel_during_validation_discards_the_late_result`). A stack dump showed the test helper's `drain()` looping on background jobs that never left its set.
- The test passed 6 of 6 times alone, and in every other full run. I could not find the exact cause.
- `drain()` now drops finished jobs itself, waits with `asyncio.wait`, and takes a timeout. The tests use 600 s, so a stuck job now fails a test instead of blocking the run.
- With this change the suite passed 388 of 388 twice more from the clean unzip.
- If it recurs, it will show up as a failed test with a clear message.

The v1.0.1 project is unchanged (verified with `diff -rq`).

## 7. Known limitations
1. **No neural embeddings or translation of names** (§1). Very different spellings fall below the threshold and get "not found" with advice. This is a deliberate choice: an unrelated teacher is never offered.
2. **Department ↔ programme mapping** is listed only where it is certain (BCS, BSE, BBA, BAF, BEN, BTY, BES). For other programmes the department is not checked.
3. **Spelling table** covers common Pakistani name variants, not every spelling.
4. **Version management** (comparing versions, notifying about changes) is not part of this phase. Superseded timetables are kept as history only.
5. **Reminders** are not scheduled yet; that is a later phase.
6. **No device or APK testing:** the Flutter screens are not compiled.

Phase 07 has not been started.
