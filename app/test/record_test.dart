// Recording drives: everyone is told, anyone may stop it, only the owner gets the switch.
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
  bool recording = false;
  @override
  Future<String> command(String text) async {
    sent.add(text);
    if (text == '/record on') recording = true;
    if (text == '/record off') recording = false;
    return '';
  }

  @override
  Future<Map<String, dynamic>> status() async => {
    'mode': 'PAUSED',
    'recording': recording,
  };
  @override
  Stream<Uint8List> video() => const Stream.empty();
}

Future<(AppState, _Bob)> start(
  WidgetTester t, {
  required Map<String, dynamic> me,
  bool recording = false,
  bool known = true,
}) async {
  t.view.physicalSize = const Size(700, 2400);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final bob = _Bob()..recording = recording;
  final s = AppState(autoConnect: false)
    ..loading = false
    ..online = true
    ..client = bob
    ..me = me
    ..status = {'mode': 'PAUSED', if (known) 'recording': recording}
    ..profile = BobProfile(
      name: 'Bob',
      host: 'x',
      port: 1,
      fingerprint: 'ab' * 32,
      token: 't',
      device: 'd',
      shared: me['shared'] == true,
    );
  await t.pumpWidget(
    ChangeNotifierProvider.value(
      value: s,
      child: const MaterialApp(home: HomeScreen()),
    ),
  );
  await t.pump(const Duration(seconds: 1));
  return (s, bob);
}

const friend = {
  'person': 'Kai',
  'owner': false,
  'profile': {'commands': <String>[], 'deny': <String>[], 'chat': false},
};

void main() {
  testWidgets('a friend sees that he is recording, and can stop it', (t) async {
    final (s, bob) = await start(t, me: friend, recording: true);
    expect(find.byKey(const Key('recording-banner')), findsOneWidget);
    await t.tap(find.text('Stop'));
    await t.pump(const Duration(seconds: 1));
    expect(bob.sent, ['/record off']);
    expect(find.byKey(const Key('recording-banner')), findsNothing);
    await t.tap(find.byKey(const Key('nav-more')));
    await t.pump(const Duration(seconds: 1));
    expect(find.byKey(const Key('toggle-record')), findsNothing);
    await t.pumpWidget(
      const SizedBox(),
    ); // closes the camera view, which keeps trying to reconnect
    await t.pump(const Duration(seconds: 10));
    s.client = null;
  });

  testWidgets('the owner can switch it on', (t) async {
    final (s, bob) = await start(
      t,
      me: {'person': 'adam', 'owner': true, 'profile': null},
    );
    expect(find.byKey(const Key('recording-banner')), findsNothing);
    await t.tap(find.byKey(const Key('nav-more')));
    await t.pump(const Duration(seconds: 1));
    await t.tap(find.byKey(const Key('toggle-record')));
    await t.pump(const Duration(seconds: 1));
    expect(bob.sent, ['/record on']);
    expect(find.byKey(const Key('recording-banner')), findsOneWidget);
    await t.pumpWidget(
      const SizedBox(),
    ); // closes the camera view, which keeps trying to reconnect
    await t.pump(const Duration(seconds: 10));
    s.client = null;
  });

  testWidgets('a locked tablet says so too, with the lock screen', (t) async {
    final (s, _) = await start(
      t,
      me: {'person': null, 'owner': false, 'shared': true, 'locked': true},
      recording: true,
    );
    expect(find.byKey(const Key('recording-banner')), findsOneWidget);
    expect(find.text('Stop'), findsNothing); // nobody is switched in
    expect(find.byKey(const Key('lock-screen')), findsOneWidget);
    await t.pumpWidget(
      const SizedBox(),
    ); // closes the camera view, which keeps trying to reconnect
    await t.pump(const Duration(seconds: 10));
    s.client = null;
  });

  testWidgets('an older Bob that cannot record gets no switch', (t) async {
    final (s, _) = await start(
      t,
      me: {'person': 'adam', 'owner': true, 'profile': null},
      known: false,
    );
    await t.tap(find.byKey(const Key('nav-more')));
    await t.pump(const Duration(seconds: 1));
    expect(find.byKey(const Key('toggle-record')), findsNothing);
    await t.pumpWidget(
      const SizedBox(),
    ); // closes the camera view, which keeps trying to reconnect
    await t.pump(const Duration(seconds: 10));
    s.client = null;
  });
}
