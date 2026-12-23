#!/usr/bin/env bash
# Fetches the Flutter framework and the app's dependencies as SOURCE from GitHub, for static analysis when
# pub.dev and Flutter's storage (engine binaries) are not reachable. Analysis only: no engine, no APK.
#
#   FLUTTER_SRC=/opt/flutter-src DART_SDK=/opt/sta-tools ./fetch_sources.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="${FLUTTER_SRC:-/opt/flutter-src}"
SDK="${DART_SDK:?set DART_SDK to the Dart SDK directory (with lib/core/core.dart)}"
mkdir -p "$ROOT/deps"
cd "$ROOT"

if [ ! -d flutter ]; then
  git clone -q --depth 1 --branch 3.50.3 --filter=blob:none --sparse https://github.com/flutter/flutter.git
  (cd flutter && git sparse-checkout set --skip-checks packages/flutter packages/flutter_test \
     packages/flutter_web_plugins engine/src/flutter/lib/ui engine/src/flutter/sky/packages/sky_engine)
fi

cd deps
clone() { # dir url [ref]
  [ -d "$1" ] && return
  if [ -n "${3:-}" ]; then git clone -q --depth 1 --branch "$3" "$2" "$1"; else git clone -q --depth 1 "$2" "$1"; fi
}
clone core https://github.com/dart-lang/core
clone tools https://github.com/dart-lang/tools
clone dtest https://github.com/dart-lang/test          # not "test": index paths containing /test/ are skipped
clone http https://github.com/dart-lang/http
clone web https://github.com/dart-lang/web
clone mcu https://github.com/material-foundation/material-color-utilities
clone leak_tracker https://github.com/dart-lang/leak_tracker
clone core-packages https://github.com/flutter/core-packages   # listen, vector_math
clone riverpod https://github.com/rrousselGit/riverpod flutter_riverpod-v2.6.1
clone state_notifier https://github.com/rrousselGit/state_notifier
clone fpackages https://github.com/flutter/packages go_router-v14.8.1
clone dio https://github.com/cfug/dio dio_v5.11.1
clone secure_storage https://github.com/juliansteenbakker/flutter_secure_storage v9.2.2
clone permission https://github.com/Baseflow/flutter-permission-handler permission_handler_v11.3.1
if [ ! -d sdk ]; then
  git clone -q --depth 1 --filter=blob:none --sparse https://github.com/dart-lang/sdk sdk
  (cd sdk && git sparse-checkout set pkg/meta pkg/vm_service)
fi
if [ ! -d native ]; then
  git clone -q --depth 1 --filter=blob:none --sparse https://github.com/dart-lang/native native
  (cd native && git sparse-checkout set --skip-checks pkgs/ffi)
fi
cd "$ROOT"

# sky_engine stand-in: dart:ui from the engine sources, every other dart: library from the installed SDK
mkdir -p sky_engine/lib
ln -sfn "$SDK/lib" sky_engine/lib/sdk
ln -sfn "$ROOT/flutter/engine/src/flutter/lib/ui" sky_engine/lib/ui
cp "$HERE/sky_engine_embedder.yaml" sky_engine/lib/_embedder.yaml
printf 'name: sky_engine\nenvironment:\n  sdk: ">=3.7.0 <4.0.0"\n' > sky_engine/pubspec.yaml

# name -> directory index used by make_config.py
find deps flutter -name pubspec.yaml -not -path "*/example/*" -not -path "*/test/*" -not -path "*/testing/*" \
  -not -path "*/fixtures/*" -not -path "*/.dart_tool/*" | while read -r f; do
  echo "$(grep -m1 -E '^name:' "$f" | awk '{print $2}') $(dirname "$f")"
done | sort > index.txt
echo "sources ready in $ROOT ($(wc -l < index.txt) packages indexed)"
