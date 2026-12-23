import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../reminders/reminder_controller.dart';
import '../share/share_controller.dart';

enum AuthStatus { unknown, signedOut, signedIn }

class AuthState {
  const AuthState({required this.status, this.user, this.onboardingSeen = false, this.pendingEmail});

  final AuthStatus status;
  final UserProfile? user;
  final bool onboardingSeen;

  /// Email awaiting verification / password reset (carried between screens).
  final String? pendingEmail;

  bool get needsVerification => status == AuthStatus.signedIn && user != null && !user!.emailVerified;

  AuthState copyWith({
    AuthStatus? status,
    UserProfile? user,
    bool clearUser = false,
    bool? onboardingSeen,
    String? pendingEmail,
  }) => AuthState(
    status: status ?? this.status,
    user: clearUser ? null : (user ?? this.user),
    onboardingSeen: onboardingSeen ?? this.onboardingSeen,
    pendingEmail: pendingEmail ?? this.pendingEmail,
  );
}

/// Owns the signed-in user. Every network call goes through sta_core's ApiSession.
class AuthController extends Notifier<AuthState> {
  StreamSubscription<SessionEndReason>? _sub;
  static const _onboardingKey = 'onboarding_seen_v1';

  @override
  AuthState build() {
    _sub = ref.read(apiSessionProvider).sessionEnded.listen((_) {
      state = state.copyWith(status: AuthStatus.signedOut, clearUser: true);
    });
    ref.onDispose(() => _sub?.cancel());
    return const AuthState(status: AuthStatus.unknown);
  }

  ApiSession get _api => ref.read(apiSessionProvider);

  /// Restores a remembered session (the refresh token is rotated if the access token expired).
  Future<void> bootstrap() async {
    final prefs = await SharedPreferences.getInstance();
    final seen = prefs.getBool(_onboardingKey) ?? false;
    if (await _api.store.read() == null) {
      state = AuthState(status: AuthStatus.signedOut, onboardingSeen: seen);
      return;
    }
    try {
      final user = await _api.me();
      state = AuthState(status: AuthStatus.signedIn, user: user, onboardingSeen: true);
    } on ApiException catch (e) {
      // Offline: keep the stored session but show signed-out screens until the network returns.
      if (e.kind != ApiErrorKind.network && e.kind != ApiErrorKind.timeout) await _api.store.clear();
      state = AuthState(status: AuthStatus.signedOut, onboardingSeen: seen);
    }
  }

  Future<void> completeOnboarding() async {
    await (await SharedPreferences.getInstance()).setBool(_onboardingKey, true);
    state = state.copyWith(onboardingSeen: true);
  }

  Future<void> registerStudent(Map<String, Object?> body, {required String password}) async {
    await _api.registerStudent(body);
    await login(body['username'] as String, password, rememberMe: true);
  }

  Future<void> quickStart(Map<String, Object?> body) async {
    final tokens = await _api.quickStart(body);
    state = AuthState(status: AuthStatus.signedIn, user: tokens.user, onboardingSeen: true);
  }

  Future<void> registerFaculty(Map<String, Object?> body, {required String password}) async {
    await _api.registerFaculty(body);
    await login(body['username'] as String, password, rememberMe: true);
  }

  Future<void> login(String login, String password, {required bool rememberMe}) async {
    final tokens = await _api.login(login, password, rememberMe: rememberMe);
    state = AuthState(
      status: AuthStatus.signedIn,
      user: tokens.user,
      onboardingSeen: true,
      pendingEmail: tokens.user.email,
    );
  }

  Future<void> verifyEmail(String code) async {
    final email = state.user?.email ?? state.pendingEmail;
    if (email == null) return;
    await _api.verifyEmail(email, code);
    // The verify endpoint returns no profile; reload it through the authenticated endpoint.
    if (state.status == AuthStatus.signedIn) state = state.copyWith(user: await _api.me());
  }

  Future<void> resendVerification() async {
    final email = state.user?.email ?? state.pendingEmail;
    if (email != null) await _api.resendVerification(email);
  }

  Future<void> forgotPassword(String email) async {
    await _api.forgotPassword(email);
    state = state.copyWith(pendingEmail: email.trim().toLowerCase());
  }

  Future<void> resetPassword(String email, String code, String password, String confirm) =>
      _api.resetPassword(email: email, code: code, newPassword: password, confirm: confirm);

  Future<void> refreshProfile() async => state = state.copyWith(user: await _api.me());

  Future<void> updateProfile(Map<String, Object?> changes) async =>
      state = state.copyWith(user: await _api.updateProfile(changes));

  Future<void> changePassword(String current, String next, String confirm) async {
    final t = await _api.changePassword(current: current, newPassword: next, confirm: confirm);
    state = state.copyWith(user: t.user);
  }

  Future<void> changePin(String current, String next) async {
    final t = await _api.changePin(current: current, newPin: next);
    state = state.copyWith(user: t.user);
  }

  /// Files shared into this account but not uploaded yet are discarded, so they can never end up in the
  /// next account that signs in on this phone. (An expired session keeps them: the upload resumes after login.)
  /// Their lecture reminders leave this phone too (other accounts' reminders on the phone stay).
  Future<void> logout({bool allDevices = false}) async {
    await ref.read(shareProvider.notifier).discardAll();
    final uid = state.user?.id;
    if (uid != null) await ref.read(reminderControllerProvider.notifier).signOut(uid);
    await _api.logout(allDevices: allDevices);
  }

  Future<void> deleteAccount(String password) async {
    final uid = state.user?.id;
    await _api.deleteAccount(password);
    await ref.read(shareProvider.notifier).discardAll();
    if (uid != null) await ref.read(reminderControllerProvider.notifier).signOut(uid);
  }
}

final authProvider = NotifierProvider<AuthController, AuthState>(AuthController.new);
