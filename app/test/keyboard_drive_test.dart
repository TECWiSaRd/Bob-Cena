import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/home_screen.dart';
import 'package:bob_app/src/widgets.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'toggles_test.dart' show FakeBob, stateWith;

class Driven extends FakeBob {
  final moves = <(double, double)>[];
  @override
  Future<void> drive(double left, double right) async =>
      moves.add((left, right));
}

/// Does W move Bob right now?
Future<bool> keysWork(WidgetTester tester, Driven bob) async {
  bob.moves.clear();
  await tester.sendKeyDownEvent(LogicalKeyboardKey.keyW);
  await tester.sendKeyUpEvent(LogicalKeyboardKey.keyW);
  await tester.pump();
  return bob.moves.any((m) => m.$1 > 0 && m.$2 > 0);
}

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  Future<Driven> open(WidgetTester tester) async {
    tester.view.physicalSize = const Size(1366, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final bob = Driven();
    await tester.pumpWidget(
      ChangeNotifierProvider<AppState>.value(
        value: stateWith(bob),
        child: const MaterialApp(home: HomeScreen()),
      ),
    );
    await tester.pump();
    return bob;
  }

  Future<void> go(WidgetTester tester, String page) async {
    await tester.tap(find.byKey(Key('nav-$page')));
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pump(const Duration(milliseconds: 500));
  }

  String who() => '${FocusManager.instance.primaryFocus}';

  testWidgets('opened from the home page', (tester) async {
    final bob = await open(tester);
    await go(tester, 'drive');
    expect(await keysWork(tester, bob), isTrue, reason: who());
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('after another page was opened first', (tester) async {
    final bob = await open(tester);
    await go(tester, 'status');
    await go(tester, 'drive');
    expect(await keysWork(tester, bob), isTrue, reason: who());
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('after going away and coming back', (tester) async {
    final bob = await open(tester);
    await go(tester, 'drive');
    await go(tester, 'status');
    await go(tester, 'drive');
    expect(await keysWork(tester, bob), isTrue, reason: who());
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('after typing in the chat', (tester) async {
    final bob = await open(tester);
    await go(tester, 'chat');
    await tester.tap(find.byType(TextField).first);
    await tester.pump();
    await go(tester, 'drive');
    expect(await keysWork(tester, bob), isTrue, reason: who());
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a click on the page takes the keyboard back', (tester) async {
    final bob = await open(tester);
    tester.view.physicalSize = const Size(1000, 1600); // room for the stick too
    await go(tester, 'drive');
    for (final spot in [MjpegView, Joystick]) {
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump();
      expect(await keysWork(tester, bob), isFalse, reason: '$spot, before');
      await tester.tap(find.byType(spot));
      await tester.pump();
      expect(await keysWork(tester, bob), isTrue, reason: '$spot: ${who()}');
    }
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('after another app was in front', (tester) async {
    final bob = await open(tester);
    await go(tester, 'drive');
    for (final st in [AppLifecycleState.inactive, AppLifecycleState.resumed]) {
      tester.binding.handleAppLifecycleStateChanged(st);
      await tester.pump();
    }
    expect(await keysWork(tester, bob), isTrue, reason: who());
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('home and back to Drive', (tester) async {
    final bob = await open(tester);
    await go(tester, 'drive');
    await go(tester, 'status');
    await go(tester, 'status'); // the open page again: home
    await go(tester, 'drive');
    expect(await keysWork(tester, bob), isTrue, reason: who());
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('the keys do nothing on the other pages', (tester) async {
    final bob = await open(tester);
    await go(tester, 'drive');
    for (final page in ['status', 'chat', 'more']) {
      await go(tester, page);
      expect(await keysWork(tester, bob), isFalse, reason: page);
    }
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('leaving the page with a key held down stops him', (
    tester,
  ) async {
    final bob = await open(tester);
    await go(tester, 'status');
    await go(tester, 'drive');
    await tester.sendKeyDownEvent(LogicalKeyboardKey.keyW);
    expect(bob.moves.last.$1, greaterThan(0));
    await go(tester, 'status');
    expect(bob.moves.last, (0.0, 0.0));
    final n = bob.moves.length;
    await tester.pump(const Duration(seconds: 1));
    expect(bob.moves.length, n);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.keyW);
    await tester.pumpWidget(const SizedBox());
  });
}
