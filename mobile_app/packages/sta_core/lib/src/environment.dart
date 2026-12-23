/// Build-time environment of the mobile app (development / production).
///
/// Values come from `--dart-define` / `--dart-define-from-file=config/<env>.json`.
/// Nothing secret is ever compiled into the app: only the public API URL.
enum AppEnvironment { development, production }

class EnvConfigError implements Exception {
  final String message;
  EnvConfigError(this.message);
  @override
  String toString() => 'EnvConfigError: $message';
}

class AppEnvConfig {
  final AppEnvironment environment;
  final Uri apiBaseUrl;
  final Duration connectTimeout;
  final Duration receiveTimeout;

  const AppEnvConfig._(this.environment, this.apiBaseUrl, this.connectTimeout, this.receiveTimeout);

  bool get isProduction => environment == AppEnvironment.production;

  /// Verbose HTTP logging only in development.
  bool get httpLogging => !isProduction;

  /// Parses and validates raw build values. Production must use HTTPS.
  factory AppEnvConfig.fromValues({required String env, required String apiBaseUrl}) {
    final e = switch (env.trim().toLowerCase()) {
      '' || 'dev' || 'development' => AppEnvironment.development,
      'prod' || 'production' => AppEnvironment.production,
      _ => throw EnvConfigError('APP_ENV must be development or production, got "$env"'),
    };
    final raw =
        apiBaseUrl.trim().isEmpty && e == AppEnvironment.development ? 'http://10.0.2.2:8000' : apiBaseUrl.trim();
    final uri = Uri.tryParse(raw);
    if (uri == null || !uri.hasScheme || uri.host.isEmpty || !(uri.isScheme('http') || uri.isScheme('https'))) {
      throw EnvConfigError('API_BASE_URL must be an absolute http(s) URL, got "$apiBaseUrl"');
    }
    if (e == AppEnvironment.production && uri.host.contains('your-domain')) {
      throw EnvConfigError('set API_BASE_URL in config/production.json to your real server address');
    }
    if (e == AppEnvironment.production && !uri.isScheme('https')) {
      throw EnvConfigError('production builds must use an https API_BASE_URL');
    }
    final normalized = uri.replace(
      path: uri.path.endsWith('/') ? uri.path.substring(0, uri.path.length - 1) : uri.path,
    );
    return AppEnvConfig._(
      e,
      normalized,
      const Duration(seconds: 15),
      e == AppEnvironment.production ? const Duration(seconds: 60) : const Duration(seconds: 120),
    );
  }

  @override
  String toString() => 'AppEnvConfig(${environment.name}, $apiBaseUrl)';
}
