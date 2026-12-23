import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/router/app_router.dart';
import '../../shared/widgets/form_widgets.dart';
import '../auth/auth_controller.dart';

/// View and edit the signed-in user's profile. Identity fields (email, username, registration
/// number, employee ID, role) are shown read-only: the backend does not allow changing them.
class ProfileScreen extends ConsumerStatefulWidget {
  const ProfileScreen({super.key});
  @override
  ConsumerState<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends ConsumerState<ProfileScreen> {
  final _form = GlobalKey<FormState>();
  final _c = {
    for (final k in ['full_name', 'department', 'program', 'batch', 'section']) k: TextEditingController(),
  };
  bool _editing = false, _busy = false;
  Map<String, String> _server = const {};

  void _startEditing(UserProfile u) {
    _c['full_name']!.text = u.fullName;
    _c['department']!.text = u.department;
    _c['program']!.text = u.student?.program ?? '';
    _c['batch']!.text = u.student?.batch ?? '';
    _c['section']!.text = u.student?.section ?? '';
    setState(() {
      _editing = true;
      _server = const {};
    });
  }

  Future<void> _save(UserProfile u) async {
    if (!_form.currentState!.validate()) return;
    final changes = <String, Object?>{
      'full_name': _c['full_name']!.text.trim(),
      'department': _c['department']!.text.trim(),
      if (u.isStudent) ...{
        'program': _c['program']!.text.trim(),
        'batch': _c['batch']!.text.trim(),
        'section': _c['section']!.text.trim(), // "" clears the section
      },
    };
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).updateProfile(changes);
      if (!mounted) return;
      setState(() => _editing = false);
      showMessage(context, 'Profile updated');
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
    for (final c in _c.values) {
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final u = ref.watch(authProvider).user;
    if (u == null) return const Scaffold(body: Center(child: CircularProgressIndicator()));
    return Scaffold(
      appBar: AppBar(
        title: const Text('Profile'),
        actions: [
          if (!_editing)
            IconButton(tooltip: 'Edit', icon: const Icon(Icons.edit_outlined), onPressed: () => _startEditing(u)),
          IconButton(tooltip: 'Help', icon: const Icon(Icons.help_outline), onPressed: () => context.push(Routes.help)),
          IconButton(
            tooltip: 'Settings',
            icon: const Icon(Icons.settings_outlined),
            onPressed: () => context.push(Routes.settings),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () => ref.read(authProvider.notifier).refreshProfile(),
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Center(
              child: CircleAvatar(
                radius: 36,
                child: Text(
                  u.fullName.isEmpty ? '?' : u.fullName[0].toUpperCase(),
                  style: const TextStyle(fontSize: 28),
                ),
              ),
            ),
            const SizedBox(height: 8),
            Center(child: Chip(label: Text(u.isStudent ? 'Student' : 'Faculty'))),
            const SizedBox(height: 8),
            _editing ? _editForm(u) : _details(u),
          ],
        ),
      ),
    );
  }

  Widget _details(UserProfile u) {
    Widget row(String k, String? v) =>
        ListTile(dense: true, title: Text(k), subtitle: Text(v == null || v.isEmpty ? '—' : v));
    return Card(
      child: Column(
        children: [
          row('Full name', u.fullName),
          if (!u.email.endsWith('@quick.invalid')) row('University email', '${u.email}${u.emailVerified ? '  ✓ verified' : ''}'),
          row('Username', u.username),
          row('Department', u.department),
          if (u.student != null) ...[
            row('Registration number', u.student!.registrationNumber),
            row('Program', u.student!.program),
            row('Batch', u.student!.batch),
            row('Section', u.student!.section ?? 'Single-section batch'),
          ],
          if (u.faculty != null) row('Employee ID', u.faculty!.employeeId),
        ],
      ),
    );
  }

  Widget _editForm(UserProfile u) => Form(
    key: _form,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        AppTextField(
          controller: _c['full_name']!,
          label: 'Full name',
          validator: Validators.fullName,
          capitalization: TextCapitalization.words,
          serverError: _server['full_name'],
        ),
        AppTextField(
          controller: _c['department']!,
          label: 'Department',
          validator: Validators.department,
          capitalization: TextCapitalization.words,
          serverError: _server['department'],
        ),
        if (u.isStudent) ...[
          AppTextField(
            controller: _c['program']!,
            label: 'Program',
            validator: Validators.program,
            capitalization: TextCapitalization.characters,
            serverError: _server['program'],
          ),
          AppTextField(
            controller: _c['batch']!,
            label: 'Batch',
            validator: Validators.batch,
            capitalization: TextCapitalization.characters,
            serverError: _server['batch'],
          ),
          AppTextField(
            controller: _c['section']!,
            label: 'Section (empty for single-section batches)',
            validator: Validators.section,
            capitalization: TextCapitalization.characters,
            serverError: _server['section'],
          ),
        ],
        const Padding(
          padding: EdgeInsets.only(bottom: 12),
          child: Text(
            'Email, username and registration number / employee ID cannot be changed.',
            style: TextStyle(fontSize: 12),
          ),
        ),
        SubmitButton(label: 'Save', busy: _busy, onPressed: () => _save(u)),
        TextButton(onPressed: _busy ? null : () => setState(() => _editing = false), child: const Text('Cancel')),
      ],
    ),
  );
}
