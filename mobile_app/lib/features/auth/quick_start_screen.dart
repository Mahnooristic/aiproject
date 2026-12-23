import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:sta_core/sta_core.dart';

import '../../shared/widgets/form_widgets.dart';
import 'auth_controller.dart';
import 'login_screen.dart';

const _programs = ['BAF', 'BAG', 'BBA', 'BCS', 'BEC', 'BED', 'BEN', 'BES', 'BMD', 'BSE', 'BSM', 'BTY', 'MB4', 'PEC', 'PEL', 'PES', 'PMS', 'PMT', 'PTY', 'RCS', 'REC', 'REL', 'RES', 'RMS', 'RMT'];
const _batches = ['FA26', 'SP26', 'FA25', 'SP25', 'FA24', 'SP24', 'FA23', 'SP23', 'FA22', 'SP22', 'FA21', 'SP21'];

/// Sign in with name, batch, program, roll number, section and a 6-digit PIN. No email, no password.
class QuickStartScreen extends ConsumerStatefulWidget {
  const QuickStartScreen({super.key});
  @override
  ConsumerState<QuickStartScreen> createState() => _QuickStartScreenState();
}

class _QuickStartScreenState extends ConsumerState<QuickStartScreen> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController(), _roll = TextEditingController(), _section = TextEditingController(), _pin = TextEditingController();
  Map<String, String> _server = const {};
  String? _batch, _program;
  bool _busy = false;

  Future<void> _submit() async {
    setState(() => _server = const {});
    if (!_form.currentState!.validate()) return;
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).quickStart({
        'full_name': _name.text.trim(),
        'batch': _batch,
        'program': _program,
        'roll_number': _roll.text.trim(),
        'section': _section.text.trim(),
        'pin': _pin.text.trim(),
      });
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
    _name.dispose();
    _roll.dispose();
    _section.dispose();
    _pin.dispose();
    super.dispose();
  }

  Widget _choice(String label, String? value, List<String> values, ValueChanged<String?> onChanged) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: DropdownButtonFormField<String>(
      initialValue: value,
      isExpanded: true,
      decoration: InputDecoration(labelText: label),
      items: [for (final v in values) DropdownMenuItem(value: v, child: Text(v))],
      onChanged: onChanged,
      validator: (v) => v == null ? 'Select $label' : null,
    ),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Smart Timetable AI')),
    body: Form(
      key: _form,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          AppTextField(
            controller: _name,
            label: 'Full name',
            validator: Validators.fullName,
            capitalization: TextCapitalization.words,
          ),
          _choice('Batch', _batch, _batches, (v) => setState(() => _batch = v)),
          _choice('Program', _program, _programs, (v) => setState(() => _program = v)),
          AppTextField(
            controller: _roll,
            label: 'Roll number',
            hint: '091',
            keyboardType: TextInputType.number,
            validator: (v) => RegExp(r'^\d{1,3}$').hasMatch((v ?? '').trim()) ? null : 'Enter 1 to 3 digits',
          ),
          AppTextField(
            controller: _section,
            label: 'Section',
            hint: 'A (leave empty if your batch has one section)',
            validator: Validators.section,
            capitalization: TextCapitalization.characters,
          ),
          PinField(controller: _pin, label: 'PIN (6 digits)', serverError: _server['pin'], validator: Validators.pin),
          const Text(
            'First time here? Choose a PIN and remember it: you need it to sign in again. '
            'If you forget it, your timetable administrator can reset it.',
            style: TextStyle(fontSize: 12),
          ),
          const SizedBox(height: 8),
          const Text('By continuing you accept the terms of use.', style: TextStyle(fontSize: 12)),
          const SizedBox(height: 8),
          SubmitButton(label: 'Start', busy: _busy, onPressed: _submit),
          TextButton(
            onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => const LoginScreen())),
            child: const Text('Log in with an existing email account'),
          ),
        ],
      ),
    ),
  );
}
