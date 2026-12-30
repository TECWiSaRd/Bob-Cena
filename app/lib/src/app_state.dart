import 'dart:async';

import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart' show ThemeMode;

import 'app_update.dart';
import 'ble_link.dart';
import 'client.dart';
import 'discovery.dart';
import 'installer.dart';
import 'profile.dart';

/// Everything the screens show: who we are paired with, Bob's latest status, and whether he is reachable.
class AppState extends ChangeNotifier {
  AppState({
    ProfileStore? store,
    this.pollEvery = const Duration(seconds: 1),
    this.autoConnect = true,
    this.checkUpdatesAtStart = false,
    Future<ReleaseInfo?> Function()? fetchRelease,
    Future<bool> Function(Uri)? openUrl,
    AppInstaller? installer,
    bool selfInstall =
        true, // false: this device only opens the browser (tests)
    Directory? downloadDir,
    Future<void> Function(Uri, File, String?, void Function(double))? download,
    BleTransport Function()? bleTransport,
  }) : _store = store ?? ProfileStore(),
       _bleTransport = bleTransport ?? UniversalBleTransport.new,
       _fetchRelease = fetchRelease ?? fetchLatestRelease,
       _openUrl = openUrl ?? openInBrowser,
       _installer = selfInstall
           ? (installer ?? installerForThisDevice())
           : null,
       _downloadDir = downloadDir,
       _download = download;

  final ProfileStore _store;
  final Duration pollEvery;
  final bool autoConnect; // false in tests that must not touch the network
  final bool
  checkUpdatesAtStart; // the real app asks GitHub once at start-up; tests don't
  bool _disposed = false;
  final Future<ReleaseInfo?> Function() _fetchRelease;
  final Future<bool> Function(Uri) _openUrl;
  final AppInstaller?
  _installer; // null on devices that can't install themselves
  final Directory? _downloadDir;
  final Future<void> Function(Uri, File, String?, void Function(double))?
  _download;
  final BleTransport Function()
  _bleTransport; // the real Bluetooth radio, or a pretend one in tests

  /// "I'll only use one Bob" (set on the first setup screen, and in More): the app hides the list of Bobs and the button to add another,
  /// and pairing a Bob replaces the one before.
  bool oneBob = false;

  Future<void> setOneBob(bool value) async {
    oneBob = value;
    notifyListeners();
    await _store.saveOneBob(value);
  }

  /// Who this device is for on Bob and what their profile allows (from /api/v1/me), or null before Bob has said.
  Map<String, dynamic>? me;
  int _pollsSinceMe = 0;

  static const _always = {'estop', 'help', 'me', 'record', 'selfdrive'};
  // The same alternative names as Bob's profiles.py (ALIASES): profiles_vs_python_test.dart checks they agree.
  static const _aliases = {
    'stop': 'estop',
    'h': 'help',
    '?': 'help',
    'whoami': 'me',
    'hush': 'pause',
    'go': 'resume',
    'auto': 'resume',
    'tell': 'ask',
    'colour': 'color',
    'colors': 'color',
    'colours': 'color',
    'cam': 'camera',
    'mic': 'listen',
    'vault': 'secrets',
    'bluetooth': 'ble',
    'profiles': 'profile',
    'cost': 'usage',
    'faces': 'face',
    'sensor': 'range',
    'unmute': 'mute',
    'exit': 'quit',
    'nickname': 'nick',
    'nicknames': 'nick',
    'pins': 'pin',
    'home': 'lights',
    'find': 'follow',
    'wheels': 'calibrate',
    'routines': 'routine',
    'fwd': 'drive',
    'back': 'drive',
    'left': 'drive',
    'right': 'drive',
    'move': 'drive',
    'strafe': 'drive',
  };

  /// May this person use a command ("/sleep on", "sleep") or a feature ("drive")? The app uses this to hide what they can't use;
  /// Bob checks every command anyway, the same way (profiles.py).
  bool may(String command) {
    if (locked) {
      return _word(command) ==
          'estop'; // a locked shared tablet can only stop Bob
    }
    final profile = me?['profile'];
    if (me == null || me!['owner'] == true || profile is! Map) return true;
    final word = _word(command);
    if (_always.contains(word)) return true;
    final deny = ((profile['deny'] as List?) ?? const []).map((e) => '$e');
    if (deny.contains(word)) return false;
    final allowed = ((profile['commands'] as List?) ?? const ['*']).map(
      (e) => '$e',
    );
    return allowed.contains('*') || allowed.contains(word);
  }

  String _word(String command) {
    final word = command
        .trim()
        .replaceFirst(RegExp(r'^/'), '')
        .split(RegExp(r'\s+'))
        .first
        .toLowerCase();
    return _aliases[word] ?? word;
  }

  /// May this person talk to Claude?
  bool get mayChat {
    if (locked) return false;
    final profile = me?['profile'];
    return me == null ||
        me!['owner'] == true ||
        profile is! Map ||
        profile['chat'] != false;
  }

  // ---- a shared tablet (paired with /pair shared, manual 34) -------------------------------------------------------
  // It belongs to nobody: it opens on a lock screen with a profile picker, a person switches in with their PIN, and it locks
  // again by hand or after a few idle minutes. Bob checks every request; the app only follows along.

  /// Is this device a tablet everyone shares?
  /// What Bob says wins; until he has answered (or when he can't be reached) the tablet goes by what it was paired as.
  bool get sharedTablet =>
      me != null ? me!['shared'] == true : profile?.shared == true;

  /// A shared tablet that nobody is switched in on: only the lock screen (and the emergency stop) is shown.
  bool get locked =>
      sharedTablet && (client?.session == null || me?['locked'] == true);

  /// Who is switched in on this shared tablet right now, or null.
  String? get tabletPerson =>
      sharedTablet && !locked ? (me!['person'])?.toString() : null;

  /// Everyone who can switch in (has a PIN), for the profile picker.
  List<String> tabletPeople = [];

  Duration get lockAfter =>
      Duration(seconds: (me?['lock_after'] as num?)?.toInt() ?? 300);
  Timer? _idle;

  /// The nicknames shown on the lock screen, by real name.
  Map<String, String> tabletNicknames = {};

  /// How to show a person: the nickname they chose, else their real name. Bob keeps the real name for everything but display.
  String? shown(String? realName) {
    if (realName == null) return null;
    if (realName == me?['person']?.toString()) {
      final mine = me?['nickname']?.toString();
      if (mine != null && mine.isNotEmpty) return mine;
    }
    return tabletNicknames[realName] ?? realName;
  }

  Future<void> loadTabletPeople() async {
    final c = client;
    if (c == null) return;
    try {
      final info = await c.peopleInfo();
      final people = ((info['people'] as List?) ?? const [])
          .map((e) => '$e')
          .toList();
      final nicks = <String, String>{
        for (final e in ((info['nicknames'] as Map?) ?? const {}).entries)
          '${e.key}': '${e.value}',
      };
      if (identical(c, client)) {
        tabletNicknames = nicks;
        tabletPeople = people;
        if (!_disposed) notifyListeners();
      }
    } catch (_) {}
  }

  /// Switch this shared tablet to [person]. Null when it worked, else what to tell them ("that PIN isn't right").
  Future<String?> switchPerson(String person, String pin) async {
    final c = client;
    if (c == null) return "Can't reach Bob";
    try {
      await c.switchPerson(person, pin);
    } on BobApiException catch (e) {
      return e.message;
    } catch (_) {
      return "Can't reach ${profile?.name ?? 'Bob'}";
    }
    await _refreshMe();
    noteActivity();
    return null;
  }

  /// Back to the lock screen (the Lock button, or after [lockAfter] with nobody touching the screen).
  Future<void> lockTablet() async {
    _idle?.cancel();
    _idle = null;
    final c = client;
    if (c == null) return;
    _becameLocked();
    try {
      await c.lock();
    } catch (_) {
      // Bob ends the session by himself once it has been idle; the app has already forgotten it.
    }
    unawaited(loadTabletPeople());
  }

  void _becameLocked() {
    client?.session = null;
    if (me != null) {
      me = {
        ...me!,
        'locked': true,
        'person': null,
        'owner': false,
        'profile': null,
      };
    }
    if (!_disposed) notifyListeners();
  }

  /// Someone touched the screen: on a shared tablet, start the idle countdown again.
  void noteActivity() {
    if (!sharedTablet || locked) return;
    _idle?.cancel();
    _idle = Timer(lockAfter, lockTablet);
  }

  /// Set or change this person's PIN for shared tablets. Null when it worked, else the reason.
  Future<String?> setPin(String pin, {String? current}) async {
    final c = client;
    if (c == null) return "Can't reach Bob";
    try {
      await c.setPin(pin, current: current);
      return null;
    } on BobApiException catch (e) {
      if (e.locked) _becameLocked();
      return e.message;
    } catch (_) {
      return "Can't reach ${profile?.name ?? 'Bob'}";
    }
  }

  /// Ask Bob again who this device is for and what they may do.
  Future<void> refreshMe() => _refreshMe();

  /// Bob answered that this tablet is locked (its session ran out, or the PIN was cleared).
  void sessionEnded() => _becameLocked();

  Future<void> _refreshMe() async {
    final c = client;
    if (c == null) return;
    try {
      final m = await c.me();
      if (identical(c, client)) {
        me = m;
        final p = profile;
        if (p != null && p.shared != (m['shared'] == true)) {
          // keep what the tablet remembers in step with Bob (an older pairing learns it here; /devices share can change it)
          final shared = m['shared'] == true;
          if (shared) unawaited(disconnectBluetooth());
          _bleKeyTried = false;
          unawaited(
            _saveProfile(
              // the Bluetooth key was one person's: Bob no longer accepts it from a shared tablet, and gives a new one afterwards
              p.copyWith(shared: shared, forgetBluetooth: true),
            ),
          );
        }
        final robot = m['robot'];
        final now = profile;
        if (now != null &&
            robot is String &&
            robot.trim().isNotEmpty &&
            robot.trim() != now.name) {
          // Bob was renamed after this device paired ([robot] name): show the name he goes by now
          unawaited(_saveProfile(now.copyWith(name: robot.trim())));
        }
        final called = m['device'];
        final saved = profile;
        if (saved != null &&
            called is String &&
            called.isNotEmpty &&
            called != saved.device) {
          // the owner gave this device another name (Manage Bob, Devices)
          unawaited(_saveProfile(saved.copyWith(device: called)));
        }
        if (m['shared'] == true && m['locked'] == true) {
          // Bob has ended the session (idle, or the PIN was cleared): back to the picker.
          c.session = null;
          _idle?.cancel();
          unawaited(loadTabletPeople());
        }
        if (!_disposed) notifyListeners();
      }
    } catch (_) {
      // An older Bob has no /me: everything stays shown, and Bob still refuses what isn't allowed.
    }
  }

  /// The Bluetooth link to Bob, once connected (for when there is no Wi-Fi). Drive, stop, commands and the emergency stop go through it
  /// while it is [usingBluetooth]; there is no camera over Bluetooth.
  BleLink? ble;
  bool bleBusy = false;
  String? bleProblem;
  bool _bleKeyTried = false;
  bool get bleAvailable =>
      profile?.bleKey != null && profile?.bleDevice != null;
  bool get usingBluetooth => ble?.ready == true;

  /// Get this device's Bluetooth key from Bob. Needs Wi-Fi (or any network) once, ideally at home, before it is needed.
  /// Returns a sentence saying what is wrong, or null when the key is saved.
  Future<String?> prepareBluetooth() async {
    final p = profile;
    final c = client;
    if (p == null || c == null) return 'Not paired with a Bob yet.';
    if (bleAvailable) return null;
    bleBusy = true;
    bleProblem = null;
    notifyListeners();
    try {
      final reply = await c.bleKey();
      final key = reply['key']?.toString() ?? '';
      final device = reply['device']?.toString() ?? '';
      if (key.length != 64 || device.isEmpty) {
        bleProblem = "Bob's answer wasn't what was expected: update Bob first.";
      } else {
        await _saveProfile(p.copyWith(bleKey: key, bleDevice: device));
        if (reply['enabled'] != true) {
          bleProblem =
              'Key saved. Bluetooth control is switched off on Bob: set [ble] enabled = true in his config.local.toml and restart him.';
        }
      }
    } on BobApiException catch (e) {
      bleProblem = e.status == 404
          ? "This Bob is too old for Bluetooth: update him first."
          : "Couldn't get the key: ${e.message}";
    } catch (_) {
      bleProblem =
          "Couldn't reach Bob over Wi-Fi to get the Bluetooth key. Do this once at home.";
    } finally {
      bleBusy = false;
      if (!_disposed) notifyListeners();
    }
    return bleProblem;
  }

  /// Have the key ready before it is needed: once per run, after Bob first answers, with no message and no screen change if it fails
  /// (an old Bob, or no Wi-Fi at that moment). Tests that must not touch the network never do this.
  Future<void> _fetchBleKeyQuietly() async {
    final p = profile;
    final c = client;
    if (sharedTablet) {
      return; // Bluetooth messages can't say who has switched in, so a shared tablet has no key
    }
    if (!autoConnect ||
        _bleKeyTried ||
        bleAvailable ||
        p == null ||
        c == null ||
        !online) {
      return;
    }
    _bleKeyTried = true;
    try {
      final reply = await c.bleKey();
      final key = reply['key']?.toString() ?? '';
      final device = reply['device']?.toString() ?? '';
      if (key.length == 64 &&
          device.isNotEmpty &&
          identical(c, client) &&
          profile?.fingerprint == p.fingerprint) {
        await _saveProfile(profile!.copyWith(bleKey: key, bleDevice: device));
      }
    } catch (_) {
      // Quietly: the Bluetooth card has a Get key button for when the person wants it.
    }
  }

  /// Connect to Bob over Bluetooth. Returns a sentence saying what is wrong, or null when it worked.
  Future<String?> connectBluetooth() async {
    final p = profile;
    if (p == null) return 'Not paired with a Bob yet.';
    if (!bleAvailable) {
      return 'No Bluetooth key yet: connect over Wi-Fi once first.';
    }
    if (bleBusy || usingBluetooth) return null;
    bleBusy = true;
    bleProblem = null;
    notifyListeners();
    final link = BleLink(
      device: p.bleDevice!,
      key: p.bleKey!,
      transport: _bleTransport(),
    );
    link.addListener(() {
      if (!_disposed) notifyListeners();
    });
    try {
      await link.connect();
      await ble?.disconnect();
      ble = link;
    } on BleException catch (e) {
      bleProblem = e.message;
      link.dispose();
    } finally {
      bleBusy = false;
      if (!_disposed) notifyListeners();
    }
    return bleProblem;
  }

  Future<void> disconnectBluetooth() async {
    final link = ble;
    ble = null;
    bleProblem = null;
    try {
      await link?.drive(0, 0);
      await link?.disconnect();
    } catch (_) {}
    link?.dispose();
    if (!_disposed) notifyListeners();
  }

  Future<void> _saveProfile(BobProfile p) async {
    final i = profiles.indexWhere((o) => o.fingerprint == p.fingerprint);
    profiles = [...profiles];
    if (i >= 0) profiles[i] = p;
    if (profile?.fingerprint == p.fingerprint) profile = p;
    await _saveProfiles();
    if (!_disposed) notifyListeners();
  }

  /// Where the in-app update is: idle, downloading (with [updateProgress]) or installing.
  String updateStage = 'idle';
  double updateProgress = 0;
  bool get canInstallHere => _installer != null;

  /// The newest GitHub release, once asked (More, App updates).
  ReleaseInfo? latestRelease;
  bool checkingUpdate = false;
  String? updateProblem;
  bool get updateAvailable =>
      latestRelease != null && isNewer(latestRelease!.version, appVersion);

  bool loading = true;
  ThemeMode themeMode =
      ThemeMode.system; // the appearance setting (More, Appearance)
  BobProfile? profile; // the Bob in use right now
  List<BobProfile> profiles = []; // every Bob paired on this device
  bool addingBob = false; // showing the pairing screen to add one more
  BobClient? client;
  Map<String, dynamic> status = {};
  bool online = false;
  String? problem;
  bool revoked = false; // Bob no longer recognises this device
  Timer? _timer;
  int _failures = 0;
  DateTime _lastRediscovery = DateTime.fromMillisecondsSinceEpoch(0);
  bool _polling = false;
  int _session = 0;

  Future<void> load() async {
    profiles = await _store.loadAll();
    final active = await _store.loadActive();
    profile = profiles.isEmpty
        ? null
        : profiles.firstWhere(
            (p) => p.fingerprint == active,
            orElse: () => profiles.first,
          );
    themeMode = await _store.loadThemeMode();
    oneBob = await _store.loadOneBob();
    loading = false;
    if (profile != null) _connect(profile!);
    notifyListeners();
    if (checkUpdatesAtStart) unawaited(checkForUpdate(quiet: true));
  }

  /// Asks GitHub for the newest release. [quiet] (the check at start-up) says nothing when it can't reach GitHub.
  Future<void> checkForUpdate({bool quiet = false}) async {
    if (checkingUpdate) return;
    checkingUpdate = true;
    if (!quiet) updateProblem = null;
    notifyListeners();
    try {
      final r = await _fetchRelease();
      if (r == null) {
        if (!quiet) {
          updateProblem = "GitHub's answer wasn't a release I understand.";
        }
      } else {
        latestRelease = r;
      }
    } catch (_) {
      if (!quiet) updateProblem = "Can't reach GitHub just now.";
    } finally {
      checkingUpdate = false;
      if (!_disposed) notifyListeners();
    }
  }

  /// Starts the download of the newest release in the browser (or its page when it has no file for this device).
  Future<bool> downloadUpdate() async {
    final r = latestRelease;
    if (r == null) return false;
    try {
      return await _openUrl(r.download ?? r.page);
    } catch (_) {
      return false;
    }
  }

  /// Downloads the newest release inside the app and installs it. Returns null when it worked (on the Mac the app
  /// closes and reopens by itself), else what went wrong in plain words. Without a file or an installer for this
  /// device it falls back to the browser.
  Future<String?> installUpdate() async {
    final r = latestRelease;
    final inst = _installer;
    if (r == null) return 'Check for updates first.';
    if (updateStage != 'idle') return null;
    if (inst == null || r.download == null) {
      return await downloadUpdate()
          ? null
          : "Couldn't open the browser. The release is on GitHub: ${r.page}";
    }
    final dir = _downloadDir ?? Directory.systemTemp;
    final name = r.download!.pathSegments.isEmpty
        ? 'bob-update'
        : r.download!.pathSegments.last;
    final file = File('${dir.path}/$name');
    updateStage = 'downloading';
    updateProgress = 0;
    notifyListeners();
    try {
      final dl =
          _download ??
          (u, f, sum, tick) =>
              downloadFile(u, f, sha256Hex: sum, onProgress: tick);
      await dl(r.download!, file, r.sha256, (v) {
        updateProgress = v;
        if (!_disposed) notifyListeners();
      });
      updateStage = 'installing';
      notifyListeners();
      await inst.install(file);
      return null;
    } on UpdateException catch (e) {
      return e.message;
    } catch (e) {
      return "The update didn't work: $e";
    } finally {
      updateStage = 'idle';
      if (!_disposed) notifyListeners();
    }
  }

  void _connect(BobProfile p) {
    _session++;
    if (!autoConnect) {
      return;
    }
    client?.close();
    client = BobClient.fromProfile(p)
      ..driving.onChanged = () {
        if (!_disposed) notifyListeners();
      };
    me = null;
    _idle?.cancel();
    tabletPeople = [];
    revoked = false;
    problem = null;
    _failures = 0;
    _timer?.cancel();
    _timer = Timer.periodic(pollEvery, (_) => poll());
    poll();
  }

  Future<void> _saveProfiles() =>
      _store.saveAll(profiles, profile?.fingerprint);

  /// Adds a Bob (or replaces the same Bob, told apart by his certificate) and starts using him.
  Future<void> setProfile(BobProfile p) async {
    final i = profiles.indexWhere((o) => o.fingerprint == p.fingerprint);
    profiles = [...profiles];
    if (i >= 0) {
      profiles[i] = p;
    } else {
      profiles.add(p);
    }
    if (oneBob) profiles = [p]; // one Bob only: the new one replaces any other
    profile = p;
    addingBob = false;
    _bleKeyTried = false;
    await _saveProfiles();
    status = {};
    _connect(p);
    notifyListeners();
  }

  /// Use another of the paired Bobs.
  Future<void> switchTo(String fingerprint) async {
    if (profile?.fingerprint == fingerprint) return;
    final p = profiles.where((o) => o.fingerprint == fingerprint).firstOrNull;
    if (p == null) return;
    // In-flight polls and drive commands belong to the Bob we are leaving.
    unawaited(client?.drive(0, 0).catchError((_) {}));
    await disconnectBluetooth();
    _bleKeyTried = false;
    profile = p;
    status = {};
    online = false;
    await _saveProfiles();
    _connect(p);
    notifyListeners();
  }

  /// Show the pairing screen so another Bob can be added; the Bob in use stays connected underneath.
  void startAddingBob() {
    addingBob = true;
    notifyListeners();
  }

  void cancelAddingBob() {
    addingBob = false;
    notifyListeners();
  }

  /// Forget the Bob in use on this device. Also tells him to forget the device if he can be reached.
  /// If other Bobs are paired, the next one is used; otherwise the pairing screen shows.
  Future<void> forget() async {
    // In-flight polls belong to the old identity and must not repopulate the
    // UI while this device is being unpaired.
    _session++;
    _timer?.cancel();
    _timer = null;
    await disconnectBluetooth();
    final old = profile;
    try {
      await client?.unpair();
    } catch (_) {}
    client?.close();
    client = null;
    profiles = [
      for (final p in profiles)
        if (p.fingerprint != old?.fingerprint) p,
    ];
    profile = profiles.isEmpty ? null : profiles.first;
    status = {};
    online = false;
    revoked = false;
    problem = null;
    addingBob = false;
    await _saveProfiles();
    if (profile != null) _connect(profile!);
    notifyListeners();
  }

  Future<void> poll() async {
    final c = client;
    if (c == null || _polling || revoked) return;
    final session = _session;
    _polling = true;
    var stale = false;
    try {
      final s = await c.status();
      stale = session != _session || !identical(c, client);
      if (!stale) {
        status = s;
        online = true;
        problem = null;
        _failures = 0;
        unawaited(
          _fetchBleKeyQuietly(),
        ); // so Bluetooth is ready before there is no Wi-Fi
        if (me == null || ++_pollsSinceMe >= 60) {
          // and what this person may do, now and then (the owner may change their profile)
          _pollsSinceMe = 0;
          unawaited(_refreshMe());
        }
      }
    } on BobApiException catch (e) {
      stale = session != _session || !identical(c, client);
      if (!stale) {
        online = false;
        if (e.unauthorized) {
          revoked = true;
          problem = 'Bob no longer recognises this device. Pair it again.';
          _timer?.cancel();
          _timer = null;
        } else {
          problem = e.message;
          _failures++;
        }
      }
    } catch (e) {
      stale = session != _session || !identical(c, client);
      if (!stale) {
        online = false;
        _failures++;
        problem = c.certificateRejected
            ? "The certificate doesn't match the one this device was paired with. This may not be your Bob, or Bob made a new certificate. If it is your Bob, forget him here and pair again."
            : "Can't reach ${profile?.name ?? 'Bob'}";
      }
    } finally {
      _polling = false;
    }
    if (stale) {
      // The identity changed while this request ran. Show the new state; if the
      // new connection's first poll was skipped by the one-flight guard, run it
      // now. Only a real switch needs this, not every stale finish.
      notifyListeners();
      if (session != _session && client != null) unawaited(poll());
      return;
    }
    if (_failures >= 4) unawaited(_maybeRediscover());
    notifyListeners();
  }

  /// Bob's address can change (the router hands out a new one). Look for him on the network and, if the certificate
  /// matches the one we are paired with, follow him there.
  Future<void> _maybeRediscover() async {
    final p = profile;
    final session = _session;
    if (p == null ||
        DateTime.now().difference(_lastRediscovery) <
            const Duration(seconds: 30)) {
      return;
    }
    _lastRediscovery = DateTime.now();
    final d = BobDiscovery();
    Iterable<FoundBob> match = const [];
    try {
      await d.start();
      await Future<void>.delayed(const Duration(seconds: 4));
      match = d.current
          .where(
            (b) =>
                b.fingerprintPrefix != null &&
                p.fingerprint.startsWith(b.fingerprintPrefix!),
          )
          .toList();
    } catch (_) {
      // No multicast permission, a socket that will not bind...: just try again later.
    } finally {
      try {
        await d.stop();
      } catch (_) {}
    }
    // The user may have unpaired or selected another Bob while discovery was
    // listening. Never resurrect or overwrite that newer choice.
    if (session != _session || !identical(profile, p)) return;
    if (match.isNotEmpty &&
        (match.first.host != p.host || match.first.port != p.port)) {
      await setProfile(
        p.copyWith(host: match.first.host, port: match.first.port),
      );
    }
  }

  Future<String> send(String text) async {
    final link = ble;
    if (link != null && link.ready) {
      // Over Bluetooth. The emergency stop also goes out over Wi-Fi if that works, so it can't be missed by either.
      if (text.trim() == '/estop') {
        unawaited(link.estop());
        unawaited(
          client?.command(text).then((_) {}).catchError((_) {}) ??
              Future<void>.value(),
        );
        return 'Emergency stop sent.';
      }
      try {
        return await link.command(text);
      } on BleException catch (e) {
        return e.message;
      }
    }
    final c = client;
    if (c == null) return '';
    final String out;
    try {
      out = await c.command(text);
    } on BobApiException catch (e) {
      if (!e.locked) rethrow;
      _becameLocked();
      return 'This tablet is locked: choose who you are first.';
    }
    unawaited(poll());
    return out;
  }

  /// Flip one setting. The screen changes at once (so the switch feels instant); if Bob can't be told, it flips back.
  /// [patch] is what the status looks like once it has worked, e.g. {'sleep': true}.
  Future<String> toggle(Map<String, dynamic> patch, String command) async {
    final before = {for (final k in patch.keys) k: status[k]};
    status = {...status, ...patch};
    notifyListeners();
    try {
      return await send(command);
    } catch (_) {
      status = {...status, ...before};
      notifyListeners();
      rethrow;
    }
  }

  Future<void> drive(double left, double right) async {
    if (!may('drive') && (left != 0 || right != 0)) {
      return; // driving isn't allowed for this person (stopping is always sent)
    }
    final link = ble;
    if (link != null && link.ready) {
      try {
        await link.drive(left, right);
      } catch (_) {}
      return;
    }
    try {
      await client?.drive(left, right);
    } on BobApiException catch (e) {
      if (e.locked) _becameLocked();
    } catch (_) {}
  }

  /// "Hold to let him drive" is held: he goes on by himself for a moment. Over Wi-Fi only: there he can say why he stops.
  Future<void> letHimDrive(int press) async {
    if (!may('drive')) return;
    noteActivity(); // a long press is use too: a shared tablet must not lock in the middle of it
    try {
      await client?.driving.along(press);
    } on BobApiException catch (e) {
      if (e.locked) _becameLocked();
    } catch (_) {}
  }

  /// It was let go: stop him, every way there is.
  Future<void> stopHim() async {
    final link = ble;
    if (link != null && link.ready) {
      unawaited(link.drive(0, 0).then((_) {}).catchError((_) {}));
    }
    try {
      await client?.driving.stop();
    } catch (_) {}
  }

  /// Who is using the app: what they typed, else a guess from the device name ("Adam's Mac"), else nobody.
  String? get userName {
    if (sharedTablet) {
      return shown(
        tabletPerson,
      ); // whoever is switched in (by nickname if they have one), not the tablet
    }
    final nick = me?['nickname']?.toString();
    if (nick != null && nick.isNotEmpty) {
      return nick; // kept on Bob, so every device shows the same
    }
    final typed = profile?.user?.trim();
    if (typed != null && typed.isNotEmpty) return typed;
    final m = RegExp(r"^(.+?)['\u2019]s\b").firstMatch(profile?.device ?? '');
    final guess = m?.group(1)?.trim();
    return (guess == null || guess.isEmpty) ? null : guess;
  }

  Future<void> setThemeMode(ThemeMode mode) async {
    themeMode = mode;
    notifyListeners();
    await _store.saveThemeMode(mode);
  }

  /// Set (or, when empty, clear) the nickname Bob keeps for this person. Null when it worked, else what to tell them.
  /// An older Bob without nicknames keeps the name on this device only, as before.
  Future<String?> setNickname(String name) async {
    final c = client;
    if (c == null) {
      await setUserName(name);
      return null;
    }
    try {
      final kept = await c.setNickname(name.trim());
      if (me != null) {
        me = {...me!, 'nickname': kept};
      }
      if (kept != null) {
        tabletNicknames = {...tabletNicknames, '${me?['person']}': kept};
      }
      if (kept == null) {
        tabletNicknames = {...tabletNicknames}..remove('${me?['person']}');
      }
      if (!_disposed) notifyListeners();
      return null;
    } on BobApiException catch (e) {
      if (e.status == 404) {
        await setUserName(name);
        return null;
      }
      if (e.locked) _becameLocked();
      return e.message;
    } catch (_) {
      return "Can't reach ${profile?.name ?? 'Bob'}";
    }
  }

  Future<void> setUserName(String name) async {
    final p = profile;
    if (p == null) return;
    final updated = p.copyWith(user: name.trim());
    profile = updated;
    profiles = [
      for (final o in profiles)
        o.fingerprint == updated.fingerprint ? updated : o,
    ];
    await _saveProfiles();
    notifyListeners();
  }

  // ---- handy views of the status ----
  String get robotName => profile?.name ?? 'Bob';
  String get mode => (status['mode'] ?? '...').toString();
  bool get estop => mode == 'E-STOP';
  Map<String, dynamic> get usage =>
      ((status['usage'] as Map?) ?? const {}).cast<String, dynamic>();
  Map<String, dynamic> get vitals =>
      ((status['vitals'] as Map?) ?? const {}).cast<String, dynamic>();
  List<String> get rooms => ((status['rooms'] as List?) ?? const [])
      .map((e) => e.toString())
      .toList();
  bool get hasMusic => status['music_enabled'] == true;

  /// Who is using Bob right now: [{name, via}].
  List<Map<String, dynamic>> get operators =>
      ((status['operators'] as List?) ?? const [])
          .whereType<Map>()
          .map((e) => e.cast<String, dynamic>())
          .toList();

  List<Map<String, dynamic>> get _logLines =>
      ((status['log'] as List?) ?? const [])
          .whereType<Map>()
          .map((e) => e.cast<String, dynamic>())
          .toList();

  /// The last thing Bob said or thought, from the log.
  String? get lastThought {
    for (final row in _logLines.reversed) {
      if (row['t'] == 'BOB' || row['t'] == 'SAY') {
        return row['m'].toString();
      }
    }
    return null;
  }

  /// A few recent things he did or was told: the event timeline if it is on, else the log.
  List<String> get recentTasks {
    final events = ((status['events'] as List?) ?? const [])
        .whereType<Map>()
        .toList();
    if (events.isNotEmpty) {
      return [
        for (final e in events.reversed.take(4))
          '${eventClock(e['t'])} ${e['kind']} ${e['text'] ?? ''}'.trim(),
      ];
    }
    const kinds = {'MOVE', 'BOB', 'SAY', 'HEARD', 'RADIO', 'YOU'};
    return [
      for (final row
          in _logLines.reversed.where((r) => kinds.contains(r['t'])).take(4))
        row['m'].toString(),
    ];
  }

  bool get aiOn => status['auto'] == true;
  bool get following => status['follow'] == true;

  /// Bob is keeping pictures with the steering (/record): everyone is told, and anyone may stop it.
  bool get recording => status['recording'] == true;

  /// Self-driving (/selfdrive), or null when this Bob doesn't have it switched on in his settings.
  Map<String, dynamic>? get selfDrive => switch (status['selfdrive']) {
    final Map<dynamic, dynamic> m => m.cast<String, dynamic>(),
    _ => null,
  };
  bool get sleeping => status['sleep'] == true;
  bool get soundOn => status['muted'] != true;
  bool get cameraOn =>
      (status['camera'] ?? 'on').toString().toLowerCase() == 'on';
  bool get going => status['going'] == true;

  @override
  void dispose() {
    _disposed = true;
    _timer?.cancel();
    _idle?.cancel();
    client?.close();
    ble?.dispose();
    super.dispose();
  }
}

/// The clock part of an event timestamp such as "2026-10-25 14:03:09": HH:MM, or HH:MM:SS with [seconds].
/// Anything that is not a date followed by a time is returned unchanged.
String eventClock(Object? raw, {bool seconds = false}) {
  final value = (raw ?? '').toString();
  final m = RegExp(
    r'^\d{4}-\d{2}-\d{2}[ T](\d{2}:\d{2})(:\d{2})?',
  ).firstMatch(value);
  if (m == null) return value;
  return seconds && m.group(2) != null
      ? '${m.group(1)}${m.group(2)}'
      : m.group(1)!;
}

/// Bob's battery in a few words ("battery 63% charging"), or null when he has no battery board. "?" means he can't read it.
String? batteryText(Object? battery) {
  if (battery is! Map) return null;
  final percent = battery['percent'];
  if (percent is! num || !percent.isFinite) return 'battery ?';
  final doing = battery['full'] == true
      ? ' full'
      : battery['charging'] == true
      ? ' charging'
      : '';
  return 'battery ${percent.round()}%$doing';
}

/// He is running low, or can't tell how full it is: worth a red mark.
bool batteryLow(Object? battery) =>
    battery is Map && (battery['low'] == true || battery['percent'] is! num);
