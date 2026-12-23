import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:sta_core/sta_core.dart';

import '../auth/secure_token_store.dart';
import '../config/app_config.dart';
import '../permissions/notification_permission.dart';
import 'dio_transport.dart';

final dioProvider = Provider<Dio>((ref) {
  final dio = DioTransport.createDio(ref.watch(appConfigProvider));
  ref.onDispose(dio.close);
  return dio;
});

final transportProvider = Provider<HttpTransport>((ref) => DioTransport(ref.watch(dioProvider)));

final tokenStoreProvider = Provider<TokenStore>((ref) => SecureTokenStore());

/// The single API entry point for the app (auth headers, refresh rotation, envelope decoding).
final apiSessionProvider = Provider<ApiSession>((ref) {
  final session = ApiSession(ref.watch(transportProvider), ref.watch(tokenStoreProvider));
  ref.onDispose(session.dispose);
  return session;
});

final notificationPermissionProvider = Provider((ref) => NotificationPermissionService());
