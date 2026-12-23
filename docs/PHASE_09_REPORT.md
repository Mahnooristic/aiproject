# Phase 09 — Notifications and AI timetable assistant

**Bottom line.**
- **Reminders:** every confirmed class now gets **one local Android notification 30 minutes before it starts**; the lead time can be changed.
  - A continuous two-slot lab gets **one** notification, never a second one for the second slot.
  - Reminders come from the consolidated class records of the user's active timetable.
  - Replacing a timetable updates **only that user's** reminders.
- **Assistant:** it answers the five required questions from the signed-in user's own timetable only. For anything the timetable does not contain it says "I could not find …" instead of guessing.

**Where the reminder logic lives.** The scheduling decisions are made by a plain-Kotlin engine, `ReminderCore.kt`, with 18 JUnit tests that run on a JVM. It covers timing, labs, duplicates, IDs, replacement, isolation, permission denial, reboot, time zones and past classes. The Android code around it (AlarmManager, notification channel, alarm and boot receivers, Flutter channel) is **type-checked** against the real Android API 34 and the real Flutter channel sources.

**Not verified, and not claimed:**
- **No APK was built** and nothing ran on a device or emulator. No Android SDK or Flutter engine is available here.
- **Untested on a real phone:**
  - an actual notification appearing;
  - alarms surviving a real reboot;
  - Doze and battery-saver behaviour;
  - the Android permission dialogs.
- **The 8 new Flutter widget tests are analysed, not run** (no Flutter engine).

## 1. How a reminder gets to the phone
```text
confirm / replace timetable ──► server: one reminder record per consolidated class (atomic, per user)
                                        │  GET /reminders/plan  (stable key per class, lead time, time zone)
app: sign-in · app resumes · activation · settings change · permission granted
     └─ ReminderSync (sta_core) ── refuses a plan for another account
          └─ MethodChannel "pk.edu.smarttimetable/reminders"
               └─ ReminderEngine.sync(userId, plan)       (Kotlin, ReminderCore.kt)
                    ├─ merge back-to-back lab slots, drop duplicates
                    ├─ cancel this user's reminders that are gone; keep unchanged ones (same id)
                    ├─ new ones: unique notification id, next weekly time (university time zone)
                    └─ AlarmManager (exact if allowed) + records saved in the app's private files
alarm ──► ReminderReceiver ──► onAlarm: post once if the class has not started; set next week's alarm
reboot / app update / clock or time-zone change ──► ReminderRescheduleReceiver ──► rescheduleAll()
```

**Message** (exactly as specified; times are in the university's time zone, 12-hour format):
```text
Upcoming Lecture
Your Artificial Intelligence lecture starts in 30 minutes.
Room: CS-3 | Time: 11:30 AM
```
- For a lab the subject is used as printed: "Your Database Systems-Lab starts in 30 minutes. Room: CS LAB-2 | Time: 10:00 AM".
- If the room is not printed: "Room: not printed".
- If Android delivers the alarm late, the minutes shown are the real time left (for example "starts in 10 minutes").

## 2. Requirements → implementation → test
| Requirement | Implementation | Tests (executed) |
|---|---|---|
| One notification 30 min before each confirmed lecture | one server record per consolidated class; `ReminderMath.next` | Kotlin `lectureReminderIs30MinutesBeforeWithTheExactMessage` (AI 11:30 → 11:00, exact text); API `test_plan_one_reminder_per_class_30_minutes_before` (14 classes → 14 reminders) |
| Two-slot lab: only one, never at the second slot | consolidated sessions; merging of back-to-back lab slots on the server (`reminder_sessions`) **and** on the phone (`consolidate`) | Kotlin `twoSlotLabGetsExactlyOneReminder` (09:30, no 11:00), `rawBackToBackLabSlotsAreMergedIntoOneReminder`; Python `test_two_slot_lab_gets_one_reminder_even_from_raw_cells`; real V-4 Database Systems-Lab Monday 10:00–13:00 → one at 09:30; live Dart contract: every lab has exactly 1 reminder, 30 min before |
| From consolidated records, not raw cells | plan built from the user's `reminders` records, written from consolidated sessions | same as above |
| Permission handling | Android 13+ `POST_NOTIFICATIONS`, plus a check of the channel and app setting; without permission nothing is scheduled (records marked BLOCKED), and scheduling resumes when it is allowed (resume, Settings) | Kotlin `permissionDeniedSchedulesNothingAndRecoversWhenGranted`; Dart `permission denied: …`; widget test (analysed) |
| Android channels | channel `lecture_reminders` ("Lecture reminders", high importance, vibration), created at start-up and before posting; Settings opens its system settings for sound and vibration | type-checked; manifest test |
| Unique notification IDs | stable hash of user + key, probing past collisions, never the test-notification id, persisted | Kotlin `notificationIdsAreUniqueStableAndNeverTheTestId` (600 reminders, 2 users) |
| Duplicate prevention | stable keys; duplicates in the plan dropped; same id = same alarm; a repeated or stale alarm never posts twice | Kotlin `syncingTheSamePlanTwiceCreatesNoDuplicates`, `aRepeatedOrStaleAlarmNeverPostsTwice` |
| Persisted notification records | phone: `files/reminders/reminders.txt` (atomic replace, damaged lines dropped); server: `reminders` collection | Kotlin `storeSurvivesRoundTripAndIgnoresDamage`; API tests |
| Reboot rescheduling | `ReminderRescheduleReceiver`: `BOOT_COMPLETED`, `QUICKBOOT_POWERON`, `MY_PACKAGE_REPLACED`, `TIME_SET`, `TIMEZONE_CHANGED`, exact-alarm permission change → `rescheduleAll()` | Kotlin `rebootReschedulesEverythingAndSkipsWhatWasMissed` (fresh alarm manager = Android after reboot; all users' reminders set again) |
| Timezone handling | class times are local to the university time zone (from the plan), not the phone's; java.time handles daylight-saving gaps; "30 minutes before" means 30 real minutes | Kotlin `universityTimeZoneDecidesNotThePhones` (phone set to Los Angeles), `daylightSavingAndMidnightAreHandled`; API: `next_fire_at` is Monday 09:30 Karachi |
| Past lecture prevention | never scheduled in the past; a reminder missed while the phone was off is skipped (next week's is set); an alarm delivered after the class started posts nothing | Kotlin `pastClassesAreNeverRemindedOrScheduled`, `aLateButStillUsefulReminderSaysTheRealTimeLeft` |
| Old reminder cancellation / new scheduling | `sync` diff: gone → cancel, new → schedule, unchanged → same id | Kotlin `replacingOneUsersTimetableOnlyChangesThatUsersReminders`, `cancelledReminderAlarmIsIgnored`; API `test_replacement_updates_only_that_users_reminders` |
| Notification preferences | `GET/PUT /reminders/preferences`: on/off and lead time (5–60 min, default 30). A new lead time rewrites this user's records in one transaction and is used by later activations. Settings: switch, lead choice, status, exact timing, sound and vibration | API `test_preferences_lead_time_and_switch_off_are_per_user`; Dart; widget tests (analysed) |
| Test notification | Settings → "Send a test notification" posts on the real channel; refused when notifications are not allowed | Kotlin; widget test (analysed) |
| Replacement updates only that user; never cancel another user's | server: every write filtered by user id; phone: `sync` / `cancelUser` touch only that user's records | Kotlin `replacingOneUsersTimetable…`, `switchingRemindersOffCancelsOnlyThatUser`; API `test_replacement_updates_only_that_users_reminders` (B's records byte-identical), `test_preferences…` (B untouched); Dart `sync: a plan of another account is refused` |

**Also in this phase:**
- **Tapping a reminder** opens that lecture's details.
- **Sign-out or account deletion** removes that user's reminders from the phone. Other accounts' reminders on the phone stay.
- **The dashboard and notification feed** now compute the next reminder time on request; previously they sorted by a stored time that went stale.

## 3. Assistant (required questions)
| Question | Answer from the real V-4 timetable, section BCS-FA25-3B (asked Sunday 10:00) |
|---|---|
| What is my next lecture? | Your next class is Monday 10:00–13:00: Database Systems-Lab (lab), CS LAB-2, Mamoona Alam. |
| How many classes do I have tomorrow? | You have 3 classes tomorrow (Monday), including 1 lab: … |
| What time is my Database Lab? | Database Systems-Lab: Monday 10:00–13:00: Database Systems-Lab (lab), CS LAB-2, Mamoona Alam. |
| Which room is my next class in? | Your next class, Database Systems-Lab (Monday 10:00–13:00), is in CS LAB-2. |
| Show my Friday schedule. | On Friday you have 2 classes: 10:00–13:00: Fundamentals of Digital Logic Design-Lab … |

**Changes in this phase:**
- **New answer types:**
  - a count for a named day ("tomorrow");
  - "which room" for the next class;
  - lab-only answers when the question says "lab";
  - a named day narrows a subject ("my calculus class on Friday").
- **Spelling variants:** "calculus" now finds the printed "Calculas", but only when *every* named word matches.
- **Two fixes:**
  - Subject words are matched as whole words. Before, "data" matched inside "database", so "Database Lab" also returned the Data Structures lab.
  - A course the user does not have now gets **not_found** ("I could not find "database" in your timetable … Your courses are: …"). Before, it listed the user's other labs.

**Isolation:**
- The assistant reads only the signed-in user's `lectures`.
- Every class an answer cites is checked to belong to that user.
- In the API test, a BCS-FA26-1A student asking about the Database Lab gets not_found and nothing of the other student's.
- A teacher without a timetable gets `no_timetable`.

It is still **rule-based**: no language model is called.

## 4. Files
| Created | |
|---|---|
| `mobile_app/android/.../reminders/ReminderCore.kt` | the engine: plan parsing, merging and duplicates, IDs, next occurrence (time zone, DST), store, sync / alarm / reboot / cancel / status / test, message text |
| `mobile_app/android/.../reminders/AndroidReminders.kt` | AlarmManager (exact, or inexact when not allowed), channel, notifier, `ReminderReceiver`, `ReminderRescheduleReceiver` |
| `mobile_app/android/app/src/test/.../reminders/ReminderCoreTest.kt` | 18 JUnit tests |
| `mobile_app/android/tool/android_compile_check.sh` + `tool/compile_stubs/` | type-check of all Android Kotlin (stubs are compile-only, never shipped, and checked against the real Flutter signatures) |
| `backend/app/modules/reminders/{service,router}.py` | plan, preferences, next-fire computation |
| `mobile_app/packages/sta_core/lib/src/reminders/reminders.dart` | models, `ReminderDevice`, `ReminderSync` |
| `mobile_app/lib/core/reminders/reminder_channel.dart` | MethodChannel bridge |
| `mobile_app/lib/features/reminders/{reminder_controller,reminder_settings}.dart` | sync triggers, Settings section |
| Tests | `tests/timetables/test_reminders_api.py` (6), `tests/timetables/test_assistant_phase09.py` (11), `tests/integration/test_android_reminders.py` (6), `sta_core/test/reminders_test.dart` (8), `mobile_app/test/reminders_flow_test.dart` (8 widget tests, analysed) |

| Modified | Change |
|---|---|
| `AndroidManifest.xml` | `SCHEDULE_EXACT_ALARM`, `RECEIVE_BOOT_COMPLETED`, two receivers |
| `MainActivity.kt` | reminders channel, tapped reminders, reschedule on resume |
| `run_jvm_tests.sh` | also compiles and runs the reminder core |
| `timetables/activation.py` | reminders from `reminder_sessions` (lab guard), user's lead time |
| `timetables/service.py`, `router.py` | next reminder computed now |
| `database/indexes.py` | `reminder_preferences` collection (schema, index, deleted with the account) |
| `assistant/engine.py` | §3 |
| `app.dart`, `auth_controller.dart`, `timetable_providers.dart`, `dashboard_screen.dart`, `settings_screen.dart`, `assistant_screen.dart` | sync triggers, sign-out cancel, Settings section, starter questions |
| `api_session.dart`, `upload_contract_test.dart` | reminder calls; live Phase 09 checks |

## 5. Tests executed
| Suite | Executed | Passed | Failed |
|---|---|---|---|
| Full Python suite (real MongoDB replica set and standalone, Redis, Celery worker, live Dart contract, Flutter static analysis, Kotlin JUnit, Android compile check) | **456** | **456** | 0 |
| Kotlin JUnit (JVM): 21 share + **18 reminders** | 39 | 39 | 0 |
| Android compile check (all Android Kotlin, `-Werror`) | 1 | 1 | 0 |
| Dart sta_core: 24 + 17 + 5 + 5 + 7 + **8** | 66 | 66 | 0 |
| Flutter `dart analyze lib test` against Flutter 3.50.3 | 0 errors, 0 warnings (only the 34 known `material.dart` deprecation infos) | | |
| Flutter widget tests (24 + 7 + **8**) | **not run** (no Flutter engine) | — | — |

**Proving the tests can fail:**
- **Kotlin, lab merge disabled:** `rawBackToBackLabSlotsAreMergedIntoOneReminder` fails.
- **Kotlin, stale-alarm guard disabled:** `aRepeatedOrStaleAlarmNeverPostsTwice` fails.
- **Compile check:** a wrong `AlarmManager` argument type and a misspelt `MethodChannel` method both fail it.

(A first lab-merge mutation did not compile, so it proved nothing; it was redone with one that compiles.)

## 6. Known limitations
1. **No APK, no device.** Not tested on a phone:
   - alarm delivery and reboot;
   - Doze;
   - manufacturer battery restrictions (some phone makers stop background alarms);
   - permission dialogs.

   Gradle builds with compileSdk 35; the check used API 34 stubs.
2. **Exact timing.** Android 14 does not grant `SCHEDULE_EXACT_ALARM` by default. Until the user allows "Alarms & reminders" (Settings offers it), reminders use inexact alarms and may arrive some minutes late. The text then shows the real minutes left.
3. **Missed reminders are skipped.** A reminder due while the phone was off is not sent late; the next week's is scheduled.
4. **Reminders repeat weekly** while the timetable is active. The timetable has no semester end date.
5. **Sign-out cancels this user's reminders.** A session that merely expires keeps them until the next sign-in or sign-out on the phone.
6. **One time zone for everyone.** The university time zone is the server setting `DEFAULT_TIMEZONE` (Asia/Karachi), the same for all users.
7. **Notification icon.** It uses the app's launcher icon. A dedicated monochrome notification icon should be added with the real app icons.
8. **The assistant is rule-based**, not a language model.

## 7. Final verification
- **Full Python suite:** 456 passed, 0 failed, 0 skipped (Phase 08: 433; new: 6 reminder API, 11 assistant, 6 Android integration). pyflakes clean.
- **Re-run from a clean unzip** of the delivered package: full Python suite 456/456, sta_core analyze clean and 66/66, Kotlin JUnit 39/39, Android compile check OK.
- **OpenAPI** regenerated (41 paths, including `/reminders/plan` and `/reminders/preferences`).
- **v1.0.1 project unchanged** (`diff -rq`).
- **Phase 10 has not been started.**
