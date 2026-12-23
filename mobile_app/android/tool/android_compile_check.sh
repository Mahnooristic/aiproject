#!/usr/bin/env bash
# Type-checks ALL of the app's Android Kotlin code (MainActivity, share intent, lecture reminders) without the
# Android SDK or a Flutter engine build. This is a compile check only: nothing is packaged, no APK is built.
#
#  * Android API: the real android.jar of API 34 (stubs published by the Android SDK), from
#      ANDROID_JAR (default /opt/android-stubs/ap/android-34/android.jar; e.g. github.com/Sable/android-platforms).
#  * Flutter channels: the REAL io.flutter.plugin.common sources (MethodChannel, EventChannel, codecs, ...) from
#      the Flutter repository, compiled here with javac (FLUTTER_SRC, default /opt/flutter-src/flutter).
#  * Compile-only stubs (tool/compile_stubs, never shipped) for androidx.annotation, io.flutter.BuildConfig and
#      the three engine classes MainActivity touches (FlutterActivity, FlutterEngine, DartExecutor). Their
#      signatures are verified below against the real Flutter sources, so a mismatch fails the check.
# Needs a JDK 17+ and the Kotlin 2.x compiler jars (GRADLE_LIB, as run_jvm_tests.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
ANDROID_JAR="${ANDROID_JAR:-/opt/android-stubs/ap/android-34/android.jar}"
FLUTTER_SRC="${FLUTTER_SRC:-/opt/flutter-src/flutter}"
L="${GRADLE_LIB:-/opt/gradle-8.14.3/lib}"
FIO="$FLUTTER_SRC/engine/src/flutter/shell/platform/android/io/flutter"
for f in "$ANDROID_JAR" "$FIO/plugin/common/MethodChannel.java" "$FIO/embedding/android/FlutterActivity.java"; do
  test -e "$f" || { echo "missing: $f"; exit 2; }
done

# 1. the stubs must match the real Flutter signatures
need() { grep -qF "$2" "$1" || { echo "stub mismatch: '$2' not in $1"; exit 1; }; }
need "$FIO/embedding/android/FlutterActivity.java" "public class FlutterActivity extends Activity"
need "$FIO/embedding/android/FlutterActivity.java" "protected void onCreate(@Nullable Bundle savedInstanceState)"
need "$FIO/embedding/android/FlutterActivity.java" "protected void onResume()"
need "$FIO/embedding/android/FlutterActivity.java" "protected void onNewIntent(@NonNull Intent intent)"
need "$FIO/embedding/android/FlutterActivity.java" "protected void onDestroy()"
need "$FIO/embedding/android/FlutterActivity.java" "public void configureFlutterEngine(@NonNull FlutterEngine flutterEngine)"
need "$FIO/embedding/engine/FlutterEngine.java" "public DartExecutor getDartExecutor()"
need "$FIO/embedding/engine/dart/DartExecutor.java" "public class DartExecutor implements BinaryMessenger"
need "$FIO/embedding/engine/dart/DartExecutor.java" "public BinaryMessenger getBinaryMessenger()"

OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
mkdir -p "$OUT/java" "$OUT/kotlin"
# 2. real Flutter channel sources + stubs (PluginRegistry needs the plugin embedding: not used by the app)
JAVA_SRC=($(ls "$FIO"/plugin/common/*.java | grep -v PluginRegistry.java) "$FIO/Log.java"
          $(find tool/compile_stubs -name '*.java'))
javac -nowarn -source 17 -target 17 -cp "$ANDROID_JAR" -d "$OUT/java" "${JAVA_SRC[@]}" 2>&1 | grep -v "^Picked up\|^Note:" || true
test -f "$OUT/java/io/flutter/plugin/common/MethodChannel.class" || { echo "javac failed"; exit 1; }

# 3. the app's Kotlin, warnings are errors
STD="$L/kotlin-stdlib-2.0.21.jar"
COMPILER_CP="$(ls "$L"/kotlin-*.jar "$L"/trove4j*.jar "$L"/annotations-*.jar "$L"/kotlinx-coroutines-core-jvm*.jar | tr '\n' ':')"
KT=($(find app/src/main/kotlin -name '*.kt' | sort))
java -cp "$COMPILER_CP" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -jvm-target 17 -Werror \
  -cp "$STD:$ANDROID_JAR:$OUT/java" -d "$OUT/kotlin" "${KT[@]}" 2>&1 | grep -v "^Picked up" || true
for c in MainActivity reminders/AndroidAlarms reminders/ReminderReceiver reminders/ReminderRescheduleReceiver \
         reminders/AndroidNotifier share/AndroidShareIntents; do
  test -f "$OUT/kotlin/pk/edu/smarttimetable/$c.class" || { echo "kotlin compile failed ($c)"; exit 1; }
done
echo "OK: ${#KT[@]} Kotlin files type-check against Android API 34 and the Flutter channel sources"
