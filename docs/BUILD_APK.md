# Building and installing the Android APK

> **Status:** no APK has been built yet. The development environment of this project has no Android SDK and no Flutter engine, and their download servers are blocked there.
>
> **What has been checked there:**
> - The Flutter code was type-checked against the Flutter 3.50.3 sources: 0 errors, 0 warnings.
> - All Android Kotlin was type-checked against Android API 34.
> - The Kotlin share and reminder cores pass 39 JUnit tests.
>
> **Two ways to get an APK:**
> - follow the steps below on a computer with Flutter, or
> - push the repository to GitHub, where `.github/workflows/ci.yml` builds one.
>
> The first build is also the first real compilation of the app, so treat it as a test.

## 1. Requirements
| Tool | Version |
|---|---|
| Flutter SDK | 3.35 or newer, stable channel (the code uses `RadioGroup`, added in 3.35). Static analysis used 3.50.3. |
| Android SDK | platform 35, build-tools, platform-tools (`adb`). Android Studio installs them. |
| JDK | 17 |
| A phone | Android 7.0 (API 24) or newer, with USB debugging on; or an emulator |

Run `flutter doctor` and fix what it reports. Optional: `mobile_app/tool/bootstrap_android.sh` (PowerShell: `bootstrap_android.ps1`) copies `local.properties` and the debug / profile manifests from a fresh `flutter create`, without overwriting anything. The project already contains:
- the Gradle wrapper (`android/gradlew`, Gradle 8.10.2);
- the Flutter Gradle plugin set-up;
- the manifest (share targets, reminders, boot receiver);
- the launcher and notification icons.

## 2. Configure the server address
The app reads `APP_ENV` and `API_BASE_URL` at build time:
- **`mobile_app/config/development.json`:** `http://10.0.2.2:8000`, which is the emulator's address for your computer.
- **`mobile_app/config/production.json`:** set your HTTPS API address here.

**Production builds:**
- A build with `APP_ENV=production` refuses to start with a plain `http://` address (`sta_core/environment.dart`).
- Android allows cleartext HTTP only to `10.0.2.2` and `localhost` (`res/xml/network_security_config.xml`).

**A real phone talking to the backend on your computer:**
```bash
adb reverse tcp:8000 tcp:8000          # the phone's localhost:8000 -> your computer's port 8000
# and build with API_BASE_URL=http://localhost:8000 (development)
```

## 3. Build
```bash
cd mobile_app
flutter pub get
flutter analyze --no-fatal-infos      # expect only the material.dart deprecation infos
flutter test                          # 39 widget tests (never run before: first real run)
(cd packages/sta_core && for t in sta_core uploads extraction timetables app reminders; do dart run test/${t}_test.dart; done)
(cd android && ./gradlew :app:testDebugUnitTest)     # Kotlin share + reminder cores

# development APK against your computer (emulator: 10.0.2.2; phone: adb reverse + localhost)
flutter build apk --debug --dart-define-from-file=config/development.json
# release APK
flutter build apk --release --dart-define-from-file=config/production.json
```
Output: `build/app/outputs/flutter-apk/app-release.apk` (or `app-debug.apk`).

## 4. Release signing
Without `android/key.properties`, the release APK is signed with the debug key. That is fine on your own phone, but not for distribution or Play. To sign properly:
```bash
keytool -genkey -v -keystore ~/smart-timetable-release.jks -keyalg RSA -keysize 2048 -validity 10000 -alias release
```
`mobile_app/android/key.properties` (never commit it; it is in `.gitignore`):
```properties
storePassword=...
keyPassword=...
keyAlias=release
storeFile=/home/you/smart-timetable-release.jks
```

## 5. Install and first run
```bash
adb install -r build/app/outputs/flutter-apk/app-release.apk
```
1. Start the backend (README §3: Docker Compose or `uvicorn` + Celery, MongoDB Atlas or local replica set).
2. Open the app, then register.
3. Open the verification code e-mail (with `EMAIL_BACKEND=console`, the code is in the API log).
4. Allow notifications when asked.
5. Then follow [`REAL_DEVICE_TEST_PLAN.md`](REAL_DEVICE_TEST_PLAN.md).

## 6. Continuous integration
`.github/workflows/ci.yml` has two jobs:
- **`backend`:** the full Python suite against a MongoDB 8 replica set and Redis, including the end-to-end journeys and the Kotlin device harness.
- **`android-apk`:** `flutter analyze`, `flutter test`, the sta_core tests, `./gradlew :app:testDebugUnitTest` and a release APK, uploaded as the build artifact `smart-timetable-ai-apk`.

The workflow has **not been run yet**; it needs the repository on GitHub.
