import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/router/app_router.dart';

/// Help (route /help): how the app works. Fixed explanatory text, no user data.
class HelpScreen extends StatelessWidget {
  const HelpScreen({super.key});

  static const _topics = <(IconData, String, String)>[
    (
      Icons.ios_share_outlined,
      'Add your timetable',
      'Open your official university timetable in WhatsApp, Files, Google Drive or your Gallery, tap Share and '
          'choose Smart Timetable AI. PDF, Excel (XLS/XLSX), CSV, JPG and PNG files up to 25 MB are supported. '
          'The app only receives files you share with it.',
    ),
    (
      Icons.fact_check_outlined,
      'Why was my file rejected?',
      'Every file is checked first. Assignments, books, invoices, fee challans or unrelated spreadsheets are '
          'shown as "Invalid Timetable File" and never change your timetable. If a real timetable is rejected, '
          'share the original PDF or Excel file, or a sharp, straight photo of the whole page.',
    ),
    (
      Icons.auto_awesome_outlined,
      'How is the timetable read?',
      'The app reads days, time slots, subjects, teachers and rooms from the file. Digital PDFs and Excel files '
          'are read exactly; photos and scans use text recognition and can contain mistakes, so check your '
          'classes before confirming. You can correct a subject, room or teacher during review.',
    ),
    (
      Icons.person_search_outlined,
      'How does the app find my classes?',
      'Students are matched by programme, batch and section (checked against the registration number). '
          'Teachers are matched by their name as printed in the timetable. When more than one option fits, the '
          'app asks you instead of guessing.',
    ),
    (
      Icons.science_outlined,
      'Labs over two slots',
      'A lab printed across two consecutive slots is one session: one card from its start to its end, and one '
          'reminder 30 minutes before it starts.',
    ),
    (
      Icons.swap_horiz,
      'A new timetable version',
      'When you share a newer version (for example V-4 after V-3), the app shows both versions and what changes '
          'in your classes. Your timetable only changes when you press Replace Timetable. Keep Current leaves it '
          'as it is. Older versions stay in your version history.',
    ),
    (
      Icons.event_repeat_outlined,
      'A new semester',
      'A timetable for another semester is never applied silently: the app asks whether you want to switch, and '
          'keeps the previous semester in your history.',
    ),
    (
      Icons.notifications_outlined,
      'Reminders',
      'One reminder is scheduled 30 minutes before each class. Allow notifications in Settings to receive them.',
    ),
    (
      Icons.lock_outline,
      'Privacy',
      'Your personal timetable belongs to your account only. Other users never see it, and their changes never '
          'affect yours, even when everyone shares the same university file.',
    ),
  ];

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Help')),
    body: ListView(
      padding: const EdgeInsets.all(12),
      children: [
        for (final (icon, title, body) in _topics)
          Card(
            child: ExpansionTile(
              key: ValueKey('help-$title'),
              leading: Icon(icon),
              title: Text(title),
              childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
              children: [Text(body)],
            ),
          ),
        const SizedBox(height: 8),
        Card(
          child: ListTile(
            leading: const Icon(Icons.smart_toy_outlined),
            title: const Text('Ask the timetable assistant'),
            subtitle: const Text('Questions about your own classes, rooms and free time.'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.go(Routes.assistant),
          ),
        ),
        Card(
          child: ListTile(
            leading: const Icon(Icons.monitor_heart_outlined),
            title: const Text('Server connection'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => context.push(Routes.systemStatus),
          ),
        ),
      ],
    ),
  );
}
