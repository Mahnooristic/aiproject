// Phase 06 personal timetable models and requests.   dart run test/timetables_test.dart
import 'package:sta_core/sta_core.dart';

import '_harness.dart';

String hexId(int n) => n.toRadixString(16).padLeft(32, '0');

Map<String, Object?> env(Object? data, {bool ok = true, String? code}) => {
      'success': ok,
      'data': data,
      'error': ok ? null : {'code': code, 'message': 'msg $code', 'details': <Object?>[]},
      'meta': {'request_id': 'r1', 'timestamp': '2026-12-12T10:00:00Z'},
    };

Map<String, Object?> session(String id, String day, String start, String end, List<int> slots, String type,
        {String? room = 'CS-2', String? faculty = 'Dr. Rab Nawaz'}) =>
    {
      'id': id,
      'day': day,
      'start': start,
      'end': end,
      'slot_indices': slots,
      'subject': type == 'laboratory' ? 'Programming Fundamentals-Lab' : 'Calculus',
      'annotations': <String>[],
      'room': room,
      'faculty': faculty,
      'faculty_department': 'CS',
      'class_type': type,
      'sections': ['BCS-FA26-1A'],
      'consolidated': slots.length > 1,
      'merge_evidence': slots.length > 1 ? 'merged_cell' : 'none',
      'source_pages': [1],
      'confidence': 1.0,
      'warnings': <String>[],
      'edited_fields': room == 'CS LAB-9' ? ['room'] : <String>[],
      'original': room == 'CS LAB-9' ? {'room': 'CS LAB-2'} : <String, Object?>{},
    };

Map<String, Object?> timetable(String status) => {
      'id': hexId(7),
      'status': status,
      'role': 'student',
      'upload_id': hexId(9),
      'semester': 'Fall 2026',
      'version_label': 'V-4',
      'version_number': 4,
      'match': {
        'kind': 'student',
        'keys': ['BCS-FA26-1A'],
        'labels': ['BCS-FA26-1A'],
        'status': 'matched',
        'chosen_by_user': false,
        'query': 'BCS FA26 section A',
        'evidence': ['the timetable prints the section BCS-FA26-1A'],
        'warnings': <String>[],
      },
      'session_count': 2,
      'lab_count': 1,
      'edited': true,
      'created_at': '2026-12-12T10:00:00Z',
      'week': [
        {
          'day': 'Monday',
          'sessions': [
            session('a' * 16, 'Monday', '08:30', '10:00', [1], 'lecture', room: null)
          ]
        },
        {
          'day': 'Friday',
          'sessions': [
            session('b' * 16, 'Friday', '13:30', '16:30', [4, 5], 'laboratory', room: 'CS LAB-9')
          ]
        },
      ],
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

Future<ApiSession> session0(Recorder t) async {
  final store = MemoryTokenStore();
  final exp = DateTime.now().toUtc().add(const Duration(minutes: 10));
  await store.write(StoredSession(
      accessToken: 'a',
      refreshToken: 'r',
      accessExpiresAt: exp,
      refreshExpiresAt: exp.add(const Duration(days: 1)),
      rememberMe: true,
      userId: hexId(1)));
  return ApiSession(t, store);
}

Future<void> main() async {
  await test('match parsing: candidates, multiple choice for faculty', () {
    final m = TimetableMatch.fromJson({
      'upload_id': hexId(9),
      'kind': 'faculty',
      'status': 'needs_confirmation',
      'message': 'Several teachers in this timetable have your name.',
      'query': 'Muhammad Amjad',
      'multiple': true,
      'candidates': [
        {
          'key': 'muhammad amjad|ES',
          'label': 'Dr. Muhammad Amjad (ES)',
          'score': 90.0,
          'spellings': ['x']
        },
        {'key': 'muhammad amjad|MATH', 'label': 'Dr. Muhammad Amjad (MATH)', 'score': 90.0},
      ],
    });
    expect(m.status, MatchStatus.needsConfirmation);
    expectTrue(m.isFaculty && m.multiple);
    expect(m.candidates.length, 2);
    expect(m.selected, null);
    expect(TimetableMatch.fromJson({'upload_id': 'x', 'kind': 'student', 'status': 'weird', 'message': ''}).status,
        MatchStatus.unknown);
  });

  await test('timetable parsing: one session for a two-slot lab, missing values stay null, edits visible', () {
    final t = PersonalTimetable.fromJson(timetable('draft'));
    expectTrue(t.isDraft);
    expect(t.sessions.length, 2);
    final lab = t.dayOf('Friday')!.sessions.single;
    expectTrue(lab.isLab && lab.consolidated);
    expect(lab.timeRange, '13:30–16:30');
    expect(lab.editedFields.single, 'room');
    expect(lab.original['room'], 'CS LAB-2');
    expect(t.dayOf('Monday')!.sessions.single.room, null);
    expect(t.labels.single, 'BCS-FA26-1A');
  });

  await test('requests: draft with chosen keys, edit, confirm; bad ids never reach the network', () async {
    final t = Recorder()
      ..answers.addAll([
        HttpResult(201, env(timetable('draft'))),
        HttpResult(200, env(timetable('draft'))),
        HttpResult(200, env(timetable('active'))),
        HttpResult(404, env(null, ok: false, code: 'no_active_timetable')),
      ]);
    final api = await session0(t);
    await api.createDraft(hexId(9), keys: ['BCS-SP25-4B']);
    await api.editSession(hexId(7), 'b' * 16, room: '');
    final active = await api.confirmTimetable(hexId(7));
    expect(active.status, TimetableStatus.active);
    expect(await api.getActiveTimetable(), null);
    expect(t.sent.join(' | '),
        'POST /timetables/drafts | PATCH /timetables/${hexId(7)}/sessions/${'b' * 16} | POST /timetables/${hexId(7)}/confirm | GET /timetables/active');
    expect((t.bodies[0] as Map)['keys'].toString(), '[BCS-SP25-4B]');
    expect((t.bodies[1] as Map)['room'], '');
    expect((await expectThrowsAsync<ApiException>(() => api.getTimetable('../users/me'))).kind, ApiErrorKind.notFound);
    expect(
        (await expectThrowsAsync<ApiException>(() => api.editSession(hexId(7), '../x'))).kind, ApiErrorKind.notFound);
    expect((await expectThrowsAsync<ApiException>(() => api.getMatch('x'))).code, 'upload_not_found');
    expect(t.sent.length, 4);
  });

  await test('Phase 07: version check with differences, Replace flags, Keep Current, history', () async {
    final vc = VersionCheck.fromJson({
      'kind': 'new_version',
      'title': 'New Timetable Version Detected',
      'lines': [
        'Your current timetable is Fall 2026 V-3.',
        'The new document appears to be Fall 2026 V-4.',
        'If you continue, your personal timetable will be updated.'
      ],
      'replace_allowed': true,
      'actions': ['replace', 'keep', 'cancel'],
      'requires': <String, Object?>{},
      'current': {'label': 'Fall 2026 V-3', 'filename': 'v3.xlsx', 'version_label': 'V-3'},
      'incoming': {'label': 'Fall 2026 V-4', 'filename': 'v4.pdf', 'version_label': 'V-4'},
      'differences': {
        'available': true,
        'added': [
          {'day': 'Monday', 'start': '10:00', 'end': '11:30', 'subject': 'Programming Fundamentals'}
        ],
        'removed': <Object?>[],
        'changed': [
          {
            'subject': 'Calculus',
            'old': {'room': 'CS-99'},
            'new': {'room': 'CS-2'},
            'fields': {
              'room': {'old': 'CS-99', 'new': 'CS-2'}
            }
          }
        ],
        'moved': <Object?>[],
        'unchanged': 9,
        'total_changes': 2,
      },
    });
    expect(vc.kind, VersionKind.newVersion);
    expect(vc.lines[1], 'The new document appears to be Fall 2026 V-4.');
    expect(vc.current!.label, 'Fall 2026 V-3');
    expect(vc.differences!.added.single.when, 'Monday 10:00–11:30');
    expect(vc.differences!.changed.single.fields.keys.single, 'room');
    final sem = VersionCheck.fromJson({
      'kind': 'different_semester',
      'title': 'Different Semester Detected',
      'lines': <String>[],
      'replace_allowed': true,
      'actions': ['replace', 'keep', 'cancel'],
      'requires': {'switch_semester': true},
      'incoming': {'label': 'Spring 2027 V-1', 'filename': 's.xlsx'},
    });
    expectTrue(sem.needsSemesterSwitch && !sem.needsOlderConfirmation);
    expect(PersonalTimetable.fromJson({...timetable('superseded')}).status, TimetableStatus.archived);

    final t = Recorder()
      ..answers.addAll([
        HttpResult(200, env(timetable('active'))),
        HttpResult(200, env(timetable('declined'))),
        HttpResult(
            200,
            env([
              {
                'id': hexId(7),
                'status': 'archived',
                'upload_id': hexId(9),
                'labels': ['BCS-FA26-1A'],
                'session_count': 11,
                'created_at': '2026-12-12T10:00:00Z',
                'version_label': 'V-3',
                'archived_reason': 'replaced'
              }
            ])),
      ]);
    final api = await session0(t);
    await api.confirmTimetable(hexId(7), switchSemester: true);
    expect((t.bodies[0] as Map)['switch_semester'], true);
    expect((await api.keepCurrent(hexId(7))).status, TimetableStatus.declined);
    final h = await api.getHistory();
    expect(h.single.archivedReason, 'replaced');
    expect(h.single.versionLabel, 'V-3');
    expect(t.sent.join(' | '),
        'POST /timetables/${hexId(7)}/confirm | POST /timetables/${hexId(7)}/keep | GET /timetables/history');
  });

  await test('error texts', () {
    expect(timetableErrorMessage('no_active_timetable'),
        'You have no active timetable yet. Share your university timetable to create one.');
    expect(timetableErrorMessage('no_match', 'This timetable has no classes for BCS FA20.'),
        'This timetable has no classes for BCS FA20.');
  });

  finish();
}
