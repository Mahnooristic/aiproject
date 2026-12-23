# Phase 08 — Complete Flutter mobile frontend

**Bottom line.**
- **The app:** a complete Android app in Flutter 3, Dart, Material 3, Riverpod and go_router, with all 23 required screens.
  - **Navigation:** a bottom bar (Home, Timetable, Assistant, Alerts, Profile); it becomes a side rail on wide screens.
  - **Data:** every screen loads from the real FastAPI endpoints, and production screens contain no sample data.
- **Real static analysis — new in this phase.** I built an offline setup that analyses the whole app with the real Dart analyzer against the **Flutter 3.50.3 framework sources** and the app's dependencies, all fetched from GitHub. The result:
  - **0 errors and 0 warnings** in `lib/` and `test/`;
  - the only findings left are the deliberate `material.dart` deprecation (§5).
- **The analysis found 9 real compile errors in Flutter code from Phases 06–07**, which until now had only been syntax-checked. All are fixed.

**Not verified, and not claimed:**
- **No APK was built and the app has not been run.** The Flutter engine is not available (Flutter's storage and pub.dev are blocked here).
- **The 31 Flutter widget tests have not been run.** They are statically analysed with 0 errors.

The logic the screens depend on is in plain Dart and is executed in tests:
- the time-grid layout (a two-slot lab is one card);
- countdowns;
- the upload-workflow stages;
- all API models and requests.

## 1. Screens (all 23)
| # | Screen | Where | Data |
|---|---|---|---|
| 1 | Splash | `splash/splash_screen.dart` | restores the stored session (`GET /users/me`) |
| 2 | Onboarding | `onboarding/onboarding_screens.dart` | — |
| 3 | Role selection | `onboarding/onboarding_screens.dart` | — |
| 4 | Student registration | `auth/register_screens.dart` | `POST /auth/register/student` |
| 5 | Faculty registration | `auth/register_screens.dart` | `POST /auth/register/faculty` |
| 6 | Login | `auth/login_screen.dart` | `POST /auth/login` |
| 7 | Forgot password | `auth/forgot_password_screen.dart` | `POST /auth/forgot-password` |
| 8 | Reset password | `auth/reset_password_screen.dart` | `POST /auth/reset-password` |
| 9 | **Student dashboard** | `dashboard/dashboard_screen.dart` | `/users/me`, `GET /dashboard` |
| 10 | **Faculty dashboard** | same screen, faculty variant | same |
| 11 | Share / upload processing | `share/share_screens.dart` | upload, `GET /uploads/{id}`, `GET /timetables/version-check` |
| 12 | **Invalid document** | `share/invalid_screen.dart` | `GET /uploads/{id}`, retry / discard |
| 13 | Extraction preview | `preview/preview_screen.dart` | `GET /uploads/{id}/preview` |
| 14 | **Version replacement confirmation** | `timetable/replace_screen.dart` | `GET /timetables/{id}/comparison`, confirm / keep / cancel |
| 15 | **Daily timetable** | `timetable/schedule_screens.dart` | `GET /timetables/active` |
| 16 | **Weekly timetable** | `timetable/schedule_screens.dart` | `GET /timetables/active` |
| 17 | **Lecture details** | `timetable/schedule_screens.dart` | `GET /timetables/active` |
| 18 | Version history | `timetable/timetable_screens.dart` | `GET /timetables/history` |
| 19 | **Notifications** | `notifications/notifications_screen.dart` | **new** `GET /notifications` |
| 20 | Profile | `profile/profile_screen.dart` | `GET/PUT /users/me` |
| 21 | Settings | `settings/settings_screen.dart` | reminders permission, **appearance (system/light/dark)**, password, logout, delete |
| 22 | **Help** | `help/help_screen.dart` | — (explanatory text) |
| 23 | **AI timetable assistant** | `assistant/assistant_screen.dart` | **new** `POST /assistant/ask` |

**Bold** = new in this phase. The match and review screens from Phase 06 remain in the flow: review → Continue → screen 14.

**Dashboards** (all values from the server):
- **Student:** name, registration number, department, program, batch, section, active semester, timetable version, today's lectures, and the next lecture with a live countdown, subject, faculty, room and time.
- **Faculty:** name, employee ID, department, semester, version, today's classes, and the next class with subject, **section(s)**, room/lab and time.
- **The countdown** uses the **server clock** (`server_time`), so a wrong phone clock does not change it. It is refreshed every 30 s and announced to screen readers.

**Weekly timetable:**
- Monday–Friday tabs (a weekend day appears only if the timetable uses it); it opens on today.
- Each day is a time grid where a card's height follows the class length, so **a two-slot lab is one continuous card** from 13:30 to 16:30.
- Overlapping classes (possible for teachers) are shown side by side.

**Upload workflow** (share → upload → processing), step by step:
1. file name and type;
2. upload progress (bytes);
3. validation (10 steps);
4. AI processing (14 modules);
5. extracted preview;
6. version detection ("New Timetable Version Detected" …);
7. confirmation.

An invalid file goes to the dedicated invalid-document screen.

**Quality:**
- **Consistency:** shared loading / error (with retry) / empty components (`shared/widgets/states.dart`) and one `LectureCard` (`shared/widgets/lecture_card.dart`) used on every timetable screen.
- **Theming and accessibility:** Material 3 colours from one seed in light and dark; labs use the tertiary palette.
- **Screen readers:** semantic labels on cards and headers.
- **Layout and refresh:** responsive navigation (bar or rail) and pull-to-refresh.

## 2. Backend added for the app
- **`GET /dashboard`** now includes the class in progress or the next one, with real UTC `starts_at` / `ends_at` (wrapping to next week), plus `server_time` and `timezone`. Lecture records now carry their sections.
- **`GET /notifications`** is built only from the user's own records:
  - upcoming reminders;
  - invalid files;
  - new versions waiting for a decision;
  - activations, archives and "kept current".
- **`POST /assistant/ask`**, the timetable assistant, **is rule-based and grounded**:
  - It understands next class, a day's classes, free time, "am I free at …", where or when a subject is, who teaches it, a teacher's classes, labs and counts.
  - It answers **only from the user's own lecture records** and lists the classes it used.
  - **No external AI or LLM model is called** (none is available or configured here). It says so when it cannot answer instead of guessing.

## 3. Files
| Created | |
|---|---|
| Flutter screens | `dashboard/dashboard_screen.dart`, `timetable/schedule_screens.dart`, `timetable/replace_screen.dart`, `timetable/timetable_providers.dart`, `share/invalid_screen.dart`, `notifications/notifications_screen.dart`, `help/help_screen.dart`, `assistant/assistant_screen.dart` |
| Flutter shared | `shared/widgets/states.dart`, `shared/widgets/lecture_card.dart`, `core/theme/theme_mode.dart` |
| Dart core (plain Dart, runs in tests) | `sta_core/lib/src/app/schedule.dart` (grid layout, countdown, days), `app/feed.dart` (notifications, assistant, upload stages) |
| Backend | `modules/assistant/{engine,router}.py`, `modules/timetables/schedule.py` |
| Analysis | `mobile_app/tool/offline_analysis/` (fetch script, package-config generator, `dart:ui` embedder, README) |
| Tests | `tests/timetables/test_dashboard_assistant.py` (13), `tests/integration/test_flutter_static_analysis.py` (1), `sta_core/test/app_test.dart` (7), `mobile_app/test/app_flow_test.dart` (7 widget tests) |

| Modified | Change |
|---|---|
| `core/router/app_router.dart` | `StatefulShellRoute` with 5 tabs, all 23 screens routed, unknown routes → not-found screen |
| `share/share_screens.dart` | Workflow stepper, version detection, redirect to the invalid-document screen |
| `timetable/timetable_screens.dart` | **Compile errors fixed**; review uses lecture cards and continues to the confirmation screen; `RadioGroup`; history with loading, error and empty states (it previously spun forever on errors) |
| `settings`, `profile`, `app.dart` | Appearance setting, links to Help and History, tab navigation |
| `features/home/home_screen.dart` | **Removed**: replaced by the dashboards (its permission, inbox and recent-uploads cards moved there) |
| `test/widget_test.dart` | **Compile error fixed**; tests updated for the new screens; new tests for weekly, daily, lecture details, invalid, replacement |
| sta_core `versions.dart`, `api_session.dart`, `route_policy.dart` | Next class, sections, notifications, assistant, 8 new routes |
| Backend `timetables/{schemas,service,router}.py`, `main.py`; live Dart contract test | Next class, notifications, assistant; live checks |

## 4–6. Tests executed / passed / failed
| Suite | Executed | Passed | Failed |
|---|---|---|---|
| Full Python suite (real MongoDB replica set and standalone, Redis, Celery worker, live Dart contract runs, Flutter static analysis) | 433 | **433** | 0 |
| of which new: `test_dashboard_assistant.py` | 13 | 13 | 0 |
| of which new: `test_flutter_static_analysis.py` (app `lib` + `test`: 0 errors, 0 warnings) | 1 | 1 | 0 |
| Dart sta_core unit: 24 + 17 + 5 + 5 + **7** (`app_test`) | 58 | 58 | 0 |
| Kotlin JVM | 21 | 21 | 0 |
| Flutter widget tests (24 in `widget_test.dart`, 7 in `app_flow_test.dart`) | **not run** (no Flutter engine); statically analysed, 0 errors | — | — |

**Proving the analysis test works:** I planted a type error in a screen. The analysis test failed and named the line; after I removed the error it passed again.

What you asked to test, and where it is tested:

| Asked for | Executed tests | Written widget tests (analysed, not run) |
|---|---|---|
| Navigation | route policy (`sta_core_test`) | bottom tabs and badge, not-signed-in → login |
| Authentication persistence | session store and refresh (`sta_core_test`), live auth contract | a remembered session opens the dashboard; an unusable session returns to login |
| Upload flow | `uploadStages` for uploading, validating, invalid, processing, failed and extracted with version (`app_test`) | invalid screen, processing steps |
| Dashboards | next class, clock offset and parsing (`app_test`, `test_dashboard_assistant`), live contract | student and faculty fields, countdown, no-timetable state |
| Timetable views | **the lab is one 180-minute block**, lanes and day navigation (`app_test`) | weekly (lab card height), daily, lecture details, empty states |
| Version confirmation | confirm flags (`timetables_test`), all Phase 07 API scenarios | texts, both versions, differences, three buttons, semester question before sending `switch_semester` |

The v1.0.1 project is unchanged (verified with `diff -rq`).

## 7. Known limitations
1. **No APK, no device run, no widget-test execution:**
   - Flutter's engine binaries and pub.dev are blocked here.
   - **The Android project also lacks the Gradle wrapper and Flutter's Gradle plugin, which `flutter create` would add** (see Phase 03).
   - The first real `flutter test` and `flutter build apk` may still show layout issues that static analysis cannot see.
2. **Analysis versions:** the app was analysed against Flutter **3.50.3** with riverpod 2.6.1, go_router 14.8.1 and dio 5.11.1, not against a `pubspec.lock` resolved by pub.
3. **`package:flutter/material.dart` is deprecated** since Flutter 3.47 in favour of `package:material_ui`, which does not exist on earlier versions. The app keeps `material.dart` for Flutter 3.35+, so 32 identical info findings remain.
4. **The assistant is rule-based, not a language model.** It handles the listed question types and otherwise suggests example questions.
5. **Notifications** list scheduled reminders and timetable events. Delivering reminders to the phone (FCM or local notifications) is still not implemented. Read state is stored on the device.

Phase 09 has not been started.
