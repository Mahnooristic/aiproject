// The app's auth layer (ApiSession) against a LIVE backend + real MongoDB.
//
//   STA_API_URL=http://127.0.0.1:8000 STA_OUTBOX_DIR=/path/to/outbox dart run test/auth_contract_test.dart
//
// The backend must run with EMAIL_BACKEND=file (codes are read from STA_OUTBOX_DIR) and a short
// ACCESS_TOKEN_TTL_SECONDS (STA_ACCESS_TTL, default 3) so expiry + transparent refresh happen for real.
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:sta_core/sta_core.dart';

import '_harness.dart';
import 'support/io_transport.dart';

late IoTransport transport;
late Directory outbox;
final rnd = Random.secure().nextInt(1 << 30).toRadixString(36);

String latestCode(String email, String kind) {
  final files = outbox.listSync().whereType<File>().where((f) => f.path.endsWith('.json')).toList()
    ..sort((a, b) => a.path.compareTo(b.path));
  for (final f in files.reversed) {
    final m = jsonDecode(f.readAsStringSync()) as Map<String, Object?>;
    if (m['to'] == email.toLowerCase() && m['kind'] == kind) return m['code'] as String;
  }
  throw StateError('no $kind email for $email');
}

Map<String, Object?> student(String tag, {String pw = 'Timetable2026'}) => {
      'full_name': 'Contract Student $tag',
      'registration_number': 'SP25-BCS-${(100 + tag.hashCode.abs() % 899)}',
      'email': 'cs.$tag.$rnd@cuivehari.edu.pk',
      'username': 'cs_${tag}_$rnd',
      'department': 'Computer Science',
      'program': 'BCS',
      'batch': 'SP25',
      'section': 'A',
      'password': pw,
      'confirm_password': pw,
      'accept_terms': true,
    };

Future<void> main() async {
  final url = Platform.environment['STA_API_URL'];
  final dir = Platform.environment['STA_OUTBOX_DIR'];
  if (url == null || dir == null) {
    stdout.writeln('STA_API_URL / STA_OUTBOX_DIR not set; skipping auth contract test');
    exit(0);
  }
  final ttl = int.parse(Platform.environment['STA_ACCESS_TTL'] ?? '3');
  transport = IoTransport(url);
  outbox = Directory(dir);
  stdout.writeln('auth contract test against $url (access token TTL ${ttl}s)');

  final storeA = MemoryTokenStore();
  final a = ApiSession(transport, storeA);
  final ended = <SessionEndReason>[];
  a.sessionEnded.listen(ended.add);
  final bodyA = student('a');
  final emailA = bodyA['email'] as String;

  await test('register student -> profile returned, not verified', () async {
    final u = await a.registerStudent(bodyA);
    expect(u.role, UserRole.student);
    expect(u.emailVerified, false);
    expect(u.student!.batch, 'SP25');
  });

  await test('duplicate registration -> ApiException(conflict) naming the field', () async {
    final e = await expectThrowsAsync<ApiException>(() => a.registerStudent({...student('dup'), 'email': emailA}));
    expect(e.kind, ApiErrorKind.conflict);
    expect(e.code, 'already_registered');
    expect(e.details.single.field, 'email');
  });

  await test('invalid registration -> ApiException(validation) with field details', () async {
    final e = await expectThrowsAsync<ApiException>(() => a.registerStudent({...student('bad'), 'batch': '2025'}));
    expect(e.kind, ApiErrorKind.validation);
    expectTrue(e.details.any((d) => d.field == 'batch'));
  });

  await test('wrong password -> invalid_credentials, nothing stored', () async {
    final e = await expectThrowsAsync<ApiException>(
        () => a.login(bodyA['username'] as String, 'Wrong2026x', rememberMe: true));
    expect(e.code, 'invalid_credentials');
    expect(await storeA.read(), null);
  });

  await test('verify email with the emailed code', () async {
    final code = latestCode(emailA, 'verify');
    await a.verifyEmail(emailA, code);
    // replaying the code (or any code) on a verified address is indistinguishable from a wrong code
    final e = await expectThrowsAsync<ApiException>(() => a.verifyEmail(emailA, code));
    expect(e.code, 'invalid_code');
  });

  await test('login (remember me) -> tokens stored, /users/me works', () async {
    final t = await a.login(emailA, 'Timetable2026', rememberMe: true);
    expect(t.rememberMe, true);
    expectTrue(t.refreshExpiresAt.difference(DateTime.now().toUtc()).inDays >= 29);
    expect((await storeA.read())!.userId, t.user.id);
    expect((await a.me()).email, emailA);
    expectTrue((await a.me()).emailVerified);
  });

  await test('access token expires -> next call refreshes transparently (rotation)', () async {
    final before = (await storeA.read())!;
    await Future<void>.delayed(Duration(seconds: ttl + 1));
    final me = await a.me();
    expect(me.email, emailA);
    final after = (await storeA.read())!;
    expectTrue(after.refreshToken != before.refreshToken, 'refresh token rotated');
    expectTrue(after.accessToken != before.accessToken, 'new access token');
    // the old refresh token is now spent: replaying it is detected by the server
    final r = await transport.send('POST', '/auth/refresh', jsonBody: {'refresh_token': before.refreshToken});
    final e = expectThrows<ApiException>(() => decodeApiResponse<Object?>(r.statusCode, r.body, (d) => d));
    expect(e.code, 'refresh_token_reused');
  });

  await test('server revoked the family after reuse -> session ends cleanly on the device', () async {
    await Future<void>.delayed(Duration(seconds: ttl + 1));
    final e = await expectThrowsAsync<ApiException>(() => a.me());
    expect(e.kind, ApiErrorKind.unauthorized);
    expect(await storeA.read(), null);
    expectTrue(ended.contains(SessionEndReason.refreshFailed));
  });

  await test('5 concurrent requests after expiry share ONE refresh (no false theft detection)', () async {
    await a.login(bodyA['username'] as String, 'Timetable2026', rememberMe: false);
    await Future<void>.delayed(Duration(seconds: ttl + 1));
    final results = await Future.wait(List.generate(5, (_) => a.me()));
    expectTrue(results.every((u) => u.email == emailA));
    expect((await storeA.read())!.rememberMe, false);
    expect((await a.me()).email, emailA); // the session is still valid afterwards
  });

  await test('device clock skew: server says token_expired -> one reactive refresh + retry', () async {
    // Pretend the device believes the access token is valid for another hour (wrong clock).
    final s = (await storeA.read())!;
    await storeA.write(StoredSession(
        accessToken: s.accessToken,
        refreshToken: s.refreshToken,
        accessExpiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
        refreshExpiresAt: s.refreshExpiresAt,
        rememberMe: s.rememberMe,
        userId: s.userId));
    await Future<void>.delayed(Duration(seconds: ttl + 1));
    final me = await a.me(); // 401 token_expired from the server -> refresh -> retry
    expect(me.email, emailA);
    expectTrue((await storeA.read())!.refreshToken != s.refreshToken);
  });

  await test('profile update', () async {
    final u = await a.updateProfile({'full_name': 'Contract  Student Renamed', 'section': 'B'});
    expect(u.fullName, 'Contract Student Renamed');
    expect(u.student!.section, 'B');
    final e = await expectThrowsAsync<ApiException>(() => a.updateProfile({'email': 'x@y.pk'}));
    expect(e.kind, ApiErrorKind.validation);
  });

  final storeB = MemoryTokenStore();
  final b = ApiSession(transport, storeB);
  final bodyB = student('b');
  await test('second account is a separate identity', () async {
    await b.registerStudent(bodyB);
    await b.verifyEmail(bodyB['email'] as String, latestCode(bodyB['email'] as String, 'verify'));
    await b.login(bodyB['username'] as String, 'Timetable2026', rememberMe: true);
    final ma = await a.me(), mb = await b.me();
    expectTrue(ma.id != mb.id);
    expect(mb.fullName, 'Contract Student b');
    expect(ma.fullName, 'Contract Student Renamed');
  });

  await test('password change keeps this device signed in, ends other sessions', () async {
    final other = ApiSession(transport, MemoryTokenStore());
    await other.login(emailA, 'Timetable2026', rememberMe: true);
    await a.changePassword(current: 'Timetable2026', newPassword: 'Changed2026x', confirm: 'Changed2026x');
    expect((await a.me()).email, emailA);
    final e = await expectThrowsAsync<ApiException>(() => other.me());
    expect(e.kind, ApiErrorKind.unauthorized);
    expect((await b.me()).id, (await b.me()).id); // B unaffected
  });

  await test('logout clears the device and the server session', () async {
    final refresh = (await storeA.read())!.refreshToken;
    await a.logout();
    expect(await storeA.read(), null);
    expectTrue(ended.contains(SessionEndReason.loggedOut));
    final r = await transport.send('POST', '/auth/refresh', jsonBody: {'refresh_token': refresh});
    expect(r.statusCode, 401);
    final e = await expectThrowsAsync<ApiException>(() => a.me());
    expect(e.code, 'not_authenticated');
  });

  await test('forgot + reset password with the emailed code', () async {
    await a.forgotPassword(emailA);
    await a.resetPassword(
        email: emailA, code: latestCode(emailA, 'reset'), newPassword: 'ResetPass2026', confirm: 'ResetPass2026');
    await expectThrowsAsync<ApiException>(() => a.login(emailA, 'Changed2026x', rememberMe: true));
    final t = await a.login(emailA, 'ResetPass2026', rememberMe: true);
    expect(t.user.email, emailA);
  });

  await test('faculty registration + login', () async {
    final f = ApiSession(transport, MemoryTokenStore());
    final email = 'fac.$rnd@cuivehari.edu.pk';
    final u = await f.registerFaculty({
      'full_name': 'Contract Faculty',
      'employee_id': 'CUI-$rnd',
      'department': 'Computer Science',
      'email': email,
      'username': 'fac_$rnd',
      'password': 'Timetable2026',
      'confirm_password': 'Timetable2026',
    });
    expect(u.role, UserRole.faculty);
    final t = await f.login('fac_$rnd', 'Timetable2026', rememberMe: true);
    expect(t.user.emailVerified, false); // must verify before using protected features
    expect(t.user.faculty!.employeeId, 'CUI-${rnd.toUpperCase()}');
  });

  await test('account deletion', () async {
    await a.deleteAccount('ResetPass2026');
    expect(await storeA.read(), null);
    expectTrue(ended.contains(SessionEndReason.accountDeleted));
    await expectThrowsAsync<ApiException>(() => a.login(emailA, 'ResetPass2026', rememberMe: true));
    expect((await b.me()).email, bodyB['email']); // other account intact
    await b.deleteAccount('Timetable2026');
  });

  transport.close();
  finish();
}
