import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import 'app_state.dart';
import 'client.dart';
import 'estop_button.dart';
import 'profile_form.dart';

/// Manage Bob (owner only: Bob refuses everyone else, so a friend who somehow got here could change nothing).
/// People and their profiles, the settings that can change while Bob runs, and paired devices with their PINs.
class ManageScreen extends StatelessWidget {
  const ManageScreen({super.key, required this.api});
  final ManageApi api;

  @override
  Widget build(BuildContext context) {
    return DefaultTabController(
      length: 3,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('Manage Bob'),
          bottom: const TabBar(
            tabs: [
              Tab(key: Key('tab-people'), text: 'People'),
              Tab(key: Key('tab-settings'), text: 'Settings'),
              Tab(key: Key('tab-devices'), text: 'Devices'),
            ],
          ),
        ),
        bottomNavigationBar: const EstopBar(),
        body: TabBarView(
          children: [
            PeopleTab(api: api),
            SettingsTab(api: api),
            DevicesTab(api: api),
          ],
        ),
      ),
    );
  }
}

/// What to tell the owner about a failure. If it is because the tablet has locked, the app goes back to its lock screen.
String explain(BuildContext context, Object error) {
  if (error is! BobApiException) return "Can't reach Bob";
  if (error.locked) context.read<AppState>().sessionEnded();
  return error.message;
}

/// Run something that talks to Bob and tell the owner plainly if it didn't work. Returns null on failure.
Future<T?> attempt<T>(BuildContext context, Future<T> Function() work) async {
  try {
    return await work();
  } catch (e) {
    if (context.mounted) {
      final text = explain(context, e);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
    }
  }
  return null;
}

Future<bool> confirm(
  BuildContext context,
  String title,
  String body, {
  String yes = 'Yes',
}) async =>
    (await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(title),
        content: Text(body),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            key: const Key('confirm-yes'),
            onPressed: () => Navigator.pop(c, true),
            child: Text(yes),
          ),
        ],
      ),
    )) ==
    true;

Widget _loading(Object? error, VoidCallback retry) => Center(
  child: error == null
      ? const CircularProgressIndicator()
      : Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text('$error', textAlign: TextAlign.center),
            const SizedBox(height: 12),
            FilledButton(onPressed: retry, child: const Text('Try again')),
          ],
        ),
);

// ======================================================================================================================
// People
// ======================================================================================================================
class PeopleTab extends StatefulWidget {
  const PeopleTab({super.key, required this.api});
  final ManageApi api;

  @override
  State<PeopleTab> createState() => _PeopleTabState();
}

class _PeopleTabState extends State<PeopleTab> {
  Map<String, dynamic>? _doc;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final doc = await widget.api.adminProfiles();
      if (mounted) setState(() => _doc = doc);
    } catch (e) {
      if (mounted) setState(() => _error = explain(context, e));
    }
  }

  List<Feature> get _features => Feature.fromJson(_doc?['features']);
  Map<String, Object?> get _everyone =>
      Map<String, Object?>.from((_doc?['everyone'] as Map?) ?? const {});
  Map<String, Map<String, Object?>> get _people => {
    for (final e in ((_doc?['people'] as Map?) ?? const {}).entries)
      '${e.key}': Map<String, Object?>.from(e.value as Map),
  };

  /// Save the whole document (Bob checks it and keeps the old file as a backup), then show what Bob now has.
  Future<bool> _save({
    bool? keysOnly,
    Map<String, Object?>? everyone,
    Map<String, Map<String, Object?>>? people,
  }) async {
    if ('${_doc?['problem'] ?? ''}'.isNotEmpty &&
        !await confirm(
          context,
          'Replace the broken file?',
          "Bob couldn't read profiles.toml, so only what you see here will be saved. Anyone's limits that "
              "aren't shown are gone until you set them again. The broken file is kept on Bob as profiles.toml.broken.",
          yes: 'Replace it',
        )) {
      return false;
    }
    if (!mounted) return false;
    final doc = {
      'rev': _doc?['rev'],
      'keys_only': keysOnly ?? _doc?['keys_only'] == true,
      'everyone': everyone ?? _everyone,
      'people': people ?? _people,
    };
    final ok = await attempt(context, () async {
      await widget.api.saveAdminProfiles(doc);
      return true;
    });
    if (ok == true) await _load();
    return ok == true;
  }

  Future<void> _edit(String? person) async {
    // person == null: the settings everyone without a profile of their own gets
    final owner = '${_doc?['owner']}';
    // (you don't follow everyone else's settings: they are for guests)
    final inheritedFrom = person == null || person == owner
        ? <String, Object?>{}
        : _everyone;
    final own = person == null ? _everyone : (_people[person] ?? {});
    final result = await Navigator.of(context).push<Object>(
      MaterialPageRoute(
        builder: (_) => PersonEditor(
          title: person ?? 'Everyone else',
          isEveryone: person == null,
          isOwner: person == owner,
          features: _features,
          inherited: inheritedFrom,
          own: own,
          keyName: person == null
              ? null
              : '${(_doc?['key_names'] as Map?)?[person] ?? ''}',
          keysOnly: _doc?['keys_only'] == true,
        ),
      ),
    );
    if (result == null || !mounted) return;
    if (result == 'remove') {
      await _save(people: {..._people}..remove(person));
    } else if (result is Map<String, Object?>) {
      if (person == null) {
        await _save(everyone: result);
      } else {
        await _save(people: {..._people, person: result});
      }
    }
  }

  Future<void> _add() async {
    final controller = TextEditingController();
    final name = await showDialog<String>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Add a person'),
        content: TextField(
          key: const Key('new-person'),
          controller: controller,
          autofocus: true,
          textCapitalization: TextCapitalization.words,
          decoration: const InputDecoration(
            labelText: 'Their name, as they use it on Bob',
            helperText:
                'It must match the name they paired with (or their Pi login).',
            helperMaxLines: 2,
          ),
          onSubmitted: (v) => Navigator.pop(c, v),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c),
            child: const Text('Cancel'),
          ),
          FilledButton(
            key: const Key('new-person-ok'),
            onPressed: () => Navigator.pop(c, controller.text),
            child: const Text('Add'),
          ),
        ],
      ),
    );
    final key = (name ?? '').trim().split(RegExp(r'\s+')).join(' ');
    if (key.isEmpty || !mounted) return;
    if (_people.keys.any((k) => k.toLowerCase() == key.toLowerCase())) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('$key already has a profile')));
      return;
    }
    if (await _save(people: {..._people, key.toLowerCase(): {}})) {
      await _edit(key.toLowerCase());
    }
  }

  @override
  Widget build(BuildContext context) {
    final doc = _doc;
    if (doc == null) return _loading(_error, _load);
    final owner = '${doc['owner']}';
    final people = _people;
    final problem = '${doc['problem'] ?? ''}';
    final scheme = Theme.of(context).colorScheme;
    String summary(Map<String, Object?> own) {
      final full = effective(_everyone, own);
      final f = ProfileForm.fromEffective(full, _features);
      final parts = <String>[
        if (!f.chat) 'no Claude chat',
        if (f.maxSpeed < 1.0) 'speed ${(f.maxSpeed * 100).round()}%',
        if (f.allowed.length < _features.length)
          '${_features.length - f.allowed.length} switched off',
        if (f.model.isNotEmpty) 'Claude ${f.model}',
        if (f.dailyUsd > 0) '\$${f.dailyUsd.toStringAsFixed(2)} a day',
      ];
      return parts.isEmpty ? 'no extra limits' : parts.join(' · ');
    }

    return ListView(
      key: const Key('people-list'),
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 96),
      children: [
        if (problem.isNotEmpty)
          Card(
            color: scheme.errorContainer,
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Text(
                'profiles.toml on Bob is broken, so everyone but you is limited '
                'to the emergency stop: $problem',
                style: TextStyle(color: scheme.onErrorContainer),
              ),
            ),
          ),
        ListTile(
          key: const Key('person-everyone'),
          contentPadding: EdgeInsets.zero,
          leading: const Icon(Icons.groups_outlined),
          title: const Text('Everyone else'),
          subtitle: Text('People with no profile of their own: ${summary({})}'),
          trailing: const Icon(Icons.chevron_right),
          onTap: () => _edit(null),
        ),
        const Divider(),
        for (final name in ({...people.keys, owner}.toList()..sort()))
          ListTile(
            key: Key('person-$name'),
            contentPadding: EdgeInsets.zero,
            leading: CircleAvatar(
              child: Text(name.isEmpty ? '?' : name[0].toUpperCase()),
            ),
            title: Text(name == owner ? '$name (you, the owner)' : name),
            subtitle: Text(
              name == owner
                  ? 'No limits. Only the Claude settings apply.'
                  : summary(people[name] ?? {}),
            ),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => _edit(name),
          ),
        const Divider(),
        SwitchListTile(
          key: const Key('keys-only'),
          contentPadding: EdgeInsets.zero,
          title: const Text('Everyone uses their own Claude key'),
          subtitle: const Text(
            'No shared key: each person needs a key in the vault '
            '(python3 vault.py set ANTHROPIC_API_KEY_NAME), and Bob thinks '
            'on his own with yours.',
          ),
          value: doc['keys_only'] == true,
          onChanged: (v) => _save(keysOnly: v),
        ),
        const SizedBox(height: 8),
        FilledButton.tonalIcon(
          key: const Key('add-person'),
          onPressed: _add,
          icon: const Icon(Icons.person_add_alt_1),
          label: const Text('Add a person'),
        ),
        const SizedBox(height: 8),
        Text(
          'A profile can only take things away. Pins, wheel set-up and the '
          'emergency stop are never part of it. Saving keeps the old file on '
          "Bob as profiles.toml.bak. (To let someone in at all, pair their "
          'device on the Devices tab.)',
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
      ],
    );
  }
}

/// Edit one person's profile (or everyone else's). Pops with the new section (only what differs from what they inherit),
/// 'remove', or nothing.
class PersonEditor extends StatefulWidget {
  const PersonEditor({
    super.key,
    required this.title,
    required this.isEveryone,
    required this.isOwner,
    required this.features,
    required this.inherited,
    required this.own,
    required this.keyName,
    required this.keysOnly,
  });
  final String title;
  final bool isEveryone;
  final bool isOwner;
  final List<Feature> features;
  final Map<String, Object?> inherited;
  final Map<String, Object?> own;
  final String? keyName;
  final bool keysOnly;

  @override
  State<PersonEditor> createState() => _PersonEditorState();
}

const _models = ['', 'haiku', 'sonnet', 'opus'];
const _efforts = ['', 'low', 'medium', 'high'];

class _PersonEditorState extends State<PersonEditor> {
  late final ProfileForm _f = ProfileForm.fromEffective(
    effective(widget.inherited, widget.own),
    widget.features,
  );
  late final _budget = TextEditingController(
    text: _f.dailyUsd == 0 ? '' : _f.dailyUsd.toStringAsFixed(2),
  );
  late final _about = TextEditingController(text: _f.about);
  late final _goal = TextEditingController(text: _f.goal);
  late final _apiKey = TextEditingController(text: _f.apiKey);

  String? _budgetProblem;

  @override
  void dispose() {
    _budget.dispose();
    _about.dispose();
    _goal.dispose();
    _apiKey.dispose();
    super.dispose();
  }

  void _done() {
    final budget = parseBudget(_budget.text);
    if (budget == null) {
      setState(() => _budgetProblem = 'Type an amount like 0.50');
      return;
    }
    _f
      ..dailyUsd = budget
      ..about = _about.text
      ..goal = _goal.text
      ..apiKey = _apiKey.text;
    final full = _f.toFull(widget.features);
    // The owner has no limits, so only their Claude settings are kept.
    final keep = widget.isOwner
        ? {
            for (final k in const [
              'claude_model',
              'claude_effort',
              'api_key',
              'about',
              'goal',
            ])
              k: full[k],
          }
        : full;
    final parent = effective(
      widget.isEveryone ? <String, Object?>{} : widget.inherited,
      {},
    );
    Navigator.pop(context, onlyDifferences(keep, parent));
  }

  Widget _dropdown(
    String label,
    String value,
    List<String> options,
    ValueChanged<String> onChanged, {
    required Key key,
    required String Function(String) show,
  }) {
    final items = {...options, value}.toList();
    return DropdownButtonFormField<String>(
      key: key,
      initialValue: value,
      decoration: InputDecoration(labelText: label),
      items: [
        for (final o in items) DropdownMenuItem(value: o, child: Text(show(o))),
      ],
      onChanged: (v) => onChanged(v ?? ''),
    );
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final f = _f;
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title),
        actions: [
          TextButton(
            key: const Key('profile-save'),
            onPressed: _done,
            child: const Text('Save'),
          ),
        ],
      ),
      bottomNavigationBar: const EstopBar(),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 48),
        children: [
          if (widget.isOwner)
            const Padding(
              padding: EdgeInsets.only(bottom: 8),
              child: Text(
                'You are the owner, so nothing here limits you. These are the '
                'Claude settings used when you talk to Bob.',
              ),
            )
          else ...[
            Text('Speed', style: Theme.of(context).textTheme.titleSmall),
            Slider(
              key: const Key('max-speed'),
              value: f.maxSpeed.clamp(0.05, 1.0),
              min: 0.05,
              max: 1.0,
              divisions: 19,
              label: f.maxSpeed >= 1.0
                  ? 'no extra limit'
                  : '${(f.maxSpeed * 100).round()}%',
              onChanged: (v) => setState(() => f.maxSpeed = v),
            ),
            Text(
              f.maxSpeed >= 1.0
                  ? "No extra limit (Bob's own speed cap still applies)."
                  : 'Never faster than ${(f.maxSpeed * 100).round()}% of full power, and never above Bob\'s own speed cap.',
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
            const SizedBox(height: 12),
            SwitchListTile(
              key: const Key('chat'),
              contentPadding: EdgeInsets.zero,
              title: const Text('May talk to Claude'),
              value: f.chat,
              onChanged: (v) => setState(() => f.chat = v),
            ),
            const SizedBox(height: 8),
            Text('May use', style: Theme.of(context).textTheme.titleSmall),
            for (final feature in widget.features)
              SwitchListTile(
                key: Key('feature-${feature.word}'),
                dense: true,
                contentPadding: EdgeInsets.zero,
                title: Text(feature.label),
                subtitle: Text(feature.word),
                value: f.allowed.contains(feature.word),
                onChanged: (v) => setState(
                  () => v
                      ? f.allowed.add(feature.word)
                      : f.allowed.remove(feature.word),
                ),
              ),
            Text(
              'The emergency stop, help and /me always work.',
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
            const SizedBox(height: 16),
          ],
          Text('Claude', style: Theme.of(context).textTheme.titleSmall),
          const SizedBox(height: 8),
          _dropdown(
            'Model',
            f.model,
            _models,
            (v) => setState(() => f.model = v),
            key: const Key('claude-model'),
            show: (o) => o.isEmpty ? "Bob's own" : o,
          ),
          const SizedBox(height: 12),
          _dropdown(
            'Effort',
            f.effort,
            _efforts,
            (v) => setState(() => f.effort = v),
            key: const Key('claude-effort'),
            show: (o) => o.isEmpty ? "Bob's own" : o,
          ),
          if (!widget.isOwner) ...[
            const SizedBox(height: 12),
            TextField(
              key: const Key('daily-budget'),
              controller: _budget,
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
              ),
              inputFormatters: [
                FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]')),
              ],
              decoration: InputDecoration(
                labelText: 'Most Claude can cost a day (dollars)',
                helperText: 'Leave empty for no limit',
                errorText: _budgetProblem,
              ),
            ),
          ],
          if (widget.keyName != null) ...[
            const SizedBox(height: 12),
            TextField(
              key: const Key('api-key-name'),
              controller: _apiKey,
              autocorrect: false,
              decoration: InputDecoration(
                labelText: 'Name of their key in the vault',
                helperText: widget.keysOnly
                    ? 'Empty means ${widget.keyName}. Store it on the Pi: python3 vault.py set NAME'
                    : 'Optional: their own Claude key, billed to them. Empty means the shared key. '
                          'Store it on the Pi: python3 vault.py set ${widget.keyName}',
                helperMaxLines: 3,
              ),
            ),
          ],
          const SizedBox(height: 12),
          TextField(
            key: const Key('about'),
            controller: _about,
            maxLines: 3,
            maxLength: 600,
            decoration: const InputDecoration(
              labelText: 'About them (Bob is told this)',
              hintText:
                  'Kai is 9 and loves dinosaurs. Keep it simple and kind.',
            ),
          ),
          const SizedBox(height: 8),
          TextField(
            key: const Key('goal'),
            controller: _goal,
            maxLines: 2,
            maxLength: 600,
            decoration: const InputDecoration(
              labelText: 'What Bob should aim for with them',
              hintText: 'Play hide and seek.',
            ),
          ),
          if (!widget.isEveryone && !widget.isOwner) ...[
            const SizedBox(height: 16),
            OutlinedButton.icon(
              key: const Key('remove-person'),
              style: OutlinedButton.styleFrom(foregroundColor: scheme.error),
              onPressed: () async {
                if (await confirm(
                      context,
                      'Remove ${widget.title}\'s profile?',
                      'They keep their paired devices, and fall back to the '
                          '"Everyone else" settings.',
                      yes: 'Remove',
                    ) &&
                    context.mounted) {
                  Navigator.pop(context, 'remove');
                }
              },
              icon: const Icon(Icons.delete_outline),
              label: const Text('Remove this profile'),
            ),
          ],
        ],
      ),
    );
  }
}

// ======================================================================================================================
// Settings
// ======================================================================================================================
class SettingsTab extends StatefulWidget {
  const SettingsTab({super.key, required this.api});
  final ManageApi api;

  @override
  State<SettingsTab> createState() => _SettingsTabState();
}

class _SettingsTabState extends State<SettingsTab> {
  List<Map<String, dynamic>>? _rows;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final rows = await widget.api.adminSettings();
      if (mounted) setState(() => _rows = rows);
    } catch (e) {
      if (mounted) setState(() => _error = explain(context, e));
    }
  }

  String _show(Object? v) => v is bool ? (v ? 'on' : 'off') : '$v';

  Future<void> _change(Map<String, dynamic> row) async {
    final key = '${row['key']}';
    final kind = '${row['kind']}';
    String? value;
    if (kind == 'bool') {
      value = row['value'] == true ? 'off' : 'on';
    } else if (kind == 'choice') {
      value = await showDialog<String>(
        context: context,
        builder: (c) => SimpleDialog(
          title: Text(key),
          children: [
            for (final o in (row['choices'] as List))
              SimpleDialogOption(
                onPressed: () => Navigator.pop(c, '$o'),
                child: Text('$o', style: const TextStyle(fontSize: 16)),
              ),
          ],
        ),
      );
    } else {
      final controller = TextEditingController(text: '${row['value']}');
      final hint = row['min'] != null
          ? 'between ${row['min']} and ${row['max']}'
          : null;
      value = await showDialog<String>(
        context: context,
        builder: (c) => AlertDialog(
          title: Text(key),
          content: TextField(
            key: const Key('setting-value'),
            controller: controller,
            autofocus: true,
            keyboardType: kind == 'text'
                ? TextInputType.text
                : const TextInputType.numberWithOptions(
                    decimal: true,
                    signed: false,
                  ),
            decoration: InputDecoration(helperText: hint),
            onSubmitted: (v) => Navigator.pop(c, v),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(c),
              child: const Text('Cancel'),
            ),
            FilledButton(
              key: const Key('setting-ok'),
              onPressed: () => Navigator.pop(c, controller.text),
              child: const Text('Save'),
            ),
          ],
        ),
      );
    }
    if (value == null || !mounted) return;
    final out = await attempt(
      context,
      () => widget.api.setAdminSetting(key, value!),
    );
    if (out != null && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(out)));
      await _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final rows = _rows;
    if (rows == null) return _loading(_error, _load);
    final scheme = Theme.of(context).colorScheme;
    return ListView(
      key: const Key('settings-list'),
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 48),
      children: [
        for (final row in rows)
          ListTile(
            key: Key('setting-${row['key']}'),
            contentPadding: EdgeInsets.zero,
            title: Text('${row['label'] ?? row['key']}'),
            subtitle: Text(
              [
                if (row['label'] != null) '${row['key']}',
                if (row['min'] != null)
                  'between ${row['min']} and ${row['max']}',
              ].join(' · '),
            ),
            trailing: Text(
              _show(row['value']),
              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
            ),
            onTap: () => _change(row),
          ),
        const SizedBox(height: 8),
        Text(
          'These change at once and are kept for next time. Pins, speed caps, '
          'move times and the wheel set-up can only be changed in '
          'config.local.toml on the Pi, on purpose.',
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
      ],
    );
  }
}

// ======================================================================================================================
// Devices
// ======================================================================================================================
class DevicesTab extends StatefulWidget {
  const DevicesTab({super.key, required this.api});
  final ManageApi api;

  @override
  State<DevicesTab> createState() => _DevicesTabState();
}

class _DevicesTabState extends State<DevicesTab> {
  Map<String, dynamic>? _data;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final data = await widget.api.adminDevices();
      if (mounted) setState(() => _data = data);
    } catch (e) {
      if (mounted) setState(() => _error = explain(context, e));
    }
  }

  Future<void> _op(Map<String, dynamic> body) async {
    final out = await attempt(context, () => widget.api.adminDeviceOp(body));
    if (out != null && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(out)));
      // This may be the very device that was just shared: find out now, not a minute later.
      await context.read<AppState>().refreshMe();
      if (mounted) await _load();
    }
  }

  Future<void> _pair({String? person, bool shared = false}) async {
    final out = await attempt(
      context,
      () => widget.api.adminPair(person: person, shared: shared),
    );
    if (out == null || !mounted) return;
    final code = RegExp(
      r'[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}',
    ).firstMatch(out)?.group(0);
    await showDialog<void>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(code == null ? 'Pairing' : 'Pairing code'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (code != null)
                Center(
                  child: SelectableText(
                    code,
                    key: const Key('pair-code'),
                    style: const TextStyle(
                      fontFamily: 'monospace',
                      fontSize: 30,
                      fontWeight: FontWeight.w800,
                      letterSpacing: 2,
                    ),
                  ),
                ),
              const SizedBox(height: 12),
              Text(
                // the rest of Bob's text, without repeating the code
                out
                    .split('\n')
                    .skip(1)
                    .map((l) => l.trim())
                    .where((l) => l.isNotEmpty)
                    .join('\n'),
              ),
              if (code == null) Text(out),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c),
            child: const Text('Done'),
          ),
        ],
      ),
    );
  }

  Future<void> _pairPerson() async {
    final controller = TextEditingController();
    final name = await showDialog<String>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Pair a person'),
        content: TextField(
          key: const Key('pair-name'),
          controller: controller,
          autofocus: true,
          textCapitalization: TextCapitalization.words,
          decoration: const InputDecoration(
            labelText: 'Their name (empty = you)',
            helperText:
                'A Pi login, or any name for someone who only uses the app.',
            helperMaxLines: 2,
          ),
          onSubmitted: (v) => Navigator.pop(c, v),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c),
            child: const Text('Cancel'),
          ),
          FilledButton(
            key: const Key('pair-name-ok'),
            onPressed: () => Navigator.pop(c, controller.text),
            child: const Text('Make a code'),
          ),
        ],
      ),
    );
    if (name != null && mounted) await _pair(person: name.trim());
  }

  @override
  Widget build(BuildContext context) {
    final data = _data;
    if (data == null) return _loading(_error, _load);
    final scheme = Theme.of(context).colorScheme;
    final devices = [
      for (final d in (data['devices'] as List)) Map<String, dynamic>.from(d),
    ];
    final pins = [for (final p in (data['pins'] as List)) '$p'];
    String line(Map<String, dynamic> d) {
      final seen = d['minutes_ago'] == null
          ? 'never used'
          : 'used ${d['minutes_ago']} min ago';
      final whose = d['shared'] == true
          ? 'shared tablet'
          : d['person'] == null
          ? 'nobody yet'
          : 'for ${d['person']}';
      return '$whose · $seen';
    }

    return ListView(
      key: const Key('devices-list'),
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 48),
      children: [
        Text('Paired devices', style: Theme.of(context).textTheme.titleSmall),
        if (devices.isEmpty) const Text('No devices are paired.'),
        for (final d in devices)
          ListTile(
            key: Key('device-${d['name']}'),
            contentPadding: EdgeInsets.zero,
            leading: Icon(
              d['shared'] == true ? Icons.tablet_mac : Icons.smartphone,
            ),
            title: Text('${d['name']}'),
            subtitle: Text(line(d)),
            trailing: PopupMenuButton<String>(
              key: Key('device-menu-${d['name']}'),
              onSelected: (v) async {
                if (v == 'share') {
                  await _op({
                    'op': 'share',
                    'name': d['name'],
                    'on': d['shared'] != true,
                  });
                } else if (v == 'remove' &&
                    await confirm(
                      context,
                      'Remove ${d['name']}?',
                      'It has to pair again to use Bob.',
                      yes: 'Remove',
                    )) {
                  await _op({'op': 'remove', 'name': d['name']});
                }
              },
              itemBuilder: (_) => [
                PopupMenuItem(
                  value: 'share',
                  child: Text(
                    d['shared'] == true
                        ? 'Make it a personal device'
                        : 'Make it a shared tablet',
                  ),
                ),
                const PopupMenuItem(value: 'remove', child: Text('Remove')),
              ],
            ),
          ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            FilledButton.tonalIcon(
              key: const Key('pair-person'),
              onPressed: _pairPerson,
              icon: const Icon(Icons.qr_code_2),
              label: const Text('Pair a person'),
            ),
            FilledButton.tonalIcon(
              key: const Key('pair-tablet'),
              onPressed: () => _pair(shared: true),
              icon: const Icon(Icons.tablet_mac),
              label: const Text('Pair a shared tablet'),
            ),
          ],
        ),
        const SizedBox(height: 24),
        Text(
          'Tablet PINs (who can switch in on a shared tablet)',
          style: Theme.of(context).textTheme.titleSmall,
        ),
        if (pins.isEmpty)
          const Text(
            'Nobody has a PIN yet. People set their own under More, Tablet PIN.',
          ),
        for (final p in pins)
          ListTile(
            key: Key('pin-$p'),
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.pin_outlined),
            title: Text(p),
            trailing: TextButton(
              onPressed: () async {
                if (await confirm(
                  context,
                  "Clear $p's PIN?",
                  'They can no longer switch in on a shared tablet until they '
                      'set a new PIN. Any tablet they are using locks.',
                  yes: 'Clear',
                )) {
                  await _op({'op': 'clear_pin', 'name': p});
                }
              },
              child: const Text('Clear PIN'),
            ),
          ),
        const SizedBox(height: 8),
        Text(
          'Shared tablets lock themselves after ${((data['lock_after'] as num?) ?? 300) ~/ 60} minutes unused.',
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
      ],
    );
  }
}
