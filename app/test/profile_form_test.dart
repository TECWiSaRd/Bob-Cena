// How the editor's switches turn into profiles.toml settings, and back.
import 'package:bob_app/src/profile_form.dart';
import 'package:flutter_test/flutter_test.dart';

const features = [
  Feature('drive', 'Drive'),
  Feature('music', 'Music'),
  Feature('dance', 'Dance'),
  Feature('shutdown', 'Shut down'),
];

ProfileForm form(Map<String, Object?> own, [Map<String, Object?>? parent]) =>
    ProfileForm.fromEffective(effective(parent ?? {}, own), features);

void main() {
  test('nothing written means no limits', () {
    final f = form({});
    expect(f.allowed, {'drive', 'music', 'dance', 'shutdown'});
    expect(f.maxSpeed, 1.0);
    expect(f.chat, isTrue);
    expect(onlyDifferences(f.toFull(features), effective({}, {})), isEmpty);
  });

  test(
    'switching a feature off on an "everything" profile adds it to deny',
    () {
      final f = form({});
      f.allowed.remove('music');
      f.allowed.remove('shutdown');
      final own = onlyDifferences(f.toFull(features), effective({}, {}));
      expect(own, {
        'deny': ['music', 'shutdown'],
      });
    },
  );

  test('a profile with a short list keeps being a short list', () {
    final f = form({
      'commands': ['say', 'dance', 'drive'],
    });
    expect(f.allowed, {'dance', 'drive'});
    expect(f.extraCommands, [
      'say',
    ]); // not something the editor has a switch for: kept
    f.allowed.add('music');
    final full = f.toFull(features);
    expect(full['commands'], ['drive', 'music', 'dance', 'say']);
    expect(full['deny'], isEmpty);
  });

  test(
    'a short list does not quietly become "everything" when all switches are on',
    () {
      final f = form({
        'commands': ['say', 'drive', 'music', 'dance', 'shutdown'],
      });
      expect(f.allowed.length, features.length);
      expect(f.toFull(features)['commands'], isNot(['*']));
      expect(f.toFull(features)['commands'], contains('say'));
    },
  );

  test('words the editor has no switch for stay in deny', () {
    final f = form({
      'deny': ['vault', 'music'],
    });
    expect(f.extraDeny, ['vault']);
    expect(f.allowed.contains('music'), isFalse);
    expect(f.toFull(features)['deny'], ['vault', 'music']);
  });

  test('a person only holds what differs from everyone else', () {
    final everyone = {
      'max_speed': 0.5,
      'deny': ['shutdown'],
    };
    final f = form({'chat': false}, everyone);
    expect(f.maxSpeed, 0.5); // inherited
    expect(f.allowed.contains('shutdown'), isFalse);
    final own = onlyDifferences(f.toFull(features), effective(everyone, {}));
    expect(own, {'chat': false}); // and nothing else is written for them
    f.maxSpeed = 0.35;
    expect(onlyDifferences(f.toFull(features), effective(everyone, {})), {
      'chat': false,
      'max_speed': 0.35,
    });
  });

  test(
    'numbers from Bob compare equal whether they arrive as int or double',
    () {
      final f = form({'max_speed': 1, 'daily_usd': 0});
      expect(onlyDifferences(f.toFull(features), effective({}, {})), isEmpty);
    },
  );

  test('text is tidied and the Claude settings carry through', () {
    final f = form({
      'claude_model': 'haiku',
      'claude_effort': 'low',
      'daily_usd': 0.5,
      'about': '  Kai is 9.  ',
      'api_key': ' KAI_KEY ',
    });
    final own = onlyDifferences(f.toFull(features), effective({}, {}));
    expect(own['claude_model'], 'haiku');
    expect(own['claude_effort'], 'low');
    expect(own['daily_usd'], 0.5);
    expect(own['about'], 'Kai is 9.');
    expect(own['api_key'], 'KAI_KEY');
  });

  test('the order of a list of words is not a difference', () {
    final everyone = {
      'deny': ['shutdown', 'music'],
    };
    final f = form({}, everyone);
    expect(
      onlyDifferences(f.toFull(features), effective(everyone, {})),
      isEmpty,
    ); // opening and saving must not copy everyone's list into this person
  });

  test('a budget is an amount, or plainly not one', () {
    expect(parseBudget(''), 0);
    expect(parseBudget(' 0.5 '), 0.5);
    expect(parseBudget('0,50'), 0.5);
    expect(parseBudget('0'), 0);
    for (final bad in ['1.2.3', '.', '0.001', 'abc', '1,000.00']) {
      expect(parseBudget(bad), isNull, reason: bad);
    }
  });
}
