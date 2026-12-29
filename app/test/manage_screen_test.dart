// The Manage Bob screens, with a pretend Bob that keeps everything in memory.
import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:bob_app/src/manage_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

class FakeBob implements ManageApi {
  Map<String, dynamic> doc = {
    'keys_only': false,
    'owner': 'adam',
    'problem': '',
    'everyone': <String, dynamic>{},
    'people': <String, dynamic>{
      'kai': {'max_speed': 0.35, 'claude_model': 'haiku'},
    },
    'features': [
      {'word': 'drive', 'label': 'Drive Bob by hand'},
      {'word': 'music', 'label': 'Music'},
      {'word': 'shutdown', 'label': 'Shut Bob down'},
    ],
    'key_names': {
      'adam': 'ANTHROPIC_API_KEY_ADAM',
      'kai': 'ANTHROPIC_API_KEY_KAI',
    },
  };
  List<Map<String, dynamic>> settings = [
    {
      'key': 'brain.tick_seconds',
      'value': 2.0,
      'kind': 'number',
      'min': 0.5,
      'max': 600.0,
    },
    {'key': 'brain.fallbacks', 'value': true, 'kind': 'bool'},
    {
      'key': 'brain.effort',
      'value': 'low',
      'kind': 'choice',
      'choices': ['low', 'medium', 'high'],
    },
  ];
  List<Map<String, dynamic>> devices = [
    {'name': "Kai's phone", 'shared': false, 'person': 'kai', 'minutes_ago': 5},
    {
      'name': 'Kitchen tablet',
      'shared': true,
      'person': null,
      'minutes_ago': null,
    },
  ];
  List<String> pins = ['Kai'];
  final saved = <Map<String, dynamic>>[];
  final ops = <Object>[];
  String? refuse; // make the next save fail with this message

  @override
  Future<Map<String, dynamic>> adminProfiles() async => doc;

  @override
  Future<void> saveAdminProfiles(Map<String, dynamic> d) async {
    if (refuse != null) throw BobApiException(400, refuse!);
    saved.add(d);
    doc = {...doc, ...d};
  }

  @override
  Future<List<Map<String, dynamic>>> adminSettings() async => settings;

  @override
  Future<String> setAdminSetting(String key, String value) async {
    ops.add('set $key $value');
    settings = [
      for (final r in settings)
        if (r['key'] == key)
          {
            ...r,
            'value': r['kind'] == 'bool'
                ? value == 'on'
                : r['kind'] == 'number'
                ? double.parse(value)
                : value,
          }
        else
          r,
    ];
    return '$key -> $value';
  }

  @override
  Future<Map<String, dynamic>> adminDevices() async => {
    'devices': devices,
    'pins': pins,
    'people': ['adam', 'Kai'],
    'lock_after': 300,
  };

  @override
  Future<String> adminDeviceOp(Map<String, dynamic> body) async {
    ops.add(body);
    if (body['op'] == 'remove') {
      devices = [
        for (final d in devices)
          if (d['name'] != body['name']) d,
      ];
    }
    if (body['op'] == 'clear_pin') pins = [];
    for (final d in devices) {
      if (d['name'] != body['name']) continue;
      if (body['op'] == 'rename') d['name'] = body['to'];
      if (body['op'] == 'claim') d['person'] = body['person'];
    }
    return 'done';
  }

  List<Map<String, dynamic>> routines = [
    {
      'id': 'good-morning',
      'name': 'Good morning',
      'at': '07:30',
      'days': ['mon', 'tue', 'wed', 'thu', 'fri'],
      'actions': [
        {'do': 'say', 'text': 'Good morning'},
        {'do': 'music', 'arg': 'play'},
      ],
      'enabled': true,
      'next': '2026-12-22T07:30-08:00',
      'summary': '07:30 weekdays: say Good morning; music play',
    },
  ];
  final routineCalls = <Map<String, dynamic>>[];
  String? historyAsked;

  @override
  Future<Map<String, dynamic>> adminRoutines() async => {
    'routines': routines,
    'actions': {
      'say': {'label': 'Say something', 'needs': 'text'},
      'music': {
        'label': 'Music',
        'needs': ['play', 'pause', 'next', 'previous'],
      },
      'pause': {'label': 'Pause the AI', 'needs': null},
    },
    'timezone': 'America/Los_Angeles',
    'problem': '',
  };

  @override
  Future<String> routineOp(Map<String, dynamic> body) async {
    routineCalls.add(body);
    if (body['op'] == 'save' && (body['routine']['name'] as String).isEmpty) {
      throw BobApiException(400, 'give the routine a name (up to 40 letters)');
    }
    if (body['op'] == 'test') return '/say Good morning | /music play';
    return 'done';
  }

  @override
  Future<Map<String, dynamic>> adminHistory({
    String words = '',
    String? kind,
  }) async {
    historyAsked = '$words|$kind';
    final rows = [
      {
        't': '2026-12-21T08:00:00',
        'kind': 'safety',
        'text': 'emergency stop (app:Kai)',
      },
      {
        't': '2026-12-21T07:30:00',
        'kind': 'routine',
        'text': 'ran Good morning (on time)',
      },
      {
        't': '2026-12-21T07:00:00',
        'kind': 'owner',
        'text': '/speed 0.5',
        'who': 'adam',
      },
    ];
    return {
      'rows': [
        for (final r in rows)
          if ((kind == null || r['kind'] == kind) &&
              '${r['text']}'.toLowerCase().contains(words.toLowerCase()))
            r,
      ],
      'kinds': {
        'routine': 'routines',
        'owner': 'owner commands',
        'safety': 'emergency stops',
      },
    };
  }

  @override
  Future<String> adminPair({String? person, bool shared = false}) async {
    ops.add(shared ? 'pair shared' : 'pair $person');
    return 'Pairing code for ${shared ? 'a SHARED TABLET' : person}: K7PQ-2M9X-4TWD\n  Good for 5 minutes, one device.';
  }
}

Widget page(ManageApi api, {AppState? state}) => ChangeNotifierProvider(
  create: (_) => state ?? AppState(autoConnect: false),
  child: MaterialApp(home: ManageScreen(api: api)),
);

Future<FakeBob> open(WidgetTester t, [FakeBob? given]) async {
  final bob = given ?? FakeBob();
  t.view.physicalSize = const Size(900, 1800);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  await t.pumpWidget(page(bob));
  await t.pumpAndSettle();
  return bob;
}

void main() {
  testWidgets('the People tab lists everyone, you, and the keys-only switch', (
    t,
  ) async {
    await open(t);
    expect(find.byKey(const Key('person-everyone')), findsOneWidget);
    expect(find.byKey(const Key('person-kai')), findsOneWidget);
    expect(find.text('adam (you, the owner)'), findsOneWidget);
    expect(find.text('speed 35% · Claude haiku'), findsOneWidget);
    expect(
      t.widget<SwitchListTile>(find.byKey(const Key('keys-only'))).value,
      isFalse,
    );
  });

  testWidgets('editing a person saves only what is special about them', (
    t,
  ) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('person-kai')));
    await t.pumpAndSettle();
    await t.ensureVisible(find.byKey(const Key('feature-music')));
    await t.tap(find.byKey(const Key('feature-music'))); // switch music off
    await t.pump();
    await t.ensureVisible(find.byKey(const Key('feature-shutdown')));
    await t.tap(find.byKey(const Key('feature-shutdown')));
    await t.pump();
    await t.tap(find.byKey(const Key('profile-save')));
    await t.pumpAndSettle();
    expect(bob.saved, hasLength(1));
    final kai = (bob.saved.single['people'] as Map)['kai'] as Map;
    expect(kai, {
      'max_speed': 0.35,
      'claude_model': 'haiku',
      'deny': ['music', 'shutdown'],
    });
    expect(bob.saved.single['keys_only'], isFalse);
    expect(
      find.text('speed 35% · 2 switched off · Claude haiku'),
      findsOneWidget,
    );
  });

  testWidgets("everyone else's settings are inherited and shown", (t) async {
    final bob = await open(t);
    bob.doc = {
      ...bob.doc,
      'everyone': {'max_speed': 0.5},
      'people': <String, dynamic>{'sam': <String, dynamic>{}},
    };
    await t.pumpWidget(
      const SizedBox(),
    ); // a fresh screen, so it asks Bob again
    await t.pumpWidget(page(bob));
    await t.pumpAndSettle();
    expect(find.text('no extra limits'), findsNothing);
    expect(
      find.text('speed 50%'),
      findsWidgets,
    ); // Sam has no section of their own but follows everyone
    await t.tap(find.byKey(const Key('person-sam')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('profile-save')));
    await t.pumpAndSettle();
    expect(
      ((bob.saved.single['people'] as Map)['sam'] as Map),
      isEmpty,
    ); // nothing copied into Sam's section
  });

  testWidgets('a refused save says why and leaves the screen as it was', (
    t,
  ) async {
    final bob = await open(t);
    bob.refuse = '[person.kai] max_speed should be between 0 and 1';
    await t.tap(find.byKey(const Key('person-kai')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('profile-save')));
    await t.pumpAndSettle();
    expect(
      find.text('[person.kai] max_speed should be between 0 and 1'),
      findsOneWidget,
    );
    expect(bob.saved, isEmpty);
    expect(find.byKey(const Key('person-kai')), findsOneWidget);
  });

  testWidgets('adding a person makes a profile and opens it', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('add-person')));
    await t.pumpAndSettle();
    await t.enterText(find.byKey(const Key('new-person')), '  Grandma   Jo ');
    await t.tap(find.byKey(const Key('new-person-ok')));
    await t.pumpAndSettle();
    expect((bob.saved.single['people'] as Map).keys, contains('grandma jo'));
    expect(find.text('grandma jo'), findsWidgets); // the editor is open on her
    expect(find.byKey(const Key('profile-save')), findsOneWidget);
  });

  testWidgets('a name that already has a profile is not added twice', (
    t,
  ) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('add-person')));
    await t.pumpAndSettle();
    await t.enterText(find.byKey(const Key('new-person')), 'KAI');
    await t.tap(find.byKey(const Key('new-person-ok')));
    await t.pumpAndSettle();
    expect(find.text('KAI already has a profile'), findsOneWidget);
    expect(bob.saved, isEmpty);
  });

  testWidgets('removing a profile asks first', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('person-kai')));
    await t.pumpAndSettle();
    await t.ensureVisible(find.byKey(const Key('remove-person')));
    await t.tap(find.byKey(const Key('remove-person')));
    await t.pumpAndSettle();
    expect(find.text("Remove kai's profile?"), findsOneWidget);
    await t.tap(find.byKey(const Key('confirm-yes')));
    await t.pumpAndSettle();
    expect((bob.saved.single['people'] as Map), isEmpty);
  });

  testWidgets('the owner has no limits to edit, only Claude settings', (
    t,
  ) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('person-adam')));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('max-speed')), findsNothing);
    expect(find.byKey(const Key('feature-music')), findsNothing);
    expect(find.byKey(const Key('remove-person')), findsNothing);
    expect(find.byKey(const Key('claude-model')), findsOneWidget);
    await t.tap(find.byKey(const Key('profile-save')));
    await t.pumpAndSettle();
    expect(bob.saved, hasLength(1));
  });

  testWidgets('the keys-only switch is saved', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('keys-only')));
    await t.pumpAndSettle();
    expect(bob.saved.single['keys_only'], isTrue);
    expect(
      t.widget<SwitchListTile>(find.byKey(const Key('keys-only'))).value,
      isTrue,
    );
  });

  testWidgets('a broken profiles.toml is explained', (t) async {
    final bob = FakeBob();
    bob.doc = {
      ...bob.doc,
      'problem': '[everyone] chat should be true or false',
    };
    await t.pumpWidget(page(bob));
    await t.pumpAndSettle();
    expect(find.textContaining('is broken'), findsOneWidget);
    expect(find.textContaining('chat should be true or false'), findsOneWidget);
  });

  testWidgets('settings: flip a switch, pick a choice, type a number', (
    t,
  ) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-settings')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('setting-brain.fallbacks')));
    await t.pumpAndSettle();
    expect(bob.ops, ['set brain.fallbacks off']);
    await t.tap(find.byKey(const Key('setting-brain.effort')));
    await t.pumpAndSettle();
    await t.tap(find.text('high'));
    await t.pumpAndSettle();
    expect(bob.ops.last, 'set brain.effort high');
    await t.tap(find.byKey(const Key('setting-brain.tick_seconds')));
    await t.pumpAndSettle();
    expect(find.text('between 0.5 and 600.0'), findsWidgets);
    await t.enterText(find.byKey(const Key('setting-value')), '3');
    await t.tap(find.byKey(const Key('setting-ok')));
    await t.pumpAndSettle();
    expect(bob.ops.last, 'set brain.tick_seconds 3');
    expect(find.text('3.0'), findsOneWidget); // reloaded from Bob
  });

  testWidgets('settings Bob refuses show his reason', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-settings')));
    await t.pumpAndSettle();
    bob.settings = bob.settings; // (a refusal comes from Bob as a 400)
    final refusing = _Refusing(bob);
    await t.pumpWidget(const SizedBox());
    await t.pumpWidget(page(refusing));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('tab-settings')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('setting-brain.tick_seconds')));
    await t.pumpAndSettle();
    await t.enterText(find.byKey(const Key('setting-value')), '0.01');
    await t.tap(find.byKey(const Key('setting-ok')));
    await t.pumpAndSettle();
    expect(
      find.text('brain.tick_seconds should be between 0.5 and 600'),
      findsOneWidget,
    );
  });

  testWidgets('devices: pair a shared tablet and see the code', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-devices')));
    await t.pumpAndSettle();
    expect(find.text('for kai · used 5 min ago'), findsOneWidget);
    expect(find.text('shared tablet · never used'), findsOneWidget);
    await t.tap(find.byKey(const Key('pair-tablet')));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('pair-code')), findsOneWidget);
    expect(find.text('K7PQ-2M9X-4TWD'), findsOneWidget);
    expect(bob.ops, ['pair shared']);
  });

  testWidgets('devices: pair a named person', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-devices')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('pair-person')));
    await t.pumpAndSettle();
    await t.enterText(find.byKey(const Key('pair-name')), 'Kai');
    await t.tap(find.byKey(const Key('pair-name-ok')));
    await t.pumpAndSettle();
    expect(bob.ops, ['pair Kai']);
    expect(find.text('K7PQ-2M9X-4TWD'), findsOneWidget);
  });

  testWidgets(
    'devices: share, remove (asks first) and clear a PIN (asks first)',
    (t) async {
      final bob = await open(t);
      await t.tap(find.byKey(const Key('tab-devices')));
      await t.pumpAndSettle();
      await t.tap(find.byKey(const Key("device-menu-Kai's phone")));
      await t.pumpAndSettle();
      await t.tap(find.text('Make it a shared tablet'));
      await t.pumpAndSettle();
      expect(bob.ops.last, {'op': 'share', 'name': "Kai's phone", 'on': true});
      await t.tap(find.byKey(const Key("device-menu-Kai's phone")));
      await t.pumpAndSettle();
      await t.tap(find.text('Remove'));
      await t.pumpAndSettle();
      expect(find.text("Remove Kai's phone?"), findsOneWidget);
      await t.tap(find.byKey(const Key('confirm-yes')));
      await t.pumpAndSettle();
      expect(bob.ops.last, {'op': 'remove', 'name': "Kai's phone"});
      expect(find.byKey(const Key("device-Kai's phone")), findsNothing);
      await t.tap(find.text('Clear PIN'));
      await t.pumpAndSettle();
      await t.tap(find.byKey(const Key('confirm-yes')));
      await t.pumpAndSettle();
      expect(bob.ops.last, {'op': 'clear_pin', 'name': 'Kai'});
    },
  );

  testWidgets('devices: rename one', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-devices')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key("device-menu-Kai's phone")));
    await t.pumpAndSettle();
    expect(
      find.text('Say whose it is'),
      findsNothing,
      reason: "it is somebody's already",
    );
    await t.tap(find.text('Rename'));
    await t.pumpAndSettle();
    final field = find.byKey(const Key('name-field'));
    expect(t.widget<TextField>(field).controller!.text, "Kai's phone");
    await t.enterText(field, '   ');
    await t.pump();
    await t.tap(find.byKey(const Key('name-ok'))); // empty: nothing happens
    await t.pumpAndSettle();
    expect(bob.ops, isEmpty);
    await t.enterText(field, " Kai's Pixel ");
    await t.pump();
    await t.tap(find.byKey(const Key('name-ok')));
    await t.pumpAndSettle();
    expect(bob.ops, [
      {'op': 'rename', 'name': "Kai's phone", 'to': "Kai's Pixel"},
    ]);
    expect(find.byKey(const Key("device-Kai's Pixel")), findsOneWidget);
  });

  testWidgets("devices: say whose an old one is, only when it is nobody's", (
    t,
  ) async {
    final bob = await open(
      t,
      FakeBob()
        ..devices = [
          {
            'name': 'Old phone',
            'shared': false,
            'person': null,
            'minutes_ago': 9,
          },
          {
            'name': 'ThinkCentre',
            'shared': false,
            'driver': true,
            'person': null,
            'minutes_ago': 9,
          },
          {'name': 'Kitchen', 'shared': true, 'person': null, 'minutes_ago': 9},
        ],
    );
    await t.tap(find.byKey(const Key('tab-devices')));
    await t.pumpAndSettle();
    for (final other in ['ThinkCentre', 'Kitchen']) {
      await t.tap(find.byKey(Key('device-menu-$other')));
      await t.pumpAndSettle();
      expect(find.text('Say whose it is'), findsNothing, reason: other);
      await t.tapAt(const Offset(5, 5));
      await t.pumpAndSettle();
    }
    await t.tap(find.byKey(const Key('device-menu-Old phone')));
    await t.pumpAndSettle();
    await t.tap(find.text('Say whose it is'));
    await t.pumpAndSettle();
    expect(find.text('Whose is Old phone?'), findsOneWidget);
    await t.tap(find.byKey(const Key('name-Kai')));
    await t.pump();
    await t.tap(find.byKey(const Key('name-ok')));
    await t.pumpAndSettle();
    expect(bob.ops, [
      {'op': 'claim', 'name': 'Old phone', 'person': 'Kai'},
    ]);
    expect(find.text('for Kai · used 9 min ago'), findsOneWidget);
  });

  testWidgets('cancelling a confirmation changes nothing', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-devices')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key("device-menu-Kai's phone")));
    await t.pumpAndSettle();
    await t.tap(find.text('Remove'));
    await t.pumpAndSettle();
    await t.tap(find.text('Cancel'));
    await t.pumpAndSettle();
    expect(bob.ops, isEmpty);
  });

  testWidgets("someone who isn't the owner just sees Bob's refusal", (t) async {
    final api = _Forbidden();
    await t.pumpWidget(page(api));
    await t.pumpAndSettle();
    expect(find.text('only the owner can manage Bob'), findsWidgets);
  });

  testWidgets('the emergency stop is on every page of Manage Bob', (t) async {
    await open(t);
    expect(find.byKey(const Key('estop')), findsOneWidget);
    await t.tap(find.byKey(const Key('person-kai')));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('estop')).hitTestable(), findsOneWidget);
  });

  testWidgets('a mistyped budget is refused, not saved as "no limit"', (
    t,
  ) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('person-kai')));
    await t.pumpAndSettle();
    final box = find.byKey(const Key('daily-budget'));
    await t.ensureVisible(box);
    for (final bad in ['1.2.3', '0.001', '.', '1,000.00']) {
      await t.enterText(box, bad);
      await t.tap(find.byKey(const Key('profile-save')));
      await t.pumpAndSettle();
      expect(
        find.text('Type an amount like 0.50'),
        findsOneWidget,
        reason: bad,
      );
      expect(bob.saved, isEmpty, reason: bad);
    }
    await t.enterText(box, '0,50'); // a decimal comma
    await t.tap(find.byKey(const Key('profile-save')));
    await t.pumpAndSettle();
    expect(
      ((bob.saved.single['people'] as Map)['kai'] as Map)['daily_usd'],
      0.5,
    );
  });

  testWidgets("the owner isn't shown, or given, what is written for guests", (
    t,
  ) async {
    final bob = FakeBob();
    bob.doc = {
      ...bob.doc,
      'everyone': {'about': 'A guest.', 'claude_model': 'haiku'},
    };
    await t.pumpWidget(page(bob));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('person-adam')));
    await t.pumpAndSettle();
    expect(find.text('A guest.'), findsNothing);
    await t.tap(find.byKey(const Key('profile-save')));
    await t.pumpAndSettle();
    expect((bob.saved.single['people'] as Map)['adam'], isEmpty);
  });

  testWidgets('saving over a broken file asks first, and says what is lost', (
    t,
  ) async {
    final bob = FakeBob();
    bob.doc = {
      ...bob.doc,
      'problem': 'oops',
      'people': <String, dynamic>{},
      'rev': 'abc',
    };
    await t.pumpWidget(page(bob));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('keys-only')));
    await t.pumpAndSettle();
    expect(find.text('Replace the broken file?'), findsOneWidget);
    await t.tap(find.text('Cancel'));
    await t.pumpAndSettle();
    expect(bob.saved, isEmpty);
    await t.tap(find.byKey(const Key('keys-only')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('confirm-yes')));
    await t.pumpAndSettle();
    expect(
      bob.saved.single['rev'],
      'abc',
    ); // so Bob can tell if the file changed meanwhile
  });

  testWidgets("a tablet whose session ran out is locked by Bob's answer", (
    t,
  ) async {
    final s = AppState(autoConnect: false)
      ..client = (BobClient(host: 'x', port: 1)..session = 'old')
      ..me = {'person': 'adam', 'owner': true, 'shared': true, 'locked': false};
    expect(s.locked, isFalse);
    await t.pumpWidget(page(_Locked(), state: s));
    await t.pumpAndSettle();
    expect(s.locked, isTrue);
    s.client = null;
  });

  testWidgets('routines are listed with when they run next', (t) async {
    await open(t);
    await t.tap(find.byKey(const Key('tab-routines')));
    await t.pumpAndSettle();
    expect(find.text('Good morning'), findsOneWidget);
    expect(
      find.text('07:30 weekdays: say Good morning; music play\nnext Tue 07:30'),
      findsOneWidget,
    );
    expect(find.textContaining('America/Los_Angeles'), findsOneWidget);
  });

  testWidgets('switching one off, and a dry run that runs nothing', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-routines')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('routine-on-good-morning')));
    await t.pumpAndSettle();
    expect(bob.routineCalls.single, {
      'op': 'enable',
      'id': 'good-morning',
      'on': false,
    });
    await t.tap(find.byKey(const Key('routine-good-morning')));
    await t.pumpAndSettle();
    await t.ensureVisible(find.byKey(const Key('routine-test')));
    await t.tap(find.byKey(const Key('routine-test')));
    await t.pumpAndSettle();
    expect(find.text('/say Good morning | /music play'), findsOneWidget);
    expect(bob.routineCalls.last['op'], 'test');
  });

  testWidgets('making a new routine sends exactly what was chosen', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-routines')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('add-routine')));
    await t.pumpAndSettle();
    await t.enterText(find.byKey(const Key('routine-name')), 'Bedtime');
    for (final d in ['sat', 'sun']) {
      await t.tap(find.byKey(Key('day-$d'))); // off at the weekend
    }
    await t.enterText(find.byKey(const Key('step-text-0')), 'Good night');
    await t.tap(find.byKey(const Key('add-step')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('step-do-1')));
    await t.pumpAndSettle();
    await t.tap(find.text('Music').last);
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('routine-save')));
    await t.pumpAndSettle();
    final sent = bob.routineCalls.single;
    expect(sent['op'], 'save');
    expect(sent['routine'], {
      'name': 'Bedtime',
      'at': '07:30',
      'days': ['mon', 'tue', 'wed', 'thu', 'fri'],
      'enabled': true,
      'actions': [
        {'do': 'say', 'text': 'Good night'},
        {'do': 'music', 'arg': 'play'},
      ],
    });
    expect(
      find.byKey(const Key('routine-save')),
      findsNothing,
    ); // back at the list
  });

  testWidgets("Bob's refusal is shown and nothing is lost", (t) async {
    await open(t);
    await t.tap(find.byKey(const Key('tab-routines')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('add-routine')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('routine-save')));
    await t.pumpAndSettle();
    expect(
      find.text('give the routine a name (up to 40 letters)'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('routine-name')), findsOneWidget);
  });

  testWidgets('running one by hand and deleting one ask first', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-routines')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('routine-good-morning')));
    await t.pumpAndSettle();
    await t.ensureVisible(find.byKey(const Key('routine-run')));
    await t.tap(find.byKey(const Key('routine-run')));
    await t.pumpAndSettle();
    await t.tap(find.text('Cancel'));
    await t.pumpAndSettle();
    expect(bob.routineCalls, isEmpty);
    await t.tap(find.byKey(const Key('routine-delete')));
    await t.pumpAndSettle();
    await t.tap(find.byKey(const Key('confirm-yes')));
    await t.pumpAndSettle();
    expect(bob.routineCalls.single, {'op': 'delete', 'id': 'good-morning'});
  });

  testWidgets('history can be searched and narrowed', (t) async {
    final bob = await open(t);
    await t.tap(find.byKey(const Key('tab-history')));
    await t.pumpAndSettle();
    expect(find.text('emergency stop (app:Kai)'), findsOneWidget);
    expect(find.text('2026-12-21 07:00:00 · adam'), findsOneWidget);
    await t.tap(find.byKey(const Key('kind-routine')));
    await t.pumpAndSettle();
    expect(bob.historyAsked, '|routine');
    expect(find.text('emergency stop (app:Kai)'), findsNothing);
    expect(find.text('ran Good morning (on time)'), findsOneWidget);
    await t.enterText(
      find.byKey(const Key('history-search')),
      'nothing like this',
    );
    await t.testTextInput.receiveAction(TextInputAction.search);
    await t.pumpAndSettle();
    expect(find.text('Nothing here yet.'), findsOneWidget);
  });
}

class _Refusing extends FakeBob {
  _Refusing(FakeBob from) {
    settings = from.settings;
  }
  @override
  Future<String> setAdminSetting(String key, String value) async =>
      throw BobApiException(
        400,
        'brain.tick_seconds should be between 0.5 and 600',
      );
}

class _Forbidden extends FakeBob {
  Never _no() => throw BobApiException(403, 'only the owner can manage Bob');
  @override
  Future<Map<String, dynamic>> adminProfiles() async => _no();
  @override
  Future<List<Map<String, dynamic>>> adminSettings() async => _no();
  @override
  Future<Map<String, dynamic>> adminDevices() async => _no();
}

class _Locked extends FakeBob {
  @override
  Future<Map<String, dynamic>> adminProfiles() async =>
      throw BobApiException(423, 'locked: choose who you are first');
}
