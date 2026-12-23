// Frontend <-> backend contract test against a LIVE backend (real HTTP, real MongoDB behind it).
//
//   STA_API_URL=http://127.0.0.1:8000 STA_EXPECT=db_up   dart run test/backend_contract_test.dart
//   STA_API_URL=http://127.0.0.1:8001 STA_EXPECT=db_down dart run test/backend_contract_test.dart
//
// Responses are decoded with decodeApiResponse(), the same function the Flutter ApiClient uses;
// only the transport differs (dart:io here, Dio in the app).
import 'dart:convert';
import 'dart:io';

import 'package:sta_core/sta_core.dart';

import '_harness.dart';

late final Uri base;
final client = HttpClient()..connectionTimeout = const Duration(seconds: 10);

class Raw {
  Raw(this.status, this.body, this.requestIdHeader);
  final int status;
  final Object? body;
  final String? requestIdHeader;
}

Future<Raw> call(String method, String path, {String? requestId, Object? json}) async {
  final req = await client.openUrl(method, base.resolve(path));
  req.headers.set('Accept', 'application/json');
  req.headers.set('X-Request-ID', requestId ?? newRequestId());
  if (json != null) {
    req.headers.contentType = ContentType.json;
    req.write(jsonEncode(json));
  }
  final res = await req.close();
  final text = await res.transform(utf8.decoder).join();
  Object? body;
  try {
    body = text.isEmpty ? null : jsonDecode(text);
  } on FormatException {
    body = text;
  }
  return Raw(res.statusCode, body, res.headers.value('x-request-id'));
}

Future<void> main() async {
  final url = Platform.environment['STA_API_URL'];
  final expectMode = Platform.environment['STA_EXPECT'] ?? 'db_up';
  if (url == null || url.isEmpty) {
    stdout.writeln('STA_API_URL not set; skipping backend contract test');
    exit(0);
  }
  base = Uri.parse(url.endsWith('/') ? url : '$url/');
  stdout.writeln('backend contract test against $base (expect $expectMode)');

  await test('GET /health -> alive, request id round-trips header + envelope', () async {
    final rid = newRequestId();
    final r = await call('GET', 'health', requestId: rid);
    expect(r.status, 200);
    expect(r.requestIdHeader, rid);
    final data = decodeApiResponse<Map<String, Object?>>(r.status, r.body, asMap);
    expect(data['status'], 'alive');
    expect(ApiResponse<Object?>.fromJson(r.body, (d) => d).meta.requestId, rid);
  });

  await test('GET /health/info -> ServerInfo', () async {
    final r = await call('GET', 'health/info');
    final info = decodeApiResponse<ServerInfo>(r.status, r.body, ServerInfo.fromJson);
    expect(info.name, 'Smart Timetable AI');
    expect(info.databaseConnected, expectMode == 'db_up');
  });

  if (expectMode == 'db_up') {
    await test('GET /health/ready -> ready, MongoDB ok with latency', () async {
      final r = await call('GET', 'health/ready');
      expect(r.status, 200);
      final ready = decodeApiResponse<ReadyStatus>(r.status, r.body, ReadyStatus.fromJson);
      expectTrue(ready.isReady, ready.status);
      expectTrue(ready.components['mongodb']!.isOk);
      expectTrue(ready.components['mongodb']!.latencyMs != null);
    });
    await test('POST /system/db-selftest -> real insert/read/update/delete passed', () async {
      final r = await call('POST', 'system/db-selftest');
      final d = decodeApiResponse<Map<String, Object?>>(r.status, r.body, asMap);
      expect(d['passed'], true);
      expectSameSet(asMap(d['steps']).keys, {'insert_ms', 'read_ms', 'update_ms', 'delete_ms'});
    });
  } else {
    await test('GET /health/ready with MongoDB down -> 503 but still a readable not_ready status', () async {
      final r = await call('GET', 'health/ready');
      expect(r.status, 503);
      final ready = decodeApiResponse<ReadyStatus>(r.status, r.body, ReadyStatus.fromJson);
      expect(ready.status, 'not_ready');
      expect(ready.components['mongodb']!.status, 'down');
    });
    await test('POST /system/db-selftest with MongoDB down -> ApiException(server, service_unavailable)', () async {
      final r = await call('POST', 'system/db-selftest');
      final e = expectThrows<ApiException>(() => decodeApiResponse<Object?>(r.status, r.body, (d) => d));
      expect(e.kind, ApiErrorKind.server);
      expect(e.code, 'service_unavailable');
      expectTrue(e.requestId != null);
    });
  }

  await test('unknown route -> ApiException(notFound) carrying the request id', () async {
    final rid = newRequestId();
    final r = await call('GET', 'no/such/route', requestId: rid);
    final e = expectThrows<ApiException>(() => decodeApiResponse<Object?>(r.status, r.body, (d) => d));
    expect(e.kind, ApiErrorKind.notFound);
    expect(e.code, 'not_found');
    expect(e.requestId, rid);
  });

  await test('wrong method -> ApiException(methodNotAllowed)', () async {
    final r = await call('DELETE', 'health');
    final e = expectThrows<ApiException>(() => decodeApiResponse<Object?>(r.status, r.body, (d) => d));
    expect(e.kind, ApiErrorKind.methodNotAllowed);
    expect(e.code, 'method_not_allowed');
  });

  await test('unsafe X-Request-ID is replaced by the server', () async {
    final r = await call('GET', 'health', requestId: 'bad id with spaces');
    expectTrue(r.requestIdHeader != 'bad id with spaces' && RegExp(r'^[0-9a-f]{32}$').hasMatch(r.requestIdHeader!));
  });

  client.close(force: true);
  finish();
}
