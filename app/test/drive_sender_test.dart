// Driving over a slow connection must not leave Bob driving after the stick is let go (DriveSender, and driveorder.py on his side).
// slow_connection_test.dart does the same with the real Python server.
import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/drive_sender.dart';
import 'package:bob_app/src/tabs.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

/// Bob's answers, given when the test says so.
class Post {
  final sent = <Map<String, dynamic>>[];
  final waiting = <Completer<Map<String, dynamic>>>[];
  Future<Map<String, dynamic>> call(Map<String, dynamic> body, Duration limit) {
    sent.add(body);
    waiting.add(Completer());
    return waiting.last.future;
  }

  Future<void> answer(int i, [Map<String, dynamic> reply = const {}]) async {
    waiting[i].complete({'output': '', ...reply});
    await Future<void>.delayed(Duration.zero);
  }

  List<double> get lefts => [for (final m in sent) m['left'] as double];
}

class _Slow extends BobClient {
  _Slow(this.reply) : super(host: 'x', port: 1);
  Map<String, dynamic> reply;
  @override
  // ignore: overridden_fields
  late final DriveSender driving = DriveSender((_, _) async => reply);
  @override
  Stream<Uint8List> video() => StreamController<Uint8List>().stream; // a picture that never arrives
}

void main() {
  group('sending', () {
    late Post post;
    late DriveSender d;
    setUp(() {
      post = Post();
      d = DriveSender(post.call);
    });

    test('one move at a time, and then only the newest', () async {
      for (var i = 1; i <= 9; i++) {
        unawaited(d.drive(i / 10, i / 10));
      }
      expect(post.lefts, [0.1]);
      await post.answer(0);
      expect(post.lefts, [0.1, 0.9]);
      await post.answer(1);
      expect(post.sent.length, 2);
      expect([for (final m in post.sent) m['n']], [1, 2]);
      expect(post.sent[0]['s'], post.sent[1]['s']);
    });

    test(
      'letting go is sent at once and drops the move that was waiting',
      () async {
        unawaited(d.drive(0.5, 0.5));
        unawaited(d.drive(0.6, 0.6));
        unawaited(d.drive(0, 0));
        expect(post.lefts, [0.5, 0]);
        expect(post.sent.last['n'], 2);
        await post.answer(0);
        expect(post.sent.length, 2); // 0.6 never goes
      },
    );

    test('two phones never share a run', () {
      unawaited(d.drive(1, 1));
      unawaited(DriveSender(post.call).drive(1, 1));
      expect(post.sent[0]['s'], isNot(post.sent[1]['s']));
      expect((post.sent[0]['s'] as String).length, 16);
    });

    test('when told to, it begins again with a new run', () async {
      unawaited(d.drive(1, 1));
      await post.answer(0, {'refused': 'restart'});
      unawaited(d.drive(1, 1));
      expect(post.sent[1]['n'], 1);
      expect(post.sent[1]['s'], isNot(post.sent[0]['s']));
    });

    test('letting him drive himself goes the same way', () async {
      final press = d.newPress();
      for (var i = 0; i < 5; i++) {
        unawaited(d.along(press));
      }
      expect(post.sent.length, 1); // one at a time
      expect(post.sent[0]['self'], press);
      expect(post.lefts, [0]); // to a Bob who doesn't know this, a stop
      expect(post.sent[0]['right'], 0);
      unawaited(d.stop());
      expect(post.sent.length, 2); // at once, and nothing after it
      expect(post.sent[1].containsKey('self'), isFalse);
      expect([for (final m in post.sent) m['n']], [1, 2]);
      await post.answer(0);
      expect(post.sent.length, 2);
      expect(d.newPress(), greaterThan(press));
    });

    test(
      'when he has stopped by himself, it says which press and why',
      () async {
        final said = <(int, String)>[];
        d.onOver = (press, why) => said.add((press, why));
        Future<void> hold(int press, Map<String, dynamic> reply) async {
          unawaited(d.along(press));
          await post.answer(post.waiting.length - 1, reply);
        }

        await hold(1, {});
        await hold(1, {'refused': 'late'});
        expect(said, isEmpty);
        await hold(1, {'over': 'he is lost'});
        expect(said, [(1, 'he is lost')]);
        // A new run would make Bob take the same press for a new one.
        await hold(2, {'refused': 'restart'});
        expect(said.length, 2);
        expect(said.last.$1, 2);
        unawaited(d.drive(1, 1)); // the stick has nothing to do with it
        await post.answer(post.waiting.length - 1, {'refused': 'restart'});
        expect(said.length, 2);
      },
    );

    test('an error does not stop the next move from being sent', () async {
      final first = d.drive(1, 1);
      post.waiting[0].completeError(const SocketException('gone'));
      await expectLater(first, throwsA(isA<SocketException>()));
      unawaited(d.drive(0.5, 0.5));
      expect(post.sent.length, 2);
    });

    test(
      'it says when the connection is too slow, until it is good again',
      () async {
        final said = <DriveTrouble>[];
        d.onChanged = () => said.add(d.trouble);
        Future<void> move(Map<String, dynamic> reply) async {
          unawaited(d.drive(1, 1));
          await post.answer(post.waiting.length - 1, reply);
        }

        await move({'refused': 'late'});
        await move({'refused': 'late'});
        await move({});
        expect(said, [DriveTrouble.slow]);
        for (var i = 0; i < 4; i++) {
          await move({});
        }
        expect(said, [DriveTrouble.slow, DriveTrouble.none]);
        final slow = d.drive(1, 1);
        post.waiting.last.completeError(TimeoutException('no answer'));
        await slow;
        expect(d.trouble, DriveTrouble.slow);
        await move({'refused': 'update'});
        expect(d.trouble, DriveTrouble.update);
      },
    );
  });

  group("Bob's clock", () {
    test('the quickest answer is the best guess', () {
      var t = 10.0;
      final c = BobClock(seconds: () => t);
      expect(c.now, isNull);
      c.heard(500.0); // took a while to get here
      t = 11;
      c.heard(501.3);
      t = 12;
      c.heard(501.9);
      expect(c.now, closeTo(502.3, 1e-9));
      c
        ..heard(null)
        ..heard('x')
        ..heard(double.nan);
      expect(c.now, closeTo(502.3, 1e-9));
    });

    test('old answers are forgotten, and all of them when Bob says so', () {
      var t = 0.0;
      final c = BobClock(seconds: () => t);
      c.heard(1000.0);
      t = 61;
      c.heard(1060.5); // his clock runs a little slower than ours
      expect(c.now, closeTo(1060.5, 1e-9));
      c.forget();
      expect(c.now, isNull);
    });
  });

  testWidgets('the Drive page explains why he is not moving', (t) async {
    await t.binding.setSurfaceSize(const Size(800, 2000));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final bob = _Slow({'refused': 'late'});
    final s = AppState(autoConnect: false)
      ..online = true
      ..client = bob
      ..me = {'person': 'adam', 'owner': true, 'profile': null};
    await t.pumpWidget(
      ChangeNotifierProvider.value(
        value: s,
        child: const MaterialApp(home: Scaffold(body: DriveTab())),
      ),
    );
    String hint() => t.widget<Text>(find.byKey(const Key('drive-hint'))).data!;
    expect(hint(), contains('stick'));
    await s.drive(0.5, 0.5);
    s.notifyListeners();
    await t.pump();
    expect(hint(), contains('too slow to drive safely'));
    bob.reply = {'refused': 'update'};
    await s.drive(0.5, 0.5);
    s.notifyListeners();
    await t.pump();
    expect(hint(), contains('newer version of this app'));
    await t.pumpWidget(const SizedBox());
  });
}
