import 'dart:async';

import 'api_decode.dart';
import 'api_envelope.dart';
import 'api_exception.dart';
import 'app/feed.dart';
import 'reminders/reminders.dart';
import 'auth/models.dart';
import 'auth/token_store.dart';
import 'http/transport.dart';
import 'request_id.dart';
import 'timetables/timetables.dart';
import 'uploads/uploads.dart';

/// Why a session ended (emitted on [ApiSession.sessionEnded]).
enum SessionEndReason { loggedOut, refreshFailed, accountDeleted, passwordReset }

/// Authenticated API access + all auth flows used by the app.
///
/// * Adds `Authorization: Bearer <access token>` and `X-Request-ID`.
/// * Refreshes proactively shortly before the access token expires, and reactively once on a 401
///   `token_expired`. Concurrent requests share ONE refresh (single flight), so a rotated refresh
///   token is never sent twice (which the backend would treat as theft).
/// * When refreshing is impossible the stored session is cleared and [sessionEnded] fires.
class ApiSession {
  ApiSession(this.transport, this.store, {DateTime Function()? now}) : _now = now ?? DateTime.now;

  final HttpTransport transport;
  final TokenStore store;
  final DateTime Function() _now;
  final _ended = StreamController<SessionEndReason>.broadcast();
  Future<StoredSession?>? _refreshing;

  static const proactiveRefreshWindow = Duration(seconds: 30);

  Stream<SessionEndReason> get sessionEnded => _ended.stream;

  // ------------------------------------------------------------------ core request

  Future<T> call<T>(
    String method,
    String path, {
    Object? body,
    required T Function(Object? data) parse,
    bool auth = true,
  }) async {
    if (!auth) return _send(method, path, body, parse, null);
    return _authorized((access) => _send(method, path, body, parse, access));
  }

  /// Runs [request] with a valid access token: proactive refresh shortly before expiry, one reactive
  /// refresh + retry on 401 `token_expired`, and the session ends when the server revoked it.
  Future<T> _authorized<T>(Future<T> Function(String accessToken) request) async {
    var session = await store.read();
    if (session == null) {
      throw const ApiException(kind: ApiErrorKind.unauthorized, code: 'not_authenticated', message: 'Please log in.');
    }
    if (session.accessExpiresAt.isBefore(_now().toUtc().add(proactiveRefreshWindow))) {
      session = await _refreshOrEnd(session);
    }
    try {
      return await request(session.accessToken);
    } on ApiException catch (e) {
      if (e.kind == ApiErrorKind.unauthorized && e.code == 'token_expired') {
        final fresh = await _refreshOrEnd(session);
        return request(fresh.accessToken);
      }
      if (e.kind == ApiErrorKind.unauthorized && (e.code == 'session_revoked' || e.code == 'invalid_token')) {
        await _end(SessionEndReason.refreshFailed);
      }
      rethrow;
    }
  }

  Future<T> _send<T>(String method, String path, Object? body, T Function(Object?) parse, String? access) async {
    final headers = <String, String>{'X-Request-ID': newRequestId(), 'Accept': 'application/json'};
    if (access != null) headers['Authorization'] = 'Bearer $access';
    final res = await transport.send(method, path, jsonBody: body, headers: headers);
    return decodeApiResponse<T>(res.statusCode, res.body, parse);
  }

  Future<StoredSession> _refreshOrEnd(StoredSession current) async {
    final fresh = await refresh(current);
    if (fresh == null) {
      throw const ApiException(
          kind: ApiErrorKind.unauthorized,
          code: 'session_ended',
          message: 'Your session has ended. Please log in again.');
    }
    return fresh;
  }

  /// Rotates the refresh token. Single flight: concurrent callers await the same refresh.
  Future<StoredSession?> refresh([StoredSession? current]) {
    return _refreshing ??= () async {
      try {
        final s = current ?? await store.read();
        if (s == null) return null;
        final stored = await store.read();
        // Another caller may already have rotated it: use the newer session.
        if (stored != null && stored.refreshToken != s.refreshToken) return stored;
        try {
          final tokens = await _send('POST', '/auth/refresh', {'refresh_token': s.refreshToken},
              (d) => AuthTokens.fromJson(d, receivedAt: _now()), null);
          final next = StoredSession.fromTokens(tokens);
          await store.write(next);
          return next;
        } on ApiException catch (e) {
          if (e.kind == ApiErrorKind.unauthorized) {
            await _end(SessionEndReason.refreshFailed);
            return null;
          }
          rethrow; // network error: keep the session, the caller can retry
        }
      } finally {
        _refreshing = null;
      }
    }();
  }

  Future<void> _end(SessionEndReason reason) async {
    await store.clear();
    _ended.add(reason);
  }

  // ------------------------------------------------------------------ auth flows

  Future<UserProfile> registerStudent(Map<String, Object?> body) => call('POST', '/auth/register/student',
      body: body, auth: false, parse: (d) => UserProfile.fromJson(asMap(d)['user']));

  Future<UserProfile> registerFaculty(Map<String, Object?> body) => call('POST', '/auth/register/faculty',
      body: body, auth: false, parse: (d) => UserProfile.fromJson(asMap(d)['user']));

  /// Sign in with name, batch, program, roll number, section and the PIN chosen at the first sign-in.
  Future<AuthTokens> quickStart(Map<String, Object?> body) async {
    final t = await call('POST', '/auth/quick-start',
        body: body, auth: false, parse: (d) => AuthTokens.fromJson(d, receivedAt: _now()));
    await store.write(StoredSession.fromTokens(t));
    return t;
  }

  Future<AuthTokens> login(String login, String password, {required bool rememberMe}) async {
    final t = await call('POST', '/auth/login',
        body: {'login': login.trim(), 'password': password, 'remember_me': rememberMe},
        auth: false,
        parse: (d) => AuthTokens.fromJson(d, receivedAt: _now()));
    await store.write(StoredSession.fromTokens(t));
    return t;
  }

  /// Always clears the local session, even when the server cannot be reached.
  Future<void> logout({bool allDevices = false}) async {
    final s = await store.read();
    try {
      if (s != null) {
        await call('POST', '/auth/logout',
            body: {'refresh_token': s.refreshToken, 'all_devices': allDevices}, auth: false, parse: (d) => d);
      }
    } on ApiException {
      // the server-side session expires on its own; local sign-out must still happen
    } finally {
      await _end(SessionEndReason.loggedOut);
    }
  }

  /// Unauthenticated; the server returns no account data. Callers that are signed in reload the
  /// profile with [me] afterwards. An already-verified address fails like a wrong code (invalid_code).
  Future<void> verifyEmail(String email, String code) => call('POST', '/auth/verify-email',
      body: {'email': email.trim(), 'code': code.trim()}, auth: false, parse: (d) => d);

  Future<void> resendVerification(String email) =>
      call('POST', '/auth/resend-verification', body: {'email': email.trim()}, auth: false, parse: (d) => d);

  Future<void> forgotPassword(String email) =>
      call('POST', '/auth/forgot-password', body: {'email': email.trim()}, auth: false, parse: (d) => d);

  Future<void> resetPassword(
      {required String email, required String code, required String newPassword, required String confirm}) async {
    await call('POST', '/auth/reset-password',
        body: {'email': email.trim(), 'code': code.trim(), 'new_password': newPassword, 'confirm_password': confirm},
        auth: false,
        parse: (d) => d);
    // Every session of that account was revoked by the server; drop any local one.
    if (await store.read() != null) await _end(SessionEndReason.passwordReset);
  }

  Future<UserProfile> me() => call('GET', '/users/me', parse: UserProfile.fromJson);

  Future<UserProfile> updateProfile(Map<String, Object?> changes) =>
      call('PUT', '/users/me', body: changes, parse: UserProfile.fromJson);

  /// The server revokes every other session and returns a fresh one for this device.
  Future<AuthTokens> changePassword(
      {required String current, required String newPassword, required String confirm}) async {
    final remember = (await store.read())?.rememberMe ?? true;
    final t = await call('PUT', '/users/me/password',
        body: {
          'current_password': current,
          'new_password': newPassword,
          'confirm_password': confirm,
          'remember_me': remember
        },
        parse: (d) => AuthTokens.fromJson(d, receivedAt: _now()));
    await store.write(StoredSession.fromTokens(t));
    return t;
  }

  /// Quick-start accounts: a new PIN. Every other phone is signed out.
  Future<AuthTokens> changePin({required String current, required String newPin}) async {
    final t = await call('PUT', '/users/me/pin',
        body: {'current_pin': current, 'new_pin': newPin}, parse: (d) => AuthTokens.fromJson(d, receivedAt: _now()));
    await store.write(StoredSession.fromTokens(t));
    return t;
  }

  Future<void> deleteAccount(String password) async {
    await call('DELETE', '/users/me', body: {'password': password}, parse: (d) => d);
    await _end(SessionEndReason.accountDeleted);
  }

  // ------------------------------------------------------------------ uploads (Phase 03)

  static final _uploadId = RegExp(r'^[0-9a-f]{32}$');

  /// Uploads a file Android received through "Share with" / "Open with". The file is streamed from the
  /// app's private copy; [onProgress] reports request-body bytes. If the access token expires during the
  /// upload the file is sent again once with a fresh token. A duplicate (same bytes already uploaded by this
  /// user) returns the existing upload with `duplicate == true`.
  Future<UploadInfo> uploadSharedFile(SharedFile f, {UploadProgress? onProgress, UploadCancelToken? cancel}) {
    final local = UploadRules.precheck(f);
    if (local != null) return Future.error(local);
    return _authorized((access) async {
      if (cancel?.isCancelled ?? false) throw ApiException.cancelled();
      final res = await transport.upload(
        '/uploads',
        file: UploadPart(path: f.path, filename: f.displayName, contentType: f.mimeType, length: f.sizeBytes),
        fields: {
          'source': f.origin,
          if (f.sourceApp != null) 'source_app': f.sourceApp!,
          'client_sha256': f.sha256,
        },
        headers: {'X-Request-ID': newRequestId(), 'Accept': 'application/json', 'Authorization': 'Bearer $access'},
        onProgress: onProgress,
        cancel: cancel,
      );
      return decodeApiResponse(res.statusCode, res.body, UploadInfo.fromJson);
    });
  }

  Future<UploadInfo> getUpload(String id) => _checkedId(id) ?? call('GET', '/uploads/$id', parse: UploadInfo.fromJson);

  Future<List<UploadInfo>> listUploads({int limit = 20}) => call('GET', '/uploads?limit=${limit.clamp(1, 100)}',
      parse: (d) => [for (final i in (asMap(d)['items'] as List)) UploadInfo.fromJson(i)]);

  /// Retry: asks the server to check the stored file again (failed check, uncertain or invalid result).
  Future<UploadInfo> validateUpload(String id) =>
      _checkedId(id) ?? call('POST', '/uploads/$id/validate', parse: UploadInfo.fromJson);

  /// Polls an upload until the server has finished with it — validation and, for a valid timetable,
  /// extraction (or [timeout]); [onUpdate] sees every state. A large scanned PDF needs minutes of OCR.
  Future<UploadInfo> waitForValidation(String id,
      {Duration interval = const Duration(milliseconds: 800),
      Duration timeout = const Duration(minutes: 30),
      void Function(UploadInfo)? onUpdate}) async {
    final deadline = DateTime.now().add(timeout);
    while (true) {
      final u = await getUpload(id);
      onUpdate?.call(u);
      if (!u.status.inProgress || DateTime.now().isAfter(deadline)) return u;
      await Future<void>.delayed(interval);
    }
  }

  /// The timetable read from the file: every section, and the classes of [section] (or of the only one).
  Future<TimetablePreview> getPreview(String id, {String? section}) {
    final bad = _checkedId(id);
    if (bad != null) return bad.then((_) => throw StateError('unreachable'));
    final q = section == null ? '' : '?section=${Uri.encodeQueryComponent(section)}';
    return call('GET', '/uploads/$id/preview$q', parse: TimetablePreview.fromJson);
  }

  // ------------------------------------------------------------ Phase 06: personal timetables

  /// Which section / printed name of this timetable is yours (read-only).
  Future<TimetableMatch> getMatch(String uploadId) {
    final bad = _checkedId(uploadId);
    if (bad != null) return bad.then((_) => throw StateError('unreachable'));
    return call('GET', '/timetables/match?upload_id=$uploadId', parse: TimetableMatch.fromJson);
  }

  /// Generates a personal timetable for review; [keys] are the chosen candidates when the match needs
  /// confirmation. Nothing is activated until [confirmTimetable].
  Future<PersonalTimetable> createDraft(String uploadId, {List<String>? keys}) {
    final bad = _checkedId(uploadId);
    if (bad != null) return bad.then((_) => throw StateError('unreachable'));
    return call('POST', '/timetables/drafts',
        body: {'upload_id': uploadId, if (keys != null) 'keys': keys}, parse: PersonalTimetable.fromJson);
  }

  Future<PersonalTimetable> getTimetable(String id, {String? day}) =>
      _timetable('GET', id, day == null ? '' : '?day=$day');

  /// The active timetable, or null when the user has none yet.
  Future<PersonalTimetable?> getActiveTimetable({String? day}) async {
    try {
      return await call('GET', '/timetables/active${day == null ? '' : '?day=$day'}',
          parse: PersonalTimetable.fromJson);
    } on ApiException catch (e) {
      if (e.code == 'no_active_timetable') return null;
      rethrow;
    }
  }

  /// Corrects the subject, room or teacher of one class of a draft ("" = not printed for room / teacher).
  Future<PersonalTimetable> editSession(String timetableId, String sessionId,
      {String? subject, String? room, String? faculty}) {
    if (!_uploadId.hasMatch(timetableId) || !RegExp(r'^[0-9a-f]{16}$').hasMatch(sessionId)) {
      return Future.error(
          const ApiException(kind: ApiErrorKind.notFound, code: 'not_found', message: 'Timetable not found.'));
    }
    return call('PATCH', '/timetables/$timetableId/sessions/$sessionId',
        body: {
          if (subject != null) 'subject': subject,
          if (room != null) 'room': room,
          if (faculty != null) 'faculty': faculty
        },
        parse: PersonalTimetable.fromJson);
  }

  /// "Replace Timetable". Send the flags the version check asked for.
  Future<PersonalTimetable> confirmTimetable(String id,
      {bool switchSemester = false, bool acceptOlder = false, bool acceptUnknown = false}) {
    if (!_uploadId.hasMatch(id)) {
      return Future.error(
          const ApiException(kind: ApiErrorKind.notFound, code: 'not_found', message: 'Timetable not found.'));
    }
    return call('POST', '/timetables/$id/confirm',
        body: {'switch_semester': switchSemester, 'accept_older': acceptOlder, 'accept_unknown': acceptUnknown},
        parse: PersonalTimetable.fromJson);
  }

  /// "Keep Current": your active timetable stays; this version is recorded as declined.
  Future<PersonalTimetable> keepCurrent(String id) => _timetable('POST', id, '/keep');

  /// How a shared file relates to your active timetable (before generating a timetable from it).
  Future<VersionCheck> getVersionCheck(String uploadId) {
    final bad = _checkedId(uploadId);
    if (bad != null) return bad.then((_) => throw StateError('unreachable'));
    return call('GET', '/timetables/version-check?upload_id=$uploadId', parse: VersionCheck.fromJson);
  }

  /// Old and new version with the differences in your classes.
  Future<VersionCheck> getComparison(String timetableId) => _uploadId.hasMatch(timetableId)
      ? call('GET', '/timetables/$timetableId/comparison', parse: VersionCheck.fromJson)
      : Future.error(
          const ApiException(kind: ApiErrorKind.notFound, code: 'not_found', message: 'Timetable not found.'));

  /// Your version history (active, archived, declined), newest first.
  Future<List<PersonalTimetable>> getHistory() =>
      call('GET', '/timetables/history', parse: (d) => [for (final x in d as List) _historyItem(x)]);

  /// Notifications built from your own records (upcoming reminders first).
  Future<List<AppNotification>> getNotifications() =>
      call('GET', '/notifications', parse: (d) => [for (final x in d as List) AppNotification.fromJson(x)]);

  /// Ask the timetable assistant about YOUR active timetable.
  Future<AssistantAnswer> askAssistant(String question) =>
      call('POST', '/assistant/ask', body: {'question': question}, parse: AssistantAnswer.fromJson);

  /// Phase 09: what this phone should schedule (one reminder per class of the active timetable).
  Future<ReminderPlan> getReminderPlan() => call('GET', '/reminders/plan', parse: ReminderPlan.fromJson);

  Future<ReminderPreferences> getReminderPreferences() =>
      call('GET', '/reminders/preferences', parse: ReminderPreferences.fromJson);

  Future<ReminderPreferences> updateReminderPreferences({bool? enabled, int? leadMinutes}) =>
      call('PUT', '/reminders/preferences',
          body: {if (enabled != null) 'enabled': enabled, if (leadMinutes != null) 'lead_minutes': leadMinutes},
          parse: ReminderPreferences.fromJson);

  Future<Dashboard> getDashboard({String? day}) =>
      call('GET', '/dashboard${day == null ? '' : '?day=$day'}', parse: Dashboard.fromJson);

  static PersonalTimetable _historyItem(Object? raw) {
    final m = asMap(raw);
    return PersonalTimetable.fromJson({
      ...m,
      'role': m['role'] ?? '',
      'match': {'labels': m['labels'] ?? const <String>[]},
      'week': const <Object?>[],
    });
  }

  Future<PersonalTimetable> cancelTimetable(String id) => _timetable('POST', id, '/cancel');

  Future<PersonalTimetable> _timetable(String method, String id, String suffix) => _uploadId.hasMatch(id)
      ? call(method, '/timetables/$id$suffix', parse: PersonalTimetable.fromJson)
      : Future.error(
          const ApiException(kind: ApiErrorKind.notFound, code: 'not_found', message: 'Timetable not found.'));

  Future<UploadInfo> cancelUpload(String id) =>
      _checkedId(id) ?? call('POST', '/uploads/$id/cancel', parse: UploadInfo.fromJson);

  Future<UploadInfo>? _checkedId(String id) => _uploadId.hasMatch(id)
      ? null
      : Future.error(
          const ApiException(kind: ApiErrorKind.notFound, code: 'upload_not_found', message: 'Upload not found.'));

  Future<void> dispose() => _ended.close();
}
