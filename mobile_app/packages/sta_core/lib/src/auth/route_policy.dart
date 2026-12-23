/// Route paths and the authentication routing policy (pure Dart, unit-tested in sta_core).
abstract final class AppRoutes {
  static const splash = '/splash';
  static const onboarding = '/onboarding';
  static const role = '/role';
  static const registerStudent = '/register/student';
  static const registerFaculty = '/register/faculty';
  static const login = '/login';
  static const forgotPassword = '/forgot-password';
  static const resetPassword = '/reset-password';
  static const verifyEmail = '/verify-email';
  static const home = '/home';
  static const profile = '/profile';
  static const settings = '/settings';
  static const systemStatus = '/system-status';

  // Phase 03: Android "Share with" flow (signed in and verified only).
  static const shareReceive = '/share';
  static const upload = '/upload'; // ?file=<shared file id>
  static const processing = '/processing'; // ?upload=<upload id>
  static const preview = '/preview'; // ?upload=<upload id>[&section=<section id>]  (Phase 05)
  // Phase 06: personal timetable
  static const match = '/match'; // ?upload=<upload id>
  static const review = '/review'; // ?timetable=<timetable id>
  static const timetable = '/timetable'; // the active timetable
  static const history = '/history'; // Phase 07: version history
  // Phase 08: the complete app
  static const day = '/timetable/day'; // ?day=Monday
  static const week = '/timetable/week'; // ?day=Monday (initial tab)
  static const lecture = '/lecture'; // ?session=<session id>
  static const invalid = '/invalid'; // ?upload=<upload id>
  static const replace = '/replace'; // ?timetable=<draft id>: version replacement confirmation
  static const notifications = '/notifications';
  static const help = '/help';
  static const assistant = '/assistant';

  /// Reachable without an account.
  static const public = {
    onboarding,
    role,
    registerStudent,
    registerFaculty,
    login,
    forgotPassword,
    resetPassword,
    systemStatus
  };
}

enum SessionPhase { unknown, signedOut, signedIn }

/// Where should [location] go? `null` = stay.
///
/// * unknown (restoring session)      -> splash
/// * signed out, onboarding not seen  -> onboarding
/// * signed out                       -> public screens only, otherwise login
/// * signed in, email not verified    -> verify-email only
/// * signed in and verified           -> never back to auth screens (home instead)
///
/// With a shared file waiting ([hasPendingShare], Phase 03):
/// * signed out                       -> login (onboarding is skipped; register screens stay reachable)
/// * signed in, email not verified    -> verify-email first (uploads require a verified account)
/// * signed in and verified           -> the receive screen instead of splash / auth screens, so the
///                                       upload resumes right after login (Home stays reachable: the
///                                       user may leave a file for later)
String? authRedirect({
  required SessionPhase phase,
  required bool onboardingSeen,
  required bool emailVerified,
  required String location,
  bool hasPendingShare = false,
}) {
  switch (phase) {
    case SessionPhase.unknown:
      return location == AppRoutes.splash ? null : AppRoutes.splash;
    case SessionPhase.signedOut:
      if (hasPendingShare) {
        final allowed = AppRoutes.public.contains(location) && location != AppRoutes.onboarding;
        return allowed ? null : AppRoutes.login;
      }
      if (!onboardingSeen && location != AppRoutes.onboarding) return AppRoutes.onboarding;
      return AppRoutes.public.contains(location) ? null : AppRoutes.login;
    case SessionPhase.signedIn:
      if (!emailVerified) return location == AppRoutes.verifyEmail ? null : AppRoutes.verifyEmail;
      final authScreen = location == AppRoutes.splash ||
          location == AppRoutes.verifyEmail ||
          (AppRoutes.public.contains(location) && location != AppRoutes.systemStatus);
      if (hasPendingShare && authScreen) return AppRoutes.shareReceive;
      return authScreen ? AppRoutes.home : null;
  }
}
