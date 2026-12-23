# Offline static analysis of the Flutter app

This environment cannot reach pub.dev or Flutter's storage, so `flutter analyze`, `flutter test` and
`flutter build apk` are unavailable. The Flutter **framework and every dependency are open source on GitHub**, so
the app can still be **type-checked by the real Dart analyzer**:

1. `fetch_sources.sh` clones Flutter 3.50.3 (framework, flutter_test, `dart:ui` sources) and the app's
   dependencies at matching versions (riverpod 2.6.1, go_router 14.8.1, dio 5.11, …).
2. A local `sky_engine` package maps `dart:ui` to the engine sources and the other `dart:` libraries to the
   installed Dart SDK (an `_embedder.yaml`, as Flutter's own tooling does).
3. `make_config.py <package dir>` writes `.dart_tool/package_config.json` from those sources.
4. `dart analyze lib test` then analyses the app exactly as `flutter analyze` would.

```bash
FLUTTER_SRC=/opt/flutter-src DART_SDK=/opt/sta-tools ./fetch_sources.sh
python3 make_config.py ../..        # the mobile_app directory
dart analyze ../../lib ../../test
```

`tests/integration/test_flutter_static_analysis.py` runs this in the test suite when the sources are present
and fails on any error or warning.

**Limits.** This is analysis only: there is no Flutter engine, so widget tests cannot run and no APK can be
built. The only accepted findings are `info` deprecations of `package:flutter/material.dart` (deprecated from
Flutter 3.47 in favour of `package:material_ui`; the app keeps `material.dart` to support Flutter 3.35+).
