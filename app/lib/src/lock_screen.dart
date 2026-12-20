import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import 'app_state.dart';
import 'design.dart';
import 'theme.dart';

/// What a shared tablet shows while nobody is switched in: who is using Bob? Tap your name, type your PIN.
/// The emergency stop stays on screen above it (home_screen.dart).
class LockScreen extends StatelessWidget {
  const LockScreen({super.key});

  Future<void> _pick(BuildContext context, AppState s, String person) async {
    await showDialog<void>(
      context: context,
      builder: (c) => PinDialog(
        title: 'Hi ${s.shown(person)}',
        subtitle: 'Type your PIN',
        submit: (pin) => s.switchPerson(person, pin),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final scheme = Theme.of(context).colorScheme;
    final top = MediaQuery.of(context).padding.top;
    return RefreshIndicator(
      onRefresh: s.loadTabletPeople,
      child: ListView(
        key: const Key('lock-screen'),
        padding: EdgeInsets.fromLTRB(24, top + 32, 24, 160),
        children: [
          Center(
            child: BobHeader(online: s.online, problem: s.problem),
          ),
          const SizedBox(height: 36),
          Text(
            "Who's using ${s.profile?.name ?? 'Bob'}?",
            textAlign: TextAlign.center,
            style: TextStyle(
              fontFamily: BobFonts.heavy,
              fontSize: 28,
              fontVariations: const [FontVariation('wght', 800)],
              color: scheme.onSurface,
            ),
          ),
          const SizedBox(height: 24),
          if (!s.online && s.tabletPeople.isEmpty)
            Column(
              key: const Key('lock-offline'),
              children: [
                Text(
                  "Can't reach ${s.profile?.name ?? 'Bob'} right now.",
                  textAlign: TextAlign.center,
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 8),
                Text(
                  'This tablet stays locked until he is back. The stop button can\'t reach him either: '
                  'if he is moving, stop him at the robot.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: scheme.onSurfaceVariant),
                ),
                const SizedBox(height: 16),
                FilledButton.tonalIcon(
                  key: const Key('lock-retry'),
                  onPressed: s.poll,
                  icon: const Icon(Icons.refresh),
                  label: const Text('Try again'),
                ),
              ],
            )
          else if (s.tabletPeople.isEmpty)
            Text(
              'Nobody has a PIN yet. On your own phone or computer open the Bob app, '
              'then More, Tablet PIN. (Or the owner, on the Pi: python3 pins.py set NAME.)',
              key: const Key('no-pins'),
              textAlign: TextAlign.center,
              style: TextStyle(color: scheme.onSurfaceVariant),
            )
          else
            Wrap(
              alignment: WrapAlignment.center,
              spacing: 16,
              runSpacing: 16,
              children: [
                for (final person in s.tabletPeople)
                  _PersonPill(
                    name: s.shown(person) ?? person,
                    key: Key('person-$person'),
                    onTap: () => _pick(context, s, person),
                  ),
              ],
            ),
        ],
      ),
    );
  }
}

class _PersonPill extends StatelessWidget {
  const _PersonPill({super.key, required this.name, required this.onTap});
  final String name;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Material(
      color: scheme.surface,
      shape: const StadiumBorder(),
      elevation: 1,
      shadowColor: Colors.black12,
      child: InkWell(
        customBorder: const StadiumBorder(),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(10, 10, 26, 10),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              CircleAvatar(
                radius: 22,
                backgroundColor: scheme.primaryContainer,
                child: Text(
                  name.isEmpty ? '?' : name.characters.first.toUpperCase(),
                  style: TextStyle(
                    fontWeight: FontWeight.w800,
                    color: scheme.onPrimaryContainer,
                  ),
                ),
              ),
              const SizedBox(width: 12),
              Text(
                name,
                style: const TextStyle(
                  fontSize: 20,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// A PIN pad: dots for what has been typed and big number keys (a hardware keyboard works too).
/// [submit] returns null when the PIN worked (the dialog closes), else the message to show.
class PinDialog extends StatefulWidget {
  const PinDialog({
    super.key,
    required this.title,
    required this.submit,
    this.subtitle,
    this.minLength = 4,
  });
  final String title;
  final String? subtitle;
  final int minLength;
  final Future<String?> Function(String pin) submit;

  @override
  State<PinDialog> createState() => _PinDialogState();
}

const _digits = [
  LogicalKeyboardKey.digit0,
  LogicalKeyboardKey.digit1,
  LogicalKeyboardKey.digit2,
  LogicalKeyboardKey.digit3,
  LogicalKeyboardKey.digit4,
  LogicalKeyboardKey.digit5,
  LogicalKeyboardKey.digit6,
  LogicalKeyboardKey.digit7,
  LogicalKeyboardKey.digit8,
  LogicalKeyboardKey.digit9,
];
const _numpad = [
  LogicalKeyboardKey.numpad0,
  LogicalKeyboardKey.numpad1,
  LogicalKeyboardKey.numpad2,
  LogicalKeyboardKey.numpad3,
  LogicalKeyboardKey.numpad4,
  LogicalKeyboardKey.numpad5,
  LogicalKeyboardKey.numpad6,
  LogicalKeyboardKey.numpad7,
  LogicalKeyboardKey.numpad8,
  LogicalKeyboardKey.numpad9,
];

class _PinDialogState extends State<PinDialog> {
  String _pin = '';
  String? _error;
  bool _busy = false;

  void _key(String k) {
    if (_busy) return;
    setState(() {
      _error = null;
      if (k == '<') {
        if (_pin.isNotEmpty) _pin = _pin.substring(0, _pin.length - 1);
      } else if (_pin.length < 8) {
        _pin += k;
      }
    });
  }

  Future<void> _go() async {
    if (_busy || _pin.length < widget.minLength) return;
    setState(() => _busy = true);
    final problem = await widget.submit(_pin);
    if (!mounted) return;
    if (problem == null) {
      Navigator.of(context).pop();
      return;
    }
    setState(() {
      _busy = false;
      _pin = '';
      _error = problem;
    });
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    Widget key(String k, {Widget? child}) => Padding(
      padding: const EdgeInsets.all(6),
      child: SizedBox(
        width: 72,
        height: 64,
        child: FilledButton.tonal(
          key: Key('pin-key-$k'),
          onPressed: () => _key(k),
          style: FilledButton.styleFrom(shape: const StadiumBorder()),
          child:
              child ??
              Text(
                k,
                style: const TextStyle(
                  fontSize: 24,
                  fontWeight: FontWeight.w700,
                ),
              ),
        ),
      ),
    );
    return CallbackShortcuts(
      bindings: {
        for (var d = 0; d <= 9; d++) ...{
          SingleActivator(_digits[d]): () => _key('$d'),
          SingleActivator(_numpad[d]): () => _key('$d'),
        },
        const SingleActivator(LogicalKeyboardKey.backspace): () => _key('<'),
        const SingleActivator(LogicalKeyboardKey.enter): _go,
        const SingleActivator(LogicalKeyboardKey.numpadEnter): _go,
      },
      child: Focus(
        autofocus: true,
        child: AlertDialog(
          title: Text(widget.title, textAlign: TextAlign.center),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (widget.subtitle != null)
                Text(
                  widget.subtitle!,
                  style: TextStyle(color: scheme.onSurfaceVariant),
                ),
              const SizedBox(height: 14),
              Row(
                key: const Key('pin-dots'),
                mainAxisSize: MainAxisSize.min,
                children: [
                  for (var i = 0; i < (_pin.length < 4 ? 4 : _pin.length); i++)
                    Container(
                      margin: const EdgeInsets.symmetric(horizontal: 6),
                      width: 14,
                      height: 14,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: i < _pin.length
                            ? scheme.onSurface
                            : scheme.outlineVariant,
                      ),
                    ),
                ],
              ),
              SizedBox(
                height: 28,
                child: Center(
                  child: Text(
                    _error ?? '',
                    key: const Key('pin-error'),
                    style: TextStyle(color: scheme.error),
                  ),
                ),
              ),
              for (final row in const [
                ['1', '2', '3'],
                ['4', '5', '6'],
                ['7', '8', '9'],
              ])
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [for (final k in row) key(k)],
                ),
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  key('<', child: const Icon(Icons.backspace_outlined)),
                  key('0'),
                  Padding(
                    padding: const EdgeInsets.all(6),
                    child: SizedBox(
                      width: 72,
                      height: 64,
                      child: FilledButton(
                        key: const Key('pin-ok'),
                        onPressed: _pin.length >= widget.minLength && !_busy
                            ? _go
                            : null,
                        style: FilledButton.styleFrom(
                          shape: const StadiumBorder(),
                          backgroundColor: BobColors.green,
                          foregroundColor: Colors.white,
                        ),
                        child: _busy
                            ? const SizedBox(
                                width: 20,
                                height: 20,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                  color: Colors.white,
                                ),
                              )
                            : const Icon(Icons.arrow_forward),
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: const Text('Cancel'),
            ),
          ],
        ),
      ),
    );
  }
}
