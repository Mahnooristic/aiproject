import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../core/router/app_router.dart';
import '../../shared/widgets/lecture_card.dart';
import '../../shared/widgets/states.dart';
import '../auth/auth_controller.dart';
import '../reminders/reminder_controller.dart';
import '../share/share_controller.dart';
import '../share/share_screens.dart';
import '../timetable/timetable_providers.dart';

final _recentUploadsProvider = FutureProvider.autoDispose<List<UploadInfo>>(
  (ref) => ref.read(apiSessionProvider).listUploads(limit: 5),
);

final _offerPermissionProvider = FutureProvider.autoDispose<bool>(
  (ref) => ref.read(notificationPermissionProvider).shouldOfferPrompt(),
);

/// Student dashboard or faculty dashboard, chosen by the signed-in user's role (route /home, first tab).
class DashboardScreen extends ConsumerWidget {
  const DashboardScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final user = ref.watch(authProvider).user;
    if (user == null) return const Scaffold(body: LoadingView());
    final dash = ref.watch(dashboardProvider);
    Future<void> reload() async {
      ref.invalidate(dashboardProvider);
      ref.invalidate(_recentUploadsProvider);
      await ref.read(authProvider.notifier).refreshProfile().catchError((_) {});
    }

    return Scaffold(
      appBar: AppBar(
        title: Text(user.isStudent ? 'Student dashboard' : 'Faculty dashboard'),
        actions: [
          IconButton(
            tooltip: 'Settings',
            icon: const Icon(Icons.settings_outlined),
            onPressed: () => context.push(Routes.settings),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: reload,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
          children: [
            _IdentityCard(user),
            const _Inbox(),
            dash.when(
              skipLoadingOnRefresh: true,
              loading: () => const Padding(padding: EdgeInsets.all(32), child: LoadingView()),
              error: (e, _) => ErrorView.of(e, onRetry: () => ref.invalidate(dashboardProvider)),
              data: (v) => _TimetablePart(v.$1, v.$2, student: user.isStudent),
            ),
            const _RecentUploads(),
          ],
        ),
      ),
    );
  }
}

/// Name and the profile fields the role requires (from GET /users/me).
class _IdentityCard extends StatelessWidget {
  const _IdentityCard(this.u);
  final UserProfile u;

  @override
  Widget build(BuildContext context) {
    final s = u.student, f = u.faculty;
    return Card(
      key: const ValueKey('identity-card'),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                CircleAvatar(child: Text(u.fullName.isEmpty ? '?' : u.fullName.trim()[0].toUpperCase())),
                const SizedBox(width: 12),
                Expanded(child: Text(u.fullName, style: Theme.of(context).textTheme.titleLarge)),
              ],
            ),
            const SizedBox(height: 12),
            if (s != null) ...[
              InfoRow('Registration no.', s.registrationNumber, icon: Icons.badge_outlined),
              InfoRow('Department', u.department, icon: Icons.apartment_outlined),
              InfoRow('Program', s.program, icon: Icons.school_outlined),
              InfoRow('Batch', s.batch, icon: Icons.event_outlined),
              InfoRow('Section', s.section, icon: Icons.groups_outlined),
            ],
            if (f != null) ...[
              InfoRow('Employee ID', f.employeeId, icon: Icons.badge_outlined),
              InfoRow('Department', u.department, icon: Icons.apartment_outlined),
            ],
          ],
        ),
      ),
    );
  }
}

class _TimetablePart extends StatelessWidget {
  const _TimetablePart(this.d, this.receivedAt, {required this.student});
  final Dashboard d;
  final DateTime receivedAt;
  final bool student;

  @override
  Widget build(BuildContext context) {
    if (!d.hasTimetable) {
      return Column(
        children: [
          if (d.pendingReviewId != null) _PendingReview(d.pendingReviewId!),
          const SizedBox(height: 8),
          EmptyView(
            icon: Icons.event_busy_outlined,
            title: 'No timetable yet',
            message:
                'Share your official university timetable (PDF, Excel, CSV or a clear photo) with '
                'Smart Timetable AI from WhatsApp, Files, Drive or your Gallery.',
            action: OutlinedButton.icon(
              onPressed: () => context.push(Routes.help),
              icon: const Icon(Icons.help_outline),
              label: const Text('How to share a file'),
            ),
          ),
        ],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (d.pendingReviewId != null) _PendingReview(d.pendingReviewId!),
        Card(
          key: const ValueKey('version-card'),
          child: ListTile(
            leading: const Icon(Icons.calendar_month_outlined),
            title: Text('Active semester: ${d.semester ?? 'not printed'}'),
            subtitle: Text(
              'Timetable version: ${d.versionLabel ?? 'not printed'}'
              '${d.labels.isNotEmpty ? ' · ${d.labels.join(', ')}' : ''}',
            ),
            trailing: const Icon(Icons.history),
            onTap: () => context.push(Routes.history),
          ),
        ),
        SectionTitle(student ? 'Next lecture' : 'Next class'),
        d.nextClass == null
            ? const Card(
                child: ListTile(leading: Icon(Icons.free_breakfast_outlined), title: Text('No upcoming class')),
              )
            : _NextClassCard(d.nextClass!, d.clockOffset(receivedAt), student: student),
        SectionTitle(
          student ? "Today's lectures · ${d.today}" : "Today's classes · ${d.today}",
          trailing: TextButton(onPressed: () => context.go(Routes.week), child: const Text('Week')),
        ),
        if (d.todayClasses.isEmpty)
          const Card(
            child: ListTile(leading: Icon(Icons.weekend_outlined), title: Text('No classes today')),
          )
        else
          for (final c in d.todayClasses)
            LectureCard(
              LectureView.fromBrief(c),
              showSections: !student,
              highlight: d.nextClass?.info.sessionId == c.sessionId ? (d.nextClass!.inProgress ? 'Now' : 'Next') : null,
              onTap: c.sessionId == null ? null : () => context.push('${Routes.lecture}?session=${c.sessionId}'),
            ),
      ],
    );
  }
}

/// The class in progress or the next one, with a countdown that ticks every 30 s using the SERVER clock.
class _NextClassCard extends StatefulWidget {
  const _NextClassCard(this.n, this.offset, {required this.student});
  final NextClass n;
  final Duration offset; // server clock - device clock
  final bool student;

  @override
  State<_NextClassCard> createState() => _NextClassCardState();
}

class _NextClassCardState extends State<_NextClassCard> {
  Timer? _tick;

  @override
  void initState() {
    super.initState();
    _tick = Timer.periodic(const Duration(seconds: 30), (_) => setState(() {}));
  }

  @override
  void dispose() {
    _tick?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final n = widget.n;
    final now = DateTime.now().toUtc().add(widget.offset);
    final inProgress = n.inProgress || (now.isAfter(n.startsAt) && now.isBefore(n.endsAt));
    final countdown = inProgress
        ? formatCountdown(n.endsAt.difference(now), inProgress: true)
        : formatCountdown(n.startsAt.difference(now));
    final cs = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Semantics(
          liveRegion: true,
          child: Container(
            key: const ValueKey('countdown'),
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            decoration: BoxDecoration(color: cs.secondaryContainer, borderRadius: BorderRadius.circular(12)),
            child: Row(
              children: [
                Icon(inProgress ? Icons.play_circle_outline : Icons.timer_outlined, color: cs.onSecondaryContainer),
                const SizedBox(width: 8),
                Text(
                  inProgress ? 'In progress · $countdown' : '${n.info.day} · starts $countdown',
                  style: Theme.of(context).textTheme.titleSmall?.copyWith(color: cs.onSecondaryContainer),
                ),
              ],
            ),
          ),
        ),
        LectureCard(
          LectureView.fromBrief(n.info),
          showSections: !widget.student,
          onTap: n.info.sessionId == null ? null : () => context.push('${Routes.lecture}?session=${n.info.sessionId}'),
        ),
      ],
    );
  }
}

class _PendingReview extends StatelessWidget {
  const _PendingReview(this.id);
  final String id;
  @override
  Widget build(BuildContext context) => Card(
    color: Theme.of(context).colorScheme.tertiaryContainer,
    child: ListTile(
      key: const ValueKey('pending-review'),
      leading: const Icon(Icons.rate_review_outlined),
      title: const Text('A timetable is waiting for your review'),
      subtitle: const Text('Nothing changes until you confirm it.'),
      trailing: const Icon(Icons.chevron_right),
      onTap: () => context.push('${Routes.review}?timetable=$id'),
    ),
  );
}

/// Shared files waiting to be uploaded, and the notification-permission explanation.
class _Inbox extends ConsumerWidget {
  const _Inbox();
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final inbox = ref.watch(shareProvider);
    final offer = ref.watch(_offerPermissionProvider).valueOrNull ?? false;
    return Column(
      children: [
        if (offer) const _NotificationPermissionCard(),
        Align(
          alignment: Alignment.centerRight,
          child: OutlinedButton.icon(
            onPressed: () => chooseTimetableFile(context, ref),
            icon: const Icon(Icons.upload_file_outlined),
            label: const Text('Choose file'),
          ),
        ),
        if (inbox.hasPending)
          Card(
            color: Theme.of(context).colorScheme.primaryContainer,
            child: ListTile(
              leading: const Icon(Icons.file_present_outlined),
              title: Text(
                inbox.files.length == 1 ? '1 shared file is waiting' : '${inbox.files.length} shared files are waiting',
              ),
              subtitle: const Text('Tap to upload it.'),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => context.go(Routes.shareReceive),
            ),
          ),
      ],
    );
  }
}

class _RecentUploads extends ConsumerWidget {
  const _RecentUploads();
  @override
  Widget build(BuildContext context, WidgetRef ref) => ref
      .watch(_recentUploadsProvider)
      .maybeWhen(
        data: (items) => items.isEmpty
            ? const SizedBox.shrink()
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const SectionTitle('Recent uploads'),
                  Card(
                    child: Column(
                      children: [
                        for (final u in items)
                          ListTile(
                            leading: Icon(fileIcon(u.fileType)),
                            title: Text(u.originalFilename, maxLines: 1, overflow: TextOverflow.ellipsis),
                            subtitle: Text(
                              '${statusLabel(u.status)} · '
                              '${MaterialLocalizations.of(context).formatMediumDate(u.createdAt.toLocal())}',
                            ),
                            onTap: () => context.push(
                              u.status == UploadStatus.invalid
                                  ? '${Routes.invalid}?upload=${u.id}'
                                  : '${Routes.processing}?upload=${u.id}',
                            ),
                          ),
                      ],
                    ),
                  ),
                ],
              ),
        orElse: () => const SizedBox.shrink(),
      );
}

class _NotificationPermissionCard extends ConsumerWidget {
  const _NotificationPermissionCard();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final svc = ref.read(notificationPermissionProvider);
    return Card(
      color: Theme.of(context).colorScheme.secondaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.notifications_active_outlined),
                const SizedBox(width: 8),
                Text('Lecture reminders', style: Theme.of(context).textTheme.titleMedium),
              ],
            ),
            const SizedBox(height: 8),
            const Text(
              'Allow notifications so the app can remind you 30 minutes before each lecture. '
              'A continuous lab gets a single reminder. You can change this any time in Settings.',
            ),
            const SizedBox(height: 8),
            Row(
              mainAxisAlignment: MainAxisAlignment.end,
              children: [
                TextButton(
                  onPressed: () async {
                    await svc.markExplained();
                    ref.invalidate(_offerPermissionProvider);
                  },
                  child: const Text('Not now'),
                ),
                FilledButton(
                  style: FilledButton.styleFrom(minimumSize: const Size(0, 40)),
                  onPressed: () async {
                    await svc.request(); // Android system dialog
                    ref.invalidate(_offerPermissionProvider);
                    await ref.read(reminderControllerProvider.notifier).sync(); // schedule now if allowed
                  },
                  child: const Text('Allow'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
