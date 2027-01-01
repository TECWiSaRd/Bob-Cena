// Self-driving: the switch, who finds the way and the route, who sees them, and the button that lets him drive himself while it is held.
import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/drive_sender.dart';
import 'package:bob_app/src/self_drive_card.dart';
import 'package:bob_app/src/tabs.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

class _Bob extends BobClient {
  _Bob(this.sd) : super(host: 'x', port: 1);
  final sent = <String>[];
  Map<String, dynamic>? sd;
  bool away = false;

  final moves = <Map<String, dynamic>>[]; // what was sent to the wheels
  Map<String, dynamic> reply = {}; // to "he may drive himself"
  @override
  // ignore: overridden_fields
  late final DriveSender driving = DriveSender((body, _) async {
    moves.add(body);
    return body.containsKey('self') ? {...reply} : {};
  });

  /// Each message as the press it was for, or null for a stop.
  List<int?> get presses => [for (final m in moves) m['self'] as int?];

  @override
  Future<String> command(String text) async {
    if (away) throw Exception('gone');
    sent.add(text);
    final w = text.split(' ');
    if (w[1] == 'on' || w[1] == 'off') sd = {...?sd, 'on': w[1] == 'on'};
    if (w[1] == 'model' || w[1] == 'route') sd = {...?sd, w[1]: w[2]};
    return '';
  }

  @override
  Future<Map<String, dynamic>> status() async => {
    'mode': 'PAUSED',
    'selfdrive': sd,
  };
  @override
  Stream<Uint8List> video() => const Stream.empty();
}

Map<String, dynamic> selfDrive({
  bool on = false,
  String route = '2026-12-20_101500',
  Map<String, dynamic>? suggestion,
  bool connected = true,
  String model = 'gnm',
  Map<String, dynamic> more = const {},
}) => {
  'on': on,
  'model': model,
  'models': {'memory': 'Memory', 'gnm': 'GNM', 'vint': 'ViNT'},
  'route': route,
  'routes': ['2026-12-21_090000', '2026-12-20_101500'],
  'connected': connected,
  'suggestion': suggestion,
  ...more,
};

/// Memory is on, and the owner lets him drive himself.
Map<String, dynamic> letsHim([Map<String, dynamic> more = const {}]) =>
    selfDrive(on: true, model: 'memory', more: {'steer': true, ...more});

const button = Key('self-drive-hold');
Finder get reason => find.byKey(const Key('self-drive-stopped'));

Future<(AppState, _Bob)> start(
  WidgetTester t,
  Map<String, dynamic>? sd, {
  bool owner = true,
}) async {
  final bob = _Bob(sd);
  final s = AppState(autoConnect: false)
    ..online = true
    ..client = bob
    ..me = {'person': owner ? 'adam' : 'Kai', 'owner': owner, 'profile': null}
    ..status = {'mode': 'PAUSED', 'selfdrive': sd};
  addTearDown(() => s.client = null);
  await t.pumpWidget(
    ChangeNotifierProvider.value(
      value: s,
      child: const MaterialApp(
        home: Scaffold(body: SingleChildScrollView(child: SelfDriveCard())),
      ),
    ),
  );
  return (s, bob);
}

void main() {
  testWidgets('says how many drives he knows the way from', (t) async {
    for (final (n, shown) in [
      (0, false),
      (1, false),
      (3, true),
      (null, false),
    ]) {
      await start(t, letsHim({'drives': n}));
      expect(
        find.text('He knows this way from 3 drives.'),
        shown ? findsOneWidget : findsNothing,
      );
      await t.pumpWidget(const SizedBox());
    }
  });

  testWidgets('says which route tag has been moved', (t) async {
    for (final moved in [
      [102],
      <int>[],
      null,
    ]) {
      await start(
        t,
        letsHim({
          'on': true,
          'suggestion': {
            'left': 0.3,
            'right': 0.3,
            'at': 3,
            'of': 20,
            'words': 'straight on',
            'moved': moved,
          },
        }),
      );
      expect(find.textContaining('Place 3 of 20'), findsOneWidget);
      expect(
        find.textContaining('Route tag 102 has been moved'),
        moved?.isNotEmpty ?? false ? findsOneWidget : findsNothing,
      );
      await t.pumpWidget(const SizedBox());
    }
  });

  testWidgets('one tap switches between GNM and ViNT, while it runs', (
    t,
  ) async {
    final (s, bob) = await start(t, selfDrive(on: true));
    await t.tap(find.text('ViNT'));
    await t.pump(const Duration(seconds: 1));
    await t.tap(find.text('GNM'));
    await t.pump(const Duration(seconds: 1));
    expect(bob.sent, ['/selfdrive model vint', '/selfdrive model gnm']);
    expect(s.selfDrive!['on'], isTrue);
  });

  testWidgets('the switch, and picking a route', (t) async {
    final (s, bob) = await start(t, selfDrive());
    await t.tap(find.byKey(const Key('self-drive-on')));
    await t.pump(const Duration(seconds: 1));
    expect(s.selfDrive!['on'], isTrue);
    await t.tap(find.byKey(const Key('self-drive-route')));
    await t.pumpAndSettle();
    await t.tap(find.text('2026-12-21 at 09:00:00').last);
    await t.pumpAndSettle();
    expect(bob.sent, ['/selfdrive on', '/selfdrive route 2026-12-21_090000']);
  });

  testWidgets('it says whether the chosen drive makes a good route', (t) async {
    Map<String, dynamic> checked(String verdict, String text) => selfDrive(
      model: 'memory',
      more: {
        'checks': {'2026-12-20_101500': verdict, '2026-12-21_090000': 'good'},
        'check': {'verdict': verdict, 'text': text},
      },
    );
    final (s, _) = await start(t, checked('checking', ''));
    expect(find.text('Looking through this drive...'), findsOneWidget);
    s
      ..status = {
        'selfdrive': checked('again', 'places 9 to 24: he turned on the spot'),
      }
      ..notifyListeners();
    await t.pump();
    expect(find.textContaining('he turned on the spot'), findsOneWidget);
    expect(find.text('2026-12-20 at 10:15:00 (record again)'), findsOneWidget);
    await t.tap(find.byKey(const Key('self-drive-route')));
    await t.pumpAndSettle();
    expect(find.text('2026-12-21 at 09:00:00 (good)'), findsWidgets);
    expect(t.takeException(), isNull);
  });

  testWidgets('without a route it cannot be switched on', (t) async {
    final (_, bob) = await start(t, selfDrive(route: ''));
    await t.tap(find.byKey(const Key('self-drive-on')));
    await t.pump();
    expect(bob.sent, isEmpty);
    expect(find.text('Choose a recorded drive as the route'), findsOneWidget);
  });

  testWidgets('it shows what the model would do, and says it is only that', (
    t,
  ) async {
    await start(
      t,
      selfDrive(
        on: true,
        suggestion: {
          'model': 'gnm',
          'left': 0.3,
          'right': 0.6,
          'at': 4,
          'of': 20,
          'words': 'a little left',
        },
      ),
    );
    expect(find.textContaining('GNM says: a little left'), findsOneWidget);
    expect(find.textContaining('Place 4 of 20'), findsOneWidget);
    expect(find.textContaining("can't move Bob"), findsOneWidget);
    final arrow = t.widget<Transform>(
      find.descendant(
        of: find.byKey(const Key('self-drive-now')),
        matching: find.byType(Transform),
      ),
    );
    expect(arrow.transform.entry(1, 0), lessThan(0)); // tipped to the left
  });

  testWidgets('it says when no driving computer is there', (t) async {
    await start(t, selfDrive(on: true, connected: false));
    expect(find.textContaining('No driving computer'), findsOneWidget);
  });

  testWidgets('a friend sees it only while it is on, and can switch it off', (
    t,
  ) async {
    await start(t, selfDrive(), owner: false);
    expect(find.byKey(const Key('self-drive')), findsNothing);
    final (_, bob) = await start(t, selfDrive(on: true), owner: false);
    await t.pump();
    expect(find.byKey(const Key('self-drive-model')), findsNothing);
    expect(find.byKey(const Key('self-drive-route')), findsNothing);
    await t.tap(find.byKey(const Key('self-drive-on')));
    await t.pump(const Duration(seconds: 1));
    expect(bob.sent, ['/selfdrive off']);
    expect(find.byKey(const Key('self-drive')), findsNothing);
  });

  testWidgets('a Bob without it shows nothing', (t) async {
    await start(t, null);
    expect(find.byKey(const Key('self-drive')), findsNothing);
  });

  testWidgets('the switch goes back when Bob cannot be reached', (t) async {
    final (s, bob) = await start(t, selfDrive());
    bob.away = true;
    await t.tap(find.byKey(const Key('self-drive-on')));
    await t.pump(const Duration(seconds: 1));
    expect(s.selfDrive!['on'], isFalse);
  });

  testWidgets('it says why Memory has nothing to say', (t) async {
    await start(
      t,
      selfDrive(
        on: true,
        model: 'memory',
        more: {'note': 'he is learning the route'},
      ),
    );
    expect(find.text('He is learning the route.'), findsOneWidget);
    expect(find.textContaining('unless you allow it'), findsOneWidget);
    expect(find.byKey(button), findsNothing);
  });

  group('the button', () {
    testWidgets('is there only when he may drive himself', (t) async {
      final (s, _) = await start(t, letsHim());
      expect(find.byKey(button), findsOneWidget);
      expect(find.textContaining('stay next to him'), findsOneWidget);
      void now(Map<String, dynamic> sd) {
        s.status = {'selfdrive': sd};
        s.notifyListeners();
      }

      now({...letsHim(), 'on': false});
      await t.pump();
      expect(find.byKey(button), findsNothing);
      now({...letsHim(), 'steer': false});
      await t.pump();
      expect(find.byKey(button), findsNothing);
      s.me = {
        'person': 'Kai',
        'owner': false,
        'profile': {
          'commands': ['*'],
          'deny': ['drive'],
        },
      };
      now(letsHim());
      await t.pump();
      expect(find.byKey(const Key('self-drive')), findsOneWidget);
      expect(find.byKey(button), findsNothing);
    });

    testWidgets('he drives while it is held, and stops when it is let go', (
      t,
    ) async {
      final (_, bob) = await start(t, letsHim());
      final g = await t.startGesture(t.getCenter(find.byKey(button)));
      await t.pump();
      expect(bob.presses, [1]); // at once
      expect(find.text('Let go to stop'), findsOneWidget);
      await t.pump(const Duration(milliseconds: 250));
      await t.pump(const Duration(milliseconds: 250));
      expect(bob.presses, [1, 1, 1]);
      await g.up();
      expect(bob.presses, [1, 1, 1, null]); // at once too
      await t.pump(const Duration(seconds: 1));
      expect(bob.moves.length, 4);
      expect(find.text('Hold to let him drive'), findsOneWidget);
      final again = await t.startGesture(t.getCenter(find.byKey(button)));
      await t.pump();
      expect(bob.presses.last, 2); // a press of its own
      await again.cancel();
      expect(bob.presses.last, isNull);
      await t.pump();
    });

    testWidgets(
      'when he stops by himself it says why, and that press is over',
      (t) async {
        final (_, bob) = await start(t, letsHim());
        final g = await t.startGesture(t.getCenter(find.byKey(button)));
        await t.pump();
        bob.reply = {'over': "he doesn't recognise this place"};
        await t.pump(const Duration(milliseconds: 250));
        await t.pump();
        expect(
          find.text(
            "He stopped: he doesn't recognise this place. You can let go.",
          ),
          findsOneWidget,
        );
        bob.reply = {};
        await t.pump(const Duration(seconds: 1));
        expect(bob.presses, [1, 1]); // the finger is still there, and he waits
        await g.up();
        await t.pump();
        // No stop either: somebody else may be driving him by now.
        expect(bob.presses, [1, 1]);
        expect(t.widget<Text>(reason).data, isNot(contains('let go')));
        final again = await t.startGesture(t.getCenter(find.byKey(button)));
        await t.pump();
        expect(bob.presses.last, 2);
        expect(reason, findsNothing);
        await again.up();
        await t.pump();
      },
    );

    testWidgets('the screen stays on while it is held, and only then', (
      t,
    ) async {
      final said = <Object?>[];
      const screen = MethodChannel('bob/screen');
      final phone = t.binding.defaultBinaryMessenger;
      phone.setMockMethodCallHandler(screen, (c) async {
        said.add(c.arguments);
        return null;
      });
      addTearDown(() => phone.setMockMethodCallHandler(screen, null));
      final (_, bob) = await start(t, letsHim());
      final one = await t.startGesture(t.getCenter(find.byKey(button)));
      await t.pump(const Duration(milliseconds: 600));
      expect(said, [true]);
      await one.up();
      await t.pump();
      expect(said, [true, false]);
      bob.reply = {'over': 'he is lost'};
      final two = await t.startGesture(t.getCenter(find.byKey(button)));
      await t.pump();
      expect(said, [true, false, true, false]);
      await two.up();
      await t.pump();
    });

    testWidgets('leaving the page lets go', (t) async {
      final (_, bob) = await start(t, letsHim());
      await t.startGesture(t.getCenter(find.byKey(button)));
      await t.pump();
      await t.pumpWidget(const SizedBox());
      expect(bob.presses, [1, null]);
      await t.pump(const Duration(seconds: 1));
      expect(bob.moves.length, 2);
    });

    testWidgets('leaving the app lets go, and coming back does not go on', (
      t,
    ) async {
      final (_, bob) = await start(t, letsHim());
      final g = await t.startGesture(t.getCenter(find.byKey(button)));
      await t.pump();
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      expect(bob.presses, [1, null]);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await t.pump(const Duration(seconds: 1));
      expect(bob.moves.length, 2); // the finger is still there
      await g.up();
      await t.pump();
      expect(bob.moves.length, 2);
    });

    testWidgets('only the first finger counts', (t) async {
      final (_, bob) = await start(t, letsHim());
      final at = t.getCenter(find.byKey(button));
      final one = await t.startGesture(at, pointer: 7);
      final two = await t.startGesture(at + const Offset(30, 0), pointer: 8);
      await t.pump();
      await two.up();
      await t.pump(const Duration(milliseconds: 250));
      expect(bob.presses, [1, 1]);
      await one.up();
      expect(bob.presses, [1, 1, null]);
      await t.pump();
    });

    testWidgets('a thumb that moves does not scroll the page away', (t) async {
      t.view.physicalSize = const Size(400, 200); // too small to show it all
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      final (_, bob) = await start(t, letsHim());
      await t.ensureVisible(find.byKey(button));
      await t.pump();
      final before = t.getCenter(find.byKey(button));
      final g = await t.startGesture(before);
      for (var i = 0; i < 5; i++) {
        await g.moveBy(const Offset(0, 20));
      }
      await t.pump();
      expect(t.getCenter(find.byKey(button)), before);
      expect(bob.presses, [1]);
      await g.up();
      await t.pump();
    });

    testWidgets('it says when somebody else is holding it, and why he stopped', (
      t,
    ) async {
      final (s, _) = await start(t, letsHim({'holding': true}));
      expect(find.textContaining('Somebody else'), findsOneWidget);
      void now(Map<String, dynamic> more) {
        s.status = {'selfdrive': letsHim(more)};
        s.notifyListeners();
      }

      now({'holding': false, 'stopped': 'this is the end of the route'});
      await t.pump();
      expect(
        find.text('He stopped: this is the end of the route.'),
        findsOneWidget,
      );
      // His news is a moment old: just after letting go it can still be about our own press.
      now({'holding': false});
      await t.pump();
      final g = await t.startGesture(t.getCenter(find.byKey(button)));
      now({'holding': true});
      await t.pump();
      await g.up();
      await t.pump();
      expect(reason, findsNothing);
      now({'holding': false});
      await t.pump();
      now({'holding': true});
      await t.pump();
      expect(find.textContaining('Somebody else'), findsOneWidget);
    });

    testWidgets('without Wi-Fi it does nothing, and says so', (t) async {
      final (s, bob) = await start(t, letsHim());
      s.online = false;
      s.notifyListeners();
      await t.pump();
      expect(find.textContaining('This needs Wi-Fi'), findsOneWidget);
      final g = await t.startGesture(t.getCenter(find.byKey(button)));
      await t.pump(const Duration(seconds: 1));
      await g.up();
      expect(bob.moves, isEmpty);
    });

    testWidgets('a press does not carry over to another connection', (t) async {
      final (s, bob) = await start(t, letsHim());
      final g = await t.startGesture(t.getCenter(find.byKey(button)));
      await t.pump();
      final other = _Bob(letsHim());
      s.client = other;
      await t.pump(const Duration(seconds: 1));
      expect(find.textContaining('connected again'), findsOneWidget);
      await g.up();
      await t.pump();
      expect(bob.presses, [1]);
      expect(other.moves, isEmpty);
    });
  });

  testWidgets('it is on the Drive page', (t) async {
    t.view.physicalSize = const Size(700, 2400);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    final s = AppState(autoConnect: false)
      ..me = {'person': 'adam', 'owner': true}
      ..status = {'mode': 'PAUSED', 'selfdrive': selfDrive()};
    await t.pumpWidget(
      ChangeNotifierProvider.value(
        value: s,
        child: const MaterialApp(home: Scaffold(body: DriveTab())),
      ),
    );
    expect(find.byKey(const Key('self-drive')), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });

  test('recording names read as dates', () {
    expect(routeLabel('2026-12-20_101500'), '2026-12-20 at 10:15:00');
    expect(routeLabel('2026-12-20_101500-2'), '2026-12-20 at 10:15:00 (2)');
    expect(routeLabel('other'), 'other');
  });
}
