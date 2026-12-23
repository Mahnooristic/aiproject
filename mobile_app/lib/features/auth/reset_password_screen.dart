import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/router/app_router.dart';
import '../../shared/widgets/form_widgets.dart';
import 'auth_controller.dart';

class ResetPasswordScreen extends ConsumerStatefulWidget {
  const ResetPasswordScreen({super.key});
  @override
  ConsumerState<ResetPasswordScreen> createState() => _ResetPasswordScreenState();
}

class _ResetPasswordScreenState extends ConsumerState<ResetPasswordScreen> {
  final _form = GlobalKey<FormState>();
  late final _email = TextEditingController(text: ref.read(authProvider).pendingEmail ?? '');
  final _code = TextEditingController();
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  bool _busy = false;
  Map<String, String> _server = const {};

  Future<void> _submit() async {
    setState(() => _server = const {});
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).resetPassword(_email.text, _code.text, _password.text, _confirm.text);
      if (!mounted) return;
      showMessage(context, 'Password updated. Please log in with your new password.');
      context.go(Routes.login);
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
    for (final c in [_email, _code, _password, _confirm]) {
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Reset password')),
      body: Form(
        key: _form,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            AppTextField(
              controller: _email,
              label: 'University email',
              keyboardType: TextInputType.emailAddress,
              validator: Validators.email,
              serverError: _server['email'],
            ),
            AppTextField(
              controller: _code,
              label: '6-digit code from the email',
              keyboardType: TextInputType.number,
              validator: Validators.code,
              serverError: _server['code'],
              autofillHints: const [AutofillHints.oneTimeCode],
            ),
            PasswordField(
              controller: _password,
              label: 'New password',
              newPassword: true,
              serverError: _server['new_password'],
              validator: (v) => Validators.password(v, email: _email.text),
            ),
            PasswordField(
              controller: _confirm,
              label: 'Confirm new password',
              newPassword: true,
              validator: (v) => Validators.confirmPassword(v, _password.text),
              onSubmitted: (_) => _submit(),
            ),
            const Padding(
              padding: EdgeInsets.only(bottom: 12),
              child: Text('Resetting your password signs you out on every device.', style: TextStyle(fontSize: 12)),
            ),
            SubmitButton(label: 'Set new password', busy: _busy, onPressed: _submit),
            TextButton(onPressed: () => context.pop(), child: const Text('Request a new code')),
          ],
        ),
      ),
    );
  }
}
