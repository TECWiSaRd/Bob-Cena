// The phone draws its clock and battery over the top of the app. Nothing of ours may be under them: on a Pixel they covered the emergency
// stop strip and its Release button (December 2026).
import 'dart:async';
import 'dart:typed_data';

import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/home_screen.dart';
import 'package:bob_app/src/profile.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

class _Bob extends BobClient {
  _Bob() : super(host: 'x', port: 1);
  final sent = <String>[];
  @override
  Future<String> command(String text) async {
    sent.add(text);
    return '';
  }

  @override
  Future<Map<String, dynamic>> status() async => {'mode': 'E-STOP'};
  @override
  Stream<Uint8List> video() => StreamController<Uint8List>().stream;
}

const _icons = 45.0; // how tall the Pixel 7a's status icons are

Future<(AppState, _Bob)> _open(
  WidgetTester t, {
  String mode = 'PAUSED',
  bool recording = false,
  bool shared = false,
}) async {
  t.view
    ..physicalSize = const Size(411, 914)
    ..devicePixelRatio = 1.0
    ..padding = const FakeViewPadding(top: _icons)
    ..viewPadding = const FakeViewPadding(top: _icons);
  addTearDown(t.view.reset);
  final bob = _Bob();
  if (shared) bob.session = 'abc'; // someone is switched in
  final s = AppState(autoConnect: false)
    ..loading = false
    ..profile = BobProfile(
      name: 'Bob',
      host: 'x',
      port: 1,
      fingerprint: 'ab' * 32,
      token: 't',
      device: 'Pixel',
      shared: shared,
    )
    ..client = bob
    ..online = true
    ..me = {
      'person': 'adam',
      'owner': true,
      'profile': null,
      if (shared) 'shared': true,
      if (shared) 'locked': false,
    }
    ..status = {'mode': mode, 'recording': recording};
  await t.pumpWidget(
    ChangeNotifierProvider.value(
      value: s,
      child: const MaterialApp(home: HomeScreen()),
    ),
  );
  await t.pump();
  return (s, bob);
}

void main() {
  testWidgets(
    'the emergency stop strip is below the clock, and Release works',
    (t) async {
      final (_, bob) = await _open(t, mode: 'E-STOP');
      final words = find.text('Emergency stop is ON. The motors are locked.');
      expect(t.getRect(words).top, greaterThanOrEqualTo(_icons));
      expect(t.getRect(find.text('Release')).top, greaterThanOrEqualTo(_icons));
      await t.tap(find.text('Release'));
      await t.pump();
      expect(bob.sent, ['/clear']);
    },
  );

  testWidgets('two strips: only the first makes room for the clock', (t) async {
    await _open(t, mode: 'E-STOP', recording: true);
    final strips = find.byType(MaterialBanner);
    expect(strips, findsNWidgets(2));
    expect(t.getRect(strips.first).top, _icons);
    expect(t.getRect(strips.last).top, t.getRect(strips.first).bottom);
  });

  testWidgets('the page makes room once, with or without a strip', (t) async {
    final (s, _) = await _open(t);
    await t.tap(find.byIcon(Icons.tune).first);
    await t.pump(const Duration(seconds: 1));
    final header = find.text('BOB').first;
    final without = t.getRect(header).top;
    expect(without, greaterThanOrEqualTo(_icons));
    s
      ..status = {'mode': 'E-STOP'}
      ..notifyListeners();
    await t.pump(const Duration(seconds: 1));
    final strip = t.getRect(find.byType(MaterialBanner));
    expect(t.getRect(header).top - strip.bottom, closeTo(without - _icons, 1));
  });

  testWidgets('what was typed stays when a strip comes and goes', (t) async {
    final (s, _) = await _open(t);
    await t.tap(find.byIcon(Icons.chat_bubble_outline).first);
    await t.pump(const Duration(seconds: 1));
    await t.enterText(find.byType(TextField).first, 'hello Bo');
    for (final mode in ['E-STOP', 'PAUSED']) {
      s
        ..status = {'mode': mode}
        ..notifyListeners();
      await t.pump(const Duration(milliseconds: 300));
      expect(find.text('hello Bo'), findsOneWidget);
    }
  });

  testWidgets('on a shared tablet the Lock button is not over Release', (
    t,
  ) async {
    await _open(t, mode: 'E-STOP', shared: true);
    final lock = t.getRect(find.byKey(const Key('tablet-lock')));
    expect(lock.overlaps(t.getRect(find.byType(MaterialBanner))), isFalse);
    expect(lock.top, greaterThanOrEqualTo(_icons));
  });
}
