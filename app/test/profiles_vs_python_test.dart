// The app hides controls with its own copy of the profile rules (AppState.may). This checks those decisions word for word against Bob's
// own profile code (profiles.py), through the REAL Python server: a real pairing, the real /api/v1/me, and Bob's answer for each word.
//
//   BOB_PYTHON=/path/to/python flutter test test/profiles_vs_python_test.dart
import 'dart:io';

import 'package:bob_app/src/app_state.dart';
import 'package:bob_app/src/client.dart';
import 'package:flutter_test/flutter_test.dart';

import 'against_python_test.dart' show PyServer;

const words = [
  'wheels',
  'calibrate',
  'record',
  'face',
  'faces',
  'range',
  'sensor',
  'unmute',
  'quit',
  'exit',
  'nick',
  'nicknames',
  'pin',
  'pins',
  'home',
  'lights',
  'find',
  'h',
  '?',
  'colors',
  'colours',
  'vault',
  'secrets',
  'bluetooth',
  'ble',
  'profiles',
  'profile',
  'cost',
  'usage',
  'mic',
  'listen',
  'music',
  'drive',
  'fwd',
  'back',
  'left',
  'right',
  'move',
  'strafe',
  'sleep',
  'pause',
  'hush',
  'resume',
  'go',
  'auto',
  'shutdown',
  'set',
  'estop',
  'stop',
  'help',
  'me',
  'whoami',
  'say',
  'dance',
  'color',
  'colour',
  'camera',
  'cam',
  'follow',
  'goto',
  'mute',
  'tell',
  'ask',
];

void main() {
  late Directory dir;
  late PyServer py;

  setUpAll(() async {
    dir = Directory.systemTemp.createTempSync('bobProfiles');
    py = await PyServer.start(dir);
  });

  tearDownAll(() async {
    await py.stop();
    dir.deleteSync(recursive: true);
  });

  Future<void> checkPerson(String device, String toml) async {
    final file = File('${dir.path}/profiles.toml')..writeAsStringSync(toml);
    expect((await py.ask('profile-file ${file.path}'))['problem'], '');
    final pairing = BobClient(host: '127.0.0.1', port: py.port);
    final profile = await pairing.pair(await py.code(), device);
    pairing.close();
    final c = BobClient.fromProfile(profile);
    final me = await c.me(); // the real /api/v1/me, from the real server
    c.close();
    expect(me['person'], device);
    expect(me['owner'], isFalse);
    final s = AppState(autoConnect: false)..me = me;
    final bob = await py.ask(
      'profile-allows ${device.toLowerCase()} ${words.join(' ')}',
    );
    final allows = bob['allows'] as Map;
    for (final w in words) {
      expect(s.may(w), allows[w], reason: '$device: "$w"');
    }
    expect(s.mayChat, bob['chat']);
    s.dispose();
  }

  test(
    'a person with things denied: the app and Bob agree on every word',
    () async {
      await checkPerson('KaiPhone', '''
[everyone]
deny = ["shutdown", "set"]

[person.kaiphone]
deny = ["music", "drive", "sleep", "pause", "face", "lights", "follow", "mute", "calibrate", "record"]
chat = false
''');
    },
  );

  test(
    'a person with only a short list: the app and Bob agree on every word',
    () async {
      await checkPerson('SamPhone', '''
[person.samphone]
commands = ["say", "dance", "color", "camera"]
''');
    },
  );

  test(
    'someone with no section of their own gets everyone, the same on both sides',
    () async {
      await checkPerson('ZoePhone', '''
[everyone]
deny = ["shutdown", "fwd", "colour", "hush"]
''');
    },
  );
}
