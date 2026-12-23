import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:sta_core/sta_core.dart';

/// Values injected at build time:
///   flutter run --dart-define-from-file=config/development.json
///   flutter build apk --release --dart-define-from-file=config/production.json
const _appEnv = String.fromEnvironment('APP_ENV', defaultValue: 'development');
const _apiBaseUrl = String.fromEnvironment('API_BASE_URL');

/// Parsed and validated once at startup (throws EnvConfigError on a bad build configuration).
AppEnvConfig loadAppConfig() => AppEnvConfig.fromValues(env: _appEnv, apiBaseUrl: _apiBaseUrl);

/// Overridden in main() with the validated config; tests override it with their own.
final appConfigProvider = Provider<AppEnvConfig>((ref) => loadAppConfig());
