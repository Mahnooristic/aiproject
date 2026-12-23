// Run with the plain Dart SDK:  dart run test/sta_core_test.dart
// (dependency-free mini test runner, so it works without fetching packages)
import 'dart:convert';
import 'dart:io';

import 'package:sta_core/sta_core.dart';

import '_harness.dart';

Object? j(String s) => jsonDecode(s);

Future<void> main() async {
  stdout.writeln('sta_core tests');

  // ------------------------------------------------------------ environment
  await test('development defaults to the emulator host', () {
    final c = AppEnvConfig.fromValues(env: '', apiBaseUrl: '');
    expect(c.environment, AppEnvironment.development);
    expect(c.apiBaseUrl.toString(), 'http://10.0.2.2:8000');
    expect(c.httpLogging, true);
  });
  await test('production requires https and strips trailing slash', () {
    final c = AppEnvConfig.fromValues(env: 'production', apiBaseUrl: 'https://api.example.edu.pk/');
    expect(c.isProduction, true);
    expect(c.apiBaseUrl.toString(), 'https://api.example.edu.pk');
    expect(c.httpLogging, false);
    expectThrows<EnvConfigError>(() => AppEnvConfig.fromValues(env: 'prod', apiBaseUrl: 'http://api.example.edu.pk'));
    expectThrows<EnvConfigError>(() => AppEnvConfig.fromValues(env: 'production', apiBaseUrl: ''));
  });
  await test('invalid environment or URL is rejected', () {
    expectThrows<EnvConfigError>(() => AppEnvConfig.fromValues(env: 'staging-x', apiBaseUrl: 'https://a.b'));
    expectThrows<EnvConfigError>(() => AppEnvConfig.fromValues(env: 'dev', apiBaseUrl: 'ftp://a.b'));
    expectThrows<EnvConfigError>(() => AppEnvConfig.fromValues(env: 'dev', apiBaseUrl: 'not a url'));
  });

  // ------------------------------------------------------------ envelope (shapes copied from the real backend)
  const okBody = '{"success":true,"data":{"status":"alive"},"error":null,'
      '"meta":{"request_id":"0536b3bdbbf0465080df1dd395ce989e","timestamp":"2026-12-12T21:51:07.369974Z"}}';
  const errBody = '{"success":false,"data":null,"error":{"code":"validation_error","message":"the request is invalid",'
      '"details":[{"field":"qty","message":"Input should be a valid integer","type":"int_parsing"}]},'
      '"meta":{"request_id":"rid-1","timestamp":"2026-12-12T21:51:07Z"}}';
  await test('parses a success envelope', () {
    final r = ApiResponse<String>.fromJson(j(okBody), (d) => asMap(d)['status'] as String);
    expect(r.success, true);
    expect(r.data, 'alive');
    expect(r.error, null);
    expect(r.meta.requestId, '0536b3bdbbf0465080df1dd395ce989e');
    expect(r.meta.timestamp!.isUtc, true);
  });
  await test('parses an error envelope', () {
    final r = ApiResponse<Object?>.fromJson(j(errBody), (d) => d);
    expect(r.success, false);
    expect(r.error!.code, 'validation_error');
    expect(r.error!.details.single.field, 'qty');
  });
  await test('rejects non-envelope bodies', () {
    expect(ApiResponse.isEnvelope(j('{"detail":"x"}')), false);
    expectThrows<EnvelopeFormatError>(() => ApiResponse<Object?>.fromJson(j('[1,2]'), (d) => d));
  });

  // ------------------------------------------------------------ exceptions
  await test('ApiException from validation envelope', () {
    final e = ApiException.fromResponse(422, j(errBody));
    expect(e.kind, ApiErrorKind.validation);
    expect(e.requestId, 'rid-1');
    expect(e.userMessage, 'qty: Input should be a valid integer');
  });
  await test('ApiException status mapping', () {
    for (final (s, k) in [
      (401, ApiErrorKind.unauthorized),
      (403, ApiErrorKind.forbidden),
      (404, ApiErrorKind.notFound),
      (409, ApiErrorKind.conflict),
      (429, ApiErrorKind.rateLimited),
      (500, ApiErrorKind.server),
      (503, ApiErrorKind.server),
    ]) {
      expect(ApiException.kindForStatus(s), k, '$s');
    }
  });
  await test('server errors include the request id for support', () {
    final e = ApiException.fromResponse(
      500,
      j(
        '{"success":false,"data":null,"error":{"code":"internal_error","message":"an unexpected error occurred","details":[]},'
        '"meta":{"request_id":"abc123","timestamp":"2026-12-12T00:00:00Z"}}',
      ),
    );
    expect(e.userMessage, 'an unexpected error occurred (ref: abc123)');
  });
  await test('non-envelope error body (e.g. proxy HTML page)', () {
    final e = ApiException.fromResponse(502, '<html>Bad gateway</html>');
    expect(e.code, 'bad_response');
    expect(e.kind, ApiErrorKind.server);
  });

  // ------------------------------------------------------------ health models (real /health/ready payloads)
  await test('ready status parsing', () {
    final r = ApiResponse<ReadyStatus>.fromJson(
      j(
        '{"success":true,"data":{"status":"ready","components":{"mongodb":{"status":"ok","latency_ms":0.76,"detail":null},'
        '"redis":{"status":"disabled","latency_ms":null,"detail":null}}},"error":null,'
        '"meta":{"request_id":"x","timestamp":"2026-12-12T21:51:07Z"}}',
      ),
      ReadyStatus.fromJson,
    );
    expect(r.data!.isReady, true);
    expect(r.data!.components['mongodb']!.latencyMs, 0.76);
    expect(r.data!.components['redis']!.isOk, false);
  });
  await test('server info parsing', () {
    final i = ServerInfo.fromJson(
      j(
        '{"name":"Smart Timetable AI","version":"0.1.0","environment":"development",'
        '"database":{"connected":true,"uri":"mongodb://127.0.0.1:27017","name":"sta"}}',
      ),
    );
    expect(i.databaseConnected, true);
    expect(i.version, '0.1.0');
  });
  await test('request ids are 32 hex chars and unique', () {
    final ids = {for (var i = 0; i < 1000; i++) newRequestId()};
    expect(ids.length, 1000);
    expect(RegExp(r'^[0-9a-f]{32}$').hasMatch(ids.first), true);
  });

  // ------------------------------------------------------------ shared decoder used by ApiClient
  await test('decodeApiResponse returns data for success envelopes, whatever the status', () {
    expect(decodeApiResponse<String>(200, j(okBody), (d) => asMap(d)['status'] as String), 'alive');
    final notReady = j(
      '{"success":true,"data":{"status":"not_ready","components":{}},"error":null,'
      '"meta":{"request_id":"r","timestamp":"2026-12-12T00:00:00Z"}}',
    );
    expect(decodeApiResponse<ReadyStatus>(503, notReady, ReadyStatus.fromJson).status, 'not_ready');
  });
  await test('decodeApiResponse throws ApiException for error envelopes and junk', () {
    final e = expectThrows<ApiException>(() => decodeApiResponse<Object?>(422, j(errBody), (d) => d));
    expect(e.kind, ApiErrorKind.validation);
    expect(
      expectThrows<ApiException>(() => decodeApiResponse<Object?>(200, 'plain text', (d) => d)).code,
      'bad_response',
    );
    expect(ApiException.kindForStatus(405), ApiErrorKind.methodNotAllowed);
  });
  await test('decodeApiResponse rejects success without data for non-nullable T', () {
    final empty = j(
      '{"success":true,"data":null,"error":null,"meta":{"request_id":"r9","timestamp":"2026-12-12T00:00:00Z"}}',
    );
    final e = expectThrows<ApiException>(() => decodeApiResponse<String>(200, empty, (d) => d as String));
    expect(e.code, 'missing_data');
    expect(e.requestId, 'r9');
    expect(decodeApiResponse<String?>(200, empty, (d) => d as String?), null);
  });

  // ------------------------------------------------------------ validators (mirror backend rules)
  await test('validators: names, email, username', () {
    expect(Validators.fullName('  Ayesha   Khan '), null);
    expectTrue(Validators.fullName('ab') != null);
    expectTrue(Validators.fullName('1abc') != null);
    expect(Validators.email('a.khan@cuivehari.edu.pk'), null);
    expectTrue(Validators.email('nope') != null);
    expect(Validators.username('Ayesha.K'), null);
    expectTrue(Validators.username('a') != null);
    expectTrue(Validators.username('.dot') != null);
  });
  await test('validators: password policy', () {
    expect(Validators.password('Timetable2026'), null);
    expectTrue(Validators.password('short1') != null);
    expectTrue(Validators.password('onlyletters') != null);
    expectTrue(Validators.password('password123') != null);
    expectTrue(Validators.password('ayesha2026x', username: 'ayesha') != null);
    expectTrue(Validators.password('khanzada2026', email: 'khanzada@x.pk') != null);
    expect(Validators.confirmPassword('a', 'a'), null);
    expectTrue(Validators.confirmPassword('a', 'b') != null);
  });
  await test('validators: student academic fields', () {
    expect(Validators.batch('sp-25'), null);
    expectTrue(Validators.batch('2025') != null);
    expect(Validators.program('bcs'), null);
    expectTrue(Validators.program('B1') != null);
    expect(Validators.section(''), null);
    expect(Validators.section('a'), null);
    expectTrue(Validators.section('1') != null);
    expect(Validators.registrationNumber('sp25-bcs-001'), null);
    expect(Validators.registrationMatchesBatch('SP25-BCS-001', 'sp25', 'bcs'), null);
    expectTrue(Validators.registrationMatchesBatch('FA24-BCS-001', 'SP25', 'BCS') != null);
    expect(Validators.registrationMatchesBatch('2025-ARID-1234', 'SP25', 'BCS'), null); // other formats allowed
    expect(Validators.employeeId('cui-0042'), null);
    expect(Validators.code(' 123456 '), null);
    expectTrue(Validators.code('12345') != null);
  });
  await test('StoredSession map round trip', () {
    final s = StoredSession(
        accessToken: 'a',
        refreshToken: 'r',
        accessExpiresAt: DateTime.utc(2026, 12, 12, 10),
        refreshExpiresAt: DateTime.utc(2027, 1, 11),
        rememberMe: true,
        userId: 'u1');
    final back = StoredSession.fromMap(s.toMap())!;
    expect(back.refreshToken, 'r');
    expect(back.accessExpiresAt, s.accessExpiresAt);
    expect(back.rememberMe, true);
    expect(StoredSession.fromMap({'access_token': 'x'}), null);
  });

  // ------------------------------------------------------------ routing policy
  await test('route policy: unknown -> splash', () {
    for (final loc in [AppRoutes.home, AppRoutes.login, AppRoutes.splash]) {
      expect(authRedirect(phase: SessionPhase.unknown, onboardingSeen: true, emailVerified: true, location: loc),
          loc == AppRoutes.splash ? null : AppRoutes.splash);
    }
  });
  await test('route policy: signed out', () {
    String? r(String loc, {bool seen = true}) =>
        authRedirect(phase: SessionPhase.signedOut, onboardingSeen: seen, emailVerified: false, location: loc);
    expect(r(AppRoutes.home, seen: false), AppRoutes.onboarding);
    expect(r(AppRoutes.onboarding, seen: false), null);
    for (final p in AppRoutes.public) {
      expect(r(p), null, p);
    }
    for (final p in [AppRoutes.home, AppRoutes.profile, AppRoutes.settings, AppRoutes.verifyEmail, AppRoutes.splash]) {
      expect(r(p), AppRoutes.login, p);
    }
  });
  await test('route policy: signed in but unverified is confined to verify-email', () {
    for (final p in [AppRoutes.home, AppRoutes.profile, AppRoutes.settings, AppRoutes.login, AppRoutes.splash]) {
      expect(authRedirect(phase: SessionPhase.signedIn, onboardingSeen: true, emailVerified: false, location: p),
          AppRoutes.verifyEmail, p);
    }
    expect(
        authRedirect(
            phase: SessionPhase.signedIn, onboardingSeen: true, emailVerified: false, location: AppRoutes.verifyEmail),
        null);
  });
  await test('route policy: signed in and verified never sees auth screens', () {
    String? r(String loc) =>
        authRedirect(phase: SessionPhase.signedIn, onboardingSeen: true, emailVerified: true, location: loc);
    for (final p in [
      AppRoutes.login,
      AppRoutes.role,
      AppRoutes.registerStudent,
      AppRoutes.registerFaculty,
      AppRoutes.forgotPassword,
      AppRoutes.resetPassword,
      AppRoutes.onboarding,
      AppRoutes.verifyEmail,
      AppRoutes.splash
    ]) {
      expect(r(p), AppRoutes.home, p);
    }
    for (final p in [AppRoutes.home, AppRoutes.profile, AppRoutes.settings, AppRoutes.systemStatus]) {
      expect(r(p), null, p);
    }
  });

  finish();
}
