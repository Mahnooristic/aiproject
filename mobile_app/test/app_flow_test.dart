// Phase 08 whole-app flows: authentication persistence, navigation (bottom tabs, redirects), student and
// faculty dashboards, notifications and the assistant. The app runs against a scripted HTTP transport that
// answers like the FastAPI backend (same envelopes and field names as the live contract tests).
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_timetable_ai/app.dart';
import 'package:smart_timetable_ai/core/config/app_config.dart';
import 'package:smart_timetable_ai/core/network/providers.dart';
import 'package:sta_core/sta_core.dart';

final _config = AppEnvConfig.fromValues(env: 'development', apiBaseUrl: 'http://10.0.2.2:8000');

Map<String, Object?> _ok(Object? data) => {
  'success': true,
  'data': data,
  'error': null,
  'meta': {'request_id': 'r', 'timestamp': '2026-12-12T10:00:00Z'},
};

Map<String, Object?> _student() => {
  'id': '1' * 32,
  'role': 'student',
  'full_name': 'Ayesha Khan',
  'email': 'ayesha@example.edu.pk',
  'username': 'ayesha',
  'department': 'Computer Science',
  'email_verified': true,
  'student': {'registration_number': 'FA26-BCS-001', 'program': 'BCS', 'batch': 'FA26', 'section': 'A'},
};

Map<String, Object?> _faculty() => {
  'id': '2' * 32,
  'role': 'faculty',
  'full_name': 'Rab Nawaz',
  'email': 'rab@example.edu.pk',
  'username': 'rabnawaz',
  'department': 'Computer Science',
  'email_verified': true,
  'faculty': {'employee_id': 'CUI-VHR-0042'},
};

Map<String, Object?> _cls(
  String id,
  String day,
  String start,
  String end,
  String subject, {
  String type = 'lecture',
  String? room = 'CS-2',
  List<String> sections = const ['BCS-FA26-1A'],
}) => {
  'session_id': id,
  'day': day,
  'start': start,
  'end': end,
  'subject': subject,
  'room': room,
  'faculty': 'Dr. Rab Nawaz',
  'class_type': type,
  'consolidated': type == 'laboratory',
  'sections': sections,
};

/// A dashboard whose next class starts 30 minutes after "server now".
Map<String, Object?> _dashboard({bool timetable = true, List<String> sections = const ['BCS-FA26-1A']}) {
  final now = DateTime.now().toUtc();
  final starts = now.add(const Duration(minutes: 30));
  return {
    'has_timetable': timetable,
    'semester': timetable ? 'Fall 2026' : null,
    'version_label': timetable ? 'V-4' : null,
    'labels': timetable ? ['BCS-FA26-1A'] : <String>[],
    'session_count': 12,
    'lab_count': 2,
    'today': 'Friday',
    'server_time': now.toIso8601String(),
    'timezone': 'Asia/Karachi',
    'today_classes': timetable
        ? [
            _cls('s1', 'Friday', '08:30', '10:00', 'Calculus', sections: sections),
            _cls(
              's2',
              'Friday',
              '13:30',
              '16:30',
              'Programming Fundamentals-Lab',
              type: 'laboratory',
              room: 'CS LAB-2',
              sections: sections,
            ),
          ]
        : <Object?>[],
    'next_class': timetable
        ? {
            ..._cls(
              's2',
              'Friday',
              '13:30',
              '16:30',
              'Programming Fundamentals-Lab',
              type: 'laboratory',
              room: 'CS LAB-2',
              sections: sections,
            ),
            'starts_at': starts.toIso8601String(),
            'ends_at': starts.add(const Duration(hours: 3)).toIso8601String(),
            'in_progress': false,
          }
        : null,
  };
}

/// Answers by path prefix, records every request.
class _Backend implements HttpTransport {
  _Backend(this.routes);
  final Map<String, Object?> routes;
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
    bodies.add(jsonBody);
    for (final e in routes.entries) {
      if (path.startsWith(e.key)) return HttpResult(200, _ok(e.value));
    }
    return const HttpResult(404, {
      'success': false,
      'data': null,
      'error': {'code': 'not_found', 'message': 'not found', 'details': <Object?>[]},
      'meta': {'request_id': 'r', 'timestamp': '2026-12-12T10:00:00Z'},
    });
  }

  @override
  Future<HttpResult> upload(
    String path, {
    required UploadPart file,
    Map<String, String> fields = const {},
    Map<String, String> headers = const {},
    UploadProgress? onProgress,
    UploadCancelToken? cancel,
  }) => throw UnimplementedError();
}

Future<_Backend> _launch(WidgetTester tester, Map<String, Object?> routes, {bool signedIn = true}) async {
  SharedPreferences.setMockInitialValues({'onboarding_seen_v1': true});
  final store = MemoryTokenStore();
  if (signedIn) {
    // a remembered session from an earlier app start (authentication persistence)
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
  }
  final backend = _Backend(routes);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(_config),
        tokenStoreProvider.overrideWithValue(store),
        transportProvider.overrideWithValue(backend),
      ],
      child: const SmartTimetableApp(),
    ),
  );
  await tester.pumpAndSettle();
  return backend;
}

Map<String, Object?> _routes(Map<String, Object?> user, {Map<String, Object?>? dashboard}) => {
  '/users/me': user,
  '/dashboard': dashboard ?? _dashboard(),
  '/uploads': <Object?>[],
  '/notifications': [
    {
      'id': 'invalid:9',
      'kind': 'invalid_file',
      'title': 'Invalid Timetable File',
      'body': 'notes.pdf cannot be used to generate your timetable.',
      'at': DateTime.now().toUtc().toIso8601String(),
      'route': '/invalid?upload=${'9' * 32}',
    },
  ],
  '/assistant/ask': {
    'question': 'next class',
    'intent': 'next_class',
    'answer': 'Your next class is Friday 13:30–16:30: Programming Fundamentals-Lab (lab), CS LAB-2, Dr. Rab Nawaz.',
    'grounded': true,
    'session_ids': ['s2'],
    'suggestions': <String>[],
  },
};

void main() {
  testWidgets('a remembered session opens the student dashboard with every required field', (tester) async {
    final backend = await _launch(tester, _routes(_student()));
    expect(backend.requests.first, 'GET /users/me'); // the session was restored, not a new login
    expect(find.text('Student dashboard'), findsOneWidget);
    for (final t in ['Ayesha Khan', 'FA26-BCS-001', 'Computer Science', 'BCS', 'FA26', 'A']) {
      expect(find.text(t), findsWidgets, reason: t);
    }
    expect(find.textContaining('Active semester: Fall 2026'), findsOneWidget);
    expect(find.textContaining('Timetable version: V-4'), findsOneWidget);
    expect(find.text('Next lecture'), findsOneWidget);
    expect(find.byKey(const ValueKey('countdown')), findsOneWidget);
    expect(find.textContaining(RegExp(r'starts in (29|30) min')), findsOneWidget);
    expect(find.text("Today's lectures · Friday"), findsOneWidget);
    expect(find.text('Programming Fundamentals-Lab'), findsWidgets);
    expect(find.text('13:30–16:30'), findsWidgets); // the lab is one card
    expect(find.text('CS LAB-2'), findsWidgets);
    expect(find.text('Dr. Rab Nawaz'), findsWidgets);
    expect(find.text('Next'), findsOneWidget); // today's card of the next class is marked
  });

  testWidgets('faculty dashboard shows employee ID and the sections of each class', (tester) async {
    await _launch(tester, _routes(_faculty(), dashboard: _dashboard(sections: const ['BCS-FA26-1A', 'BCS-FA26-1B'])));
    expect(find.text('Faculty dashboard'), findsOneWidget);
    expect(find.text('CUI-VHR-0042'), findsOneWidget);
    expect(find.text('Next class'), findsOneWidget);
    expect(find.text("Today's classes · Friday"), findsOneWidget);
    expect(find.text('BCS-FA26-1A, BCS-FA26-1B'), findsWidgets); // section(s) on the class cards
    expect(find.text('Registration no.'), findsNothing);
  });

  testWidgets('no timetable yet: the dashboard explains how to add one', (tester) async {
    await _launch(tester, _routes(_student(), dashboard: _dashboard(timetable: false)));
    expect(find.text('No timetable yet'), findsOneWidget);
    expect(find.byKey(const ValueKey('countdown')), findsNothing);
  });

  testWidgets('bottom navigation reaches timetable, assistant, notifications (with badge) and profile', (tester) async {
    final backend = await _launch(tester, {
      ..._routes(_student()),
      '/timetables/active': {
        'id': 'c' * 32,
        'status': 'active',
        'role': 'student',
        'upload_id': 'a' * 32,
        'semester': 'Fall 2026',
        'version_label': 'V-4',
        'match': {
          'kind': 'student',
          'keys': ['BCS-FA26-1A'],
          'labels': ['BCS-FA26-1A'],
        },
        'session_count': 0,
        'created_at': '2026-12-12T10:00:00Z',
        'week': <Object?>[],
      },
    });
    expect(find.byKey(const ValueKey('main-navigation')), findsOneWidget);
    expect(find.text('1'), findsOneWidget); // unread badge on Alerts
    await tester.tap(find.text('Timetable'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Weekly timetable'), findsOneWidget);
    await tester.tap(find.text('Assistant'));
    await tester.pumpAndSettle();
    expect(find.text('Timetable assistant'), findsOneWidget);
    await tester.tap(find.text('Alerts'));
    await tester.pumpAndSettle();
    expect(find.text('Invalid Timetable File'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('mark-all-read')));
    await tester.pumpAndSettle();
    expect(find.text('1'), findsNothing); // badge cleared
    await tester.tap(find.text('Profile').last);
    await tester.pumpAndSettle();
    expect(find.text('Ayesha Khan'), findsWidgets);
    await tester.tap(find.text('Home'));
    await tester.pumpAndSettle();
    expect(find.text('Student dashboard'), findsOneWidget);
    expect(backend.requests.where((r) => r == 'GET /timetables/active'), isNotEmpty);
  });

  testWidgets('the assistant sends the question and shows the grounded answer', (tester) async {
    final backend = await _launch(tester, _routes(_student()));
    await tester.tap(find.text('Assistant'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('assistant-input')), 'next class');
    await tester.tap(find.byKey(const ValueKey('assistant-send')));
    await tester.pumpAndSettle();
    expect(backend.requests.last, 'POST /assistant/ask');
    expect((backend.bodies.last as Map)['question'], 'next class');
    expect(find.textContaining('Your next class is Friday 13:30–16:30'), findsOneWidget);
    expect(find.textContaining('From your timetable'), findsOneWidget);
  });

  testWidgets('without a session the app opens login (no dashboard data is requested)', (tester) async {
    final backend = await _launch(tester, _routes(_student()), signedIn: false);
    expect(find.text('Log in'), findsWidgets);
    expect(backend.requests.where((r) => r.startsWith('GET /dashboard')), isEmpty);
  });

  testWidgets('an expired session that cannot be refreshed returns to login', (tester) async {
    final backend = await _launch(tester, {'/dashboard': _dashboard()}); // /users/me answers 404 here
    expect(find.text('Log in'), findsWidgets);
    expect(backend.requests.first, 'GET /users/me');
  });
}
