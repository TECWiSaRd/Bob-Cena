// A shared tablet (/pair shared) against the REAL Python server: real pairing, real PINs (pins.py), real sessions.
//
//   BOB_PYTHON=/path/to/python flutter test test/tablet_vs_python_test.dart
import 'dart:io';

import 'package:bob_app/src/client.dart';
import 'package:flutter_test/flutter_test.dart';

import 'against_python_test.dart' show PyServer;

void main() {
  late Directory dir;
  late PyServer py;
  late BobClient tablet;

  setUpAll(() async {
    dir = Directory.systemTemp.createTempSync('bobTablet');
    py = await PyServer.start(dir);
    await py.ask('pin Kai 4821');
    await py.ask('pin adam 90210');
    final pairing = BobClient(host: '127.0.0.1', port: py.port);
    final code = (await py.ask('code-shared'))['code'] as String;
    final profile = await pairing.pair(code, 'Kitchen tablet', user: 'Sam');
    pairing.close();
    expect(
      profile.user,
      isNull,
    ); // a shared tablet belongs to nobody, whatever was typed
    expect(
      profile.shared,
      isTrue,
    ); // and it remembers that, so it stays locked even when Bob can't be reached
    final personal = BobClient(host: '127.0.0.1', port: py.port);
    final mine = await personal.pair(await py.codeFor('adam'), "Adam's Mac");
    personal.close();
    expect(mine.shared, isFalse);
    tablet = BobClient.fromProfile(profile);
  });

  tearDownAll(() async {
    tablet.close();
    await py.stop();
    dir.deleteSync(recursive: true);
  });

  test('locked, it shows the picker and can only stop Bob', () async {
    final me = await tablet.me();
    expect(me['shared'], isTrue);
    expect(me['locked'], isTrue);
    expect(me['person'], isNull);
    expect(await tablet.people(), ['adam', 'Kai']);
    await expectLater(
      tablet.command('/say hi'),
      throwsA(isA<BobApiException>().having((e) => e.locked, 'locked', isTrue)),
    );
    expect(await tablet.command('/estop'), contains('estop'));
    final handled = (await py.ask('handled'))['handled'] as List;
    expect(handled.map((h) => h[0]), ['/estop']);
  });

  test('a wrong PIN is refused with a plain message', () async {
    await expectLater(
      tablet.switchPerson('Kai', '0000'),
      throwsA(
        isA<BobApiException>().having(
          (e) => e.message,
          'message',
          "that PIN isn't right",
        ),
      ),
    );
    expect(tablet.session, isNull);
  });

  test(
    'with the right PIN it acts as that person, until it is locked',
    () async {
      expect(await tablet.switchPerson('kai', '4821'), 'Kai');
      final me = await tablet.me();
      expect(me['person'], 'Kai');
      expect(me['locked'], isFalse);
      await tablet.command('/say hi');
      final handled = (await py.ask('handled'))['handled'] as List;
      expect(handled.last, ['/say hi', 'app:Kai']);
      await tablet.lock();
      expect(tablet.session, isNull);
      expect((await tablet.me())['locked'], isTrue);
    },
  );

  test('changing your PIN on the tablet needs the old one', () async {
    await tablet.switchPerson('Kai', '4821');
    await expectLater(tablet.setPin('1357'), throwsA(isA<BobApiException>()));
    await tablet.setPin('1357', current: '4821');
    await tablet.lock();
    expect(await tablet.switchPerson('Kai', '1357'), 'Kai');
    await tablet.lock();
  });

  test(
    'a nickname is kept by Bob and shown on the lock screen, the real name stays',
    () async {
      await tablet.switchPerson('Kai', '1357');
      expect(await tablet.setNickname('  Dino   Boy '), 'Dino Boy');
      expect((await tablet.me())['nickname'], 'Dino Boy');
      expect((await tablet.me())['person'], 'Kai');
      await tablet.command('/say hi');
      final handled = (await py.ask('handled'))['handled'] as List;
      expect(handled.last, [
        '/say hi',
        'app:Kai',
      ]); // Bob still acts on the real name
      await tablet.lock();
      final info = await tablet.peopleInfo();
      expect(info['people'], contains('Kai'));
      expect(info['nicknames'], {'Kai': 'Dino Boy'});
      await tablet.switchPerson('Kai', '1357');
      expect(
        await tablet.setNickname(''),
        isNull,
      ); // empty: the real name again
      await tablet.lock();
      expect((await tablet.peopleInfo())['nicknames'], isEmpty);
    },
  );
}
