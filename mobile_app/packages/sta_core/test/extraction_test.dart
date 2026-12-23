// Phase 05 extraction summary / preview parsing and the preview request.   dart run test/extraction_test.dart

import 'package:sta_core/sta_core.dart';

import '_harness.dart';

String hexId(int n) => n.toRadixString(16).padLeft(32, '0');

Map<String, Object?> env(Object? data, {bool ok = true, String? code}) => {
      'success': ok,
      'data': data,
      'error': ok ? null : {'code': code, 'message': 'msg $code', 'details': <Object?>[]},
      'meta': {'request_id': 'r1', 'timestamp': '2026-12-12T10:00:00Z'},
    };

Map<String, Object?> validation(String decision) => {
      'decision': decision,
      'confidence': 1.0,
      'activatable': decision == 'valid',
      'title': 'Timetable verified',
      'message': 'm',
      'document_type': 'class_timetable',
    };

Map<String, Object?> summary({bool passed = true}) => {
      'engine_version': 'extractor-1.1',
      'sections': 80,
      'lectures': 856,
      'labs': 178,
      'labs_consolidated': 152,
      'extended': 141,
      'faculty': 150,
      'rooms': 45,
      'pages': 80,
      'pages_ocr': 0,
      'duration_ms': 800,
      'validation_passed': passed,
      'validation_errors': passed ? 0 : 2,
      'validation_warnings': 0,
      'semester': 'Fall 2026',
      'version_label': 'V-4',
      'version_number': 4,
      'confidence': 1.0,
      'reused': false,
      'warnings': <String>[],
    };

Map<String, Object?> upload(String status, {Object? extraction, Object? progress, String decision = 'valid'}) => {
      'id': hexId(9),
      'original_filename': 'CUI Timetable.pdf',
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
      'activatable': true,
      'validation': validation(decision),
      'extraction': extraction,
      'extraction_progress': progress,
    };

Map<String, Object?> lecture(String day, String start, String end, List<int> slots,
        {String type = 'lecture', String? room = 'CS-2', bool teacher = true}) =>
    {
      'id': 'id$day$start',
      'day': day,
      'start': start,
      'end': end,
      'slot_indices': slots,
      'subject': 'Programming Fundamentals',
      'subject_raw': 'Programming Fundamentals${type == 'laboratory' ? '-Lab' : ''}',
      'annotations': <String>[],
      'faculty': teacher ? {'name': 'Dr. Rab Nawaz', 'department': 'CS', 'raw': 'Dr.Rab Nawaz(CS)'} : null,
      'room': room,
      'class_type': type,
      'merge_evidence': slots.length > 1 ? 'merged_cell' : 'none',
      'source_page': 1,
      'source_cells': [
        [1.0, 2.0, 3.0, 4.0]
      ],
      'confidence': 1.0,
      'warnings': <String>[],
    };

Map<String, Object?> preview() => {
      'upload_id': hexId(9),
      'extraction': summary(),
      'slots': [
        {'index': 1, 'label': '1', 'start': '08:30', 'end': '10:00', 'is_break': false},
        {'index': 0, 'label': 'Break', 'start': '13:00', 'end': '13:30', 'is_break': true},
      ],
      'sections': [
        {
          'section_id': 'BCS-FA26-1A',
          'heading': 'BCS-FA26-1A',
          'program': 'BCS',
          'batch': 'FA26',
          'semester_number': 1,
          'section_letter': 'A',
          'group_label': null,
          'source_page': 1,
          'lectures': 2,
          'confidence': 1.0
        }
      ],
      'section': {
        'section_id': 'BCS-FA26-1A',
        'heading': 'BCS-FA26-1A',
        'program': 'BCS',
        'batch': 'FA26',
        'semester_number': 1,
        'section_letter': 'A',
        'group_label': null,
        'source_page': 1,
        'lectures': 2,
        'confidence': 1.0,
        'enrollment': null,
        'home_rooms': ['CS-4'],
        'days': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'],
        'free_periods': 27,
        'warnings': <String>[],
        'items': [
          lecture('Friday', '13:30', '16:30', [4, 5], type: 'laboratory', room: 'CS LAB-2'),
          lecture('Monday', '08:30', '10:00', [1], room: null, teacher: false),
        ],
      },
    };

class Recorder implements HttpTransport {
  final sent = <String>[];
  final answers = <HttpResult>[];
  @override
  Future<HttpResult> send(String method, String path,
      {Object? jsonBody, Map<String, String> headers = const {}}) async {
    sent.add('$method $path');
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

Future<void> main() async {
  await test('extraction summary and progress parsing', () {
    final running = UploadInfo.fromJson(
        upload('processing', progress: {'step': 7, 'total': 14, 'key': 'layout', 'name': 'Layout detection'}));
    expectTrue(running.status.inProgress);
    expect(running.extractionProgress!.fraction, 0.5);
    expect(running.extraction, null);
    expect(ExtractionCopy.modules.length, 14);
    expect(ExtractionCopy.modules[6].$1, 'layout');
    final done = UploadInfo.fromJson(upload('extracted', extraction: summary()));
    expectTrue(done.hasPreview);
    expectTrue(done.activatable);
    expect(done.extraction!.labsConsolidated, 152);
    expect(done.extraction!.versionNumber, 4);
    expect(done.extraction!.usedOcr, false);
  });

  await test('activation gate: an extraction that failed its checks, or a non-valid verdict, never activates', () {
    expect(UploadInfo.fromJson(upload('extracted', extraction: summary(passed: false))).activatable, false);
    expect(UploadInfo.fromJson(upload('extracted', extraction: summary(), decision: 'uncertain')).activatable, false);
    expect(UploadInfo.fromJson(upload('failed')).activatable, false);
    expectTrue(UploadInfo.fromJson(upload('processing')).activatable);
  });

  await test('failure stage chooses the message', () {
    final f = UploadInfo.fromJson({
      ...upload('failed'),
      'failed_stage': 'extraction',
      'extraction_error': 'The timetable grid could not be read from this file.',
      'validation_error': null,
    });
    expect(f.failureMessage, 'The timetable grid could not be read from this file.');
    expectTrue(f.canRetryValidation);
  });

  await test('preview parsing keeps a two-slot lab as one record and missing values as null', () {
    final p = TimetablePreview.fromJson(preview());
    expect(p.sections.single.sectionId, 'BCS-FA26-1A');
    expect(p.slots.where((s) => s.isBreak).length, 1);
    final s = p.section!;
    expect(s.homeRooms.single, 'CS-4');
    final lab = s.on('Friday').single;
    expectTrue(lab.isLab);
    expect(lab.slotIndices.join(','), '4,5');
    expect('${lab.start}-${lab.end}', '13:30-16:30');
    final mon = s.on('Monday').single;
    expect(mon.room, null);
    expect(mon.faculty, null);
  });

  await test('getPreview encodes the section and rejects bad ids before any request', () async {
    final t = Recorder()..answers.add(HttpResult(200, env(preview())));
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
    final p = await api.getPreview(hexId(9), section: 'BAG-FA23-7 Soil S');
    expect(p.section!.items.length, 2);
    expect(t.sent.single, 'GET /uploads/${hexId(9)}/preview?section=BAG-FA23-7+Soil+S');
    final e = await expectThrowsAsync<ApiException>(() => api.getPreview('../users/me'));
    expect(e.code, 'upload_not_found');
    expect(t.sent.length, 1);
  });

  finish();
}
