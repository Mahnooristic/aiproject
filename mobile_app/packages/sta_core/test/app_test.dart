// Phase 08 app logic: timetable grid (a two-slot lab is ONE block), countdowns, day navigation, upload
// workflow stages, dashboard / notification / assistant parsing and requests.   dart run test/app_test.dart
import 'package:sta_core/sta_core.dart';

import '_harness.dart';

String hexId(int n) => n.toRadixString(16).padLeft(32, '0');

Map<String, Object?> env(Object? data) => {
      'success': true,
      'data': data,
      'error': null,
      'meta': {'request_id': 'r1', 'timestamp': '2026-12-12T10:00:00Z'},
    };

Map<String, Object?> upload(String status,
        {Map<String, Object?>? progress,
        Map<String, Object?>? extraction,
        Map<String, Object?>? extractionProgress,
        String decision = 'valid',
        String? failedStage}) =>
    {
      'id': hexId(9),
      'original_filename': 'CUI Timetable V-4.pdf',
      'file_type': 'pdf',
      'mime_type': 'application/pdf',
      'size_bytes': 1000,
      'sha256': 'a' * 64,
      'status': status,
      'source': 'share',
      'content_stored': true,
      'duplicate': false,
      'created_at': '2026-12-12T10:00:00.123Z',
      'status_updated_at': '2026-12-12T10:00:00.123Z',
      'activatable': status == 'extracted',
      'validation': status == 'validating'
          ? null
          : {
              'decision': decision,
              'confidence': 1.0,
              'activatable': decision == 'valid',
              'title': decision == 'valid' ? 'Timetable verified' : 'Invalid Timetable File',
              'message': 'm',
              'document_type': 'timetable',
            },
      'validation_progress': progress,
      'extraction': extraction,
      'extraction_progress': extractionProgress,
      'failed_stage': failedStage,
      'extraction_error': failedStage == 'extraction' ? 'The timetable grid could not be read.' : null,
    };

const summary = {
  'engine_version': 'extractor-1.1',
  'sections': 80,
  'lectures': 856,
  'labs': 178,
  'validation_passed': true,
};

class Recorder implements HttpTransport {
  final sent = <String>[];
  final bodies = <Object?>[];
  final answers = <HttpResult>[];
  @override
  Future<HttpResult> send(String method, String path,
      {Object? jsonBody, Map<String, String> headers = const {}}) async {
    sent.add('$method $path');
    bodies.add(jsonBody);
    return answers.removeAt(0);
  }

  @override
  Future<HttpResult> upload(String path,
          {required UploadPart file,
          Map<String, String> fields = const {},
          Map<String, String> headers = const {},
          UploadProgress? onProgress,
          UploadCancelToken? cancel}) =>
      throw UnimplementedError();
}

typedef C = ({String s, String e, String name});

Future<void> main() async {
  await test('a two-slot lab is ONE continuous block on the day grid', () {
    final day = <C>[
      (s: '08:30', e: '10:00', name: 'Calculus'),
      (s: '13:30', e: '16:30', name: 'Programming Fundamentals-Lab'), // slots 4 + 5
      (s: '10:00', e: '11:30', name: 'English'),
    ];
    final blocks = layoutDay<C>(day, (c) => c.s, (c) => c.e);
    expect(blocks.length, 3);
    final lab = blocks.firstWhere((b) => b.item.name.endsWith('Lab'));
    expect(lab.top, 300.0); // 13:30 is 300 min after 08:30
    expect(lab.height, 180.0); // one block of 3 h, not two of 1.5 h
    expect(lab.lanes, 1);
    expect(blocks.first.item.name, 'Calculus'); // ordered by start
  });

  await test('overlapping classes get side-by-side lanes; touching ones do not', () {
    final blocks = layoutDay<C>([
      (s: '08:30', e: '10:00', name: 'A'),
      (s: '09:00', e: '10:30', name: 'B'),
      (s: '10:30', e: '12:00', name: 'C'),
    ], (c) => c.s, (c) => c.e);
    final a = blocks.firstWhere((b) => b.item.name == 'A'), b = blocks.firstWhere((b) => b.item.name == 'B');
    final c = blocks.firstWhere((b) => b.item.name == 'C');
    expect('${a.lane}/${a.lanes} ${b.lane}/${b.lanes} ${c.lane}/${c.lanes}', '0/2 1/2 0/1');
  });

  await test('day navigation: Monday–Friday, today first, weekend only when used', () {
    expect(visibleDays(['Monday', 'Friday']).join(','), 'Monday,Tuesday,Wednesday,Thursday,Friday');
    expect(visibleDays(['Saturday']).last, 'Saturday');
    expect(initialDayIndex(DateTime(2026, 12, 9), weekdays), 2); // a Wednesday
    expect(initialDayIndex(DateTime(2026, 12, 13), weekdays), 0); // Sunday -> Monday
  });

  await test('countdown and duration texts', () {
    expect(formatCountdown(const Duration(hours: 2, minutes: 5)), 'in 2 h 05 min');
    expect(formatCountdown(const Duration(minutes: 12)), 'in 12 min');
    expect(formatCountdown(const Duration(seconds: 20)), 'in 1 min');
    expect(formatCountdown(const Duration(days: 2, hours: 3)), 'in 2 d 3 h');
    expect(formatCountdown(const Duration(minutes: 40), inProgress: true), 'ends in 40 min');
    expect(formatCountdown(Duration.zero), 'now');
    expect(durationLabel('13:30', '16:30'), '13:30–16:30 · 3 h');
    expect(durationLabel('08:30', '10:00'), '08:30–10:00 · 1 h 30 min');
  });

  await test('upload workflow stages follow the server state', () {
    String row(List<FlowStage> s) => s.map((x) => '${x.key}:${x.state.name}').join(' ');
    var s = uploadStages(fileName: 'tt.pdf', fileType: 'pdf', sentFraction: 0.42);
    expect(s[1].detail, '42 %');
    expect(row(s),
        'file:done upload:active validation:pending processing:pending preview:pending version:pending confirmation:pending');
    s = uploadStages(
        fileName: 'tt.pdf',
        fileType: 'pdf',
        upload: UploadInfo.fromJson(upload('validating', progress: {'step': 3, 'total': 10, 'key': 'text'})));
    expect(row(s).startsWith('file:done upload:done validation:active processing:pending'), true);
    expect(s[2].detail, '3/10');
    s = uploadStages(
        fileName: 'x.pdf', fileType: 'pdf', upload: UploadInfo.fromJson(upload('invalid', decision: 'invalid')));
    expect(row(s),
        'file:done upload:done validation:failed processing:skipped preview:skipped version:skipped confirmation:skipped');
    expect(s[2].detail, 'Invalid Timetable File');
    s = uploadStages(
        fileName: 'tt.pdf',
        fileType: 'pdf',
        upload: UploadInfo.fromJson(upload('processing',
            extractionProgress: {'step': 7, 'total': 14, 'key': 'layout', 'name': 'Layout detection'})));
    expect(s[3].state, StageState.active);
    expect(s[3].detail, '7/14 Layout detection');
    s = uploadStages(
        fileName: 'tt.pdf', fileType: 'pdf', upload: UploadInfo.fromJson(upload('failed', failedStage: 'extraction')));
    expect('${s[2].state.name} ${s[3].state.name}', 'done failed');
    final vc = VersionCheck.fromJson({
      'kind': 'new_version',
      'title': 'New Timetable Version Detected',
      'lines': <String>[],
      'replace_allowed': true,
      'actions': ['replace', 'keep', 'cancel'],
      'incoming': {'label': 'Fall 2026 V-4', 'filename': 'v4.pdf'},
    });
    s = uploadStages(
        fileName: 'tt.pdf',
        fileType: 'pdf',
        upload: UploadInfo.fromJson(upload('extracted', extraction: summary)),
        version: vc);
    expect(
        row(s), 'file:done upload:done validation:done processing:done preview:done version:done confirmation:pending');
    expect(s[4].detail, '80 sections · 856 classes');
    expect(s[5].detail, 'New Timetable Version Detected');
    s = uploadStages(
        fileName: 'tt.pdf',
        fileType: 'pdf',
        upload: UploadInfo.fromJson(upload('extracted', extraction: summary)),
        version: vc,
        confirmed: true);
    expect(s.last.state, StageState.done);
  });

  await test('dashboard: next class with server times, clock offset, today with one lab card', () {
    final d = Dashboard.fromJson({
      'has_timetable': true,
      'today': 'Friday',
      'semester': 'Fall 2026',
      'version_label': 'V-4',
      'server_time': '2026-12-11T08:00:00',
      'timezone': 'Asia/Karachi',
      'today_classes': [
        {
          'session_id': 's1',
          'day': 'Friday',
          'start': '13:30',
          'end': '16:30',
          'subject': 'Programming Fundamentals-Lab',
          'room': 'CS LAB-2',
          'faculty': 'Dr. Rab Nawaz',
          'class_type': 'laboratory',
          'consolidated': true,
          'sections': ['BCS-FA26-1A'],
        }
      ],
      'next_class': {
        'session_id': 's1',
        'day': 'Friday',
        'start': '13:30',
        'end': '16:30',
        'subject': 'Programming Fundamentals-Lab',
        'class_type': 'laboratory',
        'consolidated': true,
        'sections': ['BCS-FA26-1A'],
        'starts_at': '2026-12-11T08:30:00',
        'ends_at': '2026-12-11T11:30:00',
        'in_progress': false,
      },
    });
    expect(d.todayClasses.single.isLab && d.todayClasses.single.consolidated, true);
    expect(d.todayClasses.single.sections.single, 'BCS-FA26-1A');
    final nc = d.nextClass!;
    expect(nc.startsAt, DateTime.utc(2026, 12, 11, 8, 30));
    expect(formatCountdown(nc.startsAt.difference(d.serverTime!)), 'in 30 min');
    expect(d.clockOffset(DateTime.utc(2026, 12, 11, 7, 58)), const Duration(minutes: 2));
  });

  await test('notifications and assistant: parsing and requests', () async {
    final t = Recorder()
      ..answers.addAll([
        HttpResult(
            200,
            env([
              {
                'id': 'reminder:1',
                'kind': 'reminder',
                'title': 'Class reminder: Calculus',
                'body': 'Monday 08:30',
                'at': '2026-12-14T03:00:00',
                'upcoming': true,
                'route': '/timetable/week'
              },
              {
                'id': 'invalid:9',
                'kind': 'invalid_file',
                'title': 'Invalid Timetable File',
                'body': 'x.pdf cannot be used to generate your timetable.',
                'at': '2026-12-12T10:00:00',
                'route': '/invalid?upload=9'
              },
            ])),
        HttpResult(
            200,
            env({
              'question': 'next class',
              'intent': 'next_class',
              'answer': 'Your next class is Monday 08:30–10:00: Calculus, CS-2, Dr. A.',
              'grounded': true,
              'session_ids': ['s1'],
              'suggestions': <String>[],
            })),
      ]);
    final store = MemoryTokenStore();
    final exp = DateTime.now().toUtc().add(const Duration(minutes: 10));
    await store.write(StoredSession(
        accessToken: 'a',
        refreshToken: 'r',
        accessExpiresAt: exp,
        refreshExpiresAt: exp.add(const Duration(days: 1)),
        rememberMe: true,
        userId: hexId(1)));
    final api = ApiSession(t, store);
    final n = await api.getNotifications();
    expect(n.length, 2);
    expect(n.first.upcoming && !n.first.unreadSince(null), true); // reminders are never "unread"
    expect(n.last.unreadSince(DateTime.utc(2026, 12, 12, 9)), true);
    expect(n.last.unreadSince(DateTime.utc(2026, 12, 12, 11)), false);
    final a = await api.askAssistant('next class');
    expect(a.grounded && a.sessionIds.single == 's1', true);
    expect(t.sent.join(' | '), 'GET /notifications | POST /assistant/ask');
    expect((t.bodies[1] as Map)['question'], 'next class');
  });

  finish();
}
