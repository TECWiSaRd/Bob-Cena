import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

import 'drive_sender.dart';
import 'mjpeg.dart';
import 'pairing.dart';
import 'profile.dart';

class BobApiException implements Exception {
  BobApiException(this.status, this.message);
  final int status;
  final String message;
  bool get unauthorized => status == 401;

  /// A shared tablet that nobody is switched in on (or whose session ran out): show the lock screen.
  bool get locked => status == 423;
  @override
  String toString() => message;
}

/// What the Manage Bob screens need from Bob. [BobClient] is the real one; tests use a pretend one.
abstract class ManageApi {
  /// profiles.toml as the editor sees it: keys_only, everyone, people, features, key_names, owner, problem.
  Future<Map<String, dynamic>> adminProfiles();

  /// Save a whole document {keys_only, everyone, people}. Bob checks it with his own rules and refuses a bad one (the message says why).
  Future<void> saveAdminProfiles(Map<String, dynamic> doc);

  /// The settings that can change while Bob runs: key, value, kind (bool, int, number, text, choice), min, max, choices.
  Future<List<Map<String, dynamic>>> adminSettings();
  Future<String> setAdminSetting(String key, String value);

  /// {devices: [{name, shared, person, kind, by, minutes_ago}], pins: [names], people: [names], lock_after}
  Future<Map<String, dynamic>> adminDevices();

  /// {op: remove|share|clear_pin|rename|claim, name, on, to, person}: returns Bob's answer.
  Future<String> adminDeviceOp(Map<String, dynamic> body);

  /// A pairing code for [person] (or yours), or for a shared tablet. Returns Bob's text, which contains the code.
  Future<String> adminPair({String? person, bool shared = false});

  /// {routines: [{id, name, at, days, actions, enabled, next, summary}], actions: {do: {label, needs}}, timezone, problem}
  Future<Map<String, dynamic>> adminRoutines();

  /// {op: save|delete|enable|test|run, routine | id, on}: returns Bob's answer (a dry run's commands, what ran...).
  Future<String> routineOp(Map<String, dynamic> body);

  /// The activity history, newest first: {rows: [{t, kind, text, who}], kinds: {kind: what it means}}.
  Future<Map<String, dynamic>> adminHistory({String words = '', String? kind});
}

/// Talks to one Bob over HTTPS, accepting only the certificate it was paired with.
///
/// Before pairing there is nothing to pin yet, so the first certificate seen is remembered and every later connection in the
/// same pairing must present the same one; the pairing proof then ties that certificate to the code on Bob's console, which a
/// man in the middle cannot know.
class BobClient implements ManageApi {
  BobClient({
    required this.host,
    required this.port,
    this.pinnedFingerprint,
    this.token,
    this.trustOnFirstUse = true,
  });

  factory BobClient.fromProfile(BobProfile p) => BobClient(
    host: p.host,
    port: p.port,
    pinnedFingerprint: p.fingerprint,
    token: p.token,
    trustOnFirstUse: false,
  );

  final String host;
  final int port;
  final String? pinnedFingerprint;
  final String? token;

  /// True only for a client that is pairing: it has no pin yet and takes the first certificate it sees. A client made
  /// from a saved profile never does, even if its saved fingerprint were empty.
  final bool trustOnFirstUse;

  /// On a shared tablet: the session of whoever has switched in with their PIN (null = locked). Sent with every request.
  String? session;

  /// The fingerprint of the certificate seen on the first connection (used while pairing).
  String? seenFingerprint;
  bool certificateRejected = false;

  late final HttpClient _http = _makeHttp();
  final List<HttpClient> _streamClients = [];

  HttpClient _makeHttp() {
    // Deliberately start with an empty trust store. This makes the callback
    // below run for every server certificate, including one that happens to
    // chain to a system CA. Bob's fingerprint is the trust decision.
    final c = HttpClient(context: SecurityContext(withTrustedRoots: false))
      ..connectionTimeout = const Duration(seconds: 6);
    c.badCertificateCallback = (X509Certificate cert, String h, int p) {
      final fp = sha256.convert(cert.der).toString();
      // Only a client with no pin at all is pairing for the first time and may take the certificate it sees (the pairing
      // code's proof is bound to it, so a wrong one fails there). A client built from a saved profile always has a pin and
      // never falls back to trusting what it is shown.
      final pin = (pinnedFingerprint ?? '').isEmpty ? null : pinnedFingerprint;
      final expected = pin ?? seenFingerprint;
      if (expected == null) {
        if (!trustOnFirstUse) {
          certificateRejected = true;
          return false;
        }
        seenFingerprint = fp;
        return true;
      }
      final ok = fp == expected;
      if (!ok) certificateRejected = true;
      return ok;
    };
    return c;
  }

  Uri _uri(String path) {
    final asked = Uri.parse(path); // a path may carry a query (?q=...)
    return Uri(
      scheme: 'https',
      host: host,
      port: port,
      path: asked.path,
      query: asked.hasQuery ? asked.query : null,
    );
  }

  Future<Map<String, dynamic>> _json(
    String method,
    String path, {
    Map<String, dynamic>? body,
    bool auth = true,
    Duration? limit,
  }) async {
    if (limit == null) return _exchange(method, path, body, auth, (_) {});
    // Give up on the whole thing after [limit], and really drop it: left alone it could still get through later.
    HttpClientRequest? sent;
    var over = false;
    final reply = _exchange(method, path, body, auth, (r) {
      sent = r;
      if (over) r.abort();
    });
    return reply.timeout(
      limit,
      onTimeout: () {
        over = true;
        sent?.abort();
        throw TimeoutException('Bob took too long to answer', limit);
      },
    );
  }

  Future<Map<String, dynamic>> _exchange(
    String method,
    String path,
    Map<String, dynamic>? body,
    bool auth,
    void Function(HttpClientRequest) opened,
  ) async {
    final req = await _http
        .openUrl(method, _uri(path))
        .timeout(const Duration(seconds: 8));
    opened(req);
    if (auth && token != null) {
      req.headers.set('Authorization', 'Bearer $token');
    }
    if (auth && session != null) req.headers.set('X-Bob-Session', session!);
    if (body != null) {
      // Bob's server wants a Content-Length (Dart sends chunked bodies unless told the size).
      final bytes = utf8.encode(jsonEncode(body));
      req.headers.contentType = ContentType.json;
      req.contentLength = bytes.length;
      req.add(bytes);
    }
    final resp = await req.close().timeout(const Duration(seconds: 10));
    final text = await resp
        .transform(utf8.decoder)
        .join()
        .timeout(const Duration(seconds: 10));
    Map<String, dynamic> data;
    try {
      data = jsonDecode(text) as Map<String, dynamic>;
    } catch (_) {
      data = {'error': text.isEmpty ? 'no answer' : text};
    }
    if (resp.statusCode >= 400) {
      throw BobApiException(
        resp.statusCode,
        (data['error'] ?? 'error ${resp.statusCode}').toString(),
      );
    }
    return data;
  }

  Future<Map<String, dynamic>> info() =>
      _json('GET', '/api/v1/info', auth: false);

  /// Pairs this device using the code shown on Bob's console. Returns the profile to keep.
  Future<BobProfile> pair(
    String code,
    String deviceName, {
    String? user,
  }) async {
    final information =
        await info(); // also records the certificate we are being shown
    final seen = seenFingerprint;
    if (seen == null) {
      throw BobApiException(0, 'could not read his certificate');
    }
    final nonce = newNonce();
    final reply = await _json(
      'POST',
      '/api/v1/pair',
      body: {
        'device': deviceName,
        'nonce': nonce,
        'proof': clientProof(code, nonce, seen),
        if (user != null && user.trim().isNotEmpty) 'user': user.trim(),
      },
      auth: false,
    );
    final token = reply['token'] as String;
    // Bob proves he knew the code, saw the same certificate, and issued exactly this token.
    final expected = serverProof(code, nonce, seen, token);
    if (reply['server_proof'] != expected || reply['fingerprint'] != seen) {
      throw BobApiException(
        0,
        'his answer did not check out: this may not be your Bob. Nothing was saved.',
      );
    }
    return BobProfile(
      name: (reply['name'] ?? information['name'] ?? 'Bob').toString(),
      host: host,
      port: port,
      fingerprint: seen,
      token: token,
      device: (reply['device'] ?? deviceName).toString(),
      // Bob says who this device now belongs to; an invite made for someone wins over what was typed.
      user: reply['user']?.toString(),
      shared:
          reply['shared'] ==
          true, // a tablet for everyone: it opens on the lock screen, even when Bob can't be reached
    );
  }

  Future<Map<String, dynamic>> status() async {
    final s = await _json('GET', '/api/v1/status');
    driving.clock.heard(s['clock']);
    return s;
  }

  Future<String> command(String text) async =>
      ((await _json('POST', '/api/v1/cmd', body: {'cmd': text}))['output'] ??
              '')
          .toString();

  /// Everything that drives him goes through here, in order and never late.
  late final DriveSender driving = DriveSender(
    (body, limit) => _json('POST', '/api/v1/drive', body: body, limit: limit),
  );

  Future<void> drive(double left, double right) => driving.drive(left, right);

  /// Who this device is for on Bob, and what their profile lets them do: {"person", "owner", "profile": {...} or null}.
  Future<Map<String, dynamic>> me() => _json('GET', '/api/v1/me');

  /// This device's Bluetooth key and the short id Bob knows it by (asked for over Wi-Fi, while paired).
  /// The map has "key", "device", "enabled" (is Bluetooth control switched on for Bob) and "name".
  Future<Map<String, dynamic>> bleKey() =>
      _json('POST', '/api/v1/ble', body: {});

  /// The people who can switch in on a shared tablet (everyone with a PIN).
  Future<List<String>> people() async =>
      (((await _json('GET', '/api/v1/people'))['people'] as List?) ?? const [])
          .map((e) => '$e')
          .toList();

  // ---- Manage Bob (owner only: Bob refuses everyone else) ------------------------------------------------------------
  @override
  Future<Map<String, dynamic>> adminProfiles() =>
      _json('GET', '/api/v1/admin/profiles');

  @override
  Future<void> saveAdminProfiles(Map<String, dynamic> doc) => _json(
    'POST',
    '/api/v1/admin/profiles',
    body: {
      'keys_only': doc['keys_only'] == true,
      'everyone': doc['everyone'] ?? <String, dynamic>{},
      'people': doc['people'] ?? <String, dynamic>{},
      if (doc['rev'] != null) 'rev': doc['rev'],
    },
  );

  @override
  Future<List<Map<String, dynamic>>> adminSettings() async => [
    for (final r
        in ((await _json('GET', '/api/v1/admin/settings'))['settings']
                as List?) ??
            const [])
      Map<String, dynamic>.from(r as Map),
  ];

  @override
  Future<String> setAdminSetting(String key, String value) async =>
      ((await _json(
                'POST',
                '/api/v1/admin/settings',
                body: {'key': key, 'value': value},
              ))['output'] ??
              '')
          .toString();

  @override
  Future<Map<String, dynamic>> adminDevices() =>
      _json('GET', '/api/v1/admin/devices');

  @override
  Future<String> adminDeviceOp(Map<String, dynamic> body) async =>
      ((await _json('POST', '/api/v1/admin/devices', body: body))['output'] ??
              '')
          .toString();

  @override
  Future<String> adminPair({String? person, bool shared = false}) async =>
      ((await _json(
                'POST',
                '/api/v1/admin/pair',
                body: {if (shared) 'shared': true else 'person': person ?? ''},
              ))['output'] ??
              '')
          .toString();

  @override
  Future<Map<String, dynamic>> adminRoutines() =>
      _json('GET', '/api/v1/admin/routines');

  @override
  Future<String> routineOp(Map<String, dynamic> body) async =>
      ((await _json('POST', '/api/v1/admin/routines', body: body))['output'] ??
              '')
          .toString();

  @override
  Future<Map<String, dynamic>> adminHistory({
    String words = '',
    String? kind,
  }) => _json(
    'GET',
    Uri(
      path: '/api/v1/admin/history',
      queryParameters: {
        if (words.trim().isNotEmpty) 'q': words.trim(),
        'kind': ?kind,
        'limit': '200',
      },
    ).toString(),
  );

  /// The people on the lock screen with the nicknames they chose: {"people": [...], "nicknames": {"Kai": "Dino Boy"}}.
  Future<Map<String, dynamic>> peopleInfo() => _json('GET', '/api/v1/people');

  /// What the app calls you (empty = your real name again). Only changes what is shown; Bob keeps the real name.
  Future<String?> setNickname(String nickname) async {
    final reply = await _json(
      'POST',
      '/api/v1/nickname',
      body: {'nickname': nickname},
    );
    return reply['nickname']?.toString();
  }

  /// Switch a shared tablet to [person] with their PIN. Remembers the session; returns the name as Bob writes it.
  Future<String> switchPerson(String person, String pin) async {
    final reply = await _json(
      'POST',
      '/api/v1/switch',
      body: {'person': person, 'pin': pin},
    );
    session = reply['session']?.toString();
    return (reply['person'] ?? person).toString();
  }

  /// Lock a shared tablet again (back to the profile picker).
  Future<void> lock() async {
    try {
      await _json('POST', '/api/v1/lock', body: {});
    } finally {
      session = null;
    }
  }

  /// Set or change your own PIN for shared tablets ([current] is needed to change one).
  Future<void> setPin(String pin, {String? current}) => _json(
    'POST',
    '/api/v1/pin',
    body: {
      'pin': pin,
      if (current != null && current.isNotEmpty) 'current': current,
    },
  );

  Future<void> unpair() => _json('POST', '/api/v1/unpair', body: {});

  /// Bob's camera, as a stream of JPEG pictures. Cancel the subscription to stop.
  Stream<Uint8List> video() async* {
    final client = _makeHttp();
    _streamClients.add(client);
    try {
      final req = await client
          .openUrl('GET', _uri('/api/v1/stream'))
          .timeout(const Duration(seconds: 8));
      if (token != null) req.headers.set('Authorization', 'Bearer $token');
      if (session != null) req.headers.set('X-Bob-Session', session!);
      final resp = await req.close().timeout(const Duration(seconds: 10));
      if (resp.statusCode != 200) {
        throw BobApiException(resp.statusCode, 'no video (${resp.statusCode})');
      }
      final parser = MjpegParser();
      await for (final chunk in resp) {
        for (final frame in parser.add(chunk)) {
          yield frame;
        }
      }
    } finally {
      client.close(force: true);
      _streamClients.remove(client);
    }
  }

  void close() {
    _http.close(force: true);
    for (final c in List.of(_streamClients)) {
      c.close(force: true);
    }
  }
}
