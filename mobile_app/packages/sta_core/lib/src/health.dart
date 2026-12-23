import 'api_envelope.dart';

class ComponentStatus {
  final String status; // ok | down | disabled
  final double? latencyMs;
  final String? detail;
  const ComponentStatus({required this.status, this.latencyMs, this.detail});

  bool get isOk => status == 'ok';

  factory ComponentStatus.fromJson(Object? json) {
    final m = asMap(json);
    return ComponentStatus(
      status: (m['status'] as String?) ?? 'unknown',
      latencyMs: (m['latency_ms'] as num?)?.toDouble(),
      detail: m['detail'] as String?,
    );
  }
}

class ReadyStatus {
  final String status; // ready | degraded | not_ready
  final Map<String, ComponentStatus> components;
  const ReadyStatus({required this.status, required this.components});

  bool get isReady => status == 'ready';

  factory ReadyStatus.fromJson(Object? json) {
    final m = asMap(json);
    final comps = asMap(m['components'] ?? <String, Object?>{});
    return ReadyStatus(
      status: (m['status'] as String?) ?? 'unknown',
      components: {for (final e in comps.entries) e.key: ComponentStatus.fromJson(e.value)},
    );
  }
}

class ServerInfo {
  final String name;
  final String version;
  final String environment;
  final bool databaseConnected;
  const ServerInfo({
    required this.name,
    required this.version,
    required this.environment,
    required this.databaseConnected,
  });

  factory ServerInfo.fromJson(Object? json) {
    final m = asMap(json);
    final db = m['database'];
    return ServerInfo(
      name: (m['name'] as String?) ?? '',
      version: (m['version'] as String?) ?? '',
      environment: (m['environment'] as String?) ?? '',
      databaseConnected: db is Map<String, Object?> && db['connected'] == true,
    );
  }
}
