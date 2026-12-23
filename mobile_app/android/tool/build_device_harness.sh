#!/usr/bin/env bash
# Phase 10: compiles the real share + reminder cores and the end-to-end DeviceHarness (test code) into $1, for
# tests/e2e (the Python journeys drive them with the real backend). Same toolchain as run_jvm_tests.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="${1:?usage: build_device_harness.sh <out-dir>}"
L="${GRADLE_LIB:-/opt/gradle-8.14.3/lib}"
COMPILER_CP="$(ls "$L"/kotlin-*.jar "$L"/trove4j*.jar "$L"/annotations-*.jar "$L"/kotlinx-coroutines-core-jvm*.jar | tr '\n' ':')"
mkdir -p "$OUT"
java -cp "$COMPILER_CP" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -jvm-target 17 -Werror \
  -cp "$L/kotlin-stdlib-2.0.21.jar" -d "$OUT" \
  app/src/main/kotlin/pk/edu/smarttimetable/share/ShareRules.kt app/src/main/kotlin/pk/edu/smarttimetable/share/ShareImporter.kt \
  app/src/main/kotlin/pk/edu/smarttimetable/reminders/ReminderCore.kt app/src/test/kotlin/pk/edu/smarttimetable/e2e/DeviceHarness.kt \
  2>&1 | grep -v "^Picked up" || true
test -f "$OUT/pk/edu/smarttimetable/e2e/DeviceHarnessKt.class" || { echo "harness compilation failed"; exit 1; }
echo "$L/kotlin-stdlib-2.0.21.jar"
