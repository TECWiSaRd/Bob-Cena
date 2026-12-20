import 'dart:async';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'app_state.dart';
import 'theme.dart';

/// The emergency stop. Every full page of the app shows it, including the ones opened on top of the home screen.
class EstopButton extends StatelessWidget {
  const EstopButton({super.key});

  Future<void> _stop(BuildContext context) async {
    final s = context.read<AppState>();
    final messenger = ScaffoldMessenger.of(context);
    unawaited(s.drive(0, 0));
    try {
      await s.send('/estop');
    } catch (_) {
      messenger.showSnackBar(
        const SnackBar(content: Text("Couldn't reach Bob to stop him!")),
      );
    }
  }

  @override
  Widget build(BuildContext context) => FilledButton.icon(
    key: const Key('estop'),
    onPressed: () => _stop(context),
    style: FilledButton.styleFrom(
      backgroundColor: BobColors.red,
      foregroundColor: Colors.white,
      elevation: 3,
      shadowColor: Colors.black26,
    ),
    icon: const Icon(Icons.front_hand),
    label: const Text(
      'EMERGENCY STOP',
      style: TextStyle(fontWeight: FontWeight.w800, letterSpacing: 0.5),
    ),
  );
}

/// The stop button along the bottom of a page that has no bar of its own.
class EstopBar extends StatelessWidget {
  const EstopBar({super.key});

  @override
  Widget build(BuildContext context) => const SafeArea(
    top: false,
    child: Padding(
      padding: EdgeInsets.symmetric(vertical: 8),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [EstopButton()],
      ),
    ),
  );
}
