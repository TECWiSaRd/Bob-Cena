import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/home_screen.dart';
import 'package:bob_app/src/tabs.dart';
import 'package:bob_app/src/widgets.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

const half = {
  'percent': 63,
  'charging': false,
  'plugged': false,
  'full': false,
  'minutes': 190,
  'low': false,
};

Future<AppState> show(
  WidgetTester tester,
  Widget page,
  Object? battery, {
  String? room,
}) async {
  tester.view.physicalSize = const Size(1366, 1400);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  final s = AppState(autoConnect: false)
    ..online = true
    ..status = {
      'mode': 'PAUSED',
      'camera': 'on',
      'cost': 0.1,
      'usage': {'today': 0.5, 'all': 3.25},
      'vitals': {'temp_c': 51.2, 'load': 0.4, 'mem_mb': 2000},
      'battery': battery,
      'room': room,
    };
  await tester.pumpWidget(
    ChangeNotifierProvider<AppState>.value(
      value: s,
      child: MaterialApp(home: Scaffold(body: page)),
    ),
  );
  await tester.pump();
  return s;
}

void main() {
  test('the battery in words', () {
    expect(batteryText(null), isNull);
    expect(batteryText('nonsense'), isNull);
    expect(batteryText(half), 'battery 63%');
    expect(batteryText({...half, 'charging': true}), 'battery 63% charging');
    expect(
      batteryText({...half, 'percent': 100, 'charging': true, 'full': true}),
      'battery 100% full',
    );
    expect(batteryText({...half, 'percent': null}), 'battery ?');
    expect(batteryLow(half), isFalse);
    expect(batteryLow({...half, 'low': true}), isTrue);
    expect(batteryLow({...half, 'percent': null}), isTrue);
    expect(batteryLow(null), isFalse);
  });

  testWidgets('the status page shows it, in red when it is low', (
    tester,
  ) async {
    await show(tester, const StatusTab(), half);
    expect(
      tester
          .widget<StatChip>(find.widgetWithText(StatChip, 'battery 63%'))
          .color,
      isNull,
    );
    await show(tester, const StatusTab(), {
      ...half,
      'percent': 12,
      'low': true,
    });
    expect(
      tester
          .widget<StatChip>(find.widgetWithText(StatChip, 'battery 12%'))
          .color,
      isNotNull,
    );
  });

  testWidgets('the first screen shows it, also when he knows his room', (
    tester,
  ) async {
    await show(tester, const HomeScreen(), half);
    expect(find.text('battery 63%'), findsWidgets);
    await show(tester, const HomeScreen(), half, room: 'Kitchen');
    expect(find.text('51 °C · battery 63%'), findsOneWidget);
  });

  testWidgets('without a battery board nothing about one is shown', (
    tester,
  ) async {
    await show(tester, const StatusTab(), null);
    expect(find.textContaining('battery'), findsNothing);
    expect(find.text('51 °C'), findsOneWidget);
  });
}
