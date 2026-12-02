// What the app shows each person: the "one Bob" switch, and hiding what their profile on Bob doesn't allow.
// profiles_vs_python_test.dart checks the same decisions word for word against Bob's own profile code.
import 'dart:async';
import 'dart:typed_data';

import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/home_screen.dart';
import 'package:bob_app/src/pair_screen.dart';
import 'package:bob_app/src/profile.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class FakeBob extends BobClient {
  FakeBob() : super(host: 'x', port: 1);
  final drives = <List<double>>[];
  @override
  Future<void> drive(double left, double right) async =>
      drives.add([left, right]);
  @override
  Future<Map<String, dynamic>> status() async => {
    'mode': 'AUTO',
    'auto': true,
    'rooms': [],
    'log': [],
    'usage': {},
    'vitals': {},
  };
  @override
  Stream<Uint8List> video() => StreamController<Uint8List>().stream;
}

BobProfile bob(String name, String fp) => BobProfile(
  name: name,
  host: 'h',
  port: 8443,
  fingerprint: fp * 64,
  token: 't',
  device: 'My Mac',
);

Map<String, dynamic> kai({
  List<String> deny = const [],
  List<String> commands = const ['*'],
  bool chat = true,
}) => {
  'person': 'Kai',
  'owner': false,
  'profile': {
    'name': 'kai',
    'owner': false,
    'commands': commands,
    'deny': deny,
    'max_speed': 0.3,
    'chat': chat,
    'daily_usd': 0,
  },
};

AppState stateWith(FakeBob c, {Map<String, dynamic>? me}) {
  final s = AppState(autoConnect: false);
  s.loading = false;
  s.profile = bob('Bob', 'a');
  s.profiles = [s.profile!];
  s.client = c;
  s.online = true;
  s.status = {
    'mode': 'AUTO',
    'auto': true,
    'follow': false,
    'sleep': false,
    'muted': false,
    'camera': 'on',
    'log': [],
    'rooms': [],
  };
  s.me = me;
  return s;
}

Future<void> open(WidgetTester tester, AppState s, String tab) async {
  tester.view.physicalSize = const Size(1366, 1200);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ChangeNotifierProvider<AppState>.value(
      value: s,
      child: const MaterialApp(home: HomeScreen()),
    ),
  );
  await tester.pump();
  await tester.tap(find.byKey(Key('nav-$tab')));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  group('what a profile allows', () {
    test('before Bob has said, and for the owner, everything is shown', () {
      final s = stateWith(FakeBob());
      expect(s.may('/shutdown'), isTrue);
      s.me = {
        'person': 'Adam',
        'owner': true,
        'profile': {
          'deny': ['shutdown'],
        },
      };
      expect(s.may('/shutdown'), isTrue);
    });

    test(
      'deny wins, a command list is all they get, and driving words all mean drive',
      () {
        final s = stateWith(FakeBob(), me: kai(deny: ['music', 'drive']));
        expect(s.may('/music pause'), isFalse);
        for (final w in ['drive', 'fwd', '/left 1', 'strafe', 'move']) {
          expect(s.may(w), isFalse, reason: w);
        }
        expect(s.may('/sleep on'), isTrue);
        s.me = kai(commands: ['say', 'dance']);
        expect(s.may('say'), isTrue);
        expect(s.may('sleep'), isFalse);
      },
    );

    test('the emergency stop, help and me always work', () {
      final s = stateWith(FakeBob(), me: kai(commands: []));
      for (final w in ['estop', 'stop', 'help', 'me']) {
        expect(s.may(w), isTrue, reason: w);
      }
    });

    test(
      'driving is not sent when it is not allowed, but stopping always is',
      () async {
        final c = FakeBob();
        final s = stateWith(c, me: kai(deny: ['drive']));
        await s.drive(0.5, 0.5);
        await s.drive(0, 0);
        expect(c.drives, [
          [0.0, 0.0],
        ]);
      },
    );

    testWidgets('switches they may not use are hidden, the rest stay', (
      tester,
    ) async {
      final s = stateWith(
        FakeBob(),
        me: kai(deny: ['sleep', 'pause', 'camera']),
      );
      await open(tester, s, 'more');
      expect(find.byKey(const Key('toggle-sleep')), findsNothing);
      expect(find.byKey(const Key('toggle-ai')), findsNothing);
      expect(find.byKey(const Key('toggle-camera')), findsNothing);
      expect(find.byKey(const Key('toggle-sound')), findsOneWidget);
      expect(find.byKey(const Key('toggle-estop')), findsOneWidget); // always
      expect(find.text('You are Kai'), findsOneWidget);
      s.dispose();
    });

    testWidgets('the drive page says when driving is not allowed', (
      tester,
    ) async {
      final s = stateWith(FakeBob(), me: kai(deny: ['drive']));
      await open(tester, s, 'drive');
      await tester.scrollUntilVisible(
        find.textContaining("Driving isn't allowed for you"),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      expect(
        find.textContaining("Driving isn't allowed for you"),
        findsOneWidget,
      );
      s.dispose();
    });

    testWidgets('the chat box says when talking to Claude is off', (
      tester,
    ) async {
      final s = stateWith(FakeBob(), me: kai(chat: false));
      await open(tester, s, 'chat');
      expect(
        find.textContaining('Talking to Claude is switched off'),
        findsOneWidget,
      );
      s.dispose();
    });
  });

  group('one Bob only', () {
    test('is remembered', () async {
      final s = AppState(autoConnect: false);
      await s.load();
      expect(s.oneBob, isFalse);
      await s.setOneBob(true);
      final again = AppState(autoConnect: false);
      await again.load();
      expect(again.oneBob, isTrue);
    });

    test('pairing a Bob replaces the one before', () async {
      final s = AppState(autoConnect: false);
      await s.load();
      await s.setProfile(bob('Bob', 'a'));
      await s.setOneBob(true);
      await s.setProfile(bob('Garage Bob', 'b'));
      expect(s.profiles.map((p) => p.name), ['Garage Bob']);
    });

    testWidgets('More hides the list of Bobs and the add button', (
      tester,
    ) async {
      final s = stateWith(FakeBob());
      s.profiles = [s.profile!, bob('Other', 'c')];
      await open(tester, s, 'more');
      expect(find.byKey(const Key('add-bob')), findsOneWidget);
      expect(find.text('Other'), findsOneWidget);
      await tester.tap(find.byKey(const Key('one-bob-setting')));
      await tester.pumpAndSettle();
      expect(s.oneBob, isTrue);
      expect(find.byKey(const Key('add-bob')), findsNothing);
      expect(find.text('Other'), findsNothing);
      s.dispose();
    });

    testWidgets('the first setup screen offers it, and only then', (
      tester,
    ) async {
      final s = AppState(autoConnect: false);
      s.loading = false;
      await tester.pumpWidget(
        ChangeNotifierProvider<AppState>.value(
          value: s,
          child: const MaterialApp(home: PairScreen()),
        ),
      );
      await tester.pump();
      expect(find.byKey(const Key('one-bob-toggle')), findsOneWidget);
      await tester.tap(find.byKey(const Key('one-bob-toggle')));
      await tester.pump();
      expect(s.oneBob, isTrue);
      s.profiles = [bob('Bob', 'a')];
      s.notifyListeners();
      await tester.pump();
      expect(
        find.byKey(const Key('one-bob-toggle')),
        findsNothing,
      ); // adding a second Bob: not the first setup
      s.dispose();
    });
  });
}
