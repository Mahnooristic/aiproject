# Phase 02: Authentication and user profiles (implementation and verification report)

Every result below was produced in the build environment against **real services**: MongoDB 8.0.23 as a single-node replica set (27017) and as a standalone (27018), Redis 7, real `uvicorn` servers and the Dart SDK 3.14.3. No mocks, fake responses or hardcoded data are used in the backend or the contract tests. The Flutter widget tests use a recorded transport and need the Flutter SDK, so they were not run.

## 1. Files created

| Area | Files |
|---|---|
| Backend core | `backend/app/core/{clock,security,email,ratelimit,deps}.py` |
| Auth module | `backend/app/modules/auth/{models,schemas,service,router}.py`, `backend/app/modules/users/router.py` (+ `__init__.py` files) |
| Tests (Python) | `tests/auth/{conftest,test_registration,test_sessions,test_codes,test_profile_isolation,test_security_unit}.py` |
| sta_core (pure Dart) | `lib/src/api_session.dart`, `lib/src/auth/{models,validators,token_store,route_policy}.dart`, `lib/src/http/transport.dart`, `test/auth_contract_test.dart`, `test/support/io_transport.dart` |
| Flutter app | `lib/core/network/dio_transport.dart`, `lib/core/auth/secure_token_store.dart`, `lib/core/permissions/notification_permission.dart`, `lib/features/auth/{auth_controller,register_screens,login_screen,forgot_password_screen,reset_password_screen,verify_email_screen}.dart`, `lib/features/onboarding/onboarding_screens.dart`, `lib/features/profile/profile_screen.dart`, `lib/features/settings/settings_screen.dart`, `lib/shared/widgets/form_widgets.dart` |
| Docs | `docs/PHASE_02_REPORT.md`, regenerated `docs/openapi.json` |

## 2. Files modified

| File | Change |
|---|---|
| `backend/app/core/config.py` | Auth, email and rate-limit settings. `JWT_SECRET` is now required in **every** profile (tokens are signed). Production requires `EMAIL_BACKEND=smtp` |
| `backend/app/main.py` | Mounts `/auth/*` and `/users/*` |
| `database/indexes.py` | Indexes and `$jsonSchema` validators for `users`, `student_profiles`, `faculty_profiles`, `refresh_tokens`, `password_reset_tokens`, `verification_tokens`; `PERSONAL_COLLECTIONS` registry |
| `database/repository.py` | `DuplicateDocument.fields` names the violated unique key |
| `tests/conftest.py`, `tests/backend/test_config.py`, `tests/integration/test_frontend_backend_contract.py` | Memory email and no rate limit in tests; production test configs include SMTP; new config tests; new live auth contract test |
| `mobile_app/pubspec.yaml`, `AndroidManifest.xml` | `flutter_secure_storage`, `shared_preferences`, `permission_handler`; `POST_NOTIFICATIONS` permission |
| `mobile_app/lib/core/network/providers.dart`, `core/router/app_router.dart`, `features/{splash,home,system}/…` | ApiSession-based providers, auth route guards, session restore, permission prompt |
| `mobile_app/lib/core/network/api_client.dart` | **Removed.** Replaced by `DioTransport` + sta_core `ApiSession` (one decoding / auth path, tested live) |
| `sta_core/lib/sta_core.dart`, `test/sta_core_test.dart`, `test/_harness.dart` | Exports; validator and route-policy tests; async harness helpers |
| `.env.example`, `config/*.env` | New authentication and email variables |

Phase 01 functionality is preserved: all Phase 01 tests still pass (60 of the 129), and the v1.0.1 project is unchanged.

## 3. Features implemented

**Endpoints** (paths exactly as in the master prompt):

| Endpoint | Behaviour |
|---|---|
| `POST /auth/register/student` | Full name, registration number, university email, username, department, program, batch, section (optional for single-section batches), password, confirm password, **terms acceptance** (required; version and time stored). Registration number cross-checked against batch and program (`SP25-BCS-001`). User and profile created **atomically** (transaction; manual compensation on a standalone server). Sends a verification code |
| `POST /auth/register/faculty` | Full name, employee ID, department, university email, username, password, confirm password |
| `POST /auth/login` | Username **or** email; generic error; `remember_me` |
| `POST /auth/refresh` | Rotation: every use issues a new refresh token. Replaying a used token revokes its whole family (`refresh_token_reused`) |
| `POST /auth/logout` | Ends this device's session, or all devices (`all_devices: true`); idempotent |
| `POST /auth/verify-email`, `POST /auth/resend-verification` | 6-digit code, 30 min, 5 attempts, single use, one active code per account. Verify returns only a message (no account data); an already-verified or unknown address answers exactly like a wrong code. Emails are sent after the response (background task) and a mail outage never fails the request |
| `POST /auth/forgot-password`, `POST /auth/reset-password` | 6-digit code, 15 min, 5 attempts. Reset ends every session and also verifies the email |
| `GET /users/me` | Profile with a student or faculty section |
| `PUT /users/me` | Full name, department, and (students only) program, batch, section. Identity fields are rejected. A CUI registration number fixes batch and program (`SP25-BCS-001` → SP25, BCS); edits that contradict it are rejected |
| `PUT /users/me/password` | Requires the current password; the full password policy applies, including "must not contain your username or email name" (also on reset). Ends every other session and returns a fresh session for this device |
| `DELETE /users/me` | Requires the password. Deletes the user and every personal collection (atomically) |

**Security design.** Argon2id (m=64 MiB, t=3, p=4) · HS256 JWT access tokens (15 min) with `iss`, `aud`, `type`, `jti` and a `token_version` that is bumped on password change or reset · opaque refresh tokens stored as SHA-256 (30 days with "Remember me", 24 h without) · HMAC-peppered one-time codes · dummy hash verification for unknown users (no timing oracle) · identical answers for unknown emails (no enumeration) · rate limits (Redis-backed when `REDIS_URL` is set): login 10 per 5 min per IP and per account, register 10/h, forgot/resend 5/h, verify/reset 10 per 15 min · one application clock for all expiry checks.

**MongoDB.** `users` (unique `email`, `username`), `student_profiles` (unique `registration_number`, unique `user_id`), `faculty_profiles` (unique `employee_id`, unique `user_id`), `refresh_tokens` (unique `token_hash`, TTL), `password_reset_tokens` and `verification_tokens` (unique `user_id`, TTL). Identity fields are stored normalised (email and username lower-case, registration number and employee ID upper-case), so the unique indexes are effectively **case-insensitive**. Strict `$jsonSchema` validators enforce roles, enums, the batch pattern, an Argon2id hash prefix, lower-case email and the hash length.

**Flutter.** Screens: Onboarding, Role selection, Student registration (all fields + terms dialog), Faculty registration, Login (Remember me), Forgot password, Reset password, **Verify email**, Profile (view and edit; identity fields read-only), Settings (notification permission, change password, log out, log out on all devices, delete account, about). Behaviour:
- **Validation:** forms check input with sta_core `Validators`, which mirror the backend rules. Server field errors (422) are shown under the matching field.
- **Routing:** router guards come from the tested `authRedirect` policy. Signed-out users see public screens only; unverified users can only reach Verify email; verified users never return to the auth screens.
- **Session storage:** `SecureTokenStore` uses the Android Keystore and persists only with "Remember me". Otherwise the session lives in memory and closing the app signs the user out.
- **Notification permission:** `POST_NOTIFICATIONS` is requested via `permission_handler` only **after sign-in and email verification**, from an explanatory card on Home or from Settings (which also opens Android settings if it was permanently denied). **No reminders are scheduled** in this phase.

## 4–6. Tests executed / passed / failed

> **Superseded by the strict verification:** the figures below are from the original Phase 02 delivery (129 tests). After verification there are **139** Python tests, all passing; see [`PHASE_02_VERIFICATION.md`](PHASE_02_VERIFICATION.md).

| Suite | Executed | Passed | Failed | Skipped |
|---|---|---|---|---|
| Python, all real services (`TEST_MONGODB_URI` replica set, `TEST_MONGODB_STANDALONE_URI`, `TEST_REDIS_URL`, `DART_BIN`) | 129 | **129** | 0 | 0 |
| Python auth suite on the **standalone** MongoDB (non-transactional registration and deletion) | 66 | **66** | 0 | 0 |
| Python, no external services | 129 | 47 | 0 | 82 (need MongoDB / Redis / Dart; each names the variable) |
| Dart `sta_core` unit tests (validators, route policy, envelope, session map, …) | 24 | **24** | 0 | — |
| Dart **auth contract** against the live backend (inside pytest) | 17 | **17** | 0 | — |
| Dart health contract, database up / down | 7 + 7 | **14** | 0 | — |
| Static: pyflakes, compileall, `dart analyze --fatal-infos`, `docker compose config` | — | clean | 0 | — |
| Flutter widget tests (4, `mobile_app/test/widget_test.dart`) | **not run (no Flutter SDK)** | — | — | — |

Python auth tests by file: registration 23 · sessions 14 · codes 9 · profile and isolation 15 · security primitives 5.

**Coverage of the requested areas:**

| Requested | Tests |
|---|---|
| Registration | both roles stored correctly (raw MongoDB checked); normalisation; every required field; 11 validation cases incl. terms, password policy, batch, regno/batch mismatch, unknown fields; email-domain allow-list |
| Duplicates | email, username and registration number (case-insensitive), employee ID, email across roles; **no orphan user** after a failed duplicate (atomicity, on both MongoDB types) |
| Login | username or email; generic error for wrong password / unknown user / unknown email; unverified login flag; `last_login_at`; rate limit 429 |
| Logout | single device; all devices; idempotent; Dart client clears local tokens |
| Password reset | full flow (sessions ended, old password rejected, new accepted); single use; expiry; weak password rejected; also verifies email; no enumeration; codes stored hashed |
| Email verification | correct code; wrong code; attempt lockout; expiry; resend replaces the code; per-account codes |
| Profile update | student fields, clearing the section, faculty fields, wrong-role fields rejected, 8 identity fields rejected, validation |
| Token expiration | access token expiry (401 `token_expired`); refresh token expiry; transparent refresh in the app (live); clock-skew reactive refresh (live); token "from the future" rejected |
| Unauthorized access | 8 forged or invalid token types × 4 protected endpoints (no header, wrong scheme, garbage, forged signature, wrong audience, refresh token as access, wrong type, `alg: none`); a validly signed token with a mismatched role is refused |
| Isolation | separate identities; client-supplied ids ignored or rejected; one user's changes, password change and logout never affect another; another user's refresh token cannot log a user out |

**Failures found during Phase 02 and fixed** (no test weakened, no fake data):
1. PyJWT checked `nbf`/`iat` against the system clock while expiry used the app clock (two sources of time). All time checks now use the app clock, with 30 s skew tolerance, and a "token from the future" regression test was added.
2. MongoDB validator regexes were double-escaped (would have rejected valid emails). Fixed and verified.
3. A nonsensical unauthenticated-request line in `ApiSession` was fixed before the first run.
4. Four Phase 01 production-config tests failed on the new, correct "production requires SMTP" rule. The test helper now supplies SMTP for production configs, and the rule has its own test.
5. Test wiring: two schema tests lacked the app fixture; the contract server first refused a 3 s token TTL (minimum 5 s by design) and the test now uses 5 s.

## 7. MongoDB operations verified (real MongoDB 8.0.23)
- Inserts into `users` and profiles in **one transaction** (replica set) or with compensation (standalone); duplicate rollback leaves 0 orphans.
- Unique-index violations mapped to the offending field (`keyPattern`).
- Atomic `find_one_and_update` for refresh-token claiming (reuse detection) and code attempt counting.
- `$inc` of `token_version`; `update_many` revocation of token families.
- `update_one(upsert)` with `$set` + `$setOnInsert: {_id}` for one active code per account (the earlier `replace_one` failed on the second code; see PHASE_02_VERIFICATION.md); TTL indexes on every token collection.
- Atomic multi-collection deletion of an account.
- The server's `$jsonSchema` validator rejects a document with a plaintext password, an upper-case email or an invalid role.

## 8. Frontend–backend integration verified
`tests/integration/test_frontend_backend_contract.py::test_auth_flows_of_the_app_against_live_backend` starts a real backend (real MongoDB, file email outbox, 5 s access tokens) and runs `sta_core/test/auth_contract_test.dart`. That test uses the **same `ApiSession` class the Flutter app uses**, with `dart:io` in place of Dio. All 17 pass:
- **Registration:** register; duplicate → `conflict` naming the field; invalid → `validation` with field details; wrong password → `invalid_credentials` with nothing stored.
- **Sign-in:** verify email with the emailed code; login with "Remember me" (30-day refresh token).
- **Token lifecycle:**
  - The access token expires, the next call **refreshes transparently** and rotates the refresh token.
  - Replaying the old refresh token is detected by the server, and the device session then ends cleanly (`sessionEnded` fires).
  - **5 concurrent requests after expiry share one refresh.** A double refresh would trigger the server's theft detection, so this test would catch it.
  - With a wrong device clock, the server's 401 `token_expired` triggers one reactive refresh and a retry.
- **Account management:** profile update (identity field rejected); a second account is a separate identity; password change keeps this device signed in and ends the other session; logout clears device and server; forgot and reset with the emailed code; faculty registration and login; account deletion (other account intact).

Not verified: the Dio transport, secure storage, `permission_handler` and the widgets, because they **have not been compiled** (no Flutter SDK). All Flutter files parse. The analyzer, with `sta_core` resolved, attributes no errors to project code: of 1,038 errors, 1,023 are unresolved Flutter, Riverpod, Dio, GoRouter, secure-storage and permission symbols, and the other 15 are `const` lists of Flutter constants (`AutofillHints.*`, `Icons.*`) that cannot be constant while Flutter is unresolved. I inspected each of those lines by hand.

## 9. Security and isolation checks
JWT ownership only (`current_user` resolves the account from the token's `sub`, `token_version` and role); request bodies with `id`, `user_id`, `role`, `email`, `email_verified` or `password_hash` are rejected (`extra="forbid"`); query-string ids are ignored; passwords and codes are never stored or logged in plaintext (raw documents checked); refresh tokens stored only as hashes; generic login error and no account enumeration; rate limiting; token-family revocation on reuse; every session ended on password change or reset; strict validators; production refuses weak `JWT_SECRET`, non-SMTP email and `*` CORS.

## 10. Remaining limitations
1. **The Flutter app has not been compiled and no APK has been built** (no Flutter SDK here). Run `flutter analyze` and `flutter test` first on your computer; plugin API versions may need small fixes.
2. Email delivery over SMTP was not exercised (the code path is written; tests use the memory and file backends). Configure `SMTP_*` and register once to verify.
3. Changing the email address or username is not offered: they are identity fields. Changing them safely would need re-verification, which can be added later.
4. Verification uses typed 6-digit codes; deep-link verification can be added with the share-intent phase.
5. MongoDB Atlas itself and Docker were not run here (see Phase 01).

**Verdict:** every Phase 02 requirement that can be executed here passes against real services. The strict verification ([`PHASE_02_VERIFICATION.md`](PHASE_02_VERIFICATION.md)) found and fixed one functional bug and four security/consistency gaps. Phase 03 has not been started.
