import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'app_state.dart';
import 'tabs.dart' show flip;

/// Self-driving suggestions (manual 37): another computer looks through Bob's camera and says how it would steer. It can't move him.
/// The owner switches it on, and picks the route and which model suggests; everyone else sees it while it is on and can switch it off.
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
    final route = '${sd['route'] ?? ''}';
    final routes = [for (final r in (sd['routes'] as List? ?? const [])) '$r'];
    if (route.isNotEmpty && !routes.contains(route)) routes.insert(0, route);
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
                    'Self-driving suggestions',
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
              'It only suggests. It can\'t move Bob.',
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
                      DropdownMenuItem(value: r, child: Text(routeLabel(r))),
                  ],
                  onChanged: (v) {
                    if (v != null && v != route) {
                      change({'route': v}, '/selfdrive route $v');
                    }
                  },
                ),
            ],
            if (on) ...[const SizedBox(height: 8), _Now(sd, models[model])],
          ],
        ),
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
    if (now == null) {
      return Text(
        sd['connected'] == true
            ? 'Waiting for a suggestion...'
            : 'No driving computer is connected. Start the driver program there.',
        key: const Key('self-drive-waiting'),
      );
    }
    final left = (now['left'] as num?)?.toDouble() ?? 0;
    final right = (now['right'] as num?)?.toDouble() ?? 0;
    final total = left + right;
    final turn = total == 0 ? 0.0 : (right - left) / total;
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
            'Place ${now['at']} of ${now['of']} on the route',
          ),
        ),
      ],
    );
  }
}
