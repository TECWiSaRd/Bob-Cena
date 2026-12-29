// The Manage Bob calls against the REAL Python server: real pairing as the owner (and as a friend), the real profile writer and checker.
//
//   BOB_PYTHON=/path/to/python flutter test test/manage_vs_python_test.dart
import 'dart:io';

import 'package:bob_app/src/client.dart';
import 'package:flutter_test/flutter_test.dart';

import 'against_python_test.dart' show PyServer;

void main() {
  late Directory dir;
  late PyServer py;
  late BobClient owner;
  late BobClient friend;

  Future<BobClient> pairAs(String person, String device) async {
    final pairing = BobClient(host: '127.0.0.1', port: py.port);
    final profile = await pairing.pair(await py.codeFor(person), device);
    pairing.close();
    return BobClient.fromProfile(profile);
  }

  setUpAll(() async {
    dir = Directory.systemTemp.createTempSync('bobManage');
    py = await PyServer.start(dir);
    owner = await pairAs('adam', "Adam's Mac");
    friend = await pairAs('sam', "Sam's phone");
  });

  tearDownAll(() async {
    owner.close();
    friend.close();
    await py.stop();
    dir.deleteSync(recursive: true);
  });

  test('a friend is refused every Manage Bob call', () async {
    final calls = <Future<Object?> Function()>[
      friend.adminProfiles,
      () => friend.saveAdminProfiles({'people': {}}),
      friend.adminSettings,
      () => friend.setAdminSetting('brain.tick_seconds', '3'),
      friend.adminDevices,
      () => friend.adminDeviceOp({'op': 'remove', 'name': 'x'}),
      () => friend.adminPair(person: 'kai'),
    ];
    for (final call in calls) {
      await expectLater(
        call(),
        throwsA(isA<BobApiException>().having((e) => e.status, 'status', 403)),
      );
    }
  });

  test(
    'the owner saves profiles, Bob checks them and writes the file',
    () async {
      final doc = await owner.adminProfiles();
      expect(doc['owner'], 'adam');
      expect(doc['people'], isEmpty);
      expect(
        (doc['features'] as List).map((f) => (f as Map)['word']),
        contains('drive'),
      );
      await owner.saveAdminProfiles({
        'keys_only': true,
        'everyone': {
          'deny': ['shutdown'],
        },
        'people': {
          'kai': {'max_speed': 0.35, 'chat': false, 'about': 'Kai is 9.'},
        },
      });
      final after = await owner.adminProfiles();
      expect(after['keys_only'], isTrue);
      expect((after['people'] as Map)['kai'], {
        'max_speed': 0.35,
        'chat': false,
        'about': 'Kai is 9.',
      });
      final text = (await py.ask('profiles-file'))['text'] as String;
      expect(text, contains('per_person_keys_only = true'));
      expect(text, contains('[person."kai"]'));
    },
  );

  test(
    'a bad profile is refused with Bob\'s own reason and nothing changes',
    () async {
      final before = (await py.ask('profiles-file'))['text'];
      await expectLater(
        owner.saveAdminProfiles({
          'people': {
            'kai': {'max_speed': 7},
          },
        }),
        throwsA(
          isA<BobApiException>()
              .having((e) => e.status, 'status', 400)
              .having(
                (e) => e.message,
                'message',
                contains('max_speed should be between 0 and 1'),
              ),
        ),
      );
      expect((await py.ask('profiles-file'))['text'], before);
    },
  );

  test(
    'live settings: listed without wheel inversion, changed through /set, bad values refused',
    () async {
      final rows = await owner.adminSettings();
      final keys = rows.map((r) => r['key']).toList();
      expect(keys, contains('brain.tick_seconds'));
      expect(keys.where((k) => '$k'.startsWith('drive.')), isEmpty);
      await owner.setAdminSetting('brain.tick_seconds', '3');
      final handled = (await py.ask('handled'))['handled'] as List;
      expect(handled.last, ['/set brain.tick_seconds 3', null]);
      for (final bad in [
        ['brain.tick_seconds', '0.01'],
        ['drive.left_invert', 'true'],
      ]) {
        await expectLater(
          owner.setAdminSetting(bad[0], bad[1]),
          throwsA(
            isA<BobApiException>().having((e) => e.status, 'status', 400),
          ),
        );
      }
    },
  );

  test('devices and pairing codes', () async {
    final data = await owner.adminDevices();
    final names = (data['devices'] as List).map((d) => (d as Map)['name']);
    expect(names, containsAll(["Adam's Mac", "Sam's phone"]));
    final out = await owner.adminPair(person: 'Kai');
    expect(out, 'did /pair Kai'); // the console command ran, as the owner
    await owner.adminDeviceOp({
      'op': 'share',
      'name': "Sam's phone",
      'on': true,
    });
    final handled = (await py.ask('handled'))['handled'] as List;
    expect(handled.last, ["/devices share Sam's phone on", null]);
  });

  test('renaming a device, and saying whose an old one is', () async {
    await py.ask('whose-nobodys');
    final before = await owner.adminDevices();
    expect(before['people'], containsAll(['adam', 'sam']));
    expect(
      await owner.adminDeviceOp({
        'op': 'claim',
        'name': 'Old phone',
        'person': 'Kai',
      }),
      'Old phone is now for Kai (app only)',
    );
    expect(
      await owner.adminDeviceOp({
        'op': 'rename',
        'name': 'Old phone',
        'to': "Kai's phone",
      }),
      "Old phone is now called Kai's phone",
    );
    final after = (await owner.adminDevices())['devices'] as List;
    final it = after.cast<Map>().singleWhere((d) => d['name'] == "Kai's phone");
    expect(it['person'], 'Kai');
    // this very device: it goes on working, and learns its new name from Bob
    await owner.adminDeviceOp({
      'op': 'rename',
      'name': "Adam's Mac",
      'to': 'Studio Mac',
    });
    final me = await owner.me();
    expect((me['device'], me['owner']), ('Studio Mac', true));
    await owner.adminDeviceOp({
      'op': 'rename',
      'name': 'Studio Mac',
      'to': "Adam's Mac",
    });
  });

  test('routines and history through the real server', () async {
    final doc = await owner.adminRoutines();
    expect(doc['routines'], isEmpty);
    expect(
      (doc['actions'] as Map).keys,
      containsAll(['say', 'music', 'sleep']),
    );
    await owner.routineOp({
      'op': 'save',
      'routine': {
        'name': 'Good morning',
        'at': '07:30',
        'days': ['mon'],
        'actions': [
          {'do': 'say', 'text': 'hi'},
        ],
      },
    });
    final after = await owner.adminRoutines();
    expect(
      ((after['routines'] as List).single as Map)['summary'],
      '07:30 mon: say hi',
    );
    expect(
      await owner.routineOp({'op': 'test', 'id': 'good-morning'}),
      contains('/say hi'),
    );
    final hist = await owner.adminHistory(
      words: 'Good morning',
      kind: 'routine',
    );
    expect(
      ((hist['rows'] as List).first as Map)['text'],
      contains('saved Good morning'),
    );
    await expectLater(
      friend.adminHistory(),
      throwsA(isA<BobApiException>().having((e) => e.status, 'status', 403)),
    );
  });
}
