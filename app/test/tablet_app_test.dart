// The shared tablet's screens: the lock screen with its profile picker and PIN pad, and what a locked tablet may do.
import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/lock_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

Map<String, dynamic> lockedMe() => {
  'person': null,
  'owner': false,
  'profile': null,
  'shared': true,
  'locked': true,
  'lock_after': 300,
};

void main() {
  test('a locked tablet may only stop Bob, and nobody may chat', () {
    final s = AppState(autoConnect: false)..me = lockedMe();
    expect(s.sharedTablet, isTrue);
    expect(s.locked, isTrue);
    expect(s.may('estop'), isTrue);
    expect(s.may('/estop'), isTrue);
    for (final w in ['say', 'drive', 'help', 'me', 'shutdown', 'sleep']) {
      expect(s.may(w), isFalse, reason: w);
    }
    expect(s.mayChat, isFalse);
    expect(s.userName, isNull);
    s.dispose();
  });

  test('switched in, the tablet follows that person', () {
    final s = AppState(autoConnect: false);
    s.client = BobClient(host: 'x', port: 1)..session = 'abc';
    s.me = {
      'person': 'Kai',
      'owner': false,
      'profile': {
        'commands': ['*'],
        'deny': ['shutdown'],
        'chat': true,
      },
      'shared': true,
      'locked': false,
      'lock_after': 300,
    };
    expect(s.locked, isFalse);
    expect(s.tabletPerson, 'Kai');
    expect(s.userName, 'Kai'); // the greeting is for Kai, not the tablet
    expect(s.may('say'), isTrue);
    expect(s.may('shutdown'), isFalse);
    s.client = null;
    s.dispose();
  });

  test('a personal device is not a tablet', () {
    final s = AppState(autoConnect: false)
      ..me = {'person': 'Adam', 'owner': true, 'profile': null};
    expect(s.sharedTablet, isFalse);
    expect(s.locked, isFalse);
    expect(s.may('shutdown'), isTrue);
    s.dispose();
  });

  testWidgets('the lock screen lists people and asks for a PIN', (t) async {
    final s = AppState(autoConnect: false)
      ..me = lockedMe()
      ..tabletPeople = ['adam', 'Kai'];
    await t.pumpWidget(
      ChangeNotifierProvider.value(
        value: s,
        child: const MaterialApp(home: Scaffold(body: LockScreen())),
      ),
    );
    expect(find.text("Who's using Bob?"), findsOneWidget);
    expect(find.byKey(const Key('person-Kai')), findsOneWidget);
    await t.tap(find.byKey(const Key('person-Kai')));
    await t.pumpAndSettle();
    expect(find.text('Hi Kai'), findsOneWidget);
    final ok = find.byKey(const Key('pin-ok'));
    expect(t.widget<FilledButton>(ok).onPressed, isNull); // not until 4 digits
    for (final k in ['4', '8', '2']) {
      await t.tap(find.byKey(Key('pin-key-$k')));
    }
    await t.pump();
    expect(t.widget<FilledButton>(ok).onPressed, isNull);
    await t.tap(find.byKey(const Key('pin-key-1')));
    await t.pump();
    expect(t.widget<FilledButton>(ok).onPressed, isNotNull);
    await t.tap(ok);
    await t.pumpAndSettle();
    // There is no Bob in this test, so it can't switch: the pad stays open, empty, with the reason.
    expect(find.text('Hi Kai'), findsOneWidget);
    expect(find.text("Can't reach Bob"), findsOneWidget);
    s.dispose();
  });

  testWidgets('with nobody given a PIN it says how to set one', (t) async {
    final s = AppState(autoConnect: false)..me = lockedMe();
    await t.pumpWidget(
      ChangeNotifierProvider.value(
        value: s,
        child: const MaterialApp(home: Scaffold(body: LockScreen())),
      ),
    );
    expect(find.byKey(const Key('no-pins')), findsOneWidget);
    s.dispose();
  });

  test('a nickname is what the app shows; without one, the real name', () {
    final s = AppState(autoConnect: false);
    s.client = BobClient(host: 'x', port: 1)..session = 'abc';
    s.me = {
      'person': 'Kai',
      'nickname': 'Dino Boy',
      'owner': false,
      'profile': null,
      'shared': true,
      'locked': false,
      'lock_after': 300,
    };
    s.tabletNicknames = {'Sam': 'Sammy'};
    expect(s.userName, 'Dino Boy'); // the greeting
    expect(s.shown('Kai'), 'Dino Boy');
    expect(s.shown('Sam'), 'Sammy'); // on the lock screen
    expect(s.shown('Zoe'), 'Zoe');
    expect(s.shown(null), isNull);
    expect(s.tabletPerson, 'Kai'); // Bob's idea of who it is does not change
    s.client = null;
    s.dispose();
  });

  test(
    'on a personal device the nickname kept on Bob wins over a local name',
    () {
      final s = AppState(autoConnect: false)
        ..me = {
          'person': 'Adam',
          'owner': true,
          'profile': null,
          'nickname': 'Boss',
        };
      expect(s.userName, 'Boss');
      s.me = {
        'person': 'Adam',
        'owner': true,
        'profile': null,
        'nickname': null,
      };
      expect(s.userName, isNull);
      s.dispose();
    },
  );

  testWidgets('the lock screen shows nicknames but switches in by real name', (
    t,
  ) async {
    final s = AppState(autoConnect: false)
      ..me = lockedMe()
      ..tabletPeople = ['adam', 'Kai']
      ..tabletNicknames = {'Kai': 'Dino Boy'};
    await t.pumpWidget(
      ChangeNotifierProvider.value(
        value: s,
        child: const MaterialApp(home: Scaffold(body: LockScreen())),
      ),
    );
    expect(find.text('Dino Boy'), findsOneWidget);
    expect(find.text('Kai'), findsNothing);
    await t.tap(find.byKey(const Key('person-Kai'))); // keyed by the real name
    await t.pumpAndSettle();
    expect(find.text('Hi Dino Boy'), findsOneWidget);
    s.dispose();
  });
}
