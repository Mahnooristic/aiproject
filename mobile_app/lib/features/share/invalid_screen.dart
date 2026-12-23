import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../core/router/app_router.dart';
import '../../shared/widgets/states.dart';
import 'share_screens.dart';

final _uploadProvider = FutureProvider.autoDispose.family<UploadInfo, String>(
  (ref, id) => ref.read(apiSessionProvider).getUpload(id),
);

/// The invalid-document screen (route `/invalid?upload=<id>`): the required title and message, why the file
/// was rejected, and what to do next. Nothing in the user's timetable or reminders was changed.
class InvalidDocumentScreen extends ConsumerStatefulWidget {
  const InvalidDocumentScreen({super.key, required this.uploadId});
  final String? uploadId;

  @override
  ConsumerState<InvalidDocumentScreen> createState() => _InvalidDocumentScreenState();
}

class _InvalidDocumentScreenState extends ConsumerState<InvalidDocumentScreen> {
  bool _busy = false;

  Future<void> _run(Future<UploadInfo> Function() action, {required bool leave}) async {
    setState(() => _busy = true);
    try {
      final u = await action();
      if (!mounted) return;
      if (leave) {
        context.go(Routes.home);
      } else {
        context.go('${Routes.processing}?upload=${u.id}');
      }
    } on ApiException catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.userMessage)));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final id = widget.uploadId ?? '';
    final cs = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Invalid document'),
        leading: IconButton(icon: const Icon(Icons.close), onPressed: () => context.go(Routes.home)),
      ),
      body: AsyncBody<UploadInfo>(
        value: ref.watch(_uploadProvider(id)),
        onRetry: () => ref.invalidate(_uploadProvider(id)),
        data: (u) {
          final v = u.validation;
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Icon(Icons.gpp_bad_outlined, size: 64, color: cs.error),
              const SizedBox(height: 12),
              Text(
                ValidationCopy.invalidTitle, // "Invalid Timetable File"
                key: const ValueKey('invalid-title'),
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.headlineSmall,
              ),
              const SizedBox(height: 8),
              const Text(ValidationCopy.invalidMessage, textAlign: TextAlign.center),
              const SizedBox(height: 16),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    children: [
                      InfoRow('File', u.originalFilename, icon: fileIcon(u.fileType)),
                      InfoRow('Type', u.fileType.toUpperCase(), icon: Icons.description_outlined),
                      InfoRow('Status', statusLabel(u.status), icon: Icons.flag_outlined),
                      if (v?.reason != null) InfoRow('Reason', v!.reason, icon: Icons.info_outline),
                    ],
                  ),
                ),
              ),
              Card(
                color: cs.surfaceContainerHigh,
                child: const ListTile(
                  leading: Icon(Icons.verified_user_outlined),
                  title: Text('Nothing was changed'),
                  subtitle: Text('Your current timetable, its versions and your reminders are exactly as before.'),
                ),
              ),
              const SizedBox(height: 16),
              FilledButton.icon(
                icon: const Icon(Icons.ios_share_outlined),
                label: const Text('Share another file'),
                onPressed: () => context.push(Routes.help),
              ),
              if (u.canRetryValidation) ...[
                const SizedBox(height: 8),
                FilledButton.tonalIcon(
                  key: const ValueKey('retry-check'),
                  icon: const Icon(Icons.refresh),
                  label: const Text('Check this file again'),
                  onPressed: _busy
                      ? null
                      : () => _run(() => ref.read(apiSessionProvider).validateUpload(u.id), leave: false),
                ),
              ],
              const SizedBox(height: 8),
              OutlinedButton(
                key: const ValueKey('discard'),
                onPressed: _busy || u.status == UploadStatus.cancelled
                    ? null
                    : () => _run(() => ref.read(apiSessionProvider).cancelUpload(u.id), leave: true),
                child: const Text('Discard this file'),
              ),
            ],
          );
        },
      ),
    );
  }
}
