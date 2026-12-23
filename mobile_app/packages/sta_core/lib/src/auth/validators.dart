/// Form validators. They mirror the backend rules (backend/app/modules/auth/schemas.py) so users see
/// problems before submitting; the server remains the authority and re-validates everything.
/// Each returns `null` when valid, otherwise a short message.
abstract final class Validators {
  static final _email = RegExp(r'^[^\s@]+@[^\s@]+\.[^\s@]+$');
  static final _username = RegExp(r'^[a-z0-9_.]{3,32}$');
  static final _batch = RegExp(r'^(FA|SP)\d{2}$');
  static final _program = RegExp(r'^[A-Z]{2,6}$');
  static final _section = RegExp(r'^[A-Z][A-Z ]{0,19}$');
  static final _regNo = RegExp(r'^[A-Z0-9][A-Z0-9/-]{3,29}$');
  static final _cuiRegNo = RegExp(r'^((?:FA|SP)\d{2})-([A-Z]{2,6})-(\d{3})$');
  static final _employeeId = RegExp(r'^[A-Z0-9][A-Z0-9/-]{1,29}$');
  static final _code = RegExp(r'^\d{6}$');
  static const _common = {
    'password1', 'password123', '12345678a', 'qwerty123', 'abc12345',
    'comsats123', 'pakistan123', //
    'iloveyou1', 'letmein123', 'welcome123', 'admin1234',
  };

  static String normalizeBatch(String v) => v.trim().toUpperCase().replaceAll('-', '').replaceAll(' ', '');

  static String? fullName(String? v) {
    final s = (v ?? '').trim().replaceAll(RegExp(r'\s+'), ' ');
    if (s.length < 3) return 'Enter your full name';
    if (s.length > 100) return 'Name is too long';
    if (!RegExp(r'^\p{L}', unicode: true).hasMatch(s)) return 'Name must start with a letter';
    return null;
  }

  static String? department(String? v) {
    final s = (v ?? '').trim();
    if (s.length < 2) return 'Enter your department';
    return s.length > 100 ? 'Department is too long' : null;
  }

  static String? email(String? v) => _email.hasMatch((v ?? '').trim()) ? null : 'Enter a valid email address';

  static String? username(String? v) {
    final s = (v ?? '').trim().toLowerCase();
    if (!_username.hasMatch(s) || s.startsWith('.') || s.endsWith('.')) return '3-32 letters, digits, _ or .';
    return null;
  }

  static String? password(String? v, {String username = '', String email = ''}) {
    final p = v ?? '';
    if (p.length < 8 || p.length > 128) return 'Use 8-128 characters';
    if (!RegExp(r'[A-Za-z]').hasMatch(p) || !RegExp(r'\d').hasMatch(p)) return 'Use letters and digits';
    final low = p.toLowerCase();
    if (_common.contains(low)) return 'This password is too common';
    final local = email.contains('@') ? email.split('@').first.toLowerCase() : '';
    if ((username.isNotEmpty && low.contains(username.toLowerCase())) || (local.length >= 4 && low.contains(local))) {
      return 'Do not use your username or email name';
    }
    return null;
  }

  static String? confirmPassword(String? v, String password) => v == password ? null : 'Passwords do not match';

  static String? registrationNumber(String? v) =>
      _regNo.hasMatch((v ?? '').trim().toUpperCase()) ? null : 'e.g. SP25-BCS-001';

  static String? program(String? v) => _program.hasMatch((v ?? '').trim().toUpperCase()) ? null : 'e.g. BCS';

  static String? batch(String? v) => _batch.hasMatch(normalizeBatch(v ?? '')) ? null : 'e.g. SP25 or FA26';

  /// Optional: empty is valid (single-section batches).
  static String? section(String? v) {
    final s = (v ?? '').trim().toUpperCase();
    if (s.isEmpty) return null;
    return _section.hasMatch(s) ? null : 'e.g. A (leave empty if your batch has one section)';
  }

  static String? employeeId(String? v) =>
      _employeeId.hasMatch((v ?? '').trim().toUpperCase()) ? null : 'Enter your employee ID';

  /// Six digits, not one of the few everybody tries first (same rule as the server's `check_pin`).
  static String? pin(String? v) {
    final p = (v ?? '').trim();
    if (!_code.hasMatch(p)) return 'Enter 6 digits';
    final d = [for (final c in p.codeUnits) c - 48];
    final steps = {for (var i = 1; i < d.length; i++) (d[i] - d[i - 1]) % 10};
    final run = steps.length == 1 && (steps.single == 1 || steps.single == 9);
    if (d.toSet().length < 3 || run || p.substring(0, 3) == p.substring(3)) return 'Too easy to guess; choose another PIN';
    return null;
  }

  static String? code(String? v) => _code.hasMatch((v ?? '').trim()) ? null : 'Enter the 6-digit code';

  /// COMSATS registration numbers encode batch and program (SP25-BCS-001).
  static String? registrationMatchesBatch(String regNo, String batch, String program) {
    final m = _cuiRegNo.firstMatch(regNo.trim().toUpperCase());
    if (m == null) return null;
    if (m.group(1) != normalizeBatch(batch) || m.group(2) != program.trim().toUpperCase()) {
      return 'Registration number does not match your batch and program';
    }
    return null;
  }
}
