// Self-driving suggestions: the switch, the GNM/ViNT toggle and the route, and who sees them.
import 'dart:typed_data';

import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/self_drive_card.dart';
import 'package:bob_app/src/tabs.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

class _Bob extends BobClient {
  _Bob(this.sd) : super(host: 'x', port: 1);
  final sent = <String>[];
  Map<String, dynamic>? sd;
  bool away = false;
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
}) => {
  'on': on,
  'model': 'gnm',
  'models': {'gnm': 'GNM', 'vint': 'ViNT'},
  'route': route,
  'routes': ['2026-12-21_090000', '2026-12-20_101500'],
  'connected': connected,
  'suggestion': suggestion,
};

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
