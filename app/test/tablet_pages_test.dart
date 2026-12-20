// A shared tablet in the whole app: pages opened on top of the home screen must not outlive the person who opened them.
import 'package:bob_app/main.dart';
import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/profile.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Bob extends BobClient {
  _Bob() : super(host: 'x', port: 1);
  @override
  Future<void> lock() async => session = null;
  @override
  Future<Map<String, dynamic>> peopleInfo() async => {
    'people': ['adam', 'Kai'],
    'nicknames': <String, dynamic>{},
  };
}

Future<AppState> start(WidgetTester t, {int lockAfter = 300}) async {
  SharedPreferences.setMockInitialValues({});
  t.view.physicalSize = const Size(1000, 1600);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final s = AppState(autoConnect: false);
  await s.load();
  s
    ..profile = BobProfile(
      name: 'Bob',
      host: 'x',
      port: 1,
      fingerprint: 'ab' * 32,
      token: 't',
      device: 'Kitchen tablet',
      shared: true,
    )
    ..client = (_Bob()..session = 'abc')
    ..online = true
    ..me = {
      'person': 'adam',
      'owner': true,
      'profile': null,
      'shared': true,
      'locked': false,
      'lock_after': lockAfter,
    };
  await t.pumpWidget(
    ChangeNotifierProvider.value(value: s, child: const BobApp()),
  );
  await t.pump(const Duration(seconds: 1));
  return s;
}

void openPage(WidgetTester t) {
  t
      .state<NavigatorState>(find.byType(Navigator).first)
      .push(
        MaterialPageRoute<void>(
          builder: (_) =>
              const Scaffold(body: Center(child: Text("adam's private page"))),
        ),
      );
}

Future<void> finish(WidgetTester t, AppState s) async {
  await t.pumpWidget(const SizedBox());
  s.dispose();
}

void main() {
  testWidgets('locking closes whatever was open on top', (t) async {
    final s = await start(t);
    openPage(t);
    await t.pump(const Duration(seconds: 1));
    await t.pump(const Duration(seconds: 1));
    expect(find.text("adam's private page"), findsOneWidget);
    await s.lockTablet();
    await t.pump(); // the home screen sees it is locked, and closes the page...
    await t.pump(const Duration(seconds: 1));
    await t.pump(
      const Duration(seconds: 1),
    ); // ...which has an animation to finish
    expect(find.text("adam's private page"), findsNothing);
    expect(find.byKey(const Key('lock-screen')), findsOneWidget);
    expect(find.byKey(const Key('estop')), findsOneWidget);
    await finish(t, s);
  });

  testWidgets('touching a page on top counts as using the tablet', (t) async {
    final s = await start(t, lockAfter: 10);
    openPage(t);
    await t.pump(const Duration(seconds: 1));
    await t.pump(const Duration(seconds: 1));
    for (var i = 0; i < 4; i++) {
      await t.tap(find.text("adam's private page"));
      await t.pump(
        const Duration(seconds: 6),
      ); // 24 seconds in all, never 10 without a touch
      expect(s.locked, isFalse, reason: 'touch $i');
    }
    await t.pump(const Duration(seconds: 11));
    expect(s.locked, isTrue);
    await t.pump(const Duration(seconds: 1));
    await finish(t, s);
  });

  testWidgets(
    'the PIN pad on the lock screen is left alone while Bob keeps answering',
    (t) async {
      final s = await start(t);
      await s.lockTablet();
      await t.pump();
      await t.pump(const Duration(seconds: 1));
      await t.tap(find.byKey(const Key('person-Kai')));
      await t.pump(const Duration(seconds: 1));
      for (var i = 0; i < 3; i++) {
        s.status = {...s.status}; // a poll
        s.notifyListeners();
        await t.pump(const Duration(seconds: 1));
      }
      expect(find.text('Hi Kai'), findsOneWidget);
      await finish(t, s);
    },
  );
}
