#!/usr/bin/env bash
# Adds the binary boilerplate Flutter normally generates (launcher icons, gradle wrapper jar,
# gradlew, local.properties, debug/profile manifests) WITHOUT overwriting project sources.
set -euo pipefail
cd "$(dirname "$0")/.."
TMP="$(mktemp -d)"
flutter create --org pk.edu --project-name smart_timetable_ai --platforms android "$TMP/scaffold" >/dev/null
S="$TMP/scaffold/android"
cp -rn "$S/app/src/main/res/." android/app/src/main/res/
mkdir -p android/gradle/wrapper android/app/src/debug android/app/src/profile
cp -n "$S/gradle/wrapper/gradle-wrapper.jar" android/gradle/wrapper/ 2>/dev/null || true
cp -n "$S/gradlew" "$S/gradlew.bat" android/ 2>/dev/null || true
cp -n "$S/app/src/debug/AndroidManifest.xml" android/app/src/debug/ 2>/dev/null || true
cp -n "$S/app/src/profile/AndroidManifest.xml" android/app/src/profile/ 2>/dev/null || true
[ -f android/local.properties ] || cp "$S/local.properties" android/local.properties
rm -rf "$TMP"
echo "Android scaffolding ready."
