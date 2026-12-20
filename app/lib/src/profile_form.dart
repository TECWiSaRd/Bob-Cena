import 'package:flutter/foundation.dart';

/// One thing a profile can switch on or off, as Bob lists it (`FEATURES` in profiles.py).
class Feature {
  const Feature(this.word, this.label);
  final String word;
  final String label;

  static List<Feature> fromJson(Object? list) => [
    for (final f in (list as List?) ?? const [])
      Feature('${(f as Map)['word']}', '${f['label']}'),
  ];
}

/// What a profile means when nothing is written for it: no extra limits.
const Map<String, Object> profileDefaults = {
  'commands': ['*'],
  'deny': <String>[],
  'max_speed': 1.0,
  'chat': true,
  'claude_model': '',
  'claude_effort': '',
  'daily_usd': 0.0,
  'api_key': '',
  'about': '',
  'goal': '',
};

bool _same(Object? a, Object? b) {
  if (a is List && b is List) {
    return setEquals(
      a.toSet(),
      b.toSet(),
    ); // the order of a list of words means nothing
  }
  if (a is num && b is num) return a.toDouble() == b.toDouble();
  return a == b;
}

/// [own] laid over [parent] (a person's settings over everyone's, everyone's over the defaults).
Map<String, Object?> overlay(
  Map<String, Object?> parent,
  Map<String, Object?> own,
) => {...parent, ...own};

/// The settings for [parent] plus what a person's own section changes.
Map<String, Object?> effective(
  Map<String, Object?> parentOwn,
  Map<String, Object?> own,
) => overlay(overlay(profileDefaults, parentOwn), own);

/// Only the entries of [full] that differ from [inherited], so a person's section holds just what is special about them (and keeps
/// following "everyone" for the rest).
Map<String, Object?> onlyDifferences(
  Map<String, Object?> full,
  Map<String, Object?> inherited,
) => {
  for (final e in full.entries)
    if (!_same(e.value, inherited[e.key])) e.key: e.value,
};

/// The daily budget as typed: "" is no limit (0), "0,50" is 0.5. Null when it isn't an amount, or is too small to mean anything: that must
/// not quietly become "no limit".
double? parseBudget(String text) {
  final t = text.trim().replaceAll(',', '.');
  if (t.isEmpty) return 0;
  final v = double.tryParse(t);
  return v == null || !v.isFinite || (v != 0 && v < 0.01) ? null : v;
}

/// The editor's view of one profile: switches for each feature, a speed ceiling, whether they may chat, and the Claude settings.
class ProfileForm {
  ProfileForm({
    required this.allowed,
    required this.extraCommands,
    required this.extraDeny,
    required this.hadStar,
    required this.maxSpeed,
    required this.chat,
    required this.model,
    required this.effort,
    required this.dailyUsd,
    required this.apiKey,
    required this.about,
    required this.goal,
  });

  /// The feature words this person may use.
  Set<String> allowed;

  /// Words in their lists that the editor has no switch for (kept as they are).
  List<String> extraCommands;
  List<String> extraDeny;

  /// Did their list say "everything" ("*")? Then switching a feature off adds it to `deny`; otherwise `commands` names what is allowed.
  bool hadStar;
  double maxSpeed;
  bool chat;
  String model;
  String effort;
  double dailyUsd;
  String apiKey;
  String about;
  String goal;

  /// Read the effective settings (see [effective]) into switches.
  factory ProfileForm.fromEffective(
    Map<String, Object?> raw,
    List<Feature> features,
  ) {
    final words = {for (final f in features) f.word};
    final commands = [
      for (final c in (raw['commands'] as List? ?? ['*'])) '$c',
    ];
    final deny = [for (final d in (raw['deny'] as List? ?? const [])) '$d'];
    final star = commands.contains('*');
    return ProfileForm(
      allowed: {
        for (final w in words)
          if (!deny.contains(w) && (star || commands.contains(w))) w,
      },
      extraCommands: [
        for (final c in commands)
          if (c != '*' && !words.contains(c)) c,
      ],
      extraDeny: [
        for (final d in deny)
          if (!words.contains(d)) d,
      ],
      hadStar: star,
      maxSpeed: ((raw['max_speed'] as num?) ?? 1.0).toDouble(),
      chat: raw['chat'] != false,
      model: '${raw['claude_model'] ?? ''}',
      effort: '${raw['claude_effort'] ?? ''}',
      dailyUsd: ((raw['daily_usd'] as num?) ?? 0.0).toDouble(),
      apiKey: '${raw['api_key'] ?? ''}',
      about: '${raw['about'] ?? ''}',
      goal: '${raw['goal'] ?? ''}',
    );
  }

  /// All the settings these switches mean, in the shape profiles.toml holds them.
  Map<String, Object?> toFull(List<Feature> features) {
    final words = [for (final f in features) f.word];
    final off = [
      for (final w in words)
        if (!allowed.contains(w)) w,
    ];
    final List<String> commands;
    final List<String> deny;
    if (hadStar || (allowed.length == words.length && extraCommands.isEmpty)) {
      commands = const ['*'];
      deny = [...extraDeny, ...off];
    } else {
      commands = [
        for (final w in words)
          if (allowed.contains(w)) w,
        ...extraCommands,
      ];
      deny = [...extraDeny];
    }
    return {
      'commands': commands,
      'deny': deny,
      'max_speed': double.parse(maxSpeed.toStringAsFixed(2)),
      'chat': chat,
      'claude_model': model.trim(),
      'claude_effort': effort.trim(),
      'daily_usd': double.parse(dailyUsd.toStringAsFixed(2)),
      'api_key': apiKey.trim(),
      'about': about.trim(),
      'goal': goal.trim(),
    };
  }
}
