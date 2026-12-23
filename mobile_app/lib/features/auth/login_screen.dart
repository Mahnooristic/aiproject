import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/router/app_router.dart';
import '../../shared/widgets/form_widgets.dart';
import 'auth_controller.dart';

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});
  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _form = GlobalKey<FormState>();
  final _login = TextEditingController();
  final _password = TextEditingController();
  bool _remember = true, _busy = false;

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).login(_login.text, _password.text, rememberMe: _remember);
      TextInput.finishAutofillContext();
      // router: unverified -> /verify-email, otherwise -> /home
    } catch (e) {
      if (mounted) showApiError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    _login.dispose();
    _password.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Form(
          key: _form,
          child: AutofillGroup(
            child: ListView(
              padding: const EdgeInsets.all(24),
              children: [
                const SizedBox(height: 32),
                Icon(Icons.calendar_month, size: 64, color: Theme.of(context).colorScheme.primary),
                const SizedBox(height: 12),
                Text('Welcome back', textAlign: TextAlign.center, style: Theme.of(context).textTheme.headlineSmall),
                const SizedBox(height: 24),
                AppTextField(
                  controller: _login,
                  label: 'Username or email',
                  autofillHints: const [AutofillHints.username, AutofillHints.email],
                  validator: (v) => (v ?? '').trim().length < 3 ? 'Enter your username or email' : null,
                ),
                PasswordField(
                  controller: _password,
                  validator: (v) => (v ?? '').isEmpty ? 'Enter your password' : null,
                  onSubmitted: (_) => _submit(),
                ),
                CheckboxListTile(
                  value: _remember,
                  onChanged: (v) => setState(() => _remember = v ?? true),
                  title: const Text('Remember me'),
                  subtitle: const Text('Stay signed in on this phone'),
                  controlAffinity: ListTileControlAffinity.leading,
                  contentPadding: EdgeInsets.zero,
                ),
                SubmitButton(label: 'Log in', busy: _busy, onPressed: _submit),
                TextButton(onPressed: () => context.push(Routes.forgotPassword), child: const Text('Forgot password?')),
                const Divider(height: 32),
                OutlinedButton(onPressed: () => context.push(Routes.role), child: const Text('Create an account')),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
