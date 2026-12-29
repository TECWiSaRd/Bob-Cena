import 'dart:convert';

import 'package:flutter/material.dart' show ThemeMode;
import 'package:shared_preferences/shared_preferences.dart';

/// One paired Bob: where he is, which certificate to trust, and this device's token.
class BobProfile {
  BobProfile({
    required this.name,
    required this.host,
    required this.port,
    required this.fingerprint,
    required this.token,
    required this.device,
    this.user,
    this.bleKey,
    this.bleDevice,
    this.shared = false,
  });

  final String name;
  final String host;
  final int port;
  final String
  fingerprint; // SHA-256 of Bob's HTTPS certificate: the app accepts only this one
  final String token;
  final String device; // the name this device was paired under
  final String? user; // who is using the app, for "Welcome back, Adam"
  final String?
  bleKey; // this device's Bluetooth key, given by Bob over Wi-Fi: it lets the app drive him with no network at all
  final String?
  bleDevice; // the short id Bob knows this device by in Bluetooth messages

  /// Is this a tablet everyone shares (paired with /pair shared)? Remembered here so that a tablet which can't reach Bob still shows its
  /// lock screen instead of turning into a personal device; kept in step with what Bob says whenever he answers.
  final bool shared;

  BobProfile copyWith({
    String? name,
    String? host,
    int? port,
    String? user,
    String? device,
    String? bleKey,
    String? bleDevice,
    bool? shared,
    bool forgetBluetooth = false,
  }) => BobProfile(
    name: name ?? this.name,
    host: host ?? this.host,
    port: port ?? this.port,
    fingerprint: fingerprint,
    token: token,
    device: device ?? this.device,
    user: user ?? this.user,
    bleKey: forgetBluetooth ? null : bleKey ?? this.bleKey,
    bleDevice: forgetBluetooth ? null : bleDevice ?? this.bleDevice,
    shared: shared ?? this.shared,
  );

  Map<String, dynamic> toJson() => {
    'name': name,
    'host': host,
    'port': port,
    'fingerprint': fingerprint,
    'token': token,
    'device': device,
    if (user != null) 'user': user,
    if (bleKey != null) 'bleKey': bleKey,
    if (bleDevice != null) 'bleDevice': bleDevice,
    if (shared) 'shared': true,
  };

  static BobProfile? fromJson(Object? data) {
    if (data is! Map) return null;
    try {
      return BobProfile(
        name: data['name'] as String,
        host: data['host'] as String,
        port: data['port'] as int,
        fingerprint: data['fingerprint'] as String,
        token: data['token'] as String,
        device: data['device'] as String,
        user: data['user'] as String?,
        bleKey: data['bleKey'] as String?,
        bleDevice: data['bleDevice'] as String?,
        shared: data['shared'] == true,
      );
    } catch (_) {
      return null;
    }
  }
}

class ProfileStore {
  static const _oldKey = 'bob_profile_v1'; // 26.11 and before: one Bob
  static const _listKey = 'bob_profiles_v2'; // every paired Bob
  static const _activeKey = 'bob_active_v2'; // fingerprint of the Bob in use

  /// All paired Bobs. A Bob is told apart by his certificate's fingerprint, so pairing the same Bob again replaces him.
  /// A single Bob saved by an older version is picked up here.
  Future<List<BobProfile>> loadAll() async {
    final prefs = await SharedPreferences.getInstance();
    final out = <BobProfile>[];
    final raw = prefs.getString(_listKey);
    if (raw != null) {
      try {
        final data = jsonDecode(raw);
        if (data is List) {
          for (final item in data) {
            final p = BobProfile.fromJson(item);
            if (p != null && !out.any((o) => o.fingerprint == p.fingerprint)) {
              out.add(p);
            }
          }
        }
      } catch (_) {}
      return out;
    }
    final old = prefs.getString(_oldKey);
    if (old != null) {
      try {
        final p = BobProfile.fromJson(jsonDecode(old));
        if (p != null) out.add(p);
      } catch (_) {}
    }
    return out;
  }

  Future<String?> loadActive() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_activeKey);
  }

  Future<void> saveAll(List<BobProfile> profiles, String? active) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      _listKey,
      jsonEncode([for (final p in profiles) p.toJson()]),
    );
    if (active == null) {
      await prefs.remove(_activeKey);
    } else {
      await prefs.setString(_activeKey, active);
    }
    await prefs.remove(_oldKey); // the list is now the one place they live
  }

  static const _oneBobKey = 'bob_one_bob_v1';

  /// "I'll only use one Bob": the app hides the list of Bobs and the button to add another.
  Future<bool> loadOneBob() async =>
      (await SharedPreferences.getInstance()).getBool(_oneBobKey) ?? false;

  Future<void> saveOneBob(bool value) async =>
      (await SharedPreferences.getInstance()).setBool(_oneBobKey, value);

  static const _themeKey = 'bob_theme_mode_v1';

  /// Light, dark, or follow the device (the default).
  Future<ThemeMode> loadThemeMode() async {
    final prefs = await SharedPreferences.getInstance();
    return switch (prefs.getString(_themeKey)) {
      'light' => ThemeMode.light,
      'dark' => ThemeMode.dark,
      _ => ThemeMode.system,
    };
  }

  Future<void> saveThemeMode(ThemeMode mode) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_themeKey, mode.name);
  }
}
