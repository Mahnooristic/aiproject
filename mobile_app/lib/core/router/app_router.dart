import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../features/assistant/assistant_screen.dart';
import '../../features/auth/auth_controller.dart';
import '../../features/auth/forgot_password_screen.dart';
import '../../features/auth/quick_start_screen.dart';
import '../../features/auth/register_screens.dart' hide StudentRegistrationScreen;
import '../../features/auth/reset_password_screen.dart';
import '../../features/auth/verify_email_screen.dart';
import '../../features/dashboard/dashboard_screen.dart';
import '../../features/help/help_screen.dart';
import '../../features/notifications/notifications_screen.dart';
import '../../features/onboarding/onboarding_screens.dart';
import '../../features/preview/preview_screen.dart';
import '../../features/profile/profile_screen.dart';
import '../../features/settings/settings_screen.dart';
import '../../features/share/invalid_screen.dart';
import '../../features/share/share_controller.dart';
import '../../features/share/share_screens.dart';
import '../../features/splash/splash_screen.dart';
import '../../features/system/system_status_screen.dart';
import '../../features/timetable/replace_screen.dart';
import '../../features/timetable/schedule_screens.dart';
import '../../features/timetable/timetable_screens.dart';
import '../../shared/widgets/not_found_screen.dart';

/// Route names live in sta_core (unit-tested policy); re-exported here for the UI.
typedef Routes = AppRoutes;

/// The router's redirect, as a pure function of the auth state (unit-tested in sta_core).
String? redirectFor(AuthState auth, String location, {bool hasPendingShare = false}) => authRedirect(
  phase: switch (auth.status) {
    AuthStatus.unknown => SessionPhase.unknown,
    AuthStatus.signedOut => SessionPhase.signedOut,
    AuthStatus.signedIn => SessionPhase.signedIn,
  },
  onboardingSeen: auth.onboardingSeen,
  emailVerified: auth.user?.emailVerified ?? false,
  location: location,
  hasPendingShare: hasPendingShare,
);

/// Notifies GoRouter when authentication changes so redirects re-run.
class _AuthListenable extends ChangeNotifier {
  void notify() => notifyListeners();
}

final rootNavigatorKey = GlobalKey<NavigatorState>();

/// The five main destinations (bottom navigation). Everything else opens full-screen above them.
const shellTabs = <(String, IconData, IconData, String)>[
  (AppRoutes.home, Icons.dashboard_outlined, Icons.dashboard, 'Home'),
  (AppRoutes.week, Icons.calendar_view_week_outlined, Icons.calendar_view_week, 'Timetable'),
  (AppRoutes.assistant, Icons.smart_toy_outlined, Icons.smart_toy, 'Assistant'),
  (AppRoutes.notifications, Icons.notifications_outlined, Icons.notifications, 'Alerts'),
  (AppRoutes.profile, Icons.person_outline, Icons.person, 'Profile'),
];

final routerProvider = Provider<GoRouter>((ref) {
  final refresh = _AuthListenable();
  ref.listen(authProvider, (_, _) => refresh.notify());
  // a file shared while logged out sends the user to login, and to the upload after login
  ref.listen<bool>(shareProvider.select((s) => s.hasPending), (_, _) => refresh.notify());
  ref.onDispose(refresh.dispose);
  GoRoute full(String path, Widget Function(GoRouterState) page) =>
      GoRoute(path: path, parentNavigatorKey: rootNavigatorKey, builder: (_, s) => page(s));
  String? q(GoRouterState s, String key) => s.uri.queryParameters[key];

  return GoRouter(
    navigatorKey: rootNavigatorKey,
    initialLocation: Routes.splash,
    refreshListenable: refresh,
    redirect: (_, state) =>
        redirectFor(ref.read(authProvider), state.matchedLocation, hasPendingShare: ref.read(shareProvider).hasPending),
    errorBuilder: (_, state) => NotFoundScreen(location: state.uri.toString()),
    routes: [
      GoRoute(path: '/', redirect: (_, _) => Routes.home),
      // ---- signed out
      full(Routes.splash, (_) => const SplashScreen()),
      full(Routes.onboarding, (_) => const OnboardingScreen()),
      full(Routes.role, (_) => const RoleSelectionScreen()),
      full(Routes.registerStudent, (_) => const QuickStartScreen()),
      full(Routes.registerFaculty, (_) => const FacultyRegistrationScreen()),
      full(Routes.login, (_) => const QuickStartScreen()),
      full(Routes.forgotPassword, (_) => const ForgotPasswordScreen()),
      full(Routes.resetPassword, (_) => const ResetPasswordScreen()),
      full(Routes.verifyEmail, (_) => const VerifyEmailScreen()),
      full(Routes.systemStatus, (_) => const SystemStatusScreen()),
      // ---- main tabs (bottom navigation; each tab keeps its own stack)
      StatefulShellRoute.indexedStack(
        builder: (context, state, shell) => MainShell(shell: shell),
        branches: [
          StatefulShellBranch(
            routes: [GoRoute(path: Routes.home, builder: (_, _) => const DashboardScreen())],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: Routes.week,
                builder: (_, s) => WeeklyTimetableScreen(initialDay: q(s, 'day')),
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: Routes.assistant, builder: (_, _) => const AssistantScreen())],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: Routes.notifications, builder: (_, _) => const NotificationsScreen())],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: Routes.profile, builder: (_, _) => const ProfileScreen())],
          ),
        ],
      ),
      // ---- full-screen pages
      full(Routes.settings, (_) => const SettingsScreen()),
      full(Routes.help, (_) => const HelpScreen()),
      full(Routes.day, (s) => DailyTimetableScreen(day: q(s, 'day'))),
      full(Routes.lecture, (s) => LectureDetailsScreen(sessionId: q(s, 'session'))),
      full(Routes.timetable, (_) => const WeeklyTimetableScreen()),
      full(Routes.history, (_) => const HistoryScreen()),
      // upload workflow: receive -> upload -> processing (validation, AI extraction, version detection)
      full(Routes.shareReceive, (_) => const ShareReceiveScreen()),
      full(Routes.upload, (s) => UploadScreen(fileId: q(s, 'file'))),
      full(Routes.processing, (s) => ProcessingScreen(uploadId: q(s, 'upload'))),
      full(Routes.invalid, (s) => InvalidDocumentScreen(uploadId: q(s, 'upload'))),
      full(Routes.preview, (s) => PreviewScreen(uploadId: q(s, 'upload'), sectionId: q(s, 'section'))),
      full(Routes.match, (s) => MatchScreen(uploadId: q(s, 'upload'))),
      full(Routes.review, (s) => TimetableScreen(timetableId: q(s, 'timetable'))),
      full(Routes.replace, (s) => VersionConfirmationScreen(timetableId: q(s, 'timetable'))),
    ],
  );
});

/// Scaffold with the bottom navigation bar (Material 3 NavigationBar; a rail on wide screens).
class MainShell extends ConsumerWidget {
  const MainShell({super.key, required this.shell});
  final StatefulNavigationShell shell;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final unread = ref.watch(unreadCountProvider);
    void go(int i) => shell.goBranch(i, initialLocation: i == shell.currentIndex);
    Widget icon(int i, bool selected) {
      final t = shellTabs[i];
      final w = Icon(selected ? t.$3 : t.$2);
      return t.$1 == Routes.notifications && unread > 0 ? Badge(label: Text('$unread'), child: w) : w;
    }

    final wide = MediaQuery.sizeOf(context).width >= 840;
    if (wide) {
      return Scaffold(
        body: Row(
          children: [
            NavigationRail(
              selectedIndex: shell.currentIndex,
              onDestinationSelected: go,
              labelType: NavigationRailLabelType.all,
              destinations: [
                for (var i = 0; i < shellTabs.length; i++)
                  NavigationRailDestination(
                    icon: icon(i, false),
                    selectedIcon: icon(i, true),
                    label: Text(shellTabs[i].$4),
                  ),
              ],
            ),
            const VerticalDivider(width: 1),
            Expanded(child: shell),
          ],
        ),
      );
    }
    return Scaffold(
      body: shell,
      bottomNavigationBar: NavigationBar(
        key: const ValueKey('main-navigation'),
        selectedIndex: shell.currentIndex,
        onDestinationSelected: go,
        destinations: [
          for (var i = 0; i < shellTabs.length; i++)
            NavigationDestination(icon: icon(i, false), selectedIcon: icon(i, true), label: shellTabs[i].$4),
        ],
      ),
    );
  }
}
