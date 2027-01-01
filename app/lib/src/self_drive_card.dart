import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import 'app_state.dart';
import 'drive_sender.dart';
import 'tabs.dart' show flip;

/// Self-driving (manual 37), along a way Bob was driven once. Something looks through his camera and says how to steer: his own memory, or a
/// model on another computer. With his memory, and if his settings allow it, he drives himself while [HoldToDrive] is held.
/// The owner switches it on, and picks the route and who finds the way; everyone else sees it while it is on and can switch it off.
class SelfDriveCard extends StatelessWidget {
  const SelfDriveCard({super.key});

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final sd = s.selfDrive;
    final owner = s.me?['owner'] == true;
    if (sd == null || (!owner && sd['on'] != true)) {
      return const SizedBox.shrink();
    }
    final on = sd['on'] == true;
    final models = switch (sd['models']) {
      final Map<dynamic, dynamic> m => {
        for (final e in m.entries) '${e.key}': '${e.value}',
      },
      _ => const <String, String>{},
    };
    final model = '${sd['model']}';
    final steer = sd['steer'] == true;
    final route = '${sd['route'] ?? ''}';
    final routes = [for (final r in (sd['routes'] as List? ?? const [])) '$r'];
    if (route.isNotEmpty && !routes.contains(route)) routes.insert(0, route);
    final checks = switch (sd['checks']) {
      final Map<dynamic, dynamic> m => m,
      _ => const <dynamic, dynamic>{},
    };
    final scheme = Theme.of(context).colorScheme;
    void change(Map<String, dynamic> patch, String command) => flip(context, {
      'selfdrive': {...sd, 'suggestion': null, ...patch},
    }, command);

    return Card(
      key: const Key('self-drive'),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Self-driving',
                    style: Theme.of(context).textTheme.titleSmall,
                  ),
                ),
                Switch(
                  key: const Key('self-drive-on'),
                  value: on,
                  onChanged: on || route.isNotEmpty
                      ? (v) => change({
                          'on': v,
                        }, v ? '/selfdrive on' : '/selfdrive off')
                      : null,
                ),
              ],
            ),
            Text(
              steer
                  ? 'He drives only while you hold the button. He can miss things in his way, so stay next to him.'
                  : model == 'memory' && owner
                  ? 'It only suggests. It can\'t move Bob, unless you allow it in his settings (manual 37).'
                  : 'It only suggests. It can\'t move Bob.',
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
            if (owner) ...[
              const SizedBox(height: 12),
              SegmentedButton<String>(
                key: const Key('self-drive-model'),
                segments: [
                  for (final e in models.entries)
                    ButtonSegment(value: e.key, label: Text(e.value)),
                ],
                selected: {if (models.containsKey(model)) model},
                emptySelectionAllowed: true,
                onSelectionChanged: (v) {
                  if (v.isNotEmpty) {
                    change({'model': v.first}, '/selfdrive model ${v.first}');
                  }
                },
              ),
              const SizedBox(height: 12),
              if (routes.isEmpty)
                const Text(
                  'No route yet: drive him along one with "Record drives" on.',
                )
              else
                DropdownButton<String>(
                  key: const Key('self-drive-route'),
                  isExpanded: true,
                  value: route.isEmpty ? null : route,
                  hint: const Text('Choose a recorded drive as the route'),
                  items: [
                    for (final r in routes)
                      DropdownMenuItem(
                        value: r,
                        child: Text(
                          '${routeLabel(r)}${switch (checks[r]) {
                            'good' => ' (good)',
                            'watch' => ' (usable)',
                            'again' => ' (record again)',
                            _ => '',
                          }}',
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                  ],
                  onChanged: (v) {
                    if (v != null && v != route) {
                      change({
                        'route': v,
                        'check': null,
                      }, '/selfdrive route $v');
                    }
                  },
                ),
              if (sd['check'] case final Map<dynamic, dynamic> c) _Check(c),
              if (sd['drives'] case final num n when n > 1)
                Text(
                  'He knows this way from $n drives.',
                  key: const Key('self-drive-drives'),
                  style: const TextStyle(fontSize: 12),
                ),
            ],
            if (on) ...[const SizedBox(height: 8), _Now(sd, models[model])],
            if (on && steer && s.may('drive')) ...[
              const SizedBox(height: 12),
              HoldToDrive(
                reachable: s.online,
                holding: sd['holding'] == true,
                stopped: '${sd['stopped'] ?? ''}',
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// What Bob found when he looked through the chosen drive: would it make a good route? (/selfdrive check)
class _Check extends StatelessWidget {
  const _Check(this.check);
  final Map<dynamic, dynamic> check;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final verdict = '${check['verdict']}';
    final (icon, color) = switch (verdict) {
      'good' => (Icons.check_circle_outline, scheme.primary),
      'watch' => (Icons.info_outline, scheme.onSurfaceVariant),
      'checking' => (Icons.hourglass_empty, scheme.onSurfaceVariant),
      _ => (Icons.warning_amber, scheme.error),
    };
    return Padding(
      key: const Key('self-drive-check'),
      padding: const EdgeInsets.only(top: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 18, color: color),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              verdict == 'checking'
                  ? 'Looking through this drive...'
                  : '${check['text']}',
              style: const TextStyle(fontSize: 12),
            ),
          ),
        ],
      ),
    );
  }
}

/// "2026-12-20_101500" is how a recording is named: show it as a date and time.
String routeLabel(String name) {
  final m = RegExp(
    r'^(\d{4}-\d\d-\d\d)_(\d\d)(\d\d)(\d\d)(-\d+)?$',
  ).firstMatch(name);
  return m == null
      ? name
      : '${m[1]} at ${m[2]}:${m[3]}:${m[4]}${m[5] == null ? '' : ' (${m[5]!.substring(1)})'}';
}

class _Now extends StatelessWidget {
  const _Now(this.sd, this.model);
  final Map<String, dynamic> sd;
  final String? model;

  @override
  Widget build(BuildContext context) {
    final now = switch (sd['suggestion']) {
      final Map<dynamic, dynamic> m => m,
      _ => null,
    };
    final note = '${sd['note'] ?? ''}';
    if (now == null) {
      return Text(
        note.isNotEmpty
            ? sentence(note)
            : sd['connected'] == true
            ? 'Waiting for a suggestion...'
            : 'No driving computer is connected. Start the driver program there.',
        key: const Key('self-drive-waiting'),
      );
    }
    final left = (now['left'] as num?)?.toDouble() ?? 0;
    final right = (now['right'] as num?)?.toDouble() ?? 0;
    final total = left + right;
    final turn = total == 0 ? 0.0 : (right - left) / total;
    final moved = now['moved'] is List ? now['moved'] as List : const [];
    return Row(
      key: const Key('self-drive-now'),
      children: [
        total == 0
            ? const Icon(Icons.stop_circle_outlined, size: 32)
            : Transform.rotate(
                angle: -turn, // to the left when the right wheel does more
                child: const Icon(Icons.arrow_upward, size: 32),
              ),
        const SizedBox(width: 12),
        Expanded(
          child: Text(
            '${model ?? 'It'} says: ${now['words']}\n'
            'Place ${now['at']} of ${now['of']} on the route'
            '${moved.isEmpty ? '' : '\nRoute tag ${moved.join(', ')} has been moved, so he leaves it out. Put it back, or record the way again.'}',
          ),
        ),
      ],
    );
  }
}

/// "there is no picture", as Bob says it, made into a sentence of its own.
String sentence(String words) =>
    words.isEmpty ? words : '${words[0].toUpperCase()}${words.substring(1)}.';

/// "Hold to let him drive": he drives himself for as long as a finger is on it. He stops the moment it isn't, and also when this page or the
/// app is left. When he stops by himself Bob says why, and then that press is over: he waits for the next one.
class HoldToDrive extends StatefulWidget {
  const HoldToDrive({
    super.key,
    this.reachable = true,
    this.holding = false,
    this.stopped = '',
  });

  /// He can be reached over Wi-Fi or the internet. (Not over Bluetooth: there he couldn't say why he stops.)
  final bool reachable;

  /// What Bob says: is somebody holding it somewhere, and why he last stopped by himself.
  final bool holding;
  final String stopped;

  @override
  State<HoldToDrive> createState() => _HoldToDriveState();
}

class _HoldToDriveState extends State<HoldToDrive> with WidgetsBindingObserver {
  static const _screen = MethodChannel('bob/screen');
  int? _pointer; // the finger that holds it; others are ignored
  Timer? _timer; // runs while he may drive
  int _press = 0;
  String? _why; // why he stopped by himself, this time
  bool _mine =
      false; // "holding" may still be about our own press: his news is a moment old
  AppState? _state;
  DriveSender? _sender;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    // Provider lookups are not allowed from dispose.
    _state = context.read<AppState>();
  }

  @override
  void didUpdateWidget(HoldToDrive old) {
    super.didUpdateWidget(old);
    if (!widget.holding && _timer == null) _mine = false;
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _letGo();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // No finger on the button can be trusted while the app isn't in front.
    if (state != AppLifecycleState.resumed && _timer != null) {
      _letGo();
      setState(() {});
    }
  }

  void _hold(int pointer) {
    final sender = _state?.client?.driving;
    if (_pointer != null || sender == null || !widget.reachable) return;
    _pointer = pointer;
    _sender = sender..onOver = _over;
    _press = sender.newPress();
    _timer = Timer.periodic(const Duration(milliseconds: 250), (_) => _send());
    _keepScreenOn(true);
    _send();
    setState(() {
      _why = null;
      _mine = true;
    });
  }

  void _send() {
    final s = _state;
    if (s == null || s.client?.driving != _sender) {
      return _over(_press, 'the app has connected again since');
    }
    unawaited(s.letHimDrive(_press));
  }

  /// A phone switches its screen off under a thumb that lies still, and leaving the app stops him.
  void _keepScreenOn(bool on) {
    if (defaultTargetPlatform != TargetPlatform.android) return;
    unawaited(_screen.invokeMethod<void>('keepOn', on).catchError((_) {}));
  }

  void _quiet() {
    _keepScreenOn(false);
    _timer?.cancel();
    _timer = null;
    _sender?.onOver = null;
  }

  /// He stopped by himself. Nothing more is sent until the finger has been lifted and put down again.
  void _over(int press, String why) {
    if (press != _press || _timer == null) return;
    _quiet();
    unawaited(HapticFeedback.heavyImpact());
    if (mounted) setState(() => _why = why);
  }

  /// (Without a word to Bob when he had stopped already: somebody else may be driving him by now.)
  void _letGo() {
    _pointer = null;
    if (_timer == null) return;
    _quiet();
    unawaited(_state?.stopHim() ?? Future.value());
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final driving = _timer != null;
    final reason = driving
        ? ''
        : _why != null
        ? 'He stopped: $_why.${_pointer == null ? '' : ' You can let go.'}'
        : !widget.reachable
        ? 'This needs Wi-Fi: the app can\'t reach him that way now.'
        : widget.holding && !_mine
        ? 'Somebody else is holding the button.'
        : widget.stopped.isNotEmpty
        ? 'He stopped: ${widget.stopped}.'
        : '';
    final (back, front) = driving
        ? (scheme.primary, scheme.onPrimary)
        : widget.reachable
        ? (scheme.primaryContainer, scheme.onPrimaryContainer)
        : (
            scheme.onSurface.withValues(alpha: 0.12),
            scheme.onSurface.withValues(alpha: 0.38),
          );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (reason.isNotEmpty) ...[
          Text(
            reason, // above the button: below it, the hand that holds the phone is in the way
            key: const Key('self-drive-stopped'),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 8),
        ],
        // Raw touches that are claimed at once, as for the stick: the page must not scroll away under the finger.
        RawGestureDetector(
          behavior: HitTestBehavior.opaque,
          gestures: {
            EagerGestureRecognizer:
                GestureRecognizerFactoryWithHandlers<EagerGestureRecognizer>(
                  EagerGestureRecognizer.new,
                  (_) {},
                ),
          },
          child: Listener(
            behavior: HitTestBehavior.opaque,
            onPointerDown: (e) => _hold(e.pointer),
            onPointerUp: (e) {
              if (e.pointer == _pointer) setState(_letGo);
            },
            onPointerCancel: (e) {
              if (e.pointer == _pointer) setState(_letGo);
            },
            child: Semantics(
              button: true,
              label: 'Hold to let him drive',
              excludeSemantics: true,
              child: AnimatedContainer(
                key: const Key('self-drive-hold'),
                duration: const Duration(milliseconds: 120),
                constraints: const BoxConstraints(minHeight: 72),
                padding: const EdgeInsets.symmetric(
                  horizontal: 20,
                  vertical: 8,
                ),
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: back,
                  borderRadius: BorderRadius.circular(36),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(
                      driving ? Icons.pan_tool_alt : Icons.touch_app,
                      color: front,
                    ),
                    const SizedBox(width: 12),
                    Flexible(
                      child: Text(
                        driving ? 'Let go to stop' : 'Hold to let him drive',
                        style: TextStyle(
                          fontWeight: FontWeight.w600,
                          fontSize: 16,
                          color: front,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }
}
