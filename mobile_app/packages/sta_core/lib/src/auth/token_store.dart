import 'models.dart';

/// Where the device keeps the session. The Flutter app implements this with Android Keystore-backed
/// secure storage (persisted only when "Remember me" is on).
abstract interface class TokenStore {
  Future<StoredSession?> read();
  Future<void> write(StoredSession session);
  Future<void> clear();
}

class MemoryTokenStore implements TokenStore {
  StoredSession? _s;
  @override
  Future<StoredSession?> read() async => _s;
  @override
  Future<void> write(StoredSession session) async => _s = session;
  @override
  Future<void> clear() async => _s = null;
}
