import 'dart:async';
import 'dart:math';

/// Works out what Bob's clock says, from the "clock" in his replies.
///
/// A reply takes a moment to get here, so each one says a time that is already a little old: the one that was quickest is the best guess.
/// Only the last minute counts, because two clocks never run at quite the same speed.
class BobClock {
  BobClock({double Function()? seconds}) : _seconds = seconds ?? _sinceStart;

  static final Stopwatch _watch = Stopwatch()..start();
  static double _sinceStart() => _watch.elapsedMicroseconds / 1e6;

  static const _keepFor = 60.0;
  final double Function() _seconds;
  final List<(double at, double ahead)> _heard = [];

  void heard(Object? clock) {
    if (clock is! num || !clock.isFinite) return;
    final t = _seconds();
    _heard
      ..removeWhere((h) => t - h.$1 > _keepFor)
      ..add((t, clock - t));
  }

  /// He says our idea of his time is wrong (his Pi was restarted): start again.
  void forget() => _heard.clear();

  /// His time now, or null before he has told us.
  double? get now =>
      _heard.isEmpty ? null : _seconds() + _heard.map((h) => h.$2).reduce(max);
}

/// What became of the last driving, for the Drive page to explain.
enum DriveTrouble {
  none,

  /// Moves took too long to reach Bob, so he ignored them.
  slow,

  /// Bob refuses this version of the app.
  update,
}

/// Sends driving to Bob in a way that a slow connection can't turn into a runaway robot.
///
/// Sending every movement of the stick as it happens lets them pile up on a slow connection and arrive long after the stick was let go (Bob
/// drove on for ten seconds, once). So only one move is on its way at a time, and what is sent next is wherever the stick is by then. Every
/// message has a number that goes up and Bob's own time, and Bob ignores a move that is late or that something newer has overtaken
/// (driveorder.py). A stop doesn't wait: it goes at once, and cancels every move still on its way.
///
/// Letting him drive himself ([along]) goes the same way, so all of that holds for it too.
class DriveSender {
  DriveSender(this._post, {BobClock? clock, this.patience = _patience})
    : clock = clock ?? BobClock();

  static const _patience = Duration(milliseconds: 1500);

  /// Posts one message and gives Bob's reply; must give up after the time it is given.
  final Future<Map<String, dynamic>> Function(
    Map<String, dynamic> body,
    Duration limit,
  )
  _post;
  final BobClock clock;
  final Duration patience;

  /// Called when [trouble] changes.
  void Function()? onChanged;
  DriveTrouble get trouble => _trouble;
  DriveTrouble _trouble = DriveTrouble.none;

  String _run = _newRun();
  int _n = 0;
  bool _busy = false;
  Map<String, dynamic>? _next;
  int _goodInARow = 0;
  int _presses = 0;

  /// Called when Bob, driving himself, has stopped: which press that was, and why. That press doesn't count any more.
  void Function(int press, String why)? onOver;

  static String _newRun() {
    final r = Random.secure();
    return [
      for (var i = 0; i < 8; i++)
        r.nextInt(256).toRadixString(16).padLeft(2, '0'),
    ].join();
  }

  /// Drive like this from now on (or stop, for 0 and 0). Finishes when nothing is waiting to be sent.
  Future<void> drive(double left, double right) =>
      left == 0 && right == 0 ? stop() : _queue({'left': left, 'right': right});

  /// A number for a new press of "Hold to let him drive".
  int newPress() => ++_presses;

  /// The button is still held: he goes on by himself for a moment. (No speeds, so a Bob who doesn't know this would just stop.)
  Future<void> along(int press) =>
      _queue({'left': 0.0, 'right': 0.0, 'self': press});

  Future<void> stop() async {
    _next = null;
    await _send({'left': 0.0, 'right': 0.0});
  }

  Future<void> _queue(Map<String, dynamic> move) async {
    _next = move; // in place of one still waiting
    if (_busy) return;
    _busy = true;
    try {
      while (_next != null) {
        final m = _next!;
        _next = null;
        await _move(m);
      }
    } finally {
      _busy = false;
    }
  }

  Future<void> _move(Map<String, dynamic> move) async {
    try {
      final reply = await _send(move);
      if (move['self'] case final int press) {
        final over = reply['refused'] == 'restart'
            ? 'another copy of this app has driven him since'
            : reply['over'];
        if (over != null) onOver?.call(press, '$over');
      }
      switch (reply['refused']) {
        case null:
          // One quick move among slow ones doesn't make it a good connection.
          if (++_goodInARow >= 4) _set(DriveTrouble.none);
        case 'late':
          _set(DriveTrouble.slow);
        case 'update':
          _set(DriveTrouble.update);
      }
    } on TimeoutException {
      _set(DriveTrouble.slow);
    }
  }

  Future<Map<String, dynamic>> _send(Map<String, dynamic> move) async {
    final run = _run;
    final reply = await _post({
      ...move,
      's': run,
      'n': ++_n,
      'sent': clock.now,
    }, patience);
    if (reply['refused'] == 'clock') clock.forget();
    clock.heard(reply['clock']);
    if (reply['refused'] == 'restart' && run == _run) {
      _run =
          _newRun(); // another copy of the app has driven since: take over again
      _n = 0;
    }
    return reply;
  }

  void _set(DriveTrouble t) {
    if (t != DriveTrouble.none) _goodInARow = 0;
    if (t == _trouble) return;
    _trouble = t;
    onChanged?.call();
  }
}
