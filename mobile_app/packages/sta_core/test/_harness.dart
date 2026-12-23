// Dependency-free mini test runner (package:test cannot be fetched in every environment).
import 'dart:async';
import 'dart:io';

int _passed = 0;
final List<String> _failures = [];

Future<void> test(String name, FutureOr<void> Function() body) async {
  try {
    await body();
    _passed++;
    stdout.writeln('  ok   $name');
  } catch (e, st) {
    _failures.add(name);
    stdout.writeln('  FAIL $name\n       $e\n${st.toString().split('\n').take(3).join('\n')}');
  }
}

void expect(Object? actual, Object? expected, [String? why]) {
  if (actual != expected) throw StateError('expected <$expected> but got <$actual>${why != null ? ' ($why)' : ''}');
}

void expectTrue(bool v, [String? why]) => expect(v, true, why);

E expectThrows<E extends Object>(void Function() f) {
  try {
    f();
  } on E catch (e) {
    return e;
  }
  throw StateError('expected $E to be thrown');
}

Never finish() {
  stdout.writeln('\n$_passed passed, ${_failures.length} failed');
  exit(_failures.isEmpty ? 0 : 1);
}

void expectSameSet(Iterable<Object?> actual, Iterable<Object?> expected) {
  final a = actual.toSet(), e = expected.toSet();
  if (a.length != e.length || !a.containsAll(e)) throw StateError('expected set <$e> but got <$a>');
}

Future<E> expectThrowsAsync<E extends Object>(Future<Object?> Function() f) async {
  try {
    await f();
  } on E catch (e) {
    return e;
  }
  throw StateError('expected $E to be thrown');
}
