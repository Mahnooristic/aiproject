import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:sta_core/sta_core.dart';

/// Session storage backed by the Android Keystore (EncryptedSharedPreferences).
///
/// "Remember me" on  -> persisted: the user stays signed in after restarting the app (30-day refresh token).
/// "Remember me" off -> memory only: closing the app signs the user out (and the 24-hour refresh token
///                      is never written to disk).
class SecureTokenStore implements TokenStore {
  SecureTokenStore([FlutterSecureStorage? storage])
    : _storage = storage ?? const FlutterSecureStorage(aOptions: AndroidOptions(encryptedSharedPreferences: true));

  static const _key = 'sta_session_v1';
  final FlutterSecureStorage _storage;
  StoredSession? _memory;
  bool _loaded = false;

  @override
  Future<StoredSession?> read() async {
    if (!_loaded) {
      _loaded = true;
      final all = await _storage.readAll();
      final raw = {
        for (final e in all.entries)
          if (e.key.startsWith('$_key.')) e.key.substring(_key.length + 1): e.value,
      };
      _memory = raw.isEmpty ? null : StoredSession.fromMap(raw);
    }
    return _memory;
  }

  @override
  Future<void> write(StoredSession session) async {
    _memory = session;
    _loaded = true;
    await _deletePersisted();
    if (session.rememberMe) {
      for (final e in session.toMap().entries) {
        await _storage.write(key: '$_key.${e.key}', value: e.value);
      }
    }
  }

  @override
  Future<void> clear() async {
    _memory = null;
    _loaded = true;
    await _deletePersisted();
  }

  Future<void> _deletePersisted() async {
    for (final k in const [
      'access_token',
      'refresh_token',
      'access_expires_at',
      'refresh_expires_at',
      'remember_me',
      'user_id',
    ]) {
      await _storage.delete(key: '$_key.$k');
    }
  }
}
