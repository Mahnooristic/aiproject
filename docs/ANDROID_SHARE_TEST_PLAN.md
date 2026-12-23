# Android "Share with": device test plan (Phase 03)

**Status: NOT YET EXECUTED.** The build environment has no Flutter SDK, no Android SDK and no device or emulator, so none of the cases below has been run. Treat the share feature as **implemented but not device-verified** until this table is filled in.

An emulator run is useful but not enough. WhatsApp, Google Drive and OEM gallery apps behave differently on real phones: MIME types, URI grants, and Drive downloading the file on demand. Run the starred (★) rows on at least one **physical** phone.

## Setup
1. Build and install a debug APK (README §7): `flutter run --dart-define-from-file=config/development.json`, with the backend running and reachable (`adb reverse tcp:8000 tcp:8000` for USB).
2. Generate sample files: `python -m tests.uploads.write_samples /tmp/sta-samples` (repo root). Copy them to the phone, send them to yourself on WhatsApp, and upload them to Google Drive.
3. Optional quick pass: `mobile_app/tool/share_intent_smoke.sh /tmp/sta-samples` sends the same intents through `adb`. It does **not** replace the app rows below.
4. Watch the API log. MongoDB checks: `db.uploads.find({}, {original_filename:1, status:1, source_app:1})` and `db["upload_files.files"].countDocuments()`.

Record: device model, Android version, app build, ✅ / ❌, and a note.

## A. Logged in and verified
| # | From | Action | Expected | Result |
|---|---|---|---|---|
| A1 ★ | WhatsApp (document) | Open the chat with `timetable.pdf` → long-press → Share → Smart Timetable AI | App shows "Shared file", `from WhatsApp`, size, Upload / Discard | |
| A2 ★ | WhatsApp (photo) | Share `photo.jpg` sent as a photo (WhatsApp recompresses it) | Accepted as JPG; name like `IMG-…-WA….jpg` | |
| A3 ★ | Android Files | Downloads → `timetable.xlsx` → Share | Accepted as XLSX | |
| A4 | Android Files | `timetable.xls`, `timetable.csv` → Share | Accepted as XLS / CSV | |
| A5 ★ | Google Drive | File → ⋮ → Share / Send a copy → Smart Timetable AI | "Receiving file…" while Drive downloads, then the receive screen | |
| A6 | Google Drive | ⋮ → Open with → Smart Timetable AI | Receive screen (origin `open_with` in MongoDB) | |
| A7 ★ | Gallery / Google Photos | Share `screenshot.png` | Accepted as PNG, `from Gallery` / `Google Photos` | |
| A8 | Gallery | Select 2–7 photos → Share | "You shared N files" with a choice (max 5; a note if more); after choosing, the others are discarded | |
| A9 ★ | any | Tap Upload | Progress bar with % and MB, then the Processing screen: "Uploaded", "Waiting for timetable extraction" | |
| A10 | any | Share the same file again and upload | "Already uploaded" with the date; no new document in `uploads` | |
| A11 | any | Start uploading a large PDF (≈20 MB), tap Cancel | "Upload cancelled", file kept, "Try again" works | |
| A12 | any | Airplane mode, then Upload | "No connection… Your file is kept"; turn the network on → Try again works | |
| A13 | any | Share a 30 MB file | Refused immediately: larger than 25 MB (nothing uploaded) | |
| A14 | Files | Rename a `.jpg` to `timetable.pdf`, share it | Refused: "named or labelled as PDF but its content is JPEG" | |
| A15 | Files | Share an `.mp3` or `.docx` | Smart Timetable AI is **not offered** in the share sheet | |
| A16 | WhatsApp | Share a text message | Smart Timetable AI is not offered | |
| A17 ★ | any | App already open on Home → share a file from another app | Same running app switches to the receive screen (onNewIntent) | |
| A18 | any | Share, then rotate the phone on the receive screen | Still one file (not imported twice) | |
| A19 | any | Share, press Home, reopen the app **from Recents** | The file is still pending, not imported twice | |
| A20 | Processing | Tap "Cancel this upload" | Status Cancelled; GridFS file removed | |

## B. Logged out
| # | Action | Expected | Result |
|---|---|---|---|
| B1 ★ | Log out. Share `timetable.pdf` from WhatsApp | App opens on **Login** (onboarding skipped); the file is kept | |
| B2 ★ | Log in | Goes straight to the receive screen with that file; Upload works | |
| B3 | Logged out: share, then **force-stop** the app, reopen, log in | The file is still pending (survives process death) | |
| B4 | Logged out: share, then register a new account | After registration → Verify email → receive screen | |
| B5 | Signed in but email not verified: share | Verify-email screen first; after verifying → receive screen | |
| B6 | Logged in with a pending file → Settings → Log out | Pending file discarded (not handed to the next account) | |
| B7 | Session expired (wait 30 days, or revoke it server-side) → upload | "Please log in again. Your file is kept…" → log in → upload resumes | |

## C. Security and robustness (any device)
| # | Action | Expected | Result |
|---|---|---|---|
| C1 | `adb shell am start -a android.intent.action.VIEW -t application/pdf -d file:///sdcard/Download/x.pdf -n pk.edu.smarttimetable/.MainActivity` | Refused: cannot be accepted from this location | |
| C2 | Debug build: `adb shell run-as pk.edu.smarttimetable ls -l files/shared_incoming` | Files named `<32-hex>.<ext>`, mode `-rw-------`; removed after upload / discard | |
| C3 | Leave a pending file 72 h, then open the app | Expired copy removed | |
| C4 | Low storage (< 16 MB free), share a PDF | "Not enough free storage" | |
