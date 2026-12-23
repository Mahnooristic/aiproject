import 'dart:math';

final Random _rng = Random.secure();

/// 32-char hex id sent as X-Request-ID so app logs can be matched with backend logs.
String newRequestId() => List<String>.generate(16, (_) => _rng.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
