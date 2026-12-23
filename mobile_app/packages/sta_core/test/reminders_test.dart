// Phase 09: reminder plan / preferences requests and the sync between the server plan and the phone.
// The phone side is a recording stand-in here (unit test only); the real one is the Kotlin engine, tested on
// the JVM (android/run_jvm_tests.sh).   dart run test/reminders_test.dart
import 'package:sta_core/sta_core.dart';

import '_harness.dart';

String hexId(int n) => n.toRadixString(16).padLeft(32, '0');

Map<String, Object?> env(Object? data, {bool ok = true, String? code}) => {
      'success': ok,
      'data': ok ? data : null,
      'error': ok ? null : {'code': code, 'message': 'failed', 'details': <Object>[]},
      'meta': {'request_id': 'r1', 'timestamp': '2026-12-13T10:00:00Z'},
    };

Map<String, Object?> item(String key, String day, String start, String end, String subject,
        {String type = 'lecture', String? room = 'CS-3', String remindAt = '09:30', int lead = 30}) =>
    {
      'key': key,
      'reminder_id': hexId(key.hashCode.abs()),
      'session_id': 's-$key',
      'timetable_id': hexId(5),
      'subject': subject,
      'room': room,
      'class_type': type,
      'class_day': day,
      'class_start': start,
      'class_end': end,
      'remind_day': day,
      'remind_at': remindAt,
      'lead_minutes': lead,
      'timezone': 'Asia/Karachi',
      'next_fire_at': '2026-12-14T04:30:00Z',
    };

Map<String, Object?> plan(String user, {bool enabled = true, List<Map<String, Object?>>? items}) => {
      'user_id': user,
      'enabled': enabled,
      'lead_minutes': 30,
      'timetable_id': hexId(5),
      'version_label': 'V-4',
      'semester': 'Fall 2026',
      'revision': 2,
      'generated_at': '2026-12-13T10:00:00Z',
      'reminders': items ??
          [
            item('lab', 'Monday', '10:00', '13:00', 'Database Systems-Lab', type: 'laboratory', room: 'CS LAB-2'),
            {
              ...item('db', 'Tuesday', '10:00', '11:30', 'Database Systems', room: 'CS-2'),
              'next_fire_at': '2026-12-15T04:30:00Z'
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

/// Records what the app asks the phone to do (stand-in for the MethodChannel; unit test only).
class DeviceLog implements ReminderDevice {
  final calls = <String>[];
  final synced = <String, List<Map<String, Object?>>>{};
  bool permission = true;

  @override
  Future<ReminderSyncResult> sync(String userId,
      {required bool enabled, required List<Map<String, Object?>> items}) async {
    calls.add('sync $userId enabled=$enabled n=${items.length}');
    synced[userId] = enabled ? items : const [];
    return ReminderSyncResult.fromMap({
      'total': enabled ? items.length : 0,
      'scheduled': permission && enabled ? items.length : 0,
      'kept': 0,
      'cancelled': 0,
      'blocked': permission ? 0 : items.length,
      'merged_or_duplicate': 0,
      'invalid': 0,
      'permission': permission,
      'exact': true,
    });
  }

  @override
  Future<int> cancelUser(String userId) async {
    calls.add('cancel $userId');
    return synced.remove(userId)?.length ?? 0;
  }

  @override
  Future<ReminderDeviceStatus> status(String userId) async => ReminderDeviceStatus.fromMap({
        'total': synced[userId]?.length ?? 0,
        'scheduled': permission ? synced[userId]?.length ?? 0 : 0,
        'blocked': permission ? 0 : synced[userId]?.length ?? 0,
        'permission': permission,
        'exact': true,
        'next_fire_at': 1797222600000,
        'next_subject': 'Database Systems-Lab',
      });

  @override
  Future<bool> testNotification(int leadMinutes) async => permission;
}

Future<ApiSession> session(Recorder t, String user) async {
  final store = MemoryTokenStore();
  final exp = DateTime.now().toUtc().add(const Duration(minutes: 10));
  await store.write(StoredSession(
      accessToken: 'a',
      refreshToken: 'r',
      accessExpiresAt: exp,
      refreshExpiresAt: exp.add(const Duration(days: 1)),
      rememberMe: true,
      userId: user));
  return ApiSession(t, store);
}

Future<void> main() async {
  final alice = hexId(1), bob = hexId(2);

  await test('plan: parsed with one item per class; the lab is one item; next is the soonest', () async {
    final t = Recorder()..answers.add(HttpResult(200, env(plan(alice))));
    final p = await (await session(t, alice)).getReminderPlan();
    expect(t.sent.single, 'GET /reminders/plan');
    expect(p.userId, alice);
    expect(p.reminders.length, 2);
    final lab = p.reminders.first;
    expect(lab.isLab && lab.classStart == '10:00' && lab.classEnd == '13:00' && lab.remindAt == '09:30', true);
    expect(lab.nextFireAt, DateTime.utc(2026, 12, 14, 4, 30)); // 09:30 in Karachi
    expect(p.next!.key, 'lab');
    expect(lab.raw['timezone'], 'Asia/Karachi'); // passed to the phone unchanged
  });

  await test('preferences: read and update send only what changed', () async {
    final t = Recorder()
      ..answers.addAll([
        HttpResult(
            200,
            env({
              'enabled': true,
              'lead_minutes': 30,
              'lead_choices': [5, 10, 15, 20, 30, 45, 60]
            })),
        HttpResult(
            200,
            env({
              'enabled': true,
              'lead_minutes': 15,
              'lead_choices': [5, 10, 15, 20, 30, 45, 60]
            })),
        HttpResult(422, env(null, ok: false, code: 'invalid_lead')),
      ]);
    final api = await session(t, alice);
    expect((await api.getReminderPreferences()).leadMinutes, 30);
    expect((await api.updateReminderPreferences(leadMinutes: 15)).leadMinutes, 15);
    expect((t.bodies[1] as Map).keys.join(','), 'lead_minutes');
    final e = await expectThrowsAsync<ApiException>(() => api.updateReminderPreferences(leadMinutes: 7));
    expect(e.code, 'invalid_lead');
    expect(t.sent.join(' | '), 'GET /reminders/preferences | PUT /reminders/preferences | PUT /reminders/preferences');
  });

  await test('sync: the phone gets exactly the server plan, for the signed-in user only', () async {
    final device = DeviceLog();
    final p = ReminderPlan.fromJson(plan(alice));
    final r = await ReminderSync(() async => p, device).run(alice);
    expect(device.calls.single, 'sync $alice enabled=true n=2');
    expect(device.synced[alice]!.first['key'], 'lab');
    expect(identical(device.synced[alice]!.first, p.reminders.first.raw), true);
    expect(r.scheduled, 2);
  });

  await test('sync: a plan of another account is refused and nothing on the phone changes', () async {
    final device = DeviceLog();
    await ReminderSync(() async => ReminderPlan.fromJson(plan(bob)), device).run(bob);
    final e = await expectThrowsAsync<ReminderSyncException>(
        () => ReminderSync(() async => ReminderPlan.fromJson(plan(bob)), device).run(alice));
    expectTrue(e.message.contains('another account'));
    expect(device.calls.length, 1); // only bob's own sync
    expect(device.synced.keys.single, bob);
  });

  await test('sync: offline keeps the alarms the phone already has', () async {
    final device = DeviceLog();
    await ReminderSync(() async => ReminderPlan.fromJson(plan(alice)), device).run(alice);
    await expectThrowsAsync<ApiException>(() => ReminderSync(
            () async => throw const ApiException(kind: ApiErrorKind.network, code: 'network_error', message: 'offline'),
            device)
        .run(alice));
    expect(device.synced[alice]!.length, 2);
    expect(device.calls.length, 1);
  });

  await test('sync: reminders switched off empties only this user; sign-out cancels only this user', () async {
    final device = DeviceLog();
    await ReminderSync(() async => ReminderPlan.fromJson(plan(alice)), device).run(alice);
    await ReminderSync(() async => ReminderPlan.fromJson(plan(bob)), device).run(bob);
    await ReminderSync(() async => ReminderPlan.fromJson(plan(alice, enabled: false, items: [])), device).run(alice);
    expect(device.synced[alice]!.length, 0);
    expect(device.synced[bob]!.length, 2);
    expect(await ReminderSync(() async => throw StateError('unused'), device).signOut(bob), 2);
    expect(device.calls.last, 'cancel $bob');
    expectTrue(!device.synced.containsKey(bob));
  });

  await test('sync: concurrent calls share one run', () async {
    final device = DeviceLog();
    var fetches = 0;
    final s = ReminderSync(() async {
      fetches++;
      await Future<void>.delayed(const Duration(milliseconds: 5));
      return ReminderPlan.fromJson(plan(alice));
    }, device);
    await Future.wait([s.run(alice), s.run(alice), s.run(alice)]);
    expect(fetches, 1);
    await s.run(alice);
    expect(fetches, 2);
  });

  await test('permission denied: the result and the status line say so', () async {
    final device = DeviceLog()..permission = false;
    final r = await ReminderSync(() async => ReminderPlan.fromJson(plan(alice)), device).run(alice);
    expect(r.permission, false);
    expect(r.blocked, 2);
    final st = await device.status(alice);
    expect(reminderStatusLine(st, enabled: true), 'Notifications are not allowed, so no reminder can be shown.');
    device.permission = true;
    expect(reminderStatusLine(await device.status(alice), enabled: true), '2 lecture reminders scheduled.');
    expect(reminderStatusLine(await device.status(alice), enabled: false), 'Reminders are off.');
    expect(st.nextFireAt, DateTime.fromMillisecondsSinceEpoch(1797222600000, isUtc: true));
    expect(await device.testNotification(30), true);
  });

  finish();
}
