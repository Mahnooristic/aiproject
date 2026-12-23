# Phase 02 — Strict verification (authentication and user profiles)

**Scope.** I checked Phase 02 against the master prompt, the Phase 02 brief and the Phase 01 foundation by reviewing every auth code path and re-running every suite against **real services**: MongoDB 8.0.23 (single-node replica set on 27017 and standalone on 27018), Redis 7, real `uvicorn` servers and Dart SDK 3.14.3. Nothing was mocked, stubbed or hardcoded to make a test pass, and no existing assertion was weakened. Where an assertion changed, it now checks **stricter** behaviour (details in §2).

**Baseline.** The working tree was byte-identical to the delivered `smart_timetable_ai_phase02.zip`. The first run gave *126 passed, 2 failed, 1 skipped*. The two failures were the Redis tests (Redis had stopped in the build environment) and the skip was the standalone test (its URI was not set). With Redis restarted and every service configured, the delivered code gave **129 / 129**.

The review then found **one functional bug that the existing tests had masked** and **four security/consistency gaps**, all now fixed with regression tests:

| # | Severity | Finding | Fix |
|---|---|---|---|
| B1 | **Bug** (500 error) | Issuing a **second** one-time code for an account crashed with 500 (`_id` is immutable): every *resend verification* while a code was pending and every *forgot password* after the first one. The existing resend test never checked the status code, and its `if first != second` guard silently skipped the assertion | `update_one` upsert with `$set` + `$setOnInsert: {_id}`. Two regression tests; **both fail on the old code** (checked by temporarily restoring it) |
| F1 | Security (information disclosure) | `POST /auth/verify-email` (unauthenticated) returned **200 with the full profile for any code** once an address was verified. Anyone could read a user's name, username and registration number by email and confirm that the account exists | Returns only `{"message": "email verified"}`. A verified or unknown address fails exactly like a wrong code (`invalid_code`). The app reloads the profile via the authenticated `GET /users/me` |
| F2 | Security (policy gap) | Change password and reset password skipped the rule "must not contain your username or email name", which registration enforces | Policy applied with the account's username and email. On reset it runs **before** the code is consumed, so a rejected password does not burn the code or an attempt. Unknown emails still get the generic `invalid_code` |
| F3 | Data consistency | Registration requires batch and program to match a CUI registration number (`SP25-BCS-001`), but `PUT /users/me` let a student change them afterwards (e.g. to FA24/BSE) | Same rule on update (422, `registration_mismatch` per field, nothing partially applied). Free-form registration numbers can still change batch and program |
| F4 | Robustness / enumeration | A mail-server failure turned registration into a 500 *after* the account was created, and made forgot/resend slower (or fail) only for real accounts | Delivery runs after the response (FastAPI `BackgroundTasks`) through `deliver_email`, which logs and never raises. Tested with an SMTP port nobody listens on: registration 201, forgot/resend identical for real and unknown addresses |
| F5 | Test gap | `require_role` and `verified_user` had no tests, and Redis-backed rate limiting was untested | Tests added (role 403 / 200 / 401; unverified 403 `email_not_verified`; 5×200 then 429 through Redis, counters in Redis with TTL, shared by an independent client) |

## 1. Files created
| File | Purpose |
|---|---|
| `tests/auth/test_hardening.py` | 6 tests: F2 (change and reset password policy, code not burned, unknown email generic), F4 (live SMTP outage), F5 (role / verified dependencies, Redis rate limiting) |
| `docs/PHASE_02_VERIFICATION.md` | This report |

## 2. Files modified
| File | Change |
|---|---|
| `backend/app/modules/auth/service.py` | B1 code upsert; F1 `verify_email` returns nothing and treats verified/unknown as invalid; F2 `_enforce_password_policy` in change and reset; F3 regno consistency on update (validated before any write); F4 `deliver_email` / `_dispatch` (background, never raises) for registration, resend and forgot; module logger |
| `backend/app/modules/auth/router.py` | `verify-email` responds with `MessageOut`; `BackgroundTasks` on register, resend and forgot; unused import removed |
| `tests/auth/test_codes.py` | Verification test now asserts **no account data** in the response and the DB state; new disclosure regression test (verified and unknown addresses give identical answers); resend test asserts status 200, a new email and one stored code (no silent skip); new repeated-forgot regression test |
| `tests/auth/test_profile_isolation.py` | Student update test uses a change consistent with the registration number (the old test changed SP25-BCS to FA24/BSE, the inconsistency F3 removes); new mismatch test (3 cases, nothing partially applied) and free-form regno test |
| `mobile_app/packages/sta_core/lib/src/api_session.dart` | `verifyEmail` returns `Future<void>` |
| `mobile_app/lib/features/auth/auth_controller.dart` | After verifying, reloads the profile with `me()` |
| `mobile_app/packages/sta_core/test/auth_contract_test.dart` | Live test: replaying a code on a verified address → `invalid_code`; `/users/me` shows `emailVerified` |
| `mobile_app/packages/sta_core/analysis_options.yaml`, `lib/src/auth/validators.dart` | Formatter width pinned to 120 (the code's existing style), so `dart format --set-exit-if-changed` is clean; one line re-wrapped |
| `docs/openapi.json` | Regenerated: only `/auth/verify-email` changed (response `ApiResponse[MessageOut]`); still 15 paths |
| `docs/PHASE_02_REPORT.md`, `README.md` | Endpoint behaviour updated, link to this report, test-database name `sta_p02_*` |

No Phase 01 file was changed. The Flutter app's `lib/` differs from the delivered version only in `auth_controller.dart`.

## 3. Features implemented (verified status)
| Phase 02 requirement | Status |
|---|---|
| Student fields incl. terms acceptance · faculty fields | Implemented, tested (raw MongoDB documents checked) |
| Registration · login (username or email) · logout (device / all) | Implemented, tested (Python and live Dart client) |
| Forgot / reset password · email verification | Implemented, tested; **B1, F1, F2 fixed** |
| JWT access tokens · refresh rotation with reuse detection · Remember me (30 d vs 24 h) | Implemented, tested (incl. 5 concurrent requests sharing one refresh, live) |
| Profile editing · password change · account deletion | Implemented, tested; **F2, F3 fixed** |
| Argon2id · collections `users`, `student_profiles`, `faculty_profiles`, `refresh_tokens`, `password_reset_tokens`, `verification_tokens` · unique indexes (regno, username, email) | Implemented, tested on real MongoDB |
| Flutter screens: Onboarding, Role selection, Student / Faculty registration, Login, Forgot, Reset, Profile, Settings (+ Verify email) | Source complete; **not compiled** (no Flutter SDK). Logic they rely on (`ApiSession`, validators, route policy) is tested in Dart |
| Notification permission via Android permissions at the right stage; no reminders scheduled | Implemented (after sign-in and verification); **not executed** (needs a device) |
| Separate identities; JWT ownership | Tested (§9) |

## 4–6. Tests executed / passed / failed
| Suite | Executed | Passed | Failed | Skipped |
|---|---|---|---|---|
| Python, all real services (`TEST_MONGODB_URI` replica set, `TEST_MONGODB_STANDALONE_URI`, `TEST_REDIS_URL`, `DART_BIN`) | 139 | **139** | 0 | 0 |
| Python auth + database suites on the **standalone** MongoDB as primary DB (non-transactional paths) | 96 | **91** | 0 | 5 (3 need a replica set, 1 needs the standalone variable, 1 needs Redis; each names the reason) |
| Python, no external services | 139 | 47 | 0 | 92 (need MongoDB / Redis / Dart) |
| Dart `sta_core` unit tests | 24 | **24** | 0 | — |
| Dart **auth contract** against the live backend (inside pytest) | 17 | **17** | 0 | — |
| Dart health contract, database up / down | 7 + 7 | **14** | 0 | — |
| Static: `pyflakes` (backend, database, ai_engine, tests), `dart analyze --fatal-infos` and `dart format --set-exit-if-changed` (sta_core), compose file parses (api, worker, redis, mongo) | — | clean | 0 | — |
| Flutter widget tests (4) · `flutter analyze` · APK build | **not run: no Flutter SDK** | — | — | — |

Python tests by file: registration 23 · sessions 14 · codes 11 · profile and isolation 17 · hardening 6 · security primitives 5 · Phase 01 (app 14, config 18, API integration 5, database unit 7, MongoDB real 8, transactions 5, dataset 3, contract 3) = 139.

**Failures during this verification and how they were resolved:**
1. 2 Redis tests failed: Redis had stopped in the environment. Restarted; no code change.
2. B1 surfaced when the new SMTP-outage test called resend after registration: real bug, fixed (above).
3. Test-authoring errors in the new tests, fixed in the tests: one used `ghost` in both the email and the password, which the policy correctly rejects; one used an async generator inside `all()`.

## 7. MongoDB operations verified (real MongoDB 8.0.23)
- Transactional insert of user + profile (replica set) and compensation on a standalone; no orphan after a duplicate, on both.
- Unique-index violations mapped to the offending field.
- **Upsert of one active code per account:** a repeated upsert keeps the same `_id`, replaces hash and expiry and resets `attempts` to 0 (asserted on the raw document).
- Atomic `find_one_and_update` for attempt counting and refresh-token claiming; `update_many` family revocation; `$inc token_version`.
- Rejected profile update leaves both `users` and `student_profiles` documents **unchanged** (compared field by field).
- Multi-collection account deletion; `$jsonSchema` validators; TTL indexes.
- Redis: rate-limit counters stored as `sta:rl:<name>:…` with TTL ≤ window + 1 s, visible to a second independent client.

## 8. Frontend–backend integration verified
The live contract test starts a real backend (real MongoDB, file email outbox, 5 s access tokens) and drives it with the **same `ApiSession` class the Flutter app uses** (`dart:io` transport instead of Dio). All 17 scenarios pass, now including the new `verify-email` contract: the call succeeds with no payload, a replay answers `invalid_code`, and `/users/me` reports the address verified. `openapi.json` matches the running API.

Flutter analysis with `sta_core` resolved: 987 analyzer errors, all caused by Flutter not being installed. 970 are unresolved Flutter, Riverpod, Dio, GoRouter, secure-storage, shared-preferences and permission symbols. The other 17 are `const` expressions built from Flutter constants (`Color`, `Icons.*`, `AutofillHints.*`), which can only be constant once Flutter resolves; I inspected each by hand. No error points at `sta_core` APIs, including the changed `verifyEmail`.

## 9. Security and user-isolation checks
- **Ownership from the JWT only:** `sub` + `token_version` + role; ids, roles and flags in request bodies are rejected (`extra=forbid`); query-string ids are ignored. 8 forged or invalid token kinds × 4 protected endpoints → 401; a correctly signed token with a mismatched role → refused.
- **No account data from unauthenticated endpoints** (F1, regression-tested: the response contains neither username, registration number nor name).
- **No enumeration:** identical answers for real and unknown emails on forgot, resend, verify and reset, **including during a mail outage** (F4).
- Password policy applied in every place a password is set (F2). Argon2id; passwords, codes and refresh tokens never stored in plaintext; codes HMAC-peppered, single use, 5 attempts.
- Every session ended on password change or reset; refresh-token reuse revokes the family.
- Role and verified-email guards tested (F5). Rate limiting tested in memory and **through Redis** (shared across instances).
- Isolation: separate identities; one user's profile edit, password change, logout or deletion never affects another (tested, including the other user's raw documents).

## 10. Remaining limitations
1. **The Flutter app has not been compiled, no widget test has run, and no APK has been built** (no Flutter SDK here). Run `flutter pub get`, `flutter analyze` and `flutter test` on your computer; plugin API versions may need small fixes.
2. Real SMTP delivery to an inbox was not exercised. The SMTP *failure* path is tested against a live closed port; configure `SMTP_*` and register once to confirm delivery.
3. MongoDB Atlas, Docker and an Android device were not available. Atlas behaves like the replica set tested here; the notification permission flow needs a device.
4. Accepted by design (documented, not bugs):
   - Duplicate registration names the conflicting field (needed for a usable form).
   - The per-account login limit can be triggered by others (lockout trade-off).
   - An access token stays valid for at most 15 minutes after logout.
   - Registration auto-login uses a remember-me session.
5. Email or username changes are not offered (identity fields). Verification uses typed codes rather than deep links.

**Verdict: Phase 02 verified.** All 139 Python tests, 24 Dart unit tests and 31 live Dart contract scenarios pass against real MongoDB and Redis. Phase 01 is preserved, the v1.0.1 project is byte-identical, and **Phase 03 has not been started**.
