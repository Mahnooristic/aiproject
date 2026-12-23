import '../api_envelope.dart';

class StudentInfo {
  const StudentInfo({required this.registrationNumber, required this.program, required this.batch, this.section});
  final String registrationNumber;
  final String program;
  final String batch;
  final String? section;

  factory StudentInfo.fromJson(Object? json) {
    final m = asMap(json);
    return StudentInfo(
      registrationNumber: m['registration_number'] as String,
      program: m['program'] as String,
      batch: m['batch'] as String,
      section: m['section'] as String?,
    );
  }
}

class FacultyInfo {
  const FacultyInfo({required this.employeeId});
  final String employeeId;

  factory FacultyInfo.fromJson(Object? json) => FacultyInfo(employeeId: asMap(json)['employee_id'] as String);
}

enum UserRole { student, faculty }

class UserProfile {
  const UserProfile({
    required this.id,
    required this.role,
    required this.fullName,
    required this.email,
    required this.username,
    required this.department,
    required this.emailVerified,
    this.student,
    this.faculty,
  });

  final String id;
  final UserRole role;
  final String fullName;
  final String email;
  final String username;
  final String department;
  final bool emailVerified;
  final StudentInfo? student;
  final FacultyInfo? faculty;

  bool get isStudent => role == UserRole.student;

  factory UserProfile.fromJson(Object? json) {
    final m = asMap(json);
    return UserProfile(
      id: m['id'] as String,
      role: m['role'] == 'faculty' ? UserRole.faculty : UserRole.student,
      fullName: m['full_name'] as String,
      email: m['email'] as String,
      username: m['username'] as String,
      department: m['department'] as String,
      emailVerified: m['email_verified'] == true,
      student: m['student'] == null ? null : StudentInfo.fromJson(m['student']),
      faculty: m['faculty'] == null ? null : FacultyInfo.fromJson(m['faculty']),
    );
  }
}

class AuthTokens {
  const AuthTokens({
    required this.accessToken,
    required this.refreshToken,
    required this.accessExpiresAt,
    required this.refreshExpiresAt,
    required this.rememberMe,
    required this.user,
  });

  final String accessToken;
  final String refreshToken;
  final DateTime accessExpiresAt;
  final DateTime refreshExpiresAt;
  final bool rememberMe;
  final UserProfile user;

  /// [receivedAt] lets callers compute the absolute access expiry from `expires_in`.
  factory AuthTokens.fromJson(Object? json, {DateTime? receivedAt}) {
    final m = asMap(json);
    final now = (receivedAt ?? DateTime.now()).toUtc();
    return AuthTokens(
      accessToken: m['access_token'] as String,
      refreshToken: m['refresh_token'] as String,
      accessExpiresAt: now.add(Duration(seconds: (m['expires_in'] as num).toInt())),
      refreshExpiresAt: DateTime.parse(m['refresh_expires_at'] as String).toUtc(),
      rememberMe: m['remember_me'] == true,
      user: UserProfile.fromJson(m['user']),
    );
  }
}

/// What the device keeps between requests (see TokenStore).
class StoredSession {
  const StoredSession({
    required this.accessToken,
    required this.refreshToken,
    required this.accessExpiresAt,
    required this.refreshExpiresAt,
    required this.rememberMe,
    required this.userId,
  });

  final String accessToken;
  final String refreshToken;
  final DateTime accessExpiresAt;
  final DateTime refreshExpiresAt;
  final bool rememberMe;
  final String userId;

  factory StoredSession.fromTokens(AuthTokens t) => StoredSession(
        accessToken: t.accessToken,
        refreshToken: t.refreshToken,
        accessExpiresAt: t.accessExpiresAt,
        refreshExpiresAt: t.refreshExpiresAt,
        rememberMe: t.rememberMe,
        userId: t.user.id,
      );

  Map<String, String> toMap() => {
        'access_token': accessToken,
        'refresh_token': refreshToken,
        'access_expires_at': accessExpiresAt.toIso8601String(),
        'refresh_expires_at': refreshExpiresAt.toIso8601String(),
        'remember_me': rememberMe.toString(),
        'user_id': userId,
      };

  static StoredSession? fromMap(Map<String, String> m) {
    try {
      return StoredSession(
        accessToken: m['access_token']!,
        refreshToken: m['refresh_token']!,
        accessExpiresAt: DateTime.parse(m['access_expires_at']!),
        refreshExpiresAt: DateTime.parse(m['refresh_expires_at']!),
        rememberMe: m['remember_me'] == 'true',
        userId: m['user_id']!,
      );
    } catch (_) {
      return null;
    }
  }
}
