// Phase 03 upload / share logic.   dart run test/uploads_test.dart
import 'dart:io';

import 'package:sta_core/sta_core.dart';

import '_harness.dart';

const sha = 'a3f1c2d4e5b60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f9a';

Map<String, Object?> fileMap(String id,
        {String batch = 'b1', int size = 1000, String type = 'pdf', int at = 1000, String hash = sha}) =>
    {
      'id': id,
      'path': '/data/user/0/pk.edu.smarttimetable/files/shared_incoming/$id.pdf',
      'displayName': 'CUI Timetable.pdf',
      'fileType': type,
      'mimeType': 'ignored',
      'sizeBytes': size,
      'sha256': hash,
      'origin': 'share',
      'sourceApp': 'com.whatsapp',
      'batchId': batch,
      'batchSize': 1,
      'receivedAtMillis': at,
    };

String hexId(int n) => n.toRadixString(16).padLeft(32, '0');

/// Scripted transport: answers uploads from a queue and records what was sent.
class ScriptedTransport implements HttpTransport {
  final uploads = <Map<String, Object?>>[];
  final sends = <String>[];
  final List<HttpResult> uploadAnswers = [];
  final List<HttpResult> sendAnswers = [];

  @override
  Future<HttpResult> send(String method, String path,
      {Object? jsonBody, Map<String, String> headers = const {}}) async {
    sends.add('$method $path');
    return sendAnswers.removeAt(0);
  }

  @override
  Future<HttpResult> upload(String path,
      {required UploadPart file,
      Map<String, String> fields = const {},
      Map<String, String> headers = const {},
      UploadProgress? onProgress,
      UploadCancelToken? cancel}) async {
    uploads.add({'path': path, 'file': file, 'fields': fields, 'auth': headers['Authorization']});
    onProgress?.call(file.length, file.length);
    return uploadAnswers.removeAt(0);
  }
}

Map<String, Object?> env(Object? data, {bool ok = true, String? code}) => {
      'success': ok,
      'data': data,
      'error': ok ? null : {'code': code, 'message': 'msg $code', 'details': <Object?>[]},
      'meta': {'request_id': 'r1', 'timestamp': '2026-12-12T10:00:00Z'},
    };

Map<String, Object?> uploadOut({bool duplicate = false}) => {
      'id': hexId(9),
      'original_filename': 'CUI Timetable.pdf',
      'file_type': 'pdf',
      'mime_type': 'application/pdf',
      'size_bytes': 1000,
      'sha256': sha,
      'status': 'received',
      'source': 'share',
      'source_app': 'com.whatsapp',
      'content_stored': true,
      'duplicate': duplicate,
      'created_at': '2026-12-12T10:00:00.123Z',
      'status_updated_at': '2026-12-12T10:00:00.123Z',
      'cancelled_at': null,
    };

Map<String, Object?> tokens(String access) => {
      'access_token': access,
      'token_type': 'bearer',
      'expires_in': 900,
      'refresh_token': 'refresh-2',
      'refresh_expires_at': '2027-01-12T10:00:00Z',
      'remember_me': true,
      'user': {
        'id': hexId(1),
        'role': 'student',
        'full_name': 'Ayesha Noor',
        'email': 'a@cuivehari.edu.pk',
        'username': 'ayesha',
        'department': 'CS',
        'email_verified': true,
        'created_at': '2026-12-01T00:00:00Z',
        'student': {'registration_number': 'SP25-BCS-001', 'program': 'BCS', 'batch': 'SP25', 'section': 'A'},
        'faculty': null,
      },
    };

Future<void> main() async {
  await test('share events typed like Android platform channel maps are decoded', () {
    Map<Object?, Object?> channel(Map<String, Object?> m) => <Object?, Object?>{...m};
    final batch = ShareBatch.fromMap(channel({
      'batchId': 'b1',
      'accepted': <Object?>[channel({...fileMap(hexId(1)), 'origin': 'picker'})],
      'rejected': <Object?>[
        channel({'code': 'empty_file', 'message': 'Empty.', 'displayName': null})
      ],
      'alreadyPending': <Object?>[],
    }));
    expect(batch.accepted.single.origin, 'picker');
    expect(batch.rejected.single.code, 'empty_file');
  });

  stdout.writeln('upload / share tests');

  await test('SharedFile parses the Android channel map', () {
    final f = SharedFile.fromMap(fileMap(hexId(1)));
    expect(f.fileType, 'pdf');
    expect(f.mimeType, 'application/pdf'); // derived from the type, not trusted from the map
    expect(f.sourceApp, 'com.whatsapp');
    expect(f.receivedAt, DateTime.fromMillisecondsSinceEpoch(1000, isUtc: true));
    expect(f.sizeLabel, '1000 B');
  });

  await test('SharedFile rejects malformed maps', () {
    expectThrows<FormatException>(() => SharedFile.fromMap(fileMap('../etc')));
    expectThrows<FormatException>(() => SharedFile.fromMap(fileMap(hexId(1), hash: 'xyz')));
    expectThrows<FormatException>(() => SharedFile.fromMap(fileMap(hexId(1), type: 'exe')));
  });

  await test('client precheck mirrors server limits', () {
    expect(UploadRules.maxBytes, 25 * 1024 * 1024);
    expect(UploadRules.precheck(SharedFile.fromMap(fileMap(hexId(1), size: UploadRules.maxBytes))), null);
    expect(UploadRules.precheck(SharedFile.fromMap(fileMap(hexId(1), size: UploadRules.maxBytes + 1)))!.code,
        'file_too_large');
    expect(UploadRules.precheck(SharedFile.fromMap(fileMap(hexId(1), size: 0)))!.code, 'empty_file');
  });

  await test('ShareBatch parses accepted, rejected and already pending', () {
    final b = ShareBatch.fromMap({
      'batchId': 'b2',
      'accepted': [fileMap(hexId(1), batch: 'b2')],
      'rejected': [
        {'code': 'unsupported_file_type', 'message': 'not supported', 'displayName': 'notes.txt'}
      ],
      'alreadyPending': [hexId(1)],
    });
    expect(b.accepted.single.id, hexId(1));
    expect(b.rejected.single.code, 'unsupported_file_type');
    expect(b.alreadyPending.single, hexId(1));
  });

  await test('inbox: current is the latest share batch; choosing one discards the others', () {
    var inbox = const ShareInbox().withPending([SharedFile.fromMap(fileMap(hexId(1), batch: 'old', at: 1000))]);
    expect(inbox.current.single.id, hexId(1));
    inbox = inbox.startImport();
    expectTrue(inbox.importing);
    inbox = inbox.applyBatch(ShareBatch.fromMap({
      'batchId': 'multi',
      'accepted': [
        fileMap(hexId(2), batch: 'multi', at: 5000, hash: sha.replaceFirst('a', 'b')),
        fileMap(hexId(3), batch: 'multi', at: 5000, hash: sha.replaceFirst('a', 'c')),
      ],
      'rejected': [
        {'code': 'too_many_files', 'message': 'only 5', 'displayName': null}
      ],
      'alreadyPending': <Object?>[],
    }));
    expect(inbox.importing, false);
    expectSameSet(inbox.current.map((f) => f.id), [hexId(2), hexId(3)]);
    expect(inbox.notices.single.code, 'too_many_files');
    final chosen = inbox.current.first;
    expectSameSet(inbox.othersInBatch(chosen), inbox.current.where((f) => f != chosen).map((f) => f.id));
    inbox = inbox.remove(inbox.othersInBatch(chosen));
    expect(inbox.files.length, 2); // the older pending file is kept
    inbox = inbox.remove([chosen.id]);
    expect(inbox.current.single.id, hexId(1)); // back to the older pending file
    expect(inbox.clearNotices().notices.isEmpty, true);
  });

  await test('inbox: re-sharing a pending file makes it the current share', () {
    var inbox = const ShareInbox().withPending([
      SharedFile.fromMap(fileMap(hexId(1), batch: 'a', at: 1000)),
      SharedFile.fromMap(fileMap(hexId(2), batch: 'b', at: 2000, hash: sha.replaceFirst('a', 'b'))),
    ]);
    expect(inbox.current.single.id, hexId(2));
    inbox = inbox.applyBatch(ShareBatch.fromMap({
      'batchId': 'again',
      'accepted': [fileMap(hexId(1), batch: 'a', at: 1000)],
      'rejected': <Object?>[],
      'alreadyPending': [hexId(1)],
    }));
    expect(inbox.current.single.id, hexId(1));
    expect(inbox.files.length, 2);
  });

  await test('route policy: a pending share while signed out goes to login and resumes after login', () {
    String? r(SessionPhase p, String loc, {bool verified = true, bool seen = false}) =>
        authRedirect(phase: p, onboardingSeen: seen, emailVerified: verified, location: loc, hasPendingShare: true);
    expect(r(SessionPhase.signedOut, AppRoutes.splash), AppRoutes.login);
    expect(r(SessionPhase.signedOut, AppRoutes.onboarding), AppRoutes.login); // skip onboarding
    expect(r(SessionPhase.signedOut, AppRoutes.shareReceive), AppRoutes.login);
    expect(r(SessionPhase.signedOut, AppRoutes.login), null);
    expect(r(SessionPhase.signedOut, AppRoutes.registerStudent), null); // a new user can still register
    expect(r(SessionPhase.signedIn, AppRoutes.login, verified: false), AppRoutes.verifyEmail);
    expect(r(SessionPhase.signedIn, AppRoutes.shareReceive, verified: false), AppRoutes.verifyEmail);
    expect(r(SessionPhase.signedIn, AppRoutes.login), AppRoutes.shareReceive); // resumes after login
    expect(r(SessionPhase.signedIn, AppRoutes.splash), AppRoutes.shareReceive);
    expect(r(SessionPhase.signedIn, AppRoutes.verifyEmail), AppRoutes.shareReceive);
    for (final loc in [
      AppRoutes.shareReceive,
      AppRoutes.upload,
      AppRoutes.processing,
      AppRoutes.preview,
      AppRoutes.home
    ]) {
      expect(r(SessionPhase.signedIn, loc), null, loc);
    }
    // without a pending share nothing changes
    expect(
        authRedirect(
            phase: SessionPhase.signedIn, onboardingSeen: true, emailVerified: true, location: AppRoutes.login),
        AppRoutes.home);
    expect(
        authRedirect(
            phase: SessionPhase.signedOut, onboardingSeen: true, emailVerified: false, location: AppRoutes.upload),
        AppRoutes.login);
  });

  await test('upload error messages and retryability', () {
    expectTrue(uploadErrorMessage('file_too_large').contains('25 MB'));
    expect(uploadErrorMessage('content_mismatch', 'named PDF but is PNG'), 'named PDF but is PNG');
    expectTrue(uploadErrorMessage('network_error').contains('kept'));
    expectTrue(uploadErrorMessage('session_ended').contains('after login'));
    expect(uploadErrorMessage('something_new', 'server text'), 'server text');
    expectTrue(isRetryable(ApiException.network()));
    expectTrue(isRetryable(ApiException.timeout()));
    expectTrue(isRetryable(ApiException.cancelled()));
    expect(
        isRetryable(const ApiException(kind: ApiErrorKind.unsupportedMediaType, code: 'content_mismatch', message: '')),
        false);
    expect(ApiException.fromResponse(413, env(null, ok: false, code: 'file_too_large')).kind,
        ApiErrorKind.payloadTooLarge);
    expect(ApiException.fromResponse(415, env(null, ok: false, code: 'content_mismatch')).kind,
        ApiErrorKind.unsupportedMediaType);
  });

  await test('UploadInfo parses the server response', () {
    final u = UploadInfo.fromJson(uploadOut(duplicate: true));
    expect(u.status, UploadStatus.received);
    expect(u.duplicate, true);
    expect(u.createdAt, DateTime.utc(2026, 12, 12, 10, 0, 0, 123));
    expect(UploadInfo.fromJson({...uploadOut(), 'status': 'future_state'}).status, UploadStatus.unknown);
  });

  await test('validation result parsing: invalid, uncertain, valid; activation only for valid', () {
    Map<String, Object?> v(String decision, {bool activatable = false}) => {
          'decision': decision,
          'confidence': decision == 'valid' ? 1.0 : 0.2,
          'activatable': activatable,
          'title': decision == 'invalid' ? ValidationCopy.invalidTitle : 'x',
          'message': decision == 'invalid' ? ValidationCopy.invalidMessage : 'y',
          'reason': 'This looks like a fee challan',
          'evidence': ['Reads like a fee challan'],
          'document_type': 'fee_challan',
          'steps': [
            {'key': 'mime', 'name': 'File type check', 'status': 'passed', 'detail': 'PDF'}
          ],
          'section_count': 0,
        };
    final inv = UploadInfo.fromJson(
        {...uploadOut(), 'status': 'invalid', 'activatable': true, 'validation': v('invalid', activatable: true)});
    expect(inv.status, UploadStatus.invalid);
    expect(inv.activatable, false); // a wrong flag can never make an invalid file activatable
    expect(inv.validation!.activatable, false);
    expect(inv.validation!.title, 'Invalid Timetable File');
    expect(inv.validation!.message,
        'This file cannot be used to generate your timetable. Please share your official university timetable.');
    expectTrue(inv.canRetryValidation);
    final unc = UploadInfo.fromJson({...uploadOut(), 'status': 'needs_review', 'validation': v('uncertain')});
    expect(unc.status, UploadStatus.needsReview);
    expect(unc.activatable, false);
    final ok = UploadInfo.fromJson(
        {...uploadOut(), 'status': 'validated', 'activatable': true, 'validation': v('valid', activatable: true)});
    expectTrue(ok.activatable);
    expect(ok.canRetryValidation, false);
    final running = UploadInfo.fromJson({
      ...uploadOut(),
      'status': 'validating',
      'validation_progress': {'step': 3, 'total': 10, 'key': 'text', 'name': 'Text extraction'}
    });
    expectTrue(running.status.inProgress);
    expect(running.progress!.fraction, 0.3);
    expect(ValidationCopy.steps.length, 10);
    expect(UploadStatus.parse('something_new'), UploadStatus.unknown);
  });

  // ------------------------------------------------------------ ApiSession.uploadSharedFile
  StoredSession session(String access, DateTime exp) => StoredSession(
      accessToken: access,
      refreshToken: 'refresh-1',
      accessExpiresAt: exp,
      refreshExpiresAt: exp.add(const Duration(days: 30)),
      rememberMe: true,
      userId: hexId(1));
  final file = SharedFile.fromMap(fileMap(hexId(5)));

  await test('upload sends the private copy with checksum and origin fields', () async {
    final t = ScriptedTransport()..uploadAnswers.add(HttpResult(201, env(uploadOut())));
    final store = MemoryTokenStore();
    await store.write(session('acc-1', DateTime.now().toUtc().add(const Duration(minutes: 10))));
    final progress = <int>[];
    final u = await ApiSession(t, store).uploadSharedFile(file, onProgress: (s, _) => progress.add(s));
    expect(u.id, hexId(9));
    final sent = t.uploads.single;
    expect(sent['path'], '/uploads');
    expect(sent['auth'], 'Bearer acc-1');
    final fields = sent['fields'] as Map<String, String>;
    expect(fields['client_sha256'], sha);
    expect(fields['source'], 'share');
    expect(fields['source_app'], 'com.whatsapp');
    final part = sent['file'] as UploadPart;
    expect(part.path, file.path);
    expect(part.contentType, 'application/pdf');
    expect(progress.last, 1000);
  });

  await test('expired access token during upload: refresh once and resend the file', () async {
    final t = ScriptedTransport()
      ..uploadAnswers.addAll([
        HttpResult(401, env(null, ok: false, code: 'token_expired')),
        HttpResult(201, env(uploadOut())),
      ])
      ..sendAnswers.add(HttpResult(200, env(tokens('acc-2'))));
    final store = MemoryTokenStore();
    await store.write(session('acc-1', DateTime.now().toUtc().add(const Duration(minutes: 10))));
    await ApiSession(t, store).uploadSharedFile(file);
    expect(t.uploads.map((u) => u['auth']).toList().join(','), 'Bearer acc-1,Bearer acc-2');
    expect(t.sends.single, 'POST /auth/refresh');
    expect((await store.read())!.accessToken, 'acc-2');
  });

  await test('duplicate answer (200) is returned as an upload with duplicate=true', () async {
    final t = ScriptedTransport()..uploadAnswers.add(HttpResult(200, env(uploadOut(duplicate: true))));
    final store = MemoryTokenStore();
    await store.write(session('acc-1', DateTime.now().toUtc().add(const Duration(minutes: 10))));
    expect((await ApiSession(t, store).uploadSharedFile(file)).duplicate, true);
  });

  await test('signed out: upload fails with not_authenticated and nothing is sent', () async {
    final t = ScriptedTransport();
    final e = await expectThrowsAsync<ApiException>(() => ApiSession(t, MemoryTokenStore()).uploadSharedFile(file));
    expect(e.code, 'not_authenticated');
    expect(t.uploads.isEmpty, true);
    expectTrue(uploadErrorMessage(e.code).contains('after login'));
  });

  await test('too large or cancelled before start: nothing is sent', () async {
    final t = ScriptedTransport();
    final store = MemoryTokenStore();
    await store.write(session('acc-1', DateTime.now().toUtc().add(const Duration(minutes: 10))));
    final api = ApiSession(t, store);
    final big = SharedFile.fromMap(fileMap(hexId(6), size: UploadRules.maxBytes + 1));
    expect((await expectThrowsAsync<ApiException>(() => api.uploadSharedFile(big))).code, 'file_too_large');
    final token = UploadCancelToken()..cancel();
    expect((await expectThrowsAsync<ApiException>(() => api.uploadSharedFile(file, cancel: token))).kind,
        ApiErrorKind.cancelled);
    expect(t.uploads.isEmpty, true);
  });

  await test('server rejection surfaces the code and message', () async {
    final t = ScriptedTransport()..uploadAnswers.add(HttpResult(415, env(null, ok: false, code: 'content_mismatch')));
    final store = MemoryTokenStore();
    await store.write(session('acc-1', DateTime.now().toUtc().add(const Duration(minutes: 10))));
    final e = await expectThrowsAsync<ApiException>(() => ApiSession(t, store).uploadSharedFile(file));
    expect(e.code, 'content_mismatch');
    expect(e.kind, ApiErrorKind.unsupportedMediaType);
    expect(isRetryable(e), false);
  });

  await test('upload ids are validated before building URLs', () async {
    final api = ApiSession(ScriptedTransport(), MemoryTokenStore());
    expect((await expectThrowsAsync<ApiException>(() => api.getUpload('../users/me'))).code, 'upload_not_found');
    expect((await expectThrowsAsync<ApiException>(() => api.cancelUpload('x/../y'))).code, 'upload_not_found');
  });

  finish();
}
