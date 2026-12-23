// Phase 03: the app's upload path (ApiSession.uploadSharedFile + a real HTTP transport) against a LIVE
// backend and real MongoDB/GridFS. Files are handed over exactly as the Android share core does it: a private
// copy on disk plus its SHA-256.
//
//   STA_API_URL=... STA_OUTBOX_DIR=... STA_SAMPLES_DIR=... STA_WORK_DIR=... dart run test/upload_contract_test.dart
//
// Prints a `SUMMARY {json}` line; tests/integration/test_frontend_backend_contract.py then checks MongoDB.
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:sta_core/sta_core.dart';

import '_harness.dart';
import 'support/io_transport.dart';

late IoTransport transport;
late Directory outbox, samples, work;
final rnd = Random.secure().nextInt(1 << 30).toRadixString(36);
var _n = 0;

/// The server sends the email just after it answers, so the file may appear a moment later.
Future<String> latestCode(String email, String kind) async {
  for (var i = 0; i < 50; i++) {
    final code = _findCode(email, kind);
    if (code != null) return code;
    await Future<void>.delayed(const Duration(milliseconds: 100));
  }
  throw StateError('no $kind email for $email');
}

String? _findCode(String email, String kind) {
  final files = outbox.listSync().whereType<File>().where((f) => f.path.endsWith('.json')).toList()
    ..sort((a, b) => a.path.compareTo(b.path));
  for (final f in files.reversed) {
    final m = jsonDecode(f.readAsStringSync()) as Map<String, Object?>;
    if (m['to'] == email.toLowerCase() && m['kind'] == kind) return m['code'] as String;
  }
  return null;
}

Future<String> sha256Of(String path) async =>
    ((await Process.run('sha256sum', [path])).stdout as String).split(' ').first;

String hexId() => List.generate(32, (_) => Random.secure().nextInt(16).toRadixString(16)).join();

/// What the Kotlin share core hands to Flutter: a private copy + metadata.
Future<SharedFile> received(String sample, String type,
    {String? name, String? sha, String sourceApp = 'com.whatsapp'}) async {
  final id = hexId();
  final copy = File('${work.path}/$id.${type == 'jpeg' ? 'jpg' : type}');
  await File('${samples.path}/$sample').copy(copy.path);
  return SharedFile.fromMap({
    'id': id,
    'path': copy.path,
    'displayName': name ?? sample,
    'fileType': type,
    'sizeBytes': await copy.length(),
    'sha256': sha ?? await sha256Of(copy.path),
    'origin': 'share',
    'sourceApp': sourceApp,
    'batchId': 'b${_n++}',
    'batchSize': 1,
    'receivedAtMillis': DateTime.now().millisecondsSinceEpoch,
  });
}

Future<SharedFile> bigPdf(int bytes) async {
  final id = hexId();
  final f = File('${work.path}/$id.pdf');
  final raf = await f.open(mode: FileMode.write);
  await raf.writeFrom(utf8.encode('%PDF-1.7\n'));
  await raf.setPosition(bytes - 7);
  await raf.writeFrom(utf8.encode('\n%%EOF\n'));
  await raf.close();
  return SharedFile.fromMap({
    'id': id,
    'path': f.path,
    'displayName': 'big.pdf',
    'fileType': 'pdf',
    'sizeBytes': bytes,
    'sha256': await sha256Of(f.path),
    'origin': 'open_with',
    'batchId': 'big',
    'batchSize': 1,
    'receivedAtMillis': DateTime.now().millisecondsSinceEpoch,
  });
}

Map<String, Object?> student(String tag) => {
      'full_name': 'Upload Student $tag',
      'registration_number': 'SP25-BCS-${(100 + tag.hashCode.abs() % 899)}',
      'email': 'up.$tag.$rnd@cuivehari.edu.pk',
      'username': 'up_${tag}_$rnd',
      'department': 'Computer Science',
      'program': 'BCS',
      'batch': 'SP25',
      'section': 'A',
      'password': 'Timetable2026',
      'confirm_password': 'Timetable2026',
      'accept_terms': true,
    };

Future<ApiSession> signedIn(String tag, {bool verify = true}) async {
  final api = ApiSession(transport, MemoryTokenStore());
  final body = student(tag);
  await api.registerStudent(body);
  if (verify) await api.verifyEmail(body['email'] as String, await latestCode(body['email'] as String, 'verify'));
  await api.login(body['username'] as String, 'Timetable2026', rememberMe: true);
  return api;
}

Future<void> main() async {
  final env = Platform.environment;
  if (env['STA_API_URL'] == null || env['STA_OUTBOX_DIR'] == null || env['STA_SAMPLES_DIR'] == null) {
    stdout.writeln('STA_API_URL / STA_OUTBOX_DIR / STA_SAMPLES_DIR not set; skipping upload contract test');
    exit(0);
  }
  transport = IoTransport(env['STA_API_URL']!);
  outbox = Directory(env['STA_OUTBOX_DIR']!);
  samples = Directory(env['STA_SAMPLES_DIR']!);
  work = Directory(env['STA_WORK_DIR'] ?? Directory.systemTemp.createTempSync('sta_up').path)
    ..createSync(recursive: true);
  final ttl = int.parse(env['STA_ACCESS_TTL'] ?? '5');
  stdout.writeln('upload contract test against ${env['STA_API_URL']}');
  final summary = <String, Object?>{};

  final a = await signedIn('a');
  final ids = <String, String>{};

  await test('logged out: the shared file is kept and nothing is sent; after login it uploads', () async {
    final loggedOut = ApiSession(transport, MemoryTokenStore());
    final f = await received('timetable.csv', 'csv');
    final e = await expectThrowsAsync<ApiException>(() => loggedOut.uploadSharedFile(f));
    expect(e.code, 'not_authenticated');
    expectTrue(File(f.path).existsSync(), 'pending copy kept');
    final body = student('resume');
    await loggedOut.registerStudent(body);
    await loggedOut.verifyEmail(body['email'] as String, await latestCode(body['email'] as String, 'verify'));
    await loggedOut.login(body['username'] as String, 'Timetable2026', rememberMe: false);
    final u = await loggedOut.uploadSharedFile(f); // resumed upload
    expect(u.status, UploadStatus.validating); // Phase 04: validation starts at once
    expect(u.fileType, 'csv');
  });

  for (final (sample, type) in [
    ('CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf', 'pdf'),
    ('timetable.xlsx', 'xlsx'),
    ('timetable.xls', 'xls'),
    ('timetable.csv', 'csv'),
    ('IMG-20261212-WA0001.jpg', 'jpeg'),
    ('Screenshot_2026-12-12.png', 'png'),
  ]) {
    await test('upload $type with progress', () async {
      final f = await received(sample, type);
      final progress = <int>[];
      var total = 0;
      final u = await a.uploadSharedFile(f, onProgress: (s, t) {
        progress.add(s);
        total = t;
      });
      expect(u.fileType, type);
      expect(u.sha256, f.sha256);
      expect(u.sizeBytes, f.sizeBytes);
      expect(u.duplicate, false);
      expect(u.status, UploadStatus.validating);
      expect(u.progress?.total, 10);
      expectTrue(u.contentStored);
      expectTrue(progress.isNotEmpty && progress.last == total && total > f.sizeBytes, 'progress reaches total');
      for (var i = 1; i < progress.length; i++) {
        expectTrue(progress[i] >= progress[i - 1], 'monotonic');
      }
      ids[type] = u.id;
    });
  }

  await test('the same timetable shared again is detected as a duplicate (same upload)', () async {
    final f = await received('CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf', 'pdf',
        name: 'copy from Drive.pdf', sourceApp: 'com.google.android.apps.docs');
    final u = await a.uploadSharedFile(f);
    expect(u.duplicate, true);
    expect(u.id, ids['pdf']);
    expect(u.originalFilename, 'CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf');
  });

  await test('validation screen data: the real timetable is verified, with live progress', () async {
    final seen = <int>[];
    final u = await a.waitForValidation(ids['pdf']!,
        interval: const Duration(milliseconds: 50), onUpdate: (x) => seen.add(x.progress?.step ?? 10));
    // Phase 05: the same background job goes on to read the timetable (validated -> processing -> extracted)
    expect(u.status, UploadStatus.extracted);
    expectTrue(u.activatable);
    final v = u.validation!;
    expect(v.decision, ValidationDecision.valid);
    expect(v.title, 'Timetable verified');
    expect(v.semester, 'Fall 2026');
    expect(v.versionLabel, 'V-4');
    expect(v.documentDate, '2026-10-05');
    expect(v.sectionCount, 79);
    expect(v.steps.map((x) => x.key).join(','), ValidationCopy.steps.map((x) => x.$1).join(','));
    for (var i = 1; i < seen.length; i++) {
      expectTrue(seen[i] >= seen[i - 1], 'progress moves forward');
    }
    final list = await a.listUploads(limit: 50);
    expectTrue(ids.values.every((id) => list.any((x) => x.id == id)));
  });

  await test('a disguised file is refused with a clear reason', () async {
    final f = await received('setup.exe.pdf', 'pdf', name: 'timetable.pdf');
    final e = await expectThrowsAsync<ApiException>(() => a.uploadSharedFile(f));
    expect(e.code, 'content_mismatch');
    expect(e.kind, ApiErrorKind.unsupportedMediaType);
    expect(isRetryable(e), false);
  });

  await test('a file damaged on the way is detected (checksum)', () async {
    final f = await received('timetable.csv', 'csv', sha: 'f' * 64);
    final e = await expectThrowsAsync<ApiException>(() => a.uploadSharedFile(f));
    expect(e.code, 'integrity_mismatch');
    expectTrue(isRetryable(e));
  });

  await test('large file: 25 MB limit enforced on the phone and by the server over real HTTP', () async {
    final big = await bigPdf(UploadRules.maxBytes + 1);
    final local = await expectThrowsAsync<ApiException>(() => a.uploadSharedFile(big));
    expect(local.code, 'file_too_large'); // refused before any network traffic
    // bypass the client check: the server must refuse it too, with and without Content-Length
    final s = (await a.refresh())!;
    for (final chunked in [false, true]) {
      transport.chunkedUploads = chunked;
      try {
        final res = await transport.upload('/uploads',
            file:
                UploadPart(path: big.path, filename: 'big.pdf', contentType: 'application/pdf', length: big.sizeBytes),
            headers: {'Authorization': 'Bearer ${s.accessToken}'});
        expect(res.statusCode, 413, 'chunked=$chunked');
        expect(asMap(asMap(res.body)['error'])['code'], 'file_too_large');
      } on ApiException catch (e) {
        // The server answered 413 and closed while the client was still sending; some stacks then only
        // see the reset. Either way nothing was stored (checked in MongoDB afterwards).
        expect(e.kind, ApiErrorKind.network, 'chunked=$chunked');
        summary['oversize_reset_chunked_$chunked'] = true;
      } finally {
        transport.chunkedUploads = false;
      }
    }
    summary['oversize_sha'] = big.sha256;
    final atLimit = await bigPdf(UploadRules.maxBytes);
    final u = await a.uploadSharedFile(atLimit);
    expect(u.sizeBytes, UploadRules.maxBytes);
    ids['at_limit'] = u.id;
  });

  await test('cancelling mid-upload stops it and stores nothing', () async {
    final f = await bigPdf(20 * 1024 * 1024);
    final token = UploadCancelToken();
    var maxSent = 0;
    final e = await expectThrowsAsync<ApiException>(() => a.uploadSharedFile(f, cancel: token, onProgress: (s, t) {
          maxSent = s;
          if (s > t * 0.3) token.cancel();
        }));
    expect(e.kind, ApiErrorKind.cancelled);
    expectTrue(maxSent < f.sizeBytes, 'stopped before the end');
    expectTrue(File(f.path).existsSync(), 'pending copy kept for retry');
    summary['cancelled_sha'] = f.sha256;
    final list = await a.listUploads(limit: 100);
    expectTrue(list.every((u) => u.sha256 != f.sha256));
  });

  await test('access token expires before the upload: refreshed transparently', () async {
    await Future<void>.delayed(Duration(seconds: ttl + 1));
    final u = await a.uploadSharedFile(await received('Screenshot_2026-12-12.png', 'png', name: 'later.png'));
    expect(u.duplicate, true); // same bytes as the earlier PNG
  });

  await test('cancel an upload: content removed, the same file can be shared again', () async {
    final c = await a.cancelUpload(ids['xls']!);
    expect(c.status, UploadStatus.cancelled);
    expect(c.contentStored, false);
    final again = await a.uploadSharedFile(await received('timetable.xls', 'xls'));
    expect(again.duplicate, false);
    expectTrue(again.id != ids['xls']);
    ids['xls_again'] = again.id;
  });

  final b = await signedIn('b');
  await test('another account cannot see the upload and gets its own copy of the same file', () async {
    final e = await expectThrowsAsync<ApiException>(() => b.getUpload(ids['pdf']!));
    expect(e.kind, ApiErrorKind.notFound);
    expect((await b.listUploads()).isEmpty, true);
    final u = await b.uploadSharedFile(await received('CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf', 'pdf'));
    expect(u.duplicate, false);
    expectTrue(u.id != ids['pdf']);
    summary['b_pdf'] = u.id;
  });

  await test('Phase 04: an unrelated document is refused with the required wording and a reason', () async {
    final f = await received('fee_challan_fall2026.pdf', 'pdf');
    final up = await a.uploadSharedFile(f);
    final u = await a.waitForValidation(up.id, interval: const Duration(milliseconds: 100));
    expect(u.status, UploadStatus.invalid);
    expect(u.activatable, false);
    final v = u.validation!;
    expect(v.title, ValidationCopy.invalidTitle);
    expect(v.message, ValidationCopy.invalidMessage);
    expectTrue(v.reason!.startsWith('This looks like a fee challan'));
    expect(v.documentType, 'fee_challan');
    expectTrue(u.canRetryValidation);
    final again = await a.validateUpload(u.id); // Retry
    expect(again.status, UploadStatus.validating);
    final done = await a.waitForValidation(u.id, interval: const Duration(milliseconds: 100));
    expect(done.status, UploadStatus.invalid);
    expect(done.validationAttempts, 2);
    summary['invalid_upload'] = u.id;
  });

  await test('Phase 04: an ambiguous schedule needs review and is never activatable', () async {
    final f = await received('office_meeting_schedule.xlsx', 'xlsx');
    final u = await a.waitForValidation((await a.uploadSharedFile(f)).id, interval: const Duration(milliseconds: 100));
    expect(u.status, UploadStatus.needsReview);
    expect(u.activatable, false);
    expect(u.validation!.decision, ValidationDecision.uncertain);
    expect(u.validation!.activatable, false);
    summary['uncertain_upload'] = u.id;
  });

  await test('Phase 05: extraction summary and preview of the real timetable', () async {
    final u = await a.getUpload(ids['pdf']!);
    final e = u.extraction!;
    expect(e.sections, 80);
    expect(e.lectures, 856);
    expect(e.labsConsolidated, 152);
    expectTrue(e.validationPassed);
    expect(e.versionLabel, 'V-4');
    expectTrue(u.hasPreview);
    final all = await a.getPreview(u.id);
    expect(all.sections.length, 80);
    expect(all.section, null);
    expect(all.slots.where((s) => !s.isBreak).map((s) => s.start).join(','), '08:30,10:00,11:30,13:30,15:00,16:30');
    final p = await a.getPreview(u.id, section: 'BCS-FA26-1A');
    final sec = p.section!;
    expect(sec.brief.sectionId, 'BCS-FA26-1A');
    expect(sec.items.length, 12);
    final labs = sec.on('Friday').where((l) => l.isLab).toList();
    expect(labs.length, 1); // one record for the lab over two slots
    expect('${labs.single.start}-${labs.single.end}', '13:30-16:30');
    expect(labs.single.room, 'CS LAB-2');
    final group = await a.getPreview(u.id, section: 'BAG-FA23-7 Soil S'); // spaces are encoded in the query
    expect(group.section!.brief.groupLabel, 'Soil S');
    final missing = await expectThrowsAsync<ApiException>(() => a.getPreview(u.id, section: 'XYZ-FA26-9'));
    expect(missing.kind, ApiErrorKind.notFound);
    final other = await signedIn('b3');
    final e2 = await expectThrowsAsync<ApiException>(() => other.getPreview(u.id));
    expect(e2.kind, ApiErrorKind.notFound);
  });

  await test('Phase 06: personal timetable: match, review, edit, confirm; isolated from other users', () async {
    final m = await a.getMatch(ids['pdf']!);
    expect(m.status, MatchStatus.matched);
    expect(m.selected, 'BCS-SP25-4A'); // profile BCS / SP25 / A
    expect(await a.getActiveTimetable(), null); // nothing active before confirmation
    final d = await a.createDraft(ids['pdf']!);
    expectTrue(d.isDraft);
    expect(d.labels.single, 'BCS-SP25-4A');
    expect(d.week.length, 5);
    for (final l in d.sessions.where((s) => s.isLab)) {
      expectTrue(l.consolidated && l.slotIndices.length == 2, l.subject); // a two-slot lab is one session
    }
    final first = d.sessions.first;
    final edited = await a.editSession(d.id, first.id, room: 'ROOM-9');
    expect(edited.sessions.firstWhere((s) => s.id == first.id).editedFields.join(), 'room');
    final other = await signedIn('b4');
    final e = await expectThrowsAsync<ApiException>(() => other.getTimetable(d.id));
    expect(e.kind, ApiErrorKind.notFound);
    final e2 = await expectThrowsAsync<ApiException>(() => other.confirmTimetable(d.id));
    expect(e2.kind, ApiErrorKind.notFound);
    final active = await a.confirmTimetable(d.id);
    expect(active.status, TimetableStatus.active);
    final now = await a.getActiveTimetable(day: 'Friday');
    expect(now!.id, d.id);
    expect(now.week.single.day, 'Friday');
    expect(await other.getActiveTimetable(), null);
    summary['a_timetable'] = d.id;
    // Phase 07: the same file again is a duplicate of the active version; dashboard, reminders, history
    final vc = await a.getVersionCheck(ids['pdf']!);
    expect(vc.kind, VersionKind.duplicate);
    expect(vc.replaceAllowed, false);
    final dash = await a.getDashboard(day: 'Friday');
    expectTrue(dash.hasTimetable);
    expect(dash.versionLabel, 'V-4');
    expect(dash.remindersScheduled, d.sessionCount); // one reminder per class (a two-slot lab is one class)
    final hist = await a.getHistory();
    expect(hist.single.status, TimetableStatus.active);
    expect((await other.getDashboard()).hasTimetable, false);
    // Phase 08: next class with real times, notifications, the assistant (all from A's own records)
    final full = await a.getDashboard();
    final nc = full.nextClass!;
    expectTrue(nc.endsAt.isAfter(nc.startsAt));
    expectTrue(nc.inProgress || !nc.startsAt.isBefore(full.serverTime!.subtract(const Duration(seconds: 1))));
    expect(nc.info.sections.single, 'BCS-SP25-4A');
    final feed = await a.getNotifications();
    expectTrue(feed.any((n) => n.kind == 'activated'));
    expect(feed.where((n) => n.upcoming).length, 5); // the next five class reminders
    final ans = await a.askAssistant('When are my labs?');
    expect(ans.intent, 'labs');
    expectTrue(ans.grounded && ans.sessionIds.isNotEmpty);
    expect((await other.askAssistant('When are my labs?')).intent, 'no_timetable');
    expectTrue((await other.getNotifications()).every((n) => n.kind != 'activated'));
    // Phase 09: the reminder plan the phone schedules: one per class, labs once, A's own only
    final plan = await a.getReminderPlan();
    expect(plan.userId, (await a.me()).id);
    expect(plan.reminders.length, d.sessionCount);
    expect(plan.reminders.map((r) => r.key).toSet().length, d.sessionCount); // unique keys
    for (final lab in d.sessions.where((s) => s.isLab)) {
      final rs = plan.reminders.where((r) => r.sessionId == lab.id).toList();
      expect(rs.length, 1, lab.subject); // the two-slot lab: ONE reminder, 30 minutes before its first slot
      expect(rs.single.classEnd, lab.end);
      final start = int.parse(lab.start.substring(0, 2)) * 60 + int.parse(lab.start.substring(3));
      final at = int.parse(rs.single.remindAt.substring(0, 2)) * 60 + int.parse(rs.single.remindAt.substring(3));
      expect(start - at, 30);
    }
    expectTrue(plan.reminders.every((r) => r.nextFireAt.isAfter(DateTime.now().toUtc())));
    final otherPlan = await other.getReminderPlan();
    expectTrue(otherPlan.reminders.isEmpty && otherPlan.userId != plan.userId);
    final prefs = await other.updateReminderPreferences(enabled: false);
    expect(prefs.enabled, false);
    expect((await a.getReminderPlan()).reminders.length, d.sessionCount); // A is not affected
  });

  await test('Phase 04: a validated timetable cannot be re-checked; someone else cannot retry it', () async {
    final e = await expectThrowsAsync<ApiException>(() => a.validateUpload(ids['pdf']!));
    expect(e.code, 'not_revalidatable');
    final b2 = await signedIn('b2');
    final e2 = await expectThrowsAsync<ApiException>(() => b2.validateUpload(ids['pdf']!));
    expect(e2.kind, ApiErrorKind.notFound);
  });

  await test('unverified account: upload refused until the email is verified', () async {
    final c = await signedIn('c', verify: false);
    final f = await received('timetable.csv', 'csv');
    final e = await expectThrowsAsync<ApiException>(() => c.uploadSharedFile(f));
    expect(e.code, 'email_not_verified');
    expectTrue(uploadErrorMessage(e.code).contains('Verify'));
  });

  summary['a_ids'] = ids;
  summary['a_user'] = (await a.me()).id;
  stdout.writeln('SUMMARY ${jsonEncode(summary)}');
  transport.close();
  finish();
}
