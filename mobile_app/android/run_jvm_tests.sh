#!/usr/bin/env bash
# Compiles the Android-independent Kotlin cores (share: Phase 03, reminders: Phase 09) and runs its JUnit tests on a plain JVM, without
# the Android SDK. (On a machine with Flutter/Android Studio, `./gradlew :app:testDebugUnitTest` runs the
# same tests.) Needs a JDK and the Kotlin 2.x compiler + stdlib + JUnit 4.13 jars; by default they are taken
# from a Gradle 8.x distribution: GRADLE_LIB=/path/to/gradle-8.x/lib ./run_jvm_tests.sh
set -euo pipefail
cd "$(dirname "$0")"
L="${GRADLE_LIB:-/opt/gradle-8.14.3/lib}"
STD="$L/kotlin-stdlib-2.0.21.jar"
JUNIT="$L/junit-4.13.2.jar:$L/hamcrest-core-1.3.jar"
COMPILER_CP="$(ls "$L"/kotlin-*.jar "$L"/trove4j*.jar "$L"/annotations-*.jar "$L"/kotlinx-coroutines-core-jvm*.jar | tr '\n' ':')"
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
CORE=(app/src/main/kotlin/pk/edu/smarttimetable/share/ShareRules.kt app/src/main/kotlin/pk/edu/smarttimetable/share/ShareImporter.kt
      app/src/main/kotlin/pk/edu/smarttimetable/reminders/ReminderCore.kt)
TESTS=(app/src/test/kotlin/pk/edu/smarttimetable/share/*.kt app/src/test/kotlin/pk/edu/smarttimetable/reminders/*.kt)
java -cp "$COMPILER_CP" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -jvm-target 17 \
  -Werror -cp "$STD:$JUNIT" -d "$OUT" "${CORE[@]}" "${TESTS[@]}" 2>&1 | grep -v "^Picked up" || true
test -f "$OUT/pk/edu/smarttimetable/share/ShareRules.class" && test -f "$OUT/pk/edu/smarttimetable/reminders/ReminderEngine.class" || { echo "compilation failed"; exit 1; }
java -Djava.awt.headless=true -cp "$OUT:$STD:$JUNIT" org.junit.runner.JUnitCore \
  pk.edu.smarttimetable.share.ShareRulesTest pk.edu.smarttimetable.share.ShareImporterTest \
  pk.edu.smarttimetable.reminders.ReminderCoreTest 2>&1 | grep -v "^Picked up"
