import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../core/router/app_router.dart';

const _starters = [
  'What is my next lecture?',
  'How many classes do I have tomorrow?',
  'Which room is my next class in?',
  'Show my Friday schedule.',
  'When are my labs?',
  'When am I free today?',
];

class _Message {
  const _Message.user(this.text) : answer = null, failed = false;
  const _Message.bot(AssistantAnswer this.answer) : text = '', failed = false;
  const _Message.error(this.text) : answer = null, failed = true;
  final String text;
  final AssistantAnswer? answer;
  final bool failed;
  bool get fromUser => answer == null && !failed;
}

/// AI timetable assistant (route /assistant, a main tab). Answers come from the server and are based only on
/// the signed-in user's own timetable; the conversation lives in this screen only.
class AssistantScreen extends ConsumerStatefulWidget {
  const AssistantScreen({super.key});

  @override
  ConsumerState<AssistantScreen> createState() => _AssistantScreenState();
}

class _AssistantScreenState extends ConsumerState<AssistantScreen> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  final _messages = <_Message>[];
  bool _busy = false;

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _ask(String q) async {
    final question = q.trim();
    if (question.isEmpty || _busy) return;
    _input.clear();
    setState(() {
      _messages.add(_Message.user(question));
      _busy = true;
    });
    try {
      final a = await ref.read(apiSessionProvider).askAssistant(question);
      if (mounted) setState(() => _messages.add(_Message.bot(a)));
    } on ApiException catch (e) {
      if (mounted) setState(() => _messages.add(_Message.error(e.userMessage)));
    } finally {
      if (mounted) setState(() => _busy = false);
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_scroll.hasClients) {
          _scroll.animateTo(
            _scroll.position.maxScrollExtent,
            duration: const Duration(milliseconds: 250),
            curve: Curves.easeOut,
          );
        }
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Timetable assistant'),
        actions: [
          IconButton(tooltip: 'Help', icon: const Icon(Icons.help_outline), onPressed: () => context.push(Routes.help)),
        ],
      ),
      body: Column(
        children: [
          Expanded(
            child: _messages.isEmpty
                ? ListView(
                    padding: const EdgeInsets.all(24),
                    children: [
                      Icon(Icons.smart_toy_outlined, size: 56, color: cs.primary),
                      const SizedBox(height: 12),
                      Text(
                        'Ask about your classes',
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                      const SizedBox(height: 6),
                      Text(
                        'Answers come only from your own active timetable.',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: cs.onSurfaceVariant),
                      ),
                      const SizedBox(height: 16),
                      Wrap(
                        alignment: WrapAlignment.center,
                        spacing: 8,
                        runSpacing: 8,
                        children: [for (final s in _starters) ActionChip(label: Text(s), onPressed: () => _ask(s))],
                      ),
                    ],
                  )
                : ListView.builder(
                    controller: _scroll,
                    padding: const EdgeInsets.all(12),
                    itemCount: _messages.length + (_busy ? 1 : 0),
                    itemBuilder: (context, i) {
                      if (i == _messages.length) {
                        return const Padding(
                          padding: EdgeInsets.all(12),
                          child: Align(alignment: Alignment.centerLeft, child: CircularProgressIndicator()),
                        );
                      }
                      return _Bubble(_messages[i], onSuggestion: _ask);
                    },
                  ),
          ),
          SafeArea(
            top: false,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(12, 4, 12, 8),
              child: Row(
                children: [
                  Expanded(
                    child: TextField(
                      key: const ValueKey('assistant-input'),
                      controller: _input,
                      maxLength: 300,
                      textInputAction: TextInputAction.send,
                      onSubmitted: _ask,
                      decoration: const InputDecoration(hintText: 'Ask about your timetable', counterText: ''),
                    ),
                  ),
                  const SizedBox(width: 8),
                  IconButton.filled(
                    key: const ValueKey('assistant-send'),
                    tooltip: 'Send',
                    onPressed: _busy ? null : () => _ask(_input.text),
                    icon: const Icon(Icons.send),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _Bubble extends StatelessWidget {
  const _Bubble(this.m, {required this.onSuggestion});
  final _Message m;
  final void Function(String) onSuggestion;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final mine = m.fromUser;
    final a = m.answer;
    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * .82),
        child: Card(
          color: mine ? cs.primaryContainer : (m.failed ? cs.errorContainer : cs.surfaceContainerHigh),
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SelectableText(mine || m.failed ? m.text : a!.answer),
                if (a != null && a.grounded && a.sessionIds.isNotEmpty) ...[
                  const SizedBox(height: 6),
                  Text(
                    'From your timetable · ${a.sessionIds.length} class${a.sessionIds.length == 1 ? '' : 'es'}',
                    style: Theme.of(context).textTheme.labelSmall,
                  ),
                ],
                if (a != null && a.suggestions.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      for (final s in a.suggestions) ActionChip(label: Text(s), onPressed: () => onSuggestion(s)),
                    ],
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}
