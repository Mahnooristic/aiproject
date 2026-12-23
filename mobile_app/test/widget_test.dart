// Flutter widget tests (need the Flutter SDK):  flutter test
//
// These are UI-level tests: the network is replaced by a recorded transport returning real backend
// envelopes. The auth logic itself (ApiSession) is tested against the live backend in
// packages/sta_core/test/auth_contract_test.dart.
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_timetable_ai/app.dart';
import 'package:smart_timetable_ai/core/config/app_config.dart';
import 'package:smart_timetable_ai/core/network/providers.dart';
import 'package:smart_timetable_ai/core/share/share_channel.dart';
import 'package:smart_timetable_ai/features/auth/login_screen.dart';
import 'package:smart_timetable_ai/features/auth/register_screens.dart';
import 'package:smart_timetable_ai/features/preview/preview_screen.dart';
import 'package:smart_timetable_ai/features/share/invalid_screen.dart';
import 'package:smart_timetable_ai/features/share/share_controller.dart';
import 'package:smart_timetable_ai/features/share/share_screens.dart';
import 'package:smart_timetable_ai/features/system/system_status_controller.dart';
import 'package:smart_timetable_ai/features/system/system_status_screen.dart';
import 'package:smart_timetable_ai/features/timetable/replace_screen.dart';
import 'package:smart_timetable_ai/features/timetable/schedule_screens.dart';
import 'package:smart_timetable_ai/features/timetable/timetable_screens.dart';
import 'package:sta_core/sta_core.dart';

final _devConfig = AppEnvConfig.fromValues(env: 'development', apiBaseUrl: 'http://10.0.2.2:8000');

Map<String, Object?> _envelope(Object? data) => {
  'success': true,
  'data': data,
  'error': null,
  'meta': {'request_id': 'test', 'timestamp': '2026-12-12T00:00:00Z'},
};

class _RecordedTransport implements HttpTransport {
  final requests = <String>[];
  final bodies = <Object?>[];
  @override
  Future<HttpResult> send(
    String method,
    String path, {
    Object? jsonBody,
    Map<String, String> headers = const {},
  }) async {
    requests.add('$method $path');
    if (path == '/auth/login') {
      return const HttpResult(401, {
        'success': false,
        'data': null,
        'error': {
          'code': 'invalid_credentials',
          'message': 'invalid username/email or password',
          'details': <Object?>[],
        },
        'meta': {'request_id': 'r1', 'timestamp': '2026-12-12T00:00:00Z'},
      });
    }
    return HttpResult(200, _envelope({'status': 'alive'}));
  }

  @override
  Future<HttpResult> upload(
    String path, {
    required UploadPart file,
    Map<String, String> fields = const {},
    Map<String, String> headers = const {},
    UploadProgress? onProgress,
    UploadCancelToken? cancel,
  }) async {
    requests.add('UPLOAD $path ${file.filename}');
    return const HttpResult(415, {
      'success': false,
      'data': null,
      'error': {'code': 'content_mismatch', 'message': 'named PDF but is PNG', 'details': <Object?>[]},
      'meta': {'request_id': 'r2', 'timestamp': '2026-12-12T00:00:00Z'},
    });
  }
}

/// Answers GET /uploads/{id} with a fixed server response (validation screen tests).
class _UploadStatusTransport extends _RecordedTransport {
  _UploadStatusTransport(this.payload);
  final Map<String, Object?> payload;
  @override
  Future<HttpResult> send(
    String method,
    String path, {
    Object? jsonBody,
    Map<String, String> headers = const {},
  }) async {
    requests.add('$method $path');
    if (path.startsWith('/uploads/')) return HttpResult(200, _envelope(payload));
    return super.send(method, path, jsonBody: jsonBody, headers: headers);
  }
}

Map<String, Object?> _upload(
  String status, {
  Map<String, Object?>? validation,
  Map<String, Object?>? progress,
  Map<String, Object?>? extraction,
  Map<String, Object?>? extractionProgress,
}) => {
  'id': 'a' * 32,
  'original_filename': 'challan.pdf',
  'file_type': 'pdf',
  'mime_type': 'application/pdf',
  'size_bytes': 2048,
  'sha256': 'b' * 64,
  'status': status,
  'source': 'share',
  'content_stored': true,
  'duplicate': false,
  'created_at': '2026-12-12T10:00:00Z',
  'status_updated_at': '2026-12-12T10:00:01Z',
  'activatable': status == 'validated' || status == 'extracted',
  'validation': validation,
  'validation_progress': progress,
  'validation_attempts': 1,
  'extraction': extraction,
  'extraction_progress': extractionProgress,
};

/// Answers by path prefix with recorded payloads (Phase 06); `null` payload = 404 no_active_timetable.
class _PathTransport extends _RecordedTransport {
  _PathTransport(this.routes);
  final Map<String, Map<String, Object?>?> routes;
  @override
  Future<HttpResult> send(
    String method,
    String path, {
    Object? jsonBody,
    Map<String, String> headers = const {},
  }) async {
    requests.add('$method $path');
    bodies.add(jsonBody);
    for (final e in routes.entries) {
      if (path.startsWith(e.key)) {
        return e.value == null
            ? const HttpResult(404, {
                'success': false,
                'data': null,
                'error': {'code': 'no_active_timetable', 'message': 'none', 'details': <Object?>[]},
                'meta': {'request_id': 'r', 'timestamp': '2026-12-12T10:00:00Z'},
              })
            : HttpResult(200, _envelope(e.value));
      }
    }
    return super.send(method, path, jsonBody: jsonBody, headers: headers);
  }
}

Future<void> _pumpWith(WidgetTester tester, HttpTransport transport, Widget home) async {
  final store = MemoryTokenStore();
  await store.write(
    StoredSession(
      accessToken: 'a',
      refreshToken: 'r',
      accessExpiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
      refreshExpiresAt: DateTime.now().toUtc().add(const Duration(days: 30)),
      rememberMe: true,
      userId: '1' * 32,
    ),
  );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(_devConfig),
        tokenStoreProvider.overrideWithValue(store),
        transportProvider.overrideWithValue(transport),
      ],
      child: MaterialApp(home: home),
    ),
  );
  await tester.pumpAndSettle();
}

Map<String, Object?> _session(String id, String day, String start, String end, List<int> slots, String type) => {
  'id': id,
  'day': day,
  'start': start,
  'end': end,
  'slot_indices': slots,
  'subject': type == 'laboratory' ? 'Programming Fundamentals-Lab' : 'Calculus',
  'room': type == 'laboratory' ? 'CS LAB-2' : null,
  'faculty': 'Dr. Rab Nawaz',
  'class_type': type,
  'sections': ['BCS-FA26-1A'],
  'consolidated': slots.length > 1,
  'merge_evidence': 'none',
  'source_pages': [1],
  'confidence': 1.0,
};

Map<String, Object?> _personal(String status) => {
  'id': 'c' * 32,
  'status': status,
  'role': 'student',
  'upload_id': 'a' * 32,
  'match': {
    'kind': 'student',
    'keys': ['BCS-FA26-1A'],
    'labels': ['BCS-FA26-1A'],
    'status': 'matched',
    'chosen_by_user': false,
    'query': 'q',
  },
  'session_count': 2,
  'lab_count': 1,
  'edited': false,
  'created_at': '2026-12-12T10:00:00Z',
  'week': [
    {
      'day': 'Monday',
      'sessions': [
        _session('a' * 16, 'Monday', '08:30', '10:00', [1], 'lecture'),
      ],
    },
    {
      'day': 'Friday',
      'sessions': [
        _session('b' * 16, 'Friday', '13:30', '16:30', [4, 5], 'laboratory'),
      ],
    },
  ],
};

Map<String, Object?> _check(String kind) => {
  'kind': kind,
  'title': switch (kind) {
    'new_version' => 'New Timetable Version Detected',
    'duplicate' => 'Timetable Already Active',
    _ => 'Activate Your Timetable',
  },
  'lines': kind == 'new_version'
      ? [
          'Your current timetable is Fall 2026 V-3.',
          'The new document appears to be Fall 2026 V-4.',
          'If you continue, your personal timetable will be updated.',
        ]
      : ['x'],
  'replace_allowed': kind != 'duplicate',
  'actions': switch (kind) {
    'first' => ['replace', 'cancel'],
    'duplicate' => ['keep', 'cancel'],
    _ => ['replace', 'keep', 'cancel'],
  },
  'requires': <String, Object?>{},
  'current': kind == 'first' ? null : {'label': 'Fall 2026 V-3', 'filename': 'v3.xlsx'},
  'incoming': {'label': 'Fall 2026 V-4', 'filename': 'v4.pdf'},
  'differences': kind != 'new_version'
      ? null
      : {
          'available': true,
          'added': <Object?>[],
          'removed': <Object?>[],
          'changed': [
            {
              'subject': 'Calculus',
              'old': {'room': 'CS-99'},
              'new': {'room': 'CS-2'},
              'fields': {
                'room': {'old': 'CS-99', 'new': 'CS-2'},
              },
            },
          ],
          'moved': <Object?>[],
          'unchanged': 10,
          'total_changes': 1,
        },
};

/// Answers GET /uploads/{id}/preview with a recorded payload (Phase 05).
class _PreviewTransport extends _RecordedTransport {
  _PreviewTransport(this.preview);
  final Map<String, Object?> preview;
  @override
  Future<HttpResult> send(
    String method,
    String path, {
    Object? jsonBody,
    Map<String, String> headers = const {},
  }) async {
    requests.add('$method $path');
    if (path.contains('/preview')) return HttpResult(200, _envelope(preview));
    return super.send(method, path, jsonBody: jsonBody, headers: headers);
  }
}

const _validVerdict = <String, Object?>{
  'decision': 'valid',
  'confidence': 1.0,
  'activatable': true,
  'title': 'Timetable verified',
  'message': 'ok',
  'document_type': 'timetable',
  'steps': <Object?>[],
};

const _summary = <String, Object?>{
  'engine_version': 'extractor-1.1',
  'sections': 80,
  'lectures': 856,
  'labs': 178,
  'labs_consolidated': 152,
  'faculty': 150,
  'rooms': 45,
  'pages': 80,
  'pages_ocr': 0,
  'validation_passed': true,
  'semester': 'Fall 2026',
  'version_label': 'V-4',
};

/// Stands in for the Android share channel.
class _FakeShareBridge implements ShareBridge {
  _FakeShareBridge(this.files);
  final List<SharedFile> files;
  final deleted = <String>[];
  @override
  Stream<ShareEvent> get events => const Stream.empty();
  @override
  Future<List<SharedFile>> pending() async => files;
  @override
  Future<void> delete(String id) async => deleted.add(id);
}

SharedFile _shared(String id, String name, {String batch = 'b1', String type = 'pdf'}) => SharedFile.fromMap({
  'id': id.padLeft(32, '0'),
  'path': '/data/user/0/pk.edu.smarttimetable/files/shared_incoming/$id.$type',
  'displayName': name,
  'fileType': type,
  'sizeBytes': 598478,
  'sha256': 'a' * 64,
  'origin': 'share',
  'sourceApp': 'com.whatsapp',
  'batchId': batch,
  'batchSize': 1,
  'receivedAtMillis': 1797116775000,
});

Widget _wrap(Widget child, {HttpTransport? transport}) => ProviderScope(
  overrides: [
    appConfigProvider.overrideWithValue(_devConfig),
    tokenStoreProvider.overrideWithValue(MemoryTokenStore()),
    if (transport != null) transportProvider.overrideWithValue(transport),
  ],
  child: child,
);

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  testWidgets('first launch while signed out shows onboarding', (tester) async {
    await tester.pumpWidget(_wrap(const SmartTimetableApp(), transport: _RecordedTransport()));
    await tester.pumpAndSettle();
    expect(find.text('Share your timetable'), findsOneWidget);
    expect(find.text('Skip'), findsOneWidget);
  });

  testWidgets('login form validates and shows the server error', (tester) async {
    final t = _RecordedTransport();
    await tester.pumpWidget(_wrap(const MaterialApp(home: LoginScreen()), transport: t));
    await tester.tap(find.text('Log in'));
    await tester.pump();
    expect(find.text('Enter your username or email'), findsOneWidget);
    expect(t.requests, isEmpty);
    await tester.enterText(find.byType(TextFormField).at(0), 'student1');
    await tester.enterText(find.byType(TextFormField).at(1), 'Wrong2026x');
    await tester.tap(find.text('Log in'));
    await tester.pumpAndSettle();
    expect(t.requests, ['POST /auth/login']);
    expect(find.text('invalid username/email or password'), findsOneWidget);
  });

  testWidgets('student registration requires accepting the terms', (tester) async {
    final t = _RecordedTransport();
    await tester.pumpWidget(_wrap(const MaterialApp(home: StudentRegistrationScreen()), transport: t));
    await tester.scrollUntilVisible(find.text('Create account'), 300);
    await tester.tap(find.text('Create account'));
    await tester.pumpAndSettle();
    expect(find.text('You must accept the terms to register'), findsOneWidget);
    expect(t.requests, isEmpty);
  });

  testWidgets('receive screen shows a shared file with upload and discard', (tester) async {
    final bridge = _FakeShareBridge([_shared('1', 'CUI Timetable RV-4.pdf')]);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [appConfigProvider.overrideWithValue(_devConfig), shareBridgeProvider.overrideWithValue(bridge)],
        child: const MaterialApp(home: ShareReceiveScreen()),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('CUI Timetable RV-4.pdf'), findsOneWidget);
    expect(find.textContaining('from WhatsApp'), findsOneWidget);
    expect(find.text('Upload timetable'), findsOneWidget);
    expect(find.text('Discard'), findsOneWidget);
  });

  testWidgets('several shared files: the user must choose one', (tester) async {
    final bridge = _FakeShareBridge([
      _shared('1', 'page1.jpg', batch: 'm', type: 'jpeg'),
      _shared('2', 'page2.jpg', batch: 'm', type: 'jpeg'),
    ]);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [appConfigProvider.overrideWithValue(_devConfig), shareBridgeProvider.overrideWithValue(bridge)],
        child: const MaterialApp(home: ShareReceiveScreen()),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('You shared 2 files'), findsOneWidget);
    final upload = tester.widget<FilledButton>(
      find.ancestor(of: find.text('Upload timetable'), matching: find.byType(FilledButton)),
    );
    expect(upload.onPressed, isNull); // nothing chosen yet
    await tester.tap(find.text('page2.jpg'));
    await tester.pumpAndSettle();
    expect(
      tester
          .widget<FilledButton>(find.ancestor(of: find.text('Upload timetable'), matching: find.byType(FilledButton)))
          .onPressed,
      isNotNull,
    );
  });

  testWidgets('a refused upload explains why and offers to discard, not retry', (tester) async {
    final bridge = _FakeShareBridge([_shared('1', 'timetable.pdf')]);
    final store = MemoryTokenStore();
    await store.write(
      StoredSession(
        accessToken: 'a',
        refreshToken: 'r',
        accessExpiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
        refreshExpiresAt: DateTime.now().toUtc().add(const Duration(days: 30)),
        rememberMe: true,
        userId: '1' * 32,
      ),
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_devConfig),
          shareBridgeProvider.overrideWithValue(bridge),
          tokenStoreProvider.overrideWithValue(store),
          transportProvider.overrideWithValue(_RecordedTransport()),
        ],
        child: MaterialApp(home: UploadScreen(fileId: '1'.padLeft(32, '0'))),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('This file cannot be used'), findsOneWidget);
    expect(find.text('named PDF but is PNG'), findsOneWidget);
    expect(find.text('Try again'), findsNothing);
    expect(find.text('Discard file'), findsOneWidget);
  });

  Future<void> pumpValidation(WidgetTester tester, Map<String, Object?> upload) async {
    final store = MemoryTokenStore();
    await store.write(
      StoredSession(
        accessToken: 'a',
        refreshToken: 'r',
        accessExpiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
        refreshExpiresAt: DateTime.now().toUtc().add(const Duration(days: 30)),
        rememberMe: true,
        userId: '1' * 32,
      ),
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_devConfig),
          tokenStoreProvider.overrideWithValue(store),
          transportProvider.overrideWithValue(_UploadStatusTransport(upload)),
        ],
        child: MaterialApp(home: ProcessingScreen(uploadId: 'a' * 32)),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
  }

  testWidgets('invalid document screen shows the required wording, the reason and Retry', (tester) async {
    await pumpValidation(
      tester,
      _upload(
        'invalid',
        validation: {
          'decision': 'invalid',
          'confidence': 0.0,
          'activatable': false,
          'title': ValidationCopy.invalidTitle,
          'message': ValidationCopy.invalidMessage,
          'reason': "This looks like a fee challan (it mentions 'challan'), not a class timetable.",
          'document_type': 'fee_challan',
          'steps': <Object?>[],
        },
      ),
    );
    expect(find.text('Invalid Timetable File'), findsOneWidget);
    expect(
      find.text(
        'This file cannot be used to generate your timetable. Please share your official university timetable.',
      ),
      findsOneWidget,
    );
    expect(find.textContaining('fee challan'), findsOneWidget);
    expect(find.text('Retry'), findsOneWidget);
    expect(find.text('Share another file'), findsOneWidget);
  });

  testWidgets('the dedicated invalid document screen: wording, reason, nothing changed, next steps', (tester) async {
    final store = MemoryTokenStore();
    await store.write(
      StoredSession(
        accessToken: 'a',
        refreshToken: 'r',
        accessExpiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
        refreshExpiresAt: DateTime.now().toUtc().add(const Duration(days: 30)),
        rememberMe: true,
        userId: '1' * 32,
      ),
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_devConfig),
          tokenStoreProvider.overrideWithValue(store),
          transportProvider.overrideWithValue(
            _UploadStatusTransport(
              _upload(
                'invalid',
                validation: {
                  'decision': 'invalid',
                  'confidence': 0.0,
                  'activatable': false,
                  'title': ValidationCopy.invalidTitle,
                  'message': ValidationCopy.invalidMessage,
                  'reason': 'This looks like a fee challan, not a class timetable.',
                  'document_type': 'fee_challan',
                  'steps': <Object?>[],
                },
              ),
            ),
          ),
        ],
        child: MaterialApp(home: InvalidDocumentScreen(uploadId: 'a' * 32)),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('invalid-title')), findsOneWidget);
    expect(find.text('Invalid Timetable File'), findsOneWidget);
    expect(find.text(ValidationCopy.invalidMessage), findsOneWidget);
    expect(find.textContaining('fee challan'), findsOneWidget);
    expect(find.text('Nothing was changed'), findsOneWidget);
    expect(find.text('Share another file'), findsOneWidget);
    expect(find.byKey(const ValueKey('retry-check')), findsOneWidget);
    expect(find.byKey(const ValueKey('discard')), findsOneWidget);
  });

  testWidgets('verified timetable shows the success state', (tester) async {
    await pumpValidation(
      tester,
      _upload(
        'validated',
        validation: {
          'decision': 'valid',
          'confidence': 1.0,
          'activatable': true,
          'title': 'Timetable verified',
          'message': 'ok',
          'reason': 'Found 5 weekdays and 7 class time slots for 79 sections.',
          'document_type': 'timetable',
          'semester': 'Fall 2026',
          'version_label': 'V-4',
          'section_count': 79,
          'steps': <Object?>[],
        },
      ),
    );
    expect(find.text('Timetable verified'), findsOneWidget);
    expect(find.text('Fall 2026'), findsOneWidget);
    expect(find.text('V-4'), findsOneWidget);
    expect(find.text('Retry'), findsNothing);
  });

  testWidgets('validation progress lists the ten steps', (tester) async {
    await pumpValidation(
      tester,
      _upload('validating', progress: {'step': 3, 'total': 10, 'key': 'text', 'name': 'Text extraction'}),
    );
    for (final (key, name) in ValidationCopy.steps) {
      expect(find.byKey(ValueKey('step-$key')), findsOneWidget);
      expect(find.text(name), findsOneWidget);
    }
    expect(find.text('Cancel'), findsOneWidget);
  });

  testWidgets('extraction progress lists the fourteen modules', (tester) async {
    await pumpValidation(
      tester,
      _upload(
        'processing',
        validation: _validVerdict,
        extractionProgress: {'step': 6, 'total': 14, 'key': 'ocr', 'name': 'OCR'},
      ),
    );
    for (final (key, name) in ExtractionCopy.modules) {
      expect(find.byKey(ValueKey('module-$key')), findsOneWidget);
      expect(find.text(name), findsOneWidget);
    }
    expect(find.text('Reading your timetable'), findsOneWidget);
    expect(find.text('Cancel'), findsOneWidget);
  });

  testWidgets('extracted timetable shows the summary and opens the preview', (tester) async {
    await pumpValidation(tester, _upload('extracted', validation: _validVerdict, extraction: _summary));
    expect(find.text('Timetable read from the file'), findsOneWidget);
    expect(find.text('856'), findsOneWidget);
    expect(find.byKey(const ValueKey('view-timetable')), findsOneWidget);
    expect(find.text('Cancel'), findsNothing);
    expect(find.text('Retry'), findsNothing);
  });

  testWidgets('a failed extraction says the timetable could not be read and offers Retry', (tester) async {
    await pumpValidation(tester, {
      ..._upload('failed', validation: _validVerdict),
      'failed_stage': 'extraction',
      'extraction_error': 'The timetable grid could not be read from this file.',
    });
    expect(find.text('The timetable could not be read'), findsOneWidget);
    expect(find.text('The timetable grid could not be read from this file.'), findsOneWidget);
    expect(find.text('Retry'), findsOneWidget);
  });

  testWidgets('preview shows one record for a two-slot lab and "not printed" for missing values', (tester) async {
    final store = MemoryTokenStore();
    await store.write(
      StoredSession(
        accessToken: 'a',
        refreshToken: 'r',
        accessExpiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
        refreshExpiresAt: DateTime.now().toUtc().add(const Duration(days: 30)),
        rememberMe: true,
        userId: '1' * 32,
      ),
    );
    Map<String, Object?> lec(
      String id,
      String day,
      String start,
      String end,
      List<int> slots,
      String type, {
      String? room,
      bool teacher = true,
    }) => {
      'id': id,
      'day': day,
      'start': start,
      'end': end,
      'slot_indices': slots,
      'subject': type == 'laboratory' ? 'Programming Fundamentals-Lab' : 'Functional English',
      'subject_raw': type == 'laboratory' ? 'Programming Fundamentals-Lab' : 'Functional English',
      'faculty': teacher ? {'name': 'Dr. Rab Nawaz', 'department': 'CS', 'raw': 'Dr.Rab Nawaz(CS)'} : null,
      'room': room,
      'class_type': type,
      'merge_evidence': slots.length > 1 ? 'merged_cell' : 'none',
      'source_page': 1,
      'confidence': 1.0,
    };
    final brief = {
      'section_id': 'BCS-FA26-1A',
      'heading': 'BCS-FA26-1A',
      'source_page': 1,
      'lectures': 2,
      'confidence': 1.0,
    };
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_devConfig),
          tokenStoreProvider.overrideWithValue(store),
          transportProvider.overrideWithValue(
            _PreviewTransport({
              'upload_id': 'a' * 32,
              'extraction': _summary,
              'slots': <Object?>[],
              'sections': [brief],
              'section': {
                ...brief,
                'days': ['Monday', 'Friday'],
                'free_periods': 10,
                'home_rooms': ['CS-4'],
                'items': [
                  lec('l1', 'Monday', '08:30', '10:00', [1], 'lecture', teacher: false),
                  lec('l2', 'Friday', '13:30', '16:30', [4, 5], 'laboratory', room: 'CS LAB-2'),
                ],
              },
            }),
          ),
        ],
        child: MaterialApp(home: PreviewScreen(uploadId: 'a' * 32)),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('BCS-FA26-1A'), findsOneWidget);
    expect(find.byKey(const ValueKey('lecture-l2')), findsOneWidget);
    expect(find.text('13:30'), findsOneWidget);
    expect(find.text('16:30'), findsOneWidget);
    expect(find.text('Lab'), findsOneWidget);
    expect(find.textContaining('Room not printed'), findsOneWidget);
    expect(find.textContaining('Teacher not printed'), findsOneWidget);
  });

  testWidgets('match that needs confirmation offers choices and enables Create only after a choice', (tester) async {
    await _pumpWith(
      tester,
      _PathTransport({
        '/timetables/match': {
          'upload_id': 'a' * 32,
          'kind': 'student',
          'status': 'needs_confirmation',
          'message': 'BCS SP25 has 2 sections in this timetable. Choose yours.',
          'query': 'BCS SP25',
          'candidates': [
            {'key': 'BCS-SP25-4A', 'label': 'BCS-SP25-4A', 'lectures': 11},
            {'key': 'BCS-SP25-4B', 'label': 'BCS-SP25-4B', 'lectures': 12},
          ],
        },
      }),
      MatchScreen(uploadId: 'a' * 32),
    );
    expect(find.textContaining('2 sections'), findsOneWidget);
    expect(find.byKey(const ValueKey('candidate-BCS-SP25-4A')), findsOneWidget);
    expect(tester.widget<ButtonStyleButton>(find.byKey(const ValueKey('create-draft'))).onPressed, isNull);
    await tester.tap(find.text('BCS-SP25-4B'));
    await tester.pumpAndSettle();
    expect(tester.widget<ButtonStyleButton>(find.byKey(const ValueKey('create-draft'))).onPressed, isNotNull);
  });

  testWidgets('no match shows the message and no Create button', (tester) async {
    await _pumpWith(
      tester,
      _PathTransport({
        '/timetables/match': {
          'upload_id': 'a' * 32,
          'kind': 'student',
          'status': 'not_found',
          'message': 'This timetable has no classes for BCS FA20.',
          'query': 'BCS FA20 section A',
        },
      }),
      MatchScreen(uploadId: 'a' * 32),
    );
    expect(find.text('This timetable has no classes for BCS FA20.'), findsOneWidget);
    expect(find.byKey(const ValueKey('create-draft')), findsNothing);
    expect(find.text('Check my profile'), findsOneWidget);
  });

  testWidgets('draft review: banner, the two-slot lab as ONE card, editable, Continue to confirmation', (tester) async {
    await _pumpWith(
      tester,
      _PathTransport({'/timetables/': _personal('draft')}),
      TimetableScreen(timetableId: 'c' * 32),
    );
    expect(find.byKey(const ValueKey('review-banner')), findsOneWidget);
    expect(find.byKey(ValueKey('lecture-${'b' * 16}')), findsOneWidget);
    expect(find.text('13:30–16:30'), findsOneWidget); // one card over the whole lab
    expect(find.text('Lab'), findsOneWidget);
    expect(find.textContaining('Room not printed'), findsOneWidget);
    expect(find.byKey(const ValueKey('continue-to-confirm')), findsOneWidget);
    expect(find.byKey(const ValueKey('replace')), findsNothing); // nothing is activated on the review screen
  });

  testWidgets('version confirmation: required texts, both versions, differences, three buttons', (tester) async {
    await _pumpWith(
      tester,
      _PathTransport({'/timetables/${'c' * 32}/comparison': _check('new_version')}),
      VersionConfirmationScreen(timetableId: 'c' * 32),
    );
    expect(find.text('New Timetable Version Detected'), findsOneWidget);
    expect(find.text('Your current timetable is Fall 2026 V-3.'), findsOneWidget);
    expect(find.text('The new document appears to be Fall 2026 V-4.'), findsOneWidget);
    expect(find.text('If you continue, your personal timetable will be updated.'), findsOneWidget);
    expect(find.text('Fall 2026 V-3'), findsOneWidget);
    expect(find.text('Fall 2026 V-4'), findsOneWidget);
    expect(find.textContaining('room CS-99 → CS-2'), findsOneWidget);
    expect(find.text('Replace Timetable'), findsOneWidget);
    expect(find.byKey(const ValueKey('keep-current')), findsOneWidget);
    expect(find.byKey(const ValueKey('cancel')), findsOneWidget);
  });

  testWidgets('version confirmation: a duplicate offers no Replace', (tester) async {
    await _pumpWith(
      tester,
      _PathTransport({'/timetables/${'c' * 32}/comparison': _check('duplicate')}),
      VersionConfirmationScreen(timetableId: 'c' * 32),
    );
    expect(find.text('Timetable Already Active'), findsOneWidget);
    expect(find.byKey(const ValueKey('replace')), findsNothing);
    expect(find.byKey(const ValueKey('keep-current')), findsOneWidget);
  });

  testWidgets('version confirmation: a different semester asks first and sends switch_semester', (tester) async {
    final t = _PathTransport({
      '/timetables/${'c' * 32}/comparison': {
        ..._check('new_version'),
        'kind': 'different_semester',
        'title': 'Different Semester Detected',
        'requires': {'switch_semester': true},
        'incoming': {'label': 'Spring 2027 V-1', 'filename': 's.xlsx', 'semester': 'Spring 2027'},
        'current': {'label': 'Fall 2026 V-4', 'filename': 'v4.pdf', 'semester': 'Fall 2026'},
      },
      '/timetables/${'c' * 32}/confirm': _personal('active'),
    });
    await _pumpWith(tester, t, VersionConfirmationScreen(timetableId: 'c' * 32));
    await tester.tap(find.byKey(const ValueKey('replace')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Switch to Spring 2027?'), findsOneWidget);
    expect(t.requests.where((r) => r.contains('/confirm')), isEmpty); // nothing sent before the answer
    await tester.tap(find.byKey(const ValueKey('confirm-extra')));
    await tester.pumpAndSettle();
    expect(t.requests.last, 'POST /timetables/${'c' * 32}/confirm');
    expect((t.bodies.last as Map)['switch_semester'], true);
  });

  testWidgets('weekly timetable: Monday–Friday tabs, the lab is ONE card spanning both slots', (tester) async {
    await _pumpWith(
      tester,
      _PathTransport({'/timetables/active': _personal('active')}),
      const WeeklyTimetableScreen(initialDay: 'Friday'),
    );
    for (final d in ['Mon', 'Tue', 'Wed', 'Thu', 'Fri']) {
      expect(find.text(d), findsOneWidget);
    }
    final lab = find.byKey(ValueKey('lecture-${'b' * 16}'));
    expect(lab, findsOneWidget);
    expect(find.text('13:30–16:30'), findsOneWidget);
    // 180 minutes tall, i.e. twice a 90-minute lecture: one continuous card
    expect(tester.getSize(lab).height, greaterThan(180 * 1.15 - 8));
    await tester.tap(find.text('Mon'));
    await tester.pumpAndSettle();
    expect(find.byKey(ValueKey('lecture-${'a' * 16}')), findsOneWidget);
  });

  testWidgets('no active timetable: weekly and daily views show the empty state', (tester) async {
    await _pumpWith(tester, _PathTransport({'/timetables/active': null}), const WeeklyTimetableScreen());
    expect(find.text('No active timetable'), findsOneWidget);
    await _pumpWith(tester, _PathTransport({'/timetables/active': null}), const DailyTimetableScreen(day: 'Monday'));
    expect(find.text('No active timetable'), findsOneWidget);
  });

  testWidgets('lecture details show every field and the 30-minute reminder', (tester) async {
    await _pumpWith(
      tester,
      _PathTransport({'/timetables/active': _personal('active')}),
      LectureDetailsScreen(sessionId: 'b' * 16),
    );
    expect(find.text('Programming Fundamentals-Lab'), findsWidgets);
    expect(find.text('13:30–16:30 · 3 h'), findsOneWidget);
    expect(find.textContaining('one continuous session over two slots'), findsOneWidget);
    expect(find.text('13:00 (30 minutes before)'), findsOneWidget);
    expect(find.text('CS LAB-2'), findsWidgets);
  });

  testWidgets('system status screen lists components', (tester) async {
    const ready = ReadyStatus(
      status: 'ready',
      components: {
        'mongodb': ComponentStatus(status: 'ok', latencyMs: 0.8),
        'redis': ComponentStatus(status: 'disabled'),
      },
    );
    const info = ServerInfo(
      name: 'Smart Timetable AI',
      version: '0.2.0',
      environment: 'development',
      databaseConnected: true,
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_devConfig),
          systemStatusProvider.overrideWith((ref) async => const SystemStatus(ready: ready, info: info)),
        ],
        child: const MaterialApp(home: SystemStatusScreen()),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('MongoDB'), findsOneWidget);
    expect(find.text('ready'), findsOneWidget);
  });
}
