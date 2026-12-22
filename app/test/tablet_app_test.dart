// The shared tablet's screens: the lock screen with its profile picker and PIN pad, and what a locked tablet may do.
import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/lock_screen.dart';
import 'package:bob_app/src/profile.dart';
import 'package:shared_preferences/shared_preferences.dart';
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
    final s = AppState(autoConnect: false)
      ..me = lockedMe()
      ..online = true; // (offline it says it can't reach Bob instead)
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

  BobProfile tabletProfile({bool shared = true}) => BobProfile(
    name: 'Bob',
    host: 'x',
    port: 1,
    fingerprint: 'ab' * 32,
    token: 't',
    device: 'Kitchen tablet',
    shared: shared,
  );

  test('a profile remembers that it is a shared tablet', () {
    final p = tabletProfile();
    expect(BobProfile.fromJson(p.toJson())!.shared, isTrue);
    expect(
      BobProfile.fromJson(tabletProfile(shared: false).toJson())!.shared,
      isFalse,
    );
    expect(
      tabletProfile(shared: false).toJson().containsKey('shared'),
      isFalse,
    );
    expect(
      BobProfile.fromJson({...p.toJson()}..remove('shared'))!.shared,
      isFalse,
    ); // paired before this existed
    expect(p.copyWith(shared: false).shared, isFalse);
    expect(p.copyWith(user: 'x').shared, isTrue);
  });

  test(
    'a shared tablet that cannot reach Bob stays locked instead of turning personal',
    () {
      final s = AppState(autoConnect: false)..profile = tabletProfile();
      expect(s.me, isNull); // Bob has not answered
      expect(s.sharedTablet, isTrue);
      expect(s.locked, isTrue);
      expect(
        s.userName,
        isNull,
      ); // not a name left over from the tablet's own settings
      expect(s.mayChat, isFalse);
      for (final w in ['say', 'drive', 'sleep', 'shutdown']) {
        expect(s.may(w), isFalse, reason: w);
      }
      expect(s.may('estop'), isTrue);
      s.dispose();
    },
  );

  test('a personal device is unaffected when Bob cannot be reached', () {
    final s = AppState(autoConnect: false)
      ..profile = tabletProfile(shared: false);
    expect(s.sharedTablet, isFalse);
    expect(s.locked, isFalse);
    expect(s.may('say'), isTrue);
    s.dispose();
  });

  test(
    "once Bob answers, what he says wins over what the tablet remembered",
    () {
      final s = AppState(autoConnect: false)..profile = tabletProfile();
      s.me = {
        'person': 'Adam',
        'owner': true,
        'profile': null,
      }; // Bob says: not shared (any more)
      expect(s.sharedTablet, isFalse);
      expect(s.locked, isFalse);
      s.dispose();
    },
  );

  test('the tablet keeps its memory in step with Bob', () async {
    SharedPreferences.setMockInitialValues({});
    final answers = <Map<String, dynamic>>[
      {
        'person': null,
        'owner': false,
        'profile': null,
        'shared': true,
        'locked': true,
        'lock_after': 300,
      },
      {'person': 'Adam', 'owner': true, 'profile': null},
    ];
    final s = AppState(autoConnect: false);
    final p = tabletProfile(
      shared: false,
    ); // an older pairing: it never recorded that it is shared
    s.profile = p;
    s.profiles = [p];
    s.client = _AnswersMe(answers);
    await s.refreshMe();
    await Future<void>.delayed(Duration.zero);
    expect(s.profile!.shared, isTrue); // learned, and saved
    expect(s.profiles.single.shared, isTrue);
    await s.refreshMe();
    await Future<void>.delayed(Duration.zero);
    expect(
      s.profile!.shared,
      isFalse,
    ); // /devices share NAME off: personal again
    s.client = null;
    s.dispose();
  });

  test('a renamed Bob shows his new name, and the pairing is kept', () async {
    final answers = [
      {
        'person': null,
        'owner': false,
        'shared': true,
        'locked': true,
        'robot': 'Bob',
      },
      {
        'person': null,
        'owner': false,
        'shared': true,
        'locked': true,
        'robot': '  ',
      },
      {'person': null, 'owner': false, 'shared': true, 'locked': true},
    ];
    final s = AppState(autoConnect: false);
    final p = BobProfile(
      name: 'Lyra', // the name he had when the tablet paired
      host: '100.125.163.15',
      port: 8443,
      fingerprint: 'ab' * 32,
      token: 'tok',
      device: 'Tablet',
      shared: true,
    );
    s.profile = p;
    s.profiles = [p];
    s.client = _AnswersMe(answers);
    await s.refreshMe();
    await Future<void>.delayed(Duration.zero);
    expect(s.robotName, 'Bob');
    expect(s.profiles.single.name, 'Bob'); // saved, so it stays after a restart
    expect(s.profile!.token, 'tok');
    expect(s.profile!.host, '100.125.163.15');
    for (var i = 0; i < 2; i++) {
      await s
          .refreshMe(); // a blank or missing name (an older Bob) changes nothing
      await Future<void>.delayed(Duration.zero);
      expect(s.robotName, 'Bob');
    }
    s.client = null;
    s.dispose();
  });

  testWidgets('the lock screen says so plainly when Bob cannot be reached', (
    t,
  ) async {
    final s = AppState(autoConnect: false)..profile = tabletProfile();
    await t.pumpWidget(
      ChangeNotifierProvider.value(
        value: s,
        child: const MaterialApp(home: Scaffold(body: LockScreen())),
      ),
    );
    expect(find.byKey(const Key('lock-offline')), findsOneWidget);
    expect(find.byKey(const Key('lock-retry')), findsOneWidget);
    expect(
      find.byKey(const Key('no-pins')),
      findsNothing,
    ); // not the misleading "nobody has a PIN"
    expect(find.textContaining("Can't reach Bob right now"), findsOneWidget);
    expect(
      find.textContaining('stop him at the robot'),
      findsOneWidget,
    ); // the button can't reach him either: never claim it works
    s.online = true;
    s.notifyListeners();
    await t.pump();
    expect(find.byKey(const Key('lock-offline')), findsNothing);
    expect(
      find.byKey(const Key('no-pins')),
      findsOneWidget,
    ); // online, and truly nobody has one
    s.dispose();
  });
}

class _AnswersMe extends BobClient {
  _AnswersMe(this.answers) : super(host: 'x', port: 1);
  final List<Map<String, dynamic>> answers;
  @override
  Future<Map<String, dynamic>> me() async => answers.removeAt(0);
  @override
  Future<Map<String, dynamic>> peopleInfo() async => {
    'people': [],
    'nicknames': {},
  };
}
