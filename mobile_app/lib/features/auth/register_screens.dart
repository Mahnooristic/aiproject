import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/router/app_router.dart';
import '../../shared/widgets/form_widgets.dart';
import 'auth_controller.dart';

const _departments = <String>['Computer Science', 'Software Engineering', 'Information Technology', 'Artificial Intelligence', 'Data Science', 'Cyber Security', 'Electrical Engineering', 'Computer Engineering', 'Business Administration', 'Mathematics', 'Physics', 'Civil Engineering', 'Mechanical Engineering'];
const _programs = <String>['BAF', 'BAG', 'BBA', 'BCS', 'BEC', 'BED', 'BEN', 'BES', 'BMD', 'BSE', 'BSM', 'BTY', 'MB4', 'PEC', 'PEL', 'PES', 'PMS', 'PMT', 'PTY', 'RCS', 'REC', 'REL', 'RES', 'RMS', 'RMT'];
const _batches = <String>['FA26', 'SP26', 'FA25', 'SP25', 'FA24', 'SP24', 'FA23', 'SP23', 'FA22', 'SP22', 'FA21', 'SP21'];

const termsText = '''Smart Timetable AI processes the timetable files you share to build your personal schedule.

• Your account data (name, university email, registration number or employee ID, academic details) is used only to identify your classes.
• Files you share are used to extract timetables. Files that are not timetables are rejected and not kept.
• Your timetable and reminders are private to your account. Other users can never change them.
• You can delete your account and all personal data at any time in Settings.''';

Future<void> showTermsDialog(BuildContext context) => showDialog<void>(
  context: context,
  builder: (c) => AlertDialog(
    title: const Text('Terms of use'),
    content: const SingleChildScrollView(child: Text(termsText)),
    actions: [TextButton(onPressed: () => Navigator.pop(c), child: const Text('Close'))],
  ),
);

class StudentRegistrationScreen extends ConsumerStatefulWidget {
  const StudentRegistrationScreen({super.key});
  @override
  ConsumerState<StudentRegistrationScreen> createState() => _StudentRegistrationScreenState();
}

class _StudentRegistrationScreenState extends ConsumerState<StudentRegistrationScreen> {
  final _form = GlobalKey<FormState>();
  final _c = {
    for (final k in [
      'full_name',
      'registration_number',
      'email',
      'username',
      'department',
      'program',
      'batch',
      'section',
      'password',
      'confirm_password',
    ])
      k: TextEditingController(),
  };
  bool _terms = false, _busy = false, _termsError = false;
  bool _pickRegistration = true;
  String? _selectedDepartment, _selectedProgram, _selectedBatch;
  final _regDigits = TextEditingController();
  Map<String, String> _server = const {};

  Future<void> _submit() async {
    setState(() {
      _server = const {};
      _termsError = !_terms;
    });
    if (!_form.currentState!.validate() || !_terms) return;
    if (!_pickRegistration) {
      final match = RegExp(r'^([A-Z]{2}\d{2})-([A-Z0-9]+)-(\d{1,3})$', caseSensitive: false)
          .firstMatch(_c['registration_number']!.text.trim());
      if (match != null) {
        _c['batch']!.text = match.group(1)!.toUpperCase();
        _c['program']!.text = match.group(2)!.toUpperCase();
      }
    }
    final body = <String, Object?>{
      for (final e in _c.entries) e.key: e.value.text.trim(),
      'password': _c['password']!.text,
      'confirm_password': _c['confirm_password']!.text,
      'accept_terms': _terms,
    };
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).registerStudent(body, password: _c['password']!.text);
      // router moves to /verify-email (signed in, email not verified)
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
    _regDigits.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    String text(String k) => _c[k]!.text;
    return Scaffold(
      appBar: AppBar(title: const Text('Student registration')),
      body: Form(
        key: _form,
        child: AutofillGroup(
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              AppTextField(
                controller: _c['full_name']!,
                label: 'Full name',
                validator: Validators.fullName,
                capitalization: TextCapitalization.words,
                serverError: _server['full_name'],
                autofillHints: const [AutofillHints.name],
              ),
              _RegistrationNumberPicker(
                pickFromList: _pickRegistration,
                onModeChanged: (v) => setState(() => _pickRegistration = v),
                batch: _selectedBatch,
                program: _selectedProgram,
                batches: _batches,
                programs: _programs,
                digitsController: _regDigits,
                textController: _c['registration_number']!,
                error: _server['registration_number'],
                onSelectionChanged: (batch, program) {
                  _selectedBatch = batch;
                  _selectedProgram = program;
                  _c['batch']!.text = batch ?? '';
                  _c['program']!.text = program ?? '';
                  if (_pickRegistration && batch != null && program != null && _regDigits.text.isNotEmpty) {
                    _c['registration_number']!.text = '$batch-$program-${_regDigits.text.padLeft(3, '0')}';
                  }
                },
              ),
              AppTextField(
                controller: _c['email']!,
                label: 'University email',
                validator: Validators.email,
                keyboardType: TextInputType.emailAddress,
                serverError: _server['email'],
                autofillHints: const [AutofillHints.email],
              ),
              AppTextField(
                controller: _c['username']!,
                label: 'Username',
                validator: Validators.username,
                serverError: _server['username'],
                autofillHints: const [AutofillHints.newUsername],
              ),
              _DepartmentPicker(
                value: _selectedDepartment,
                error: _server['department'],
                onChanged: (v) {
                  setState(() => _selectedDepartment = v);
                  _c['department']!.text = v ?? '';
                },
              ),
              AppTextField(
                controller: _c['section']!,
                label: 'Section',
                hint: 'A — leave empty if your batch has one section',
                validator: Validators.section,
                capitalization: TextCapitalization.characters,
                serverError: _server['section'],
              ),
              PasswordField(
                controller: _c['password']!,
                newPassword: true,
                serverError: _server['password'],
                validator: (v) => Validators.password(v, username: text('username'), email: text('email')),
              ),
              PasswordField(
                controller: _c['confirm_password']!,
                label: 'Confirm password',
                newPassword: true,
                validator: (v) => Validators.confirmPassword(v, text('password')),
              ),
              CheckboxListTile(
                value: _terms,
                onChanged: (v) => setState(() {
                  _terms = v ?? false;
                  _termsError = false;
                }),
                controlAffinity: ListTileControlAffinity.leading,
                contentPadding: EdgeInsets.zero,
                title: const Text('I accept the terms of use'),
                subtitle: _termsError || _server.containsKey('accept_terms')
                    ? Text(
                        'You must accept the terms to register',
                        style: TextStyle(color: Theme.of(context).colorScheme.error),
                      )
                    : null,
                secondary: TextButton(onPressed: () => showTermsDialog(context), child: const Text('Read')),
              ),
              const SizedBox(height: 8),
              SubmitButton(label: 'Create account', busy: _busy, onPressed: _submit),
              TextButton(onPressed: () => context.go(Routes.login), child: const Text('Already registered? Log in')),
            ],
          ),
        ),
      ),
    );
  }
}

class FacultyRegistrationScreen extends ConsumerStatefulWidget {
  const FacultyRegistrationScreen({super.key});
  @override
  ConsumerState<FacultyRegistrationScreen> createState() => _FacultyRegistrationScreenState();
}

class _FacultyRegistrationScreenState extends ConsumerState<FacultyRegistrationScreen> {
  final _form = GlobalKey<FormState>();
  final _c = {
    for (final k in ['full_name', 'employee_id', 'department', 'email', 'username', 'password', 'confirm_password'])
      k: TextEditingController(),
  };
  bool _busy = false;
  Map<String, String> _server = const {};

  Future<void> _submit() async {
    setState(() => _server = const {});
    if (!_form.currentState!.validate()) return;
    final body = <String, Object?>{
      for (final e in _c.entries) e.key: e.value.text.trim(),
      'password': _c['password']!.text,
      'confirm_password': _c['confirm_password']!.text,
    };
    setState(() => _busy = true);
    try {
      await ref.read(authProvider.notifier).registerFaculty(body, password: _c['password']!.text);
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
    String text(String k) => _c[k]!.text;
    return Scaffold(
      appBar: AppBar(title: const Text('Faculty registration')),
      body: Form(
        key: _form,
        child: AutofillGroup(
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              AppTextField(
                controller: _c['full_name']!,
                label: 'Full name',
                hint: 'As printed in the timetable',
                validator: Validators.fullName,
                capitalization: TextCapitalization.words,
                serverError: _server['full_name'],
              ),
              AppTextField(
                controller: _c['employee_id']!,
                label: 'Employee ID',
                validator: Validators.employeeId,
                capitalization: TextCapitalization.characters,
                serverError: _server['employee_id'],
              ),
              _DepartmentPicker(
                value: _c['department']!.text.isEmpty ? null : _c['department']!.text,
                error: _server['department'],
                onChanged: (v) => setState(() => _c['department']!.text = v ?? ''),
              ),
              AppTextField(
                controller: _c['email']!,
                label: 'University email',
                validator: Validators.email,
                keyboardType: TextInputType.emailAddress,
                serverError: _server['email'],
              ),
              AppTextField(
                controller: _c['username']!,
                label: 'Username',
                validator: Validators.username,
                serverError: _server['username'],
              ),
              PasswordField(
                controller: _c['password']!,
                newPassword: true,
                serverError: _server['password'],
                validator: (v) => Validators.password(v, username: text('username'), email: text('email')),
              ),
              PasswordField(
                controller: _c['confirm_password']!,
                label: 'Confirm password',
                newPassword: true,
                validator: (v) => Validators.confirmPassword(v, text('password')),
              ),
              const Padding(
                padding: EdgeInsets.only(bottom: 12),
                child: Text(
                  'Your classes are found by your name as printed in the timetable. If several names are similar, '
                  'you will be asked to confirm which one is you.',
                  style: TextStyle(fontSize: 12),
                ),
              ),
              SubmitButton(label: 'Create account', busy: _busy, onPressed: _submit),
              TextButton(onPressed: () => context.go(Routes.login), child: const Text('Already registered? Log in')),
            ],
          ),
        ),
      ),
    );
  }
}


class _RegistrationNumberPicker extends StatelessWidget {
  const _RegistrationNumberPicker({required this.pickFromList, required this.onModeChanged, required this.batch, required this.program, required this.batches, required this.programs, required this.digitsController, required this.textController, required this.error, required this.onSelectionChanged});
  final bool pickFromList;
  final ValueChanged<bool> onModeChanged;
  final String? batch, program;
  final List<String> batches, programs;
  final TextEditingController digitsController, textController;
  final String? error;
  final void Function(String?, String?) onSelectionChanged;

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
    Row(children: [const Expanded(child: Text('Registration number', style: TextStyle(fontWeight: FontWeight.w600))), SegmentedButton<bool>(segments: const [ButtonSegment(value: false, label: Text('Type it')), ButtonSegment(value: true, label: Text('Pick from list'))], selected: {pickFromList}, onSelectionChanged: (s) => onModeChanged(s.first), showSelectedIcon: false)]),
    const SizedBox(height: 8),
    if (pickFromList) Row(children: [
      Expanded(flex: 4, child: DropdownButtonFormField<String>(initialValue: batch, isExpanded: true, decoration: const InputDecoration(labelText: 'Batch'), items: batches.map((v) => DropdownMenuItem(value: v, child: Text(v))).toList(), onChanged: (v) => onSelectionChanged(v, program))),
      const SizedBox(width: 8),
      Expanded(flex: 4, child: DropdownButtonFormField<String>(initialValue: program, isExpanded: true, decoration: const InputDecoration(labelText: 'Program'), items: programs.map((v) => DropdownMenuItem(value: v, child: Text(v))).toList(), onChanged: (v) => onSelectionChanged(batch, v))),
      const SizedBox(width: 8),
      Expanded(flex: 2, child: TextFormField(controller: digitsController, keyboardType: TextInputType.number, maxLength: 3, decoration: const InputDecoration(labelText: 'Roll No.', counterText: '', hintText: '091'), validator: (v) => (batch == null || program == null || (v ?? '').length != 3) ? 'Select batch/program and enter 3 digits' : null, onChanged: (_) => onSelectionChanged(batch, program))),
    ]) else TextFormField(controller: textController, textCapitalization: TextCapitalization.characters, decoration: const InputDecoration(hintText: 'SP25-BCS-091'), validator: (v) => Validators.registrationNumber(v)),
    if (error != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text(error!, style: TextStyle(color: Theme.of(context).colorScheme.error, fontSize: 12))),
  ]);
}

class _DepartmentPicker extends StatefulWidget {
  const _DepartmentPicker({required this.value, required this.onChanged, this.error});
  final String? value, error;
  final ValueChanged<String?> onChanged;
  @override
  State<_DepartmentPicker> createState() => _DepartmentPickerState();
}

class _DepartmentPickerState extends State<_DepartmentPicker> {
  bool _pickFromList = true;
  late final TextEditingController _typed = TextEditingController(text: widget.value ?? '');

  @override
  void didUpdateWidget(covariant _DepartmentPicker oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.value != widget.value && widget.value != _typed.text) {
      _typed.text = widget.value ?? '';
    }
  }

  @override
  void dispose() { _typed.dispose(); super.dispose(); }

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [
        const Expanded(child: Text('Department', style: TextStyle(fontWeight: FontWeight.w600))),
        SegmentedButton<bool>(
          segments: const [
            ButtonSegment(value: false, label: Text('Type it')),
            ButtonSegment(value: true, label: Text('Pick from list')),
          ],
          selected: {_pickFromList},
          showSelectedIcon: false,
          onSelectionChanged: (s) => setState(() => _pickFromList = s.first),
        ),
      ]),
      const SizedBox(height: 9),
      if (_pickFromList)
        DropdownButtonFormField<String>(
          initialValue: _departments.contains(widget.value) ? widget.value : null,
          isExpanded: true,
          decoration: const InputDecoration(hintText: 'Choose your department'),
          items: _departments.map((v) => DropdownMenuItem(value: v, child: Text(v))).toList(),
          onChanged: widget.onChanged,
          validator: (v) => v == null ? 'Please select your department' : null,
        )
      else
        TextFormField(
          controller: _typed,
          textCapitalization: TextCapitalization.words,
          decoration: const InputDecoration(hintText: 'Enter your department'),
          onChanged: widget.onChanged,
          validator: (v) => (v ?? '').trim().isEmpty ? 'Please enter your department' : null,
        ),
      if (widget.error != null) Padding(
        padding: const EdgeInsets.only(top: 6),
        child: Text(widget.error!, style: TextStyle(color: Theme.of(context).colorScheme.error, fontSize: 12)),
      ),
    ]),
  );
}
