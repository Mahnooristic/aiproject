import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'dart:async';

import 'package:sta_core/sta_core.dart';

import 'core/config/app_config.dart';
import 'core/router/app_router.dart';
import 'core/theme/app_theme.dart';
import 'core/theme/theme_mode.dart';
import 'features/auth/auth_controller.dart';
import 'features/reminders/reminder_controller.dart';
import 'features/share/share_controller.dart';

final _messenger = GlobalKey<ScaffoldMessengerState>();

class SmartTimetableApp extends ConsumerStatefulWidget {
  const SmartTimetableApp({super.key});

  @override
  ConsumerState<SmartTimetableApp> createState() => _SmartTimetableAppState();
}

class _SmartTimetableAppState extends ConsumerState<SmartTimetableApp> {
  StreamSubscription<ShareBatch>? _shares;
  StreamSubscription<String>? _openedReminders;
  AppLifecycleListener? _lifecycle;

  bool get _ready {
    final auth = ref.read(authProvider);
    return auth.status == AuthStatus.signedIn && (auth.user?.emailVerified ?? false);
  }

  /// Phase 09: keep the phone's reminders in step with the signed-in user's timetable.
  void _syncReminders() {
    if (_ready) unawaited(ref.read(reminderControllerProvider.notifier).sync());
  }

  /// A tapped lecture reminder opens that lecture's details.
  void _openLecture(String sessionId) {
    if (_ready) ref.read(routerProvider).push('${Routes.lecture}?session=${Uri.encodeQueryComponent(sessionId)}');
  }

  Future<void> _openLaunchReminder() async {
    final id = await ref.read(reminderBridgeProvider).takeOpened().catchError((Object _) => null);
    if (id != null) _openLecture(id);
  }

  @override
  void initState() {
    super.initState();
    // A file shared while the app is open: show it. (Signed out: the router sends the user to login and
    // resumes after login; the copy is already safe in private storage.)
    _shares = ref.read(shareProvider.notifier).received.listen((batch) {
      final auth = ref.read(authProvider);
      final ready = auth.status == AuthStatus.signedIn && (auth.user?.emailVerified ?? false);
      if (ready) {
        ref.read(routerProvider).go(Routes.shareReceive);
      } else if (batch.accepted.isEmpty && batch.rejected.isNotEmpty) {
        _messenger.currentState?.showSnackBar(SnackBar(content: Text(batch.rejected.first.message)));
      }
    });
    _openedReminders = ref.read(reminderBridgeProvider).opened.listen(_openLecture);
    // back in the foreground: the timetable may have changed on another device, notifications may have been
    // allowed in Settings
    _lifecycle = AppLifecycleListener(onResume: _syncReminders);
    // signed in (or a remembered session restored, or the email just verified): schedule this user's reminders
    ref.listenManual<AuthState>(authProvider, (prev, next) {
      final was = prev?.status == AuthStatus.signedIn && (prev?.user?.emailVerified ?? false);
      final now = next.status == AuthStatus.signedIn && (next.user?.emailVerified ?? false);
      if (now && (!was || prev?.user?.id != next.user?.id)) {
        _syncReminders();
        unawaited(_openLaunchReminder());
      }
    });
  }

  @override
  void dispose() {
    _shares?.cancel();
    _openedReminders?.cancel();
    _lifecycle?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final config = ref.watch(appConfigProvider);
    return MaterialApp.router(
      scaffoldMessengerKey: _messenger,
      title: 'Smart Timetable AI',
      debugShowCheckedModeBanner: !config.isProduction,
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      themeMode: ref.watch(themeModeProvider),
      routerConfig: ref.watch(routerProvider),
    );
  }
}
