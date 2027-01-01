import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'app_state.dart';
import 'design.dart';
import 'estop_button.dart';
import 'home_page.dart';
import 'lock_screen.dart';
import 'tabs.dart';
import 'theme.dart';

const _items = [
  NavItem('drive', 'Drive', Icons.sports_esports),
  NavItem('status', 'Status', Icons.speed),
  NavItem('chat', 'Chat', Icons.chat_bubble_outline),
  NavItem('more', 'More', Icons.tune),
];

/// The main screen once paired: the home page, four sections reached by the bar at the bottom, and an emergency stop that is
/// always on screen.
class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  int? _tab; // null = the home page
  String? _person; // on a shared tablet: who the screens below were built for
  bool _wasLocked = false;
  final _homeProgress = ValueNotifier<double>(
    0,
  ); // how far the home page has scrolled, 0 to 1

  @override
  void dispose() {
    _homeProgress.dispose();
    super.dispose();
  }

  void _select(int i) => setState(
    () => _tab = _tab == i ? null : i,
  ); // tapping the open section again goes home

  @override
  Widget build(BuildContext context) {
    final s = context.watch<AppState>();
    final scheme = Theme.of(context).colorScheme;
    // A shared tablet starts every person on the home page with fresh screens (nothing half-typed by the last person).
    if (s.sharedTablet && s.tabletPerson != _person) {
      _person = s.tabletPerson;
      _tab = null;
    }

    // When it locks, close whatever was open on top (Manage Bob, a pairing code, a half-typed PIN): the next person must find the
    // lock screen, not the last person's page. Only at that moment, so the PIN pad opened from the lock screen stays.
    if (s.locked && !_wasLocked) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) Navigator.of(context).popUntil((r) => r.isFirst);
      });
    }
    _wasLocked = s.locked;

    final banners = <MaterialBanner>[
      if (_tab != null && (!s.online || s.problem != null))
        MaterialBanner(
          backgroundColor: scheme.surface,
          content: Text(s.problem ?? 'Connecting...'),
          leading: Icon(s.revoked ? Icons.lock : Icons.cloud_off),
          actions: [
            if (s.revoked)
              TextButton(onPressed: s.forget, child: const Text('Pair again'))
            else
              TextButton(onPressed: s.poll, child: const Text('Retry')),
          ],
        ),
      if (_tab == null && s.revoked)
        MaterialBanner(
          backgroundColor: scheme.surface,
          content: Text(s.problem ?? ''),
          leading: const Icon(Icons.lock),
          actions: [
            TextButton(onPressed: s.forget, child: const Text('Pair again')),
          ],
        ),
      if (s.recording)
        MaterialBanner(
          key: const Key('recording-banner'),
          backgroundColor: scheme.surface,
          leading: const Icon(Icons.fiber_manual_record, color: BobColors.red),
          content: const Text(
            'Recording: Bob is saving what his camera sees while he drives.',
          ),
          actions: [
            if (s.locked)
              const SizedBox.shrink()
            else
              TextButton(
                onPressed: () =>
                    flip(context, {'recording': false}, '/record off'),
                child: const Text('Stop'),
              ),
          ],
        ),
      if (s.estop)
        MaterialBanner(
          backgroundColor: scheme.errorContainer,
          content: const Text('Emergency stop is ON. The motors are locked.'),
          actions: [
            TextButton(
              onPressed: () => s.send('/clear'),
              child: const Text('Release'),
            ),
          ],
        ),
    ];
    // The phone's clock and battery are drawn over the top of the app. The first banner makes room for them, or the page does when there
    // is no banner, but never both.
    final top = banners.isEmpty ? MediaQuery.of(context).padding.top : 0.0;

    final body = s.locked
        ? const LockScreen()
        : _tab == null
        ? HomePage(
            items: _items,
            selected: null,
            onSelect: _select,
            progress: _homeProgress,
            onOpen: (i) => setState(() => _tab = i),
          )
        : Column(
            children: [
              Padding(
                padding: EdgeInsets.fromLTRB(24, top + 12, 24, 4),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: BobHeader(
                    online: s.online,
                    problem: s.problem,
                    compact: true,
                    onTitleTap: () => setState(() => _tab = null),
                  ),
                ),
              ),
              Expanded(
                child: IndexedStack(
                  key: ValueKey(_person),
                  index: _tab!,
                  children: [
                    DriveTab(active: _tab == 0),
                    const StatusTab(),
                    const ChatTab(),
                    const MoreTab(),
                  ],
                ),
              ),
            ],
          );

    final person = s.tabletPerson;
    return Scaffold(
      body: Stack(
        children: [
          Positioned.fill(
            child: Column(
              children: [
                ColoredBox(
                  color:
                      banners.firstOrNull?.backgroundColor ??
                      Colors.transparent,
                  child: SafeArea(
                    top: banners.isNotEmpty,
                    bottom: false,
                    child: Column(children: banners),
                  ),
                ),
                Expanded(
                  child: MediaQuery.removePadding(
                    context: context,
                    removeTop: banners.isNotEmpty,
                    child: Stack(
                      children: [
                        Positioned.fill(
                          child: KeyedSubtree(
                            key: ValueKey(_person),
                            child: body,
                          ),
                        ),
                        if (person != null)
                          Positioned(
                            top: top + 8,
                            right: 16,
                            child: ActionChip(
                              key: const Key('tablet-lock'),
                              avatar: const Icon(Icons.lock_outline, size: 18),
                              label: Text('${s.shown(person)} · Lock'),
                              onPressed: s.lockTablet,
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
          Align(
            alignment: Alignment.bottomCenter,
            // On the home page there is no bar under the stop button; it rides above where the icons are, and settles
            // lower once the icons have flowed away to the edges.
            child: ValueListenableBuilder<double>(
              valueListenable: _homeProgress,
              builder: (context, p, child) {
                final lift = s.locked
                    ? 24 + MediaQuery.of(context).padding.bottom
                    : _tab == null
                    ? (104 + MediaQuery.of(context).padding.bottom) * (1 - p) +
                          20 * p
                    : 0.0;
                return Padding(
                  padding: EdgeInsets.only(bottom: lift),
                  child: child,
                );
              },
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const EstopButton(),
                  if (_tab != null && !s.locked)
                    BobNavBar(items: _items, selected: _tab, onSelect: _select),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
