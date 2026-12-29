// The app's own driving code against the REAL Python server, over a connection that can be made slow or stopped. This is how Bob came to drive
// on for ten seconds after the stick was let go (December 2026): moves piled up in a phone's connection, then all arrived.
//
//   BOB_PYTHON=/path/to/python flutter test test/slow_connection_test.dart
import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/drive_sender.dart';
import 'package:bob_app/src/profile.dart';
import 'package:flutter_test/flutter_test.dart';

import 'against_python_test.dart' show PyServer;

/// Passes everything on to Bob's server, after [delay], and nothing at all while [stalled].
class SlowRoad {
  SlowRoad(this.port);
  final int port;
  Duration delay = Duration.zero;
  Completer<void>? stalled;
  Duration _trickle = Duration.zero;
  int _turn = 0;
  late ServerSocket _in;
  final _sockets = <Socket>[];

  static Future<SlowRoad> to(int port) async {
    final r = SlowRoad(port);
    r._in = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
    r._in.listen((a) async {
      final Socket b;
      try {
        b = await Socket.connect('127.0.0.1', port);
      } catch (_) {
        return a.destroy();
      }
      r._sockets.addAll([a, b]);
      r._pass(a, b);
      r._pass(b, a);
    });
    return r;
  }

  int get port2 => _in.port;

  void _pass(Socket from, Socket to) {
    var last = Future<void>.value();
    from.listen(
      (Uint8List data) {
        final wait = Future<void>.delayed(delay); // measured from when it came
        last = last.then((_) async {
          await wait;
          while (stalled != null) {
            await stalled!.future;
            await Future<void>.delayed(_trickle * _turn++); // one after another
          }
          try {
            to.add(data);
          } catch (_) {}
        });
      },
      onDone: () => last.then((_) => to.destroy()),
      onError: (_) => to.destroy(),
    );
    to.done.ignore();
  }

  /// Let everything through again, each connection [trickle] after the one before.
  void go({Duration trickle = Duration.zero}) {
    _trickle = trickle;
    _turn = 0;
    final s = stalled;
    stalled = null;
    s?.complete();
  }

  Future<void> close() async {
    go();
    await _in.close();
    for (final s in _sockets) {
      s.destroy();
    }
  }
}

void main() {
  late Directory dir;
  late PyServer py;
  late SlowRoad road;
  late BobClient bob;

  setUpAll(() async {
    dir = Directory.systemTemp.createTempSync('bobSlow');
    py = await PyServer.start(dir);
    final p = await BobClient(
      host: '127.0.0.1',
      port: py.port,
    ).pair(await py.code(), 'Phone');
    road = await SlowRoad.to(py.port);
    bob = BobClient.fromProfile(
      BobProfile(
        name: p.name,
        host: '127.0.0.1',
        port: road.port2,
        fingerprint: p.fingerprint,
        token: p.token,
        device: p.device,
      ),
    );
    await bob.status();
  });
  tearDownAll(() async {
    bob.close();
    await road.close();
    await py.stop();
    dir.deleteSync(recursive: true);
  });

  /// Holds the stick for a while as the Drive page does, lets go, waits, and gives (moves obeyed in that time, how many seconds after
  /// letting go the last one was obeyed).
  Future<(int, double)> holdTheStick({
    required Duration hold,
    void Function()? halfway,
    void Function()? afterwards,
    Duration then = const Duration(milliseconds: 2500),
    Future<void> Function()? sends, // (instead of the stick)
  }) async {
    final before = ((await py.ask('handled'))['moved_at'] as List).length;
    void quietly(Future<void> f) => unawaited(f.catchError((Object _) {}));
    final send = sends ?? () => bob.drive(0.5, 0.5);
    quietly(send());
    final t = Timer.periodic(
      const Duration(milliseconds: 250),
      (_) => quietly(send()),
    );
    await Future<void>.delayed(hold ~/ 2);
    halfway?.call();
    await Future<void>.delayed(hold ~/ 2);
    t.cancel();
    final letGo = (await py.ask('handled'))['clock'] as double;
    quietly(bob.drive(0, 0));
    await Future<void>.delayed(const Duration(milliseconds: 100));
    afterwards?.call();
    await Future<void>.delayed(then);
    final moved = ((await py.ask('handled'))['moved_at'] as List)
        .cast<double>()
        .skip(before)
        .toList();
    return (moved.length, moved.isEmpty ? -1.0 : moved.last - letGo);
  }

  test('an ordinary phone connection still drives him', () async {
    road.delay = const Duration(milliseconds: 60);
    final (moves, late) = await holdTheStick(
      hold: const Duration(seconds: 2),
      then: const Duration(milliseconds: 800),
    );
    expect(moves, greaterThanOrEqualTo(5));
    expect(late, lessThan(0.7));
  });

  test('a connection that stops, then lets everything through bit by bit, '
      'does not drive him on after the stick was let go', () async {
    road.delay = const Duration(milliseconds: 30);
    final (moves, late) = await holdTheStick(
      hold: const Duration(seconds: 4),
      halfway: () => road.stalled = Completer(),
      afterwards: () => road.go(trickle: const Duration(milliseconds: 300)),
      then: const Duration(seconds: 5),
    );
    expect(moves, greaterThan(0)); // he drove before it stopped...
    // ...and at most on a move sent just before letting go: 0.7 s is as old as Bob takes.
    expect(late, lessThan(0.75));
    expect(((await py.ask('handled'))['moves'] as List).last, 'stop');
  });

  test('"Hold to let him drive" obeys the same rules', () async {
    road.delay = const Duration(milliseconds: 30);
    final press = bob.driving.newPress();
    final (moves, late) = await holdTheStick(
      sends: () => bob.driving.along(press),
      hold: const Duration(seconds: 3),
      halfway: () => road.stalled = Completer(),
      afterwards: () => road.go(trickle: const Duration(milliseconds: 300)),
      then: const Duration(seconds: 4),
    );
    expect(moves, greaterThan(3));
    expect(late, lessThan(0.75));
    final all = (await py.ask('handled'))['moves'] as List;
    expect(all.last, 'stop');
    expect(all.where((m) => m is List && m.first == 'self').length, moves);
  });

  test('when he stops by himself, the app hears why', () async {
    road.delay = const Duration(milliseconds: 30);
    final said = <(int, String)>[];
    bob.driving.onOver = (press, why) => said.add((press, why));
    final press = bob.driving.newPress();
    await bob.driving.along(press);
    expect(said, isEmpty);
    await py.ask("self-stops he doesn't recognise this place");
    await bob.driving.along(press);
    expect(said, [(press, "he doesn't recognise this place")]);
    await py.ask('self-stops');
    await bob.driving.stop();
    bob.driving.onOver = null;
  });

  test(
    'a very slow connection does not drive him at all, and says so',
    () async {
      road.delay = const Duration(milliseconds: 800); // each way
      final (moves, _) = await holdTheStick(hold: const Duration(seconds: 4));
      expect(moves, 0);
      expect(bob.driving.trouble, DriveTrouble.slow);
      road.delay = Duration.zero;
    },
  );
}
