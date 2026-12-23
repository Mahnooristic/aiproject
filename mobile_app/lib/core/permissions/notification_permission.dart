import 'package:permission_handler/permission_handler.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Android notification permission (POST_NOTIFICATIONS, runtime on Android 13+).
///
/// Asked at the appropriate stage: after the user has signed in and verified their email, with an
/// explanation first - never at app start or during onboarding. Without it no lecture reminder is scheduled
/// (Phase 09); they are scheduled as soon as it is allowed.
class NotificationPermissionService {
  static const _askedKey = 'notification_permission_explained';

  Future<PermissionStatus> status() => Permission.notification.status;

  Future<bool> shouldOfferPrompt() async {
    final prefs = await SharedPreferences.getInstance();
    if (prefs.getBool(_askedKey) ?? false) return false;
    final s = await status();
    return !s.isGranted && !s.isPermanentlyDenied && !s.isRestricted;
  }

  Future<void> markExplained() async => (await SharedPreferences.getInstance()).setBool(_askedKey, true);

  /// Shows the Android system dialog (or returns the current state if Android will not show it again).
  Future<PermissionStatus> request() async {
    await markExplained();
    return Permission.notification.request();
  }

  Future<bool> openSettings() => openAppSettings();
}
