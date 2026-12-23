import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/config/app_config.dart';
import '../../core/router/app_router.dart';
import '../../core/theme/theme_mode.dart';
import '../../shared/widgets/form_widgets.dart';
import '../auth/auth_controller.dart';
import '../reminders/reminder_settings.dart';

class SettingsScreen extends ConsumerWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final config = ref.watch(appConfigProvider);
    final auth = ref.read(authProvider.notifier);
    final cs = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(title: const Text('Settings')),
      body: ListView(
        children: [
          const _Header('Lecture reminders'),
          const ReminderSettingsSection(),
          const _Header('Appearance'),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
            child: SegmentedButton<ThemeMode>(
              key: const ValueKey('theme-mode'),
              segments: const [
                ButtonSegment(value: ThemeMode.system, label: Text('System'), icon: Icon(Icons.brightness_auto)),
                ButtonSegment(value: ThemeMode.light, label: Text('Light'), icon: Icon(Icons.light_mode_outlined)),
                ButtonSegment(value: ThemeMode.dark, label: Text('Dark'), icon: Icon(Icons.dark_mode_outlined)),
              ],
              selected: {ref.watch(themeModeProvider)},
              onSelectionChanged: (s) => ref.read(themeModeProvider.notifier).set(s.first),
            ),
          ),
          const _Header('Timetable'),
          ListTile(
            leading: const Icon(Icons.history),
            title: const Text('Version history'),
            onTap: () => context.push(Routes.history),
          ),
          ListTile(
            leading: const Icon(Icons.help_outline),
            title: const Text('Help'),
            onTap: () => context.push(Routes.help),
          ),
          const _Header('Account'),
          ListTile(
            leading: const Icon(Icons.person_outline),
            title: const Text('Profile'),
            onTap: () => context.go(Routes.profile),
          ),
          if (ref.watch(authProvider).user?.email.endsWith('@quick.invalid') ?? false)
            ListTile(
              leading: const Icon(Icons.pin_outlined),
              title: const Text('Change PIN'),
              onTap: () => _changePin(context),
            )
          else
            ListTile(
              leading: const Icon(Icons.password),
              title: const Text('Change password'),
              onTap: () => _changePassword(context, ref),
            ),
          ListTile(leading: const Icon(Icons.logout), title: const Text('Log out'), onTap: () => auth.logout()),
          ListTile(
            leading: const Icon(Icons.devices),
            title: const Text('Log out on all devices'),
            onTap: () async {
              if (await _confirm(
                context,
                'Log out everywhere?',
                'You will be signed out on every phone where you are logged in.',
              )) {
                await auth.logout(allDevices: true);
              }
            },
          ),
          ListTile(
            leading: Icon(Icons.delete_forever_outlined, color: cs.error),
            title: Text('Delete account', style: TextStyle(color: cs.error)),
            onTap: () => _deleteAccount(context, ref),
          ),
          const _Header('About'),
          ListTile(
            leading: const Icon(Icons.info_outline),
            title: const Text('Smart Timetable AI 0.2.0'),
            subtitle: Text('${config.environment.name} · ${config.apiBaseUrl}'),
            onTap: () => context.push(Routes.systemStatus),
          ),
        ],
      ),
    );
  }

  Future<bool> _confirm(BuildContext context, String title, String body) async =>
      await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: Text(title),
          content: Text(body),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Continue')),
          ],
        ),
      ) ??
      false;

  Future<void> _changePassword(BuildContext context, WidgetRef ref) async {
    final changed = await showDialog<bool>(context: context, builder: (_) => const _ChangePasswordDialog());
    if (changed == true && context.mounted) {
      showMessage(context, 'Password changed. Other devices have been signed out.');
    }
  }

  Future<void> _changePin(BuildContext context) async {
    final changed = await showDialog<bool>(context: context, builder: (_) => const _ChangePinDialog());
    if (changed == true && context.mounted) {
      showMessage(context, 'PIN changed. Other devices have been signed out.');
    }
  }

  Future<void> _deleteAccount(BuildContext context, WidgetRef ref) async {
    await showDialog<void>(context: context, builder: (_) => const _DeleteAccountDialog());
  }
}

class _Header extends StatelessWidget {
  const _Header(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(16, 20, 16, 4),
    child: Text(
      text,
      style: Theme.of(context).textTheme.labelLarge?.copyWith(color: Theme.of(context).colorScheme.primary),
    ),
  );
}

class _ChangePasswordDialog extends ConsumerStatefulWidget {
  const _ChangePasswordDialog();
  @override
  ConsumerState<_ChangePasswordDialog> createState() => _ChangePasswordDialogState();
}

class _ChangePasswordDialogState extends ConsumerState<_ChangePasswordDialog> {
  final _form = GlobalKey<FormState>();
  final _current = TextEditingController(), _new = TextEditingController(), _confirm = TextEditingController();
  bool _busy = false;
  Map<String, String> _server = const {};

  Future<void> _submit() async {
    setState(() => _server = const {});
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).changePassword(_current.text, _new.text, _confirm.text);
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (!mounted) return;
      setState(() => _server = fieldErrors(e));
      showApiError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    for (final c in [_current, _new, _confirm]) {
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final user = ref.read(authProvider).user;
    return AlertDialog(
      title: const Text('Change password'),
      content: Form(
        key: _form,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              PasswordField(
                controller: _current,
                label: 'Current password',
                serverError: _server['current_password'],
                validator: (v) => (v ?? '').isEmpty ? 'Enter your current password' : null,
              ),
              PasswordField(
                controller: _new,
                label: 'New password',
                newPassword: true,
                serverError: _server['new_password'],
                validator: (v) =>
                    Validators.password(v, username: user?.username ?? '', email: user?.email ?? '') ??
                    (v == _current.text ? 'Must differ from the current password' : null),
              ),
              PasswordField(
                controller: _confirm,
                label: 'Confirm new password',
                newPassword: true,
                validator: (v) => Validators.confirmPassword(v, _new.text),
              ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.pop(context, false), child: const Text('Cancel')),
        FilledButton(onPressed: _busy ? null : _submit, child: const Text('Change')),
      ],
    );
  }
}

class _ChangePinDialog extends ConsumerStatefulWidget {
  const _ChangePinDialog();
  @override
  ConsumerState<_ChangePinDialog> createState() => _ChangePinDialogState();
}

class _ChangePinDialogState extends ConsumerState<_ChangePinDialog> {
  final _form = GlobalKey<FormState>();
  final _current = TextEditingController(), _new = TextEditingController(), _confirm = TextEditingController();
  bool _busy = false;
  Map<String, String> _server = const {};

  Future<void> _submit() async {
    setState(() => _server = const {});
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).changePin(_current.text, _new.text);
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (!mounted) return;
      setState(() => _server = fieldErrors(e));
      showApiError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    for (final c in [_current, _new, _confirm]) {
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Change PIN'),
    content: Form(
      key: _form,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            PinField(
              controller: _current,
              label: 'Current PIN',
              serverError: _server['current_pin'],
              validator: (v) => (v ?? '').isEmpty ? 'Enter your current PIN' : null,
            ),
            PinField(
              controller: _new,
              label: 'New PIN (6 digits)',
              serverError: _server['new_pin'],
              validator: Validators.pin,
            ),
            PinField(
              controller: _confirm,
              label: 'Confirm new PIN',
              validator: (v) => v == _new.text ? null : 'PINs do not match',
            ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(onPressed: _busy ? null : () => Navigator.pop(context, false), child: const Text('Cancel')),
      FilledButton(onPressed: _busy ? null : _submit, child: const Text('Change')),
    ],
  );
}

class _DeleteAccountDialog extends ConsumerStatefulWidget {
  const _DeleteAccountDialog();
  @override
  ConsumerState<_DeleteAccountDialog> createState() => _DeleteAccountDialogState();
}

class _DeleteAccountDialogState extends ConsumerState<_DeleteAccountDialog> {
  final _password = TextEditingController();
  bool _busy = false;

  Future<void> _delete() async {
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).deleteAccount(_password.text);
      if (mounted) Navigator.pop(context); // router moves to login (session ended)
    } catch (e) {
      if (mounted) showApiError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    _password.dispose();
    super.dispose();
  }

  bool get quick => ref.read(authProvider).user?.email.endsWith('@quick.invalid') ?? false;

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Delete account?'),
    content: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        const Text(
          'This permanently deletes your profile, sessions, timetables and reminders (also those on this '
          'phone). It cannot be undone.',
        ),
        const SizedBox(height: 12),
        PasswordField(controller: _password, label: quick ? 'PIN' : 'Password'),
      ],
    ),
    actions: [
      TextButton(onPressed: _busy ? null : () => Navigator.pop(context), child: const Text('Cancel')),
      FilledButton(
        style: FilledButton.styleFrom(
          backgroundColor: Theme.of(context).colorScheme.error,
          minimumSize: const Size(0, 40),
        ),
        onPressed: _busy ? null : _delete,
        child: const Text('Delete'),
      ),
    ],
  );
}
