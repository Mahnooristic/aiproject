#!/usr/bin/env bash
# Sends real Android share intents to an INSTALLED Smart Timetable AI build on a connected device or
# emulator (adb). It exercises the same intent filters and Kotlin code as sharing from another app, but it
# does NOT replace the manual tests from WhatsApp / Files / Drive / Gallery in docs/ANDROID_SHARE_TEST_PLAN.md:
# real apps grant URI permissions and report MIME types their own way.
#
#   ./tool/share_intent_smoke.sh /path/to/folder/with/sample/files
#
# The folder should contain: timetable.pdf timetable.xlsx timetable.xls timetable.csv photo.jpg screenshot.png
# (generate them with:  python -m tests.uploads.write_samples /tmp/sta-samples   from the repo root).
set -euo pipefail
SRC="${1:?folder with sample files}"
PKG=pk.edu.smarttimetable
ACT="$PKG/.MainActivity"
DEST=/sdcard/Download/sta-share-test
command -v adb >/dev/null || { echo "adb not found (Android SDK platform-tools)"; exit 1; }
adb get-state >/dev/null

adb shell mkdir -p "$DEST"
for f in "$SRC"/*; do adb push "$f" "$DEST/" >/dev/null; done
# Let MediaStore index the files so they get content:// URIs (as Files / Gallery would hand out).
for f in "$SRC"/*; do
  adb shell am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d "file://$DEST/$(basename "$f")" >/dev/null 2>&1 || true
done
adb shell cmd media.provider scan-volume external_primary >/dev/null 2>&1 || true
sleep 3

uri_of() {  # content:// URI of a pushed file via MediaStore
  local id
  id=$(adb shell content query --uri content://media/external/file --projection _id \
        --where "\"_data='$DEST/$1'\"" | sed -n 's/.*_id=\([0-9]*\).*/\1/p' | head -1)
  [ -n "$id" ] || { echo "MediaStore has no entry for $1 (open the Files app once and retry)"; exit 1; }
  echo "content://media/external/file/$id"
}

step() { echo; echo "== $1"; echo "   expected: $2"; read -r -p "   press Enter to send... " _; }

step "ACTION_SEND application/pdf" "app opens, 'Shared file' screen shows timetable.pdf (or login if signed out)"
adb shell am start -W -a android.intent.action.SEND -t application/pdf --grant-read-uri-permission \
  --eu android.intent.extra.STREAM "$(uri_of timetable.pdf)" -n "$ACT"

for pair in "timetable.xlsx:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" \
            "timetable.xls:application/vnd.ms-excel" "timetable.csv:text/csv" \
            "photo.jpg:image/jpeg" "screenshot.png:image/png"; do
  name="${pair%%:*}"; mime="${pair#*:}"
  step "ACTION_SEND $mime" "receive screen shows $name"
  adb shell am start -W -a android.intent.action.SEND -t "$mime" --grant-read-uri-permission \
    --eu android.intent.extra.STREAM "$(uri_of "$name")" -n "$ACT"
done

step "ACTION_SEND_MULTIPLE (2 images)" "'You shared 2 files' with a choice; upload one, the other is discarded"
adb shell am start -W -a android.intent.action.SEND_MULTIPLE -t "image/*" --grant-read-uri-permission \
  --eula android.intent.extra.STREAM "$(uri_of photo.jpg),$(uri_of screenshot.png)" -n "$ACT"

step "ACTION_VIEW (Open with) PDF" "receive screen shows timetable.pdf (origin: open_with)"
adb shell am start -W -a android.intent.action.VIEW -t application/pdf --grant-read-uri-permission \
  -d "$(uri_of timetable.pdf)" -n "$ACT"

step "ACTION_VIEW with a file:// URI" "refused: 'This file cannot be accepted from this location'"
adb shell am start -W -a android.intent.action.VIEW -t application/pdf -d "file://$DEST/timetable.pdf" -n "$ACT" || true

step "ACTION_SEND the same PDF again" "the existing pending file is shown again (no second copy); after upload: 'Already uploaded'"
adb shell am start -W -a android.intent.action.SEND -t application/pdf --grant-read-uri-permission \
  --eu android.intent.extra.STREAM "$(uri_of timetable.pdf)" -n "$ACT"

step "Unsupported type (text/plain)" "Android does not offer the app for plain text (no intent filter): am reports an error"
adb shell am start -W -a android.intent.action.SEND -t text/plain --es android.intent.extra.TEXT hello -n "$ACT" || true

echo; echo "Private copies on the device (debug builds only):"
adb shell run-as "$PKG" ls -l files/shared_incoming 2>/dev/null || echo "  (run-as needs a debuggable build)"
