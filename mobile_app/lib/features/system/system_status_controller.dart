import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';

class SystemStatus {
  const SystemStatus({required this.ready, required this.info});
  final ReadyStatus ready;
  final ServerInfo info;
}

/// Calls GET /health/ready and GET /health/info on the configured backend.
final systemStatusProvider = FutureProvider.autoDispose<SystemStatus>((ref) async {
  final api = ref.watch(apiSessionProvider);
  final results = await Future.wait<Object>([
    api.call<ReadyStatus>('GET', '/health/ready', auth: false, parse: ReadyStatus.fromJson),
    api.call<ServerInfo>('GET', '/health/info', auth: false, parse: ServerInfo.fromJson),
  ]);
  return SystemStatus(ready: results[0] as ReadyStatus, info: results[1] as ServerInfo);
});
