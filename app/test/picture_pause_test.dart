// The camera picture stops while nobody can see the app, and comes back by itself.
import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/profile.dart';
import 'package:bob_app/src/widgets.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

final _png = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
);

class _Bob extends BobClient {
  _Bob() : super(host: 'x', port: 1);
  int opened = 0, watching = 0;
  late StreamController<Uint8List> picture;

  @override
  Stream<Uint8List> video() {
    opened++;
    picture = StreamController<Uint8List>(
      onListen: () => watching++,
      onCancel: () => watching--,
    );
    return picture.stream;
  }
}

class _Me extends BobClient {
  _Me(this.name) : super(host: 'x', port: 1);
  Object? name;
  @override
  Future<Map<String, dynamic>> me() async => {'person': 'Kai', 'device': name};
}

void main() {
  late _Bob bob;
  Future<void> show(WidgetTester t) async {
    bob = _Bob();
    addTearDown(
      () => t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed),
    );
    await t.pumpWidget(MaterialApp(home: MjpegView(client: bob)));
  }

  void become(WidgetTester t, AppLifecycleState s) =>
      t.binding.handleAppLifecycleStateChanged(s);

  testWidgets('it stops when the app goes away and starts again on return', (
    t,
  ) async {
    await show(t);
    bob.picture.add(_png);
    await t.pump(); // the picture arrives
    await t.pump(); // and is drawn
    expect(find.byType(Image), findsOneWidget);
    // the order a phone goes through when another app comes in front
    become(t, AppLifecycleState.inactive);
    await t.pump();
    expect(
      bob.watching,
      1,
      reason: 'still visible behind a pulled-down notification',
    );
    become(t, AppLifecycleState.hidden);
    become(t, AppLifecycleState.paused);
    await t.pump();
    expect(bob.watching, 0);
    await t.pump(const Duration(minutes: 5));
    expect(bob.opened, 1, reason: 'it must not reconnect behind your back');
    become(t, AppLifecycleState.hidden);
    become(t, AppLifecycleState.inactive);
    await t.pump();
    expect((bob.watching, bob.opened), (1, 2));
    expect(
      find.byType(Image),
      findsNothing,
      reason: 'the old picture could pass for what he sees now',
    );
    bob.picture.add(_png);
    await t.pump(); // the picture arrives
    await t.pump(); // and is drawn
    expect(find.byType(Image), findsOneWidget);
    become(t, AppLifecycleState.resumed);
    await t.pump();
    expect(bob.opened, 2);
  });

  testWidgets('a picture that dropped is not fetched again while hidden', (
    t,
  ) async {
    await show(t);
    await bob.picture
        .close(); // the connection drops: it would try again in 3 s
    await t.pump();
    become(t, AppLifecycleState.inactive);
    become(t, AppLifecycleState.hidden);
    await t.pump(const Duration(seconds: 10));
    expect(bob.opened, 1);
    become(t, AppLifecycleState.inactive);
    await t.pump();
    expect((bob.opened, bob.watching), (2, 1));
    await t.pump(const Duration(seconds: 10));
    expect(bob.opened, 2, reason: 'one connection, not two');
  });

  testWidgets('it still tries again by itself while the app is open', (
    t,
  ) async {
    await show(t);
    await bob.picture.close();
    await t.pump();
    await t.pump(const Duration(seconds: 4));
    expect((bob.opened, bob.watching), (2, 1));
    await t.pumpWidget(const SizedBox()); // leaving the page ends it
    await t.pump(const Duration(seconds: 10));
    expect((bob.opened, bob.watching), (2, 0));
  });

  test('this device takes over the name the owner gave it', () async {
    SharedPreferences.setMockInitialValues({});
    final p = BobProfile(
      name: 'Bob',
      host: 'h',
      port: 1,
      fingerprint: 'ab' * 32,
      token: 'tok',
      device: 'localhost',
      bleKey: 'k',
      bleDevice: 'b',
    );
    final s = AppState(autoConnect: false)
      ..profile = p
      ..profiles = [p];
    for (final (name, want) in [
      (null, 'localhost'), // an older Bob says nothing
      ('', 'localhost'),
      ("Kai's Pixel", "Kai's Pixel"),
    ]) {
      s.client = _Me(name);
      await s.refreshMe();
      await Future<void>.delayed(Duration.zero);
      expect(s.profile!.device, want);
    }
    expect(s.profiles.single.device, "Kai's Pixel");
    expect(
      (s.profile!.token, s.profile!.bleKey, s.profile!.bleDevice),
      ('tok', 'k', 'b'),
      reason: 'still the same device',
    );
    s.client = null;
    s.dispose();
  });
}
