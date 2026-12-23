import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/router/app_router.dart';
import '../../shared/widgets/form_widgets.dart';
import 'auth_controller.dart';

class ForgotPasswordScreen extends ConsumerStatefulWidget {
  const ForgotPasswordScreen({super.key});
  @override
  ConsumerState<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends ConsumerState<ForgotPasswordScreen> {
  final _form = GlobalKey<FormState>();
  final _email = TextEditingController();
  bool _busy = false;

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).forgotPassword(_email.text);
      if (!mounted) return;
      // Same message whether or not the account exists (the server does not reveal it either).
      showMessage(context, 'If an account exists for this email, a 6-digit code has been sent.');
      context.push(Routes.resetPassword);
    } catch (e) {
      if (mounted) showApiError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    _email.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Forgot password')),
      body: Form(
        key: _form,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            const Text(
              'Enter the university email of your account. We will send a 6-digit code to reset your password.',
            ),
            const SizedBox(height: 16),
            AppTextField(
              controller: _email,
              label: 'University email',
              keyboardType: TextInputType.emailAddress,
              validator: Validators.email,
              textInputAction: TextInputAction.done,
              onSubmitted: (_) => _submit(),
            ),
            SubmitButton(label: 'Send code', busy: _busy, onPressed: _submit),
            TextButton(onPressed: () => context.push(Routes.resetPassword), child: const Text('I already have a code')),
          ],
        ),
      ),
    );
  }
}
