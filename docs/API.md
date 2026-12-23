# Smart Timetable AI - API reference

Generated from the application's OpenAPI schema (Smart Timetable AI API 0.1.0) by `backend/scripts/export_api_docs.py`; the machine-readable file is [`openapi.json`](openapi.json). Interactive docs: `/docs` (Swagger UI) and `/redoc` when `APP_ENV` is not production.

**Conventions**

* Every response is an envelope: `{"success": true, "data": ..., "error": null, "meta": {"request_id", "timestamp"}}`; errors have `success: false` and `error: {code, message, details}`.
* Authentication: `Authorization: Bearer <access token>` (JWT, 15 minutes). `POST /auth/refresh` exchanges the refresh token for a new pair (rotation; reusing an old one revokes the session family).
* "Owner" endpoints only ever see the signed-in user's data: another user's id answers 404.
* Times: ISO 8601 UTC; class times (`HH:MM`) are local to the university's time zone (Asia/Karachi).

## assistant

| Method | Path | Auth | Summary |
|---|---|---|---|
| POST | `/assistant/ask` | Bearer token | Ask. Answers from your own lecture records only; never another user's, never invented. |

## auth

| Method | Path | Auth | Summary |
|---|---|---|---|
| POST | `/auth/forgot-password` | public | Forgot Password |
| POST | `/auth/login` | public | Login |
| POST | `/auth/logout` | refresh token (body) | Logout |
| POST | `/auth/quick-start` | public | Quick Start |
| POST | `/auth/refresh` | refresh token (body) | Refresh |
| POST | `/auth/register/faculty` | public | Register Faculty |
| POST | `/auth/register/student` | public | Register Student |
| POST | `/auth/resend-verification` | public | Resend Verification |
| POST | `/auth/reset-password` | public | Reset Password |
| POST | `/auth/verify-email` | public | Verify Email |

## dashboard

| Method | Path | Auth | Summary |
|---|---|---|---|
| GET | `/dashboard` | Bearer token | Dashboard. Your active timetable at a glance: version, today's classes, next reminder, a version waiting for you. |
| GET | `/notifications` | Bearer token | Notifications. Your notifications: upcoming class reminders first, then timetable events (newest first). |
| GET | `/reminders` | Bearer token | Reminders. Your class reminder records (one per class, 30 minutes before it starts), soonest first; `next_fire_at` is |

## health

| Method | Path | Auth | Summary |
|---|---|---|---|
| GET | `/health` | public | Liveness |
| GET | `/health/info` | public | Info |
| GET | `/health/ready` | public | Readiness |

## profile

| Method | Path | Auth | Summary |
|---|---|---|---|
| DELETE | `/users/me` | Bearer token | Delete Me |
| GET | `/users/me` | Bearer token | Me |
| PUT | `/users/me` | Bearer token | Update Me |
| PUT | `/users/me/password` | Bearer token | Change Password |
| PUT | `/users/me/pin` | Bearer token | Change Pin. Quick-start accounts: a new PIN; every other phone is signed out. |

## reminders

| Method | Path | Auth | Summary |
|---|---|---|---|
| GET | `/reminders/plan` | Bearer token | Get Plan. The reminders your phone should schedule: one per class of your active timetable (a two-slot lab is one |
| GET | `/reminders/preferences` | Bearer token | Get Preferences |
| PUT | `/reminders/preferences` | Bearer token | Put Preferences. Reminders on/off and how many minutes before a class (default 30). Changes only your reminders. |

## system

| Method | Path | Auth | Summary |
|---|---|---|---|
| POST | `/system/db-selftest` | public (off in production) | Db Selftest |

## timetables

| Method | Path | Auth | Summary |
|---|---|---|---|
| GET | `/timetables` | Bearer token | List Timetables |
| GET | `/timetables/active` | Bearer token | Active |
| GET | `/timetables/aliases` | Bearer token | Aliases |
| DELETE | `/timetables/aliases/{alias_id}` | Bearer token | Delete Alias |
| POST | `/timetables/drafts` | Bearer token | Create Draft. Generates your personal timetable for review. Nothing is activated until you confirm it. |
| GET | `/timetables/history` | Bearer token | History. Your version history: the active timetable, archived ones and versions you chose not to use. |
| GET | `/timetables/match` | Bearer token | Match. Which section (student) or printed name (faculty) of this timetable is yours. Read-only. |
| GET | `/timetables/version-check` | Bearer token | Version Check. How a shared file relates to YOUR active timetable (before any timetable is generated from it). |
| GET | `/timetables/versions` | Bearer token | Version Registry. Version metadata of every timetable file you shared (newest first). |
| GET | `/timetables/{timetable_id}` | Bearer token | Get Timetable |
| POST | `/timetables/{timetable_id}/cancel` | Bearer token | Cancel |
| GET | `/timetables/{timetable_id}/comparison` | Bearer token | Comparison. Old and new version and the differences in your classes (fresh against your current active timetable). |
| POST | `/timetables/{timetable_id}/confirm` | Bearer token | Confirm. Replace Timetable: activates this draft for you only, atomically (archive old, activate new, lecture |
| POST | `/timetables/{timetable_id}/keep` | Bearer token | Keep Current. Keep Current: your active timetable stays; this version is recorded as declined. |
| PATCH | `/timetables/{timetable_id}/sessions/{session_id}` | Bearer token | Edit Session. Correct the subject, room or teacher of one class before confirming (times come from the timetable). |

## uploads

| Method | Path | Auth | Summary |
|---|---|---|---|
| GET | `/uploads` | Bearer token | List Uploads |
| POST | `/uploads` | Bearer token | Create Upload |
| GET | `/uploads/{upload_id}` | Bearer token | Get Upload |
| POST | `/uploads/{upload_id}/cancel` | Bearer token | Cancel Upload |
| GET | `/uploads/{upload_id}/preview` | Bearer token | Preview Upload. The timetable read from the file (Phase 05): all sections, and the lectures of `?section=` (or of the |
| POST | `/uploads/{upload_id}/validate` | Bearer token | Revalidate Upload. Retry: checks the stored file again (after a failed check, or for an uncertain / invalid result). |
