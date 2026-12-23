// Phase 09 app flows for lecture reminders: the signed-in user's plan reaches the phone after sign-in,
// settings (on/off, lead time, status, test notification), permission denied, sign-out removes only this
// user's reminders, and a tapped reminder opens the lecture. The phone side is a recording stand-in for the
// MethodChannel (the real one is the Kotlin engine, tested on the JVM by android/run_jvm_tests.sh).
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:smart_timetable_ai/app.dart';
import 'package:smart_timetable_ai/core/config/app_config.dart';
import 'package:smart_timetable_ai/core/network/providers.dart';
import 'package:smart_timetable_ai/core/reminders/reminder_channel.dart';
import 'package:smart_timetable_ai/core/router/app_router.dart';
import 'package:smart_timetable_ai/features/reminders/reminder_controller.dart';
import 'package:sta_core/sta_core.dart';

final _config = AppEnvConfig.fromValues(env: 'development', apiBaseUrl: 'http://10.0.2.2:8000');
final _uid = '1' * 32;

Map<String, Object?> _ok(Object? data) => {
  'success': true,
  'data': data,
  'error': null,
  'meta': {'request_id': 'r', 'timestamp': '2026-12-13T10:00:00Z'},
};

Map<String, Object?> _student() => {
  'id': _uid,
  'role': 'student',
  'full_name': 'Ayesha Khan',
  'email': 'ayesha@example.edu.pk',
  'username': 'ayesha',
  'department': 'Computer Science',
  'email_verified': true,
  'student': {'registration_number': 'FA25-BCS-001', 'program': 'BCS', 'batch': 'FA25', 'section': 'B'},
};

Map<String, Object?> _item(
  String key,
  String day,
  String start,
  String end,
  String subject,
  String remindAt, {
  String type = 'lecture',
  String room = 'CS-2',
}) => {
  'key': key,
  'reminder_id': key.padRight(32, '0'),
  'session_id': 's-$key',
  'timetable_id': 'c' * 32,
  'subject': subject,
  'room': room,
  'class_type': type,
  'class_day': day,
  'class_start': start,
  'class_end': end,
  'remind_day': day,
  'remind_at': remindAt,
  'lead_minutes': 30,
  'timezone': 'Asia/Karachi',
  'next_fire_at': '2026-12-14T04:30:00Z',
};

Map<String, Object?> _plan({bool enabled = true}) => {
  'user_id': _uid,
  'enabled': enabled,
  'lead_minutes': 30,
  'timetable_id': 'c' * 32,
  'version_label': 'V-4',
  'revision': 1,
  'generated_at': '2026-12-13T10:00:00Z',
  'reminders': enabled
      ? [
          _item(
            'lab',
            'Monday',
            '10:00',
            '13:00',
            'Database Systems-Lab',
            '09:30',
            type: 'laboratory',
            room: 'CS LAB-2',
          ),
          _item('db', 'Tuesday', '10:00', '11:30', 'Database Systems', '09:30'),
        ]
      : <Object?>[],
};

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
    if (method == 'PUT' && path == '/reminders/preferences') {
      final b = jsonBody! as Map;
      final prefs = routes['/reminders/preferences']! as Map<String, Object?>;
      routes['/reminders/preferences'] = {
        ...prefs,
        if (b.containsKey('enabled')) 'enabled': b['enabled'],
        if (b.containsKey('lead_minutes')) 'lead_minutes': b['lead_minutes'],
      };
      routes['/reminders/plan'] = _plan(enabled: (routes['/reminders/preferences']! as Map)['enabled'] == true);
      return HttpResult(200, _ok(routes['/reminders/preferences']));
    }
    if (method == 'POST' && path.startsWith('/auth/logout')) return HttpResult(200, _ok({'message': 'ok'}));
    for (final e in routes.entries) {
      if (path.startsWith(e.key)) return HttpResult(200, _ok(e.value));
    }
    return const HttpResult(404, {
      'success': false,
      'data': null,
      'error': {'code': 'not_found', 'message': 'not found', 'details': <Object?>[]},
      'meta': {'request_id': 'r', 'timestamp': '2026-12-13T10:00:00Z'},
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

/// Records what the app asks the phone to do (stand-in for the MethodChannel).
class _Phone implements ReminderBridge {
  final calls = <String>[];
  final scheduled = <String, List<Map<String, Object?>>>{
    'someone-else': const [{}],
  };
  bool permission = true;
  bool exact = true;
  final _opened = StreamController<String>.broadcast();

  void tapReminder(String sessionId) => _opened.add(sessionId);

  @override
  Stream<String> get opened => _opened.stream;

  @override
  Future<ReminderSyncResult> sync(
    String userId, {
    required bool enabled,
    required List<Map<String, Object?>> items,
  }) async {
    calls.add('sync $userId $enabled ${items.length}');
    scheduled[userId] = enabled ? items : const [];
    return ReminderSyncResult.fromMap({
      'total': items.length,
      'scheduled': permission ? items.length : 0,
      'blocked': permission ? 0 : items.length,
      'permission': permission,
      'exact': exact,
    });
  }

  @override
  Future<int> cancelUser(String userId) async {
    calls.add('cancel $userId');
    return scheduled.remove(userId)?.length ?? 0;
  }

  @override
  Future<ReminderDeviceStatus> status(String userId) async {
    final n = scheduled[userId]?.length ?? 0;
    return ReminderDeviceStatus.fromMap({
      'total': n,
      'scheduled': permission ? n : 0,
      'blocked': permission ? 0 : n,
      'permission': permission,
      'exact': exact,
      'next_fire_at': n == 0 ? null : DateTime.utc(2026, 12, 14, 4, 30).millisecondsSinceEpoch,
      'next_subject': n == 0 ? null : 'Database Systems-Lab',
    });
  }

  @override
  Future<bool> testNotification(int leadMinutes) async {
    calls.add('test $leadMinutes');
    return permission;
  }

  @override
  Future<String?> takeOpened() async => null;
  @override
  Future<bool> openNotificationSettings() async => true;
  @override
  Future<bool> openExactAlarmSettings() async {
    calls.add('exact-settings');
    return true;
  }
}

Map<String, Object?> _routes() => {
  '/users/me': _student(),
  '/dashboard': {
    'has_timetable': true,
    'semester': 'Fall 2026',
    'version_label': 'V-4',
    'labels': ['BCS-FA25-3B'],
    'session_count': 2,
    'lab_count': 1,
    'today': 'Monday',
    'server_time': DateTime.now().toUtc().toIso8601String(),
    'timezone': 'Asia/Karachi',
    'today_classes': <Object?>[],
    'next_class': null,
  },
  '/uploads': <Object?>[],
  '/notifications': <Object?>[],
  '/reminders/plan': _plan(),
  '/reminders/preferences': {
    'enabled': true,
    'lead_minutes': 30,
    'lead_choices': [5, 10, 15, 20, 30, 45, 60],
  },
  '/timetables/active': {
    'id': 'c' * 32,
    'status': 'active',
    'role': 'student',
    'upload_id': 'a' * 32,
    'semester': 'Fall 2026',
    'version_label': 'V-4',
    'match': {
      'kind': 'student',
      'keys': ['BCS-FA25-3B'],
      'labels': ['BCS-FA25-3B'],
    },
    'session_count': 1,
    'lab_count': 1,
    'created_at': '2026-12-12T10:00:00Z',
    'week': [
      {
        'day': 'Monday',
        'sessions': [
          {
            'id': 's-lab',
            'day': 'Monday',
            'start': '10:00',
            'end': '13:00',
            'slot_indices': [2, 3],
            'subject': 'Database Systems-Lab',
            'room': 'CS LAB-2',
            'faculty': 'Dr. A',
            'class_type': 'laboratory',
            'sections': ['BCS-FA25-3B'],
            'consolidated': true,
            'merge_evidence': 'none',
            'source_pages': [1],
            'confidence': 1.0,
          },
        ],
      },
    ],
  },
};

Future<(_Backend, _Phone, ProviderContainer)> _launch(WidgetTester tester, {_Phone? phone}) async {
  SharedPreferences.setMockInitialValues({'onboarding_seen_v1': true});
  final store = MemoryTokenStore();
  await store.write(
    StoredSession(
      accessToken: 'a',
      refreshToken: 'r',
      accessExpiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
      refreshExpiresAt: DateTime.now().toUtc().add(const Duration(days: 30)),
      rememberMe: true,
      userId: _uid,
    ),
  );
  final backend = _Backend(_routes());
  final p = phone ?? _Phone();
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(_config),
        tokenStoreProvider.overrideWithValue(store),
        transportProvider.overrideWithValue(backend),
        reminderBridgeProvider.overrideWithValue(p),
      ],
      child: const SmartTimetableApp(),
    ),
  );
  await tester.pumpAndSettle();
  final container = ProviderScope.containerOf(tester.element(find.byType(SmartTimetableApp)));
  return (backend, p, container);
}

Future<void> _openSettings(WidgetTester tester, ProviderContainer c) async {
  unawaited(c.read(routerProvider).push(Routes.settings));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('after sign-in the phone gets exactly this user\'s plan (the lab once)', (tester) async {
    final (backend, phone, _) = await _launch(tester);
    expect(backend.requests, contains('GET /reminders/plan'));
    expect(phone.calls, contains('sync $_uid true 2'));
    expect(phone.scheduled[_uid]!.map((i) => i['key']), ['lab', 'db']);
    expect(phone.scheduled['someone-else'], isNotNull); // another account's reminders are untouched
  });

  testWidgets('settings show what is scheduled, the next reminder, and send a test notification', (tester) async {
    final (_, phone, c) = await _launch(tester);
    await _openSettings(tester, c);
    expect(find.text('Lecture reminders'), findsWidgets);
    expect(find.textContaining('2 lecture reminders scheduled.'), findsOneWidget);
    expect(find.textContaining('Next: Database Systems-Lab at'), findsOneWidget);
    expect(find.text('30 min before (default)'), findsOneWidget);
    await tester.scrollUntilVisible(find.byKey(const ValueKey('reminder-test')), 200);
    await tester.tap(find.byKey(const ValueKey('reminder-test')));
    await tester.pumpAndSettle();
    expect(phone.calls.last, 'test 30');
    expect(find.text('Test notification sent.'), findsOneWidget);
  });

  testWidgets('switching reminders off empties this user\'s reminders on the phone', (tester) async {
    final (backend, phone, c) = await _launch(tester);
    await _openSettings(tester, c);
    await tester.tap(find.byKey(const ValueKey('reminders-enabled')));
    await tester.pumpAndSettle();
    expect(backend.requests, contains('PUT /reminders/preferences'));
    expect(backend.bodies.whereType<Map>().last, {'enabled': false});
    expect(phone.calls.last, 'sync $_uid false 0');
    expect(phone.scheduled[_uid], isEmpty);
    expect(phone.scheduled['someone-else'], isNotNull);
    expect(find.textContaining('Reminders are off.'), findsOneWidget);
  });

  testWidgets('choosing another lead time is saved and synced', (tester) async {
    final (backend, phone, c) = await _launch(tester);
    await _openSettings(tester, c);
    await tester.tap(find.byKey(const ValueKey('reminder-lead')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('15 min before').last);
    await tester.pumpAndSettle();
    expect(backend.bodies.whereType<Map>().last, {'lead_minutes': 15});
    expect(phone.calls.where((x) => x.startsWith('sync')).length, greaterThanOrEqualTo(2));
  });

  testWidgets('notifications not allowed: settings say no reminder can be shown', (tester) async {
    final (_, _, c) = await _launch(tester, phone: _Phone()..permission = false);
    await _openSettings(tester, c);
    expect(find.textContaining('Notifications are not allowed, so no reminder can be shown.'), findsOneWidget);
  });

  testWidgets('exact alarms not allowed: settings offer to allow exact timing', (tester) async {
    final (_, phone, c) = await _launch(tester, phone: _Phone()..exact = false);
    await _openSettings(tester, c);
    expect(find.textContaining('may arrive a few minutes late'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('exact-alarms')));
    await tester.pumpAndSettle();
    expect(phone.calls.last, 'exact-settings');
  });

  testWidgets('log out removes only this user\'s reminders from the phone', (tester) async {
    final (_, phone, c) = await _launch(tester);
    await _openSettings(tester, c);
    await tester.scrollUntilVisible(find.text('Log out'), 200);
    await tester.tap(find.text('Log out'));
    await tester.pumpAndSettle();
    expect(phone.calls.where((x) => x.startsWith('cancel')), ['cancel $_uid']);
    expect(phone.scheduled.keys, ['someone-else']);
  });

  testWidgets('tapping a reminder opens that lecture', (tester) async {
    final (_, phone, _) = await _launch(tester);
    phone.tapReminder('s-lab');
    await tester.pumpAndSettle();
    expect(find.text('Database Systems-Lab'), findsWidgets);
    expect(find.textContaining('10:00–13:00'), findsWidgets);
  });
}
