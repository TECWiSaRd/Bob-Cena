import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vault  # noqa: E402
from blecodec import short_id  # noqa: E402

try:
    import cryptography  # noqa: F401
    HAVE_CRYPTO = True
except ImportError:                                  # a Mac venv without it: these tests are skipped (the Pi has python3-cryptography)
    HAVE_CRYPTO = False

ROOT = Path(__file__).resolve().parent.parent
ENV = """# my settings
ANTHROPIC_API_KEY=sk-ant-test-1234567890
BOB_STREAM_TOKEN="owner-secret-123"
TOKEN_KAI=kai-long-secret-1
TOKEN_SAM='sam-long-secret-2'
WIFI[Kai's House]=KAI
ANTHROPIC_API_KEY_KAI=sk-ant-kai-0987
HEARTBEAT_URL=https://hc.example/abc
BOB_SOMETHING_ELSE=keep-me
HA_TOKEN=
"""
LOCAL = """[drive]
left_invert = true

[microbit]
enabled = true
key = "tupaz"       # the radio word

[radio]
key = "not-this-one"
"""


@unittest.skipUnless(HAVE_CRYPTO, "needs the cryptography package")
class JunkFiles(unittest.TestCase):
    def test_a_junk_vault_file_is_a_clean_refusal_not_a_crash_at_startup(self):
        # Found in a security review: a file holding [] or null raised AttributeError, which open_for_bob doesn't catch.
        import tempfile
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        seal = vault.FileSeal(d / "key")
        for junk in ("[]", "null", "0", '"x"', "{", "", '{"v": 1}', '{"v": 1, "secrets": 5}', "\x00" * 50):
            (d / "v.json").write_text(junk)
            with self.assertRaises(vault.VaultError, msg=junk):
                vault.Vault.open(d / "v.json", seal)
            self.assertIn("SECRET VAULT NOT OPEN", vault.open_for_bob(d / "v.json", seal), junk)
        vault.set_active(None)

    def test_a_damaged_recovery_part_is_a_clean_refusal(self):
        import tempfile
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        v, code = vault.Vault.create(d / "v.json", vault.FileSeal(d / "key"), {"A": "1"})
        doc = json.loads((d / "v.json").read_text())
        doc["recovery"] = {"n": "x"}
        (d / "v.json").write_text(json.dumps(doc))
        with self.assertRaises(vault.VaultError):
            vault.Vault.open_with_code(d / "v.json", code)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.vpath = self.dir / "cfg" / "vault.json"
        self.seal = vault.FileSeal(self.dir / "sealed" / "key")
        self.addCleanup(vault.set_active, None)


class TheEncryption(Case):
    def test_a_round_trip_and_a_wrong_key_or_a_changed_byte_is_caught(self):
        key = os.urandom(32)
        box = vault.encrypt(key, b"hello", b"aad")
        self.assertEqual(vault.decrypt(key, box, b"aad"), b"hello")
        with self.assertRaises(vault.VaultError):
            vault.decrypt(os.urandom(32), box, b"aad")
        with self.assertRaises(vault.VaultError):
            vault.decrypt(key, box, b"other")
        data = bytearray(vault._unb64(box["data"]))
        data[0] ^= 1
        with self.assertRaises(vault.VaultError):
            vault.decrypt(key, {**box, "data": vault._b64(bytes(data))}, b"aad")

    def test_recovery_codes_are_long_readable_and_forgiving_to_type(self):
        code = vault.new_recovery_code()
        self.assertEqual(len(code), vault.CODE_LENGTH)
        self.assertTrue(set(code) <= set(vault.CODE_ALPHABET))
        for confusing in "0O1IL":
            self.assertNotIn(confusing, code)
        shown = vault.show_code(code)
        self.assertEqual(shown.count("-"), 5)
        self.assertEqual(vault.normalize_code(shown.lower().replace("-", " ")), code)


class TheVault(Case):
    def test_make_open_read_change_and_the_values_never_appear_in_the_file(self):
        v, code = vault.Vault.create(self.vpath, self.seal, {"ANTHROPIC_API_KEY": "sk-ant-secret-value"})
        raw = self.vpath.read_text()
        self.assertNotIn("sk-ant-secret-value", raw)
        self.assertNotIn(code, raw)
        again = vault.Vault.open(self.vpath, self.seal)
        self.assertEqual(again.get("ANTHROPIC_API_KEY"), "sk-ant-secret-value")
        again.set("HA_TOKEN", "ha-123")
        self.assertTrue(again.delete("ANTHROPIC_API_KEY"))
        self.assertFalse(again.delete("ANTHROPIC_API_KEY"))
        third = vault.Vault.open(self.vpath, self.seal)
        self.assertEqual(third.names(), ["HA_TOKEN"])

    def test_only_this_account_can_read_the_file_or_its_folder(self):
        vault.Vault.create(self.vpath, self.seal, {"A": "1"})
        self.assertEqual(stat.S_IMODE(self.vpath.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.vpath.parent.stat().st_mode), 0o700)

    def test_there_is_never_a_second_vault_on_top_of_the_first(self):
        vault.Vault.create(self.vpath, self.seal)
        with self.assertRaises(vault.VaultError):
            vault.Vault.create(self.vpath, self.seal)

    def test_the_recovery_code_opens_it_and_can_seal_it_to_a_new_pi(self):
        v, code = vault.Vault.create(self.vpath, self.seal, {"A": "1"})
        self.seal.remove()                                            # the old Pi is gone
        with self.assertRaises(vault.VaultError):
            vault.Vault.open(self.vpath, self.seal)
        opened = vault.Vault.open_with_code(self.vpath, vault.show_code(code).lower())
        new_pi = vault.FileSeal(self.dir / "newpi" / "key")
        opened.reseal(new_pi)
        self.assertEqual(vault.Vault.open(self.vpath, new_pi).get("A"), "1")

    def test_a_wrong_code_does_not_open_it(self):
        vault.Vault.create(self.vpath, self.seal, {"A": "1"})
        with self.assertRaises(vault.VaultError):
            vault.Vault.open_with_code(self.vpath, vault.new_recovery_code())

    def test_a_new_recovery_code_retires_the_old_one(self):
        v, old = vault.Vault.create(self.vpath, self.seal, {"A": "1"})
        new = v.new_recovery_code()
        self.assertEqual(vault.Vault.open_with_code(self.vpath, new).get("A"), "1")
        with self.assertRaises(vault.VaultError):
            vault.Vault.open_with_code(self.vpath, old)

    def test_odd_names_are_refused(self):
        v, _ = vault.Vault.create(self.vpath, self.seal)
        for bad in ("a\nb", "x" * 200, "", "semi;colon"):
            with self.assertRaises(vault.VaultError):
                v.set(bad, "1")

    def test_a_damaged_or_foreign_file_is_reported_in_plain_words(self):
        self.vpath.parent.mkdir(parents=True)
        self.vpath.write_text("{not json")
        with self.assertRaises(vault.VaultError):
            vault.Vault.open(self.vpath, self.seal)
        self.vpath.write_text('{"v": 99}')
        with self.assertRaises(vault.VaultError):
            vault.Vault.open(self.vpath, self.seal)
        with self.assertRaises(vault.VaultError):
            vault.Vault.open(self.dir / "missing.json", self.seal)


class SealedWithSystemd(Case):
    """systemd-creds is stood in for: the tests check exactly what Bob asks it to do."""

    def runner(self, replies):
        calls = []

        def run(args, data=None, timeout=30.0):
            calls.append((list(args), data))
            for match, reply in replies:
                if match in " ".join(args):
                    return SimpleNamespace(returncode=reply[0], stdout=reply[1], stderr=reply[2])
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        return run, calls

    def test_sealing_hands_the_key_to_systemd_creds_through_sudo_never_on_the_command_line(self):
        run, calls = self.runner([])
        s = vault.SystemdSeal(Path("/etc/credstore.encrypted/bob-vault"), run=run)
        key = os.urandom(32)
        s.seal(key)
        enc = [c for c in calls if "encrypt" in c[0]][0]
        self.assertEqual(enc[0][:3], ["sudo", "-n", "systemd-creds"])
        self.assertIn("--with-key=host", enc[0])
        self.assertIn("--name=bob-vault", enc[0])
        self.assertEqual(enc[1], key.hex().encode())                       # through stdin
        self.assertNotIn(key.hex(), " ".join(enc[0]))                      # and never in the arguments (ps would show it)

    def test_under_the_service_the_key_comes_from_the_credentials_folder_without_sudo(self):
        run, calls = self.runner([])
        key = os.urandom(32)
        folder = self.dir / "creds"
        folder.mkdir()
        (folder / "bob-vault").write_text(key.hex())
        old = os.environ.get("CREDENTIALS_DIRECTORY")
        os.environ["CREDENTIALS_DIRECTORY"] = str(folder)
        self.addCleanup(lambda: os.environ.pop("CREDENTIALS_DIRECTORY") if old is None else os.environ.__setitem__("CREDENTIALS_DIRECTORY", old))
        self.assertEqual(vault.SystemdSeal(Path("/x"), run=run).unseal(), key)
        self.assertEqual(calls, [])

    def test_by_hand_it_asks_systemd_creds_to_decrypt(self):
        key = os.urandom(32)
        run, calls = self.runner([("decrypt", (0, key.hex().encode() + b"\n", b""))])
        os.environ.pop("CREDENTIALS_DIRECTORY", None)
        self.assertEqual(vault.SystemdSeal(Path("/nope"), run=run).unseal(), key)
        dec = [c for c in calls if "decrypt" in c[0]][0][0]
        self.assertEqual(dec[:3], ["sudo", "-n", "systemd-creds"])

    def test_failures_say_what_to_do(self):
        run, _ = self.runner([("decrypt", (1, b"", b"sudo: a password is required"))])
        with self.assertRaises(vault.VaultError) as cm:
            vault.SystemdSeal(Path("/nope"), run=run).unseal()
        self.assertIn("sudo", str(cm.exception))
        run, _ = self.runner([("decrypt", (1, b"", b"Failed to decrypt: no such file"))])
        with self.assertRaises(vault.VaultError) as cm:
            vault.SystemdSeal(Path("/nope"), run=run).unseal()
        self.assertIn("vault.py recover", str(cm.exception))


class Migration(Case):
    def base(self, env=ENV, local=LOCAL, devices=None):
        base = self.dir / "bob"
        base.mkdir()
        (base / ".env").write_text(env)
        os.chmod(base / ".env", 0o600)
        (base / "config.local.toml").write_text(local)
        if devices is not None:
            (base / "devices.json").write_text(json.dumps(devices))
        return base

    def test_every_secret_moves_and_everything_else_stays(self):
        base = self.base(devices={"devices": {"Adam's Mac": {"token_hash": "h", "ble_key": "ab" * 32}, "Old": {"token_hash": "x"}}})
        v, code, moved = vault.migrate(base, self.seal, self.vpath, say=lambda m: None)
        self.assertEqual(set(moved), {"ANTHROPIC_API_KEY", "BOB_STREAM_TOKEN", "TOKEN_KAI", "TOKEN_SAM", "ANTHROPIC_API_KEY_KAI",
                                      "HEARTBEAT_URL", "MICROBIT_KEY", "BLE_KEY:" + short_id("Adam's Mac")})
        v2 = vault.Vault.open(self.vpath, self.seal)
        self.assertEqual(v2.get("BOB_STREAM_TOKEN"), "owner-secret-123")                 # quotes taken off
        self.assertEqual(v2.get("TOKEN_SAM"), "sam-long-secret-2")
        self.assertEqual(v2.get("MICROBIT_KEY"), "tupaz")
        self.assertEqual(v2.get("BLE_KEY:" + short_id("Adam's Mac")), "ab" * 32)

        env = (base / ".env").read_text()
        for gone in ("sk-ant", "owner-secret", "kai-long-secret", "sam-long", "hc.example"):
            self.assertNotIn(gone, env)
        for kept in ("# my settings", "WIFI[Kai's House]=KAI", "BOB_SOMETHING_ELSE=keep-me", "HA_TOKEN=", "Secrets moved to the encrypted vault"):
            self.assertIn(kept, env)
        self.assertEqual(stat.S_IMODE((base / ".env").stat().st_mode), 0o600)

        local = (base / "config.local.toml").read_text()
        self.assertNotIn("tupaz", local)
        self.assertIn('key = ""', local)
        self.assertIn('key = "not-this-one"', local)                                    # only the [microbit] key
        self.assertIn("left_invert = true", local)

        devices = json.loads((base / "devices.json").read_text())["devices"]
        self.assertNotIn("ble_key", devices["Adam's Mac"])
        self.assertEqual(devices["Adam's Mac"]["token_hash"], "h")
        self.assertEqual(vault.Vault.open_with_code(self.vpath, code).get("TOKEN_KAI"), "kai-long-secret-1")

    def test_if_the_vault_does_not_read_back_nothing_is_removed(self):
        base = self.base()

        class Forgetful(vault.FileSeal):
            def unseal(self):
                return os.urandom(32)                                                     # the seal gives back the wrong key
        with self.assertRaises(vault.VaultError):
            vault.migrate(base, Forgetful(self.dir / "f" / "key"), self.vpath, say=lambda m: None)
        self.assertEqual((base / ".env").read_text(), ENV)                                # untouched
        self.assertEqual((base / "config.local.toml").read_text(), LOCAL)

    def test_running_it_again_adds_to_the_same_vault_and_makes_no_new_code(self):
        base = self.base()
        vault.migrate(base, self.seal, self.vpath, say=lambda m: None)
        (base / ".env").write_text((base / ".env").read_text() + "TOKEN_ZOE=zoe-long-secret\n")
        v, code, moved = vault.migrate(base, self.seal, self.vpath, say=lambda m: None)
        self.assertIsNone(code)
        self.assertEqual(moved, ["TOKEN_ZOE"])
        self.assertEqual(vault.Vault.open(self.vpath, self.seal).get("ANTHROPIC_API_KEY"), "sk-ant-test-1234567890")

    def test_nothing_to_move_still_makes_a_vault_and_changes_no_file(self):
        base = self.base(env="# nothing secret\nFOO=bar\n", local="[drive]\nleft_invert = true\n")
        v, code, moved = vault.migrate(base, self.seal, self.vpath, say=lambda m: None)
        self.assertEqual(moved, [])
        self.assertEqual((base / ".env").read_text(), "# nothing secret\nFOO=bar\n")

    def test_the_old_bytes_are_overwritten_before_the_new_file_goes_in(self):
        p = self.dir / "f.env"
        p.write_text("SECRET=x\n")
        os.chmod(p, 0o600)
        old_inode = os.stat(p).st_ino
        written = {}
        real_replace = os.replace

        def spy(src, dst):
            if Path(dst) == p:
                written["old"] = Path(dst).read_bytes()
            return real_replace(src, dst)
        os.replace = spy
        try:
            vault.scrub_and_replace(p, "SAFE=1\n")
        finally:
            os.replace = real_replace
        self.assertEqual(written["old"], b"\0" * len("SECRET=x\n"))
        self.assertEqual(p.read_text(), "SAFE=1\n")
        self.assertNotEqual(os.stat(p).st_ino, old_inode)


class WhatBobReads(Case):
    def test_the_vault_wins_then_the_environment_then_the_default(self):
        os.environ["BOB_TEST_SECRET"] = "from-env"
        self.addCleanup(os.environ.pop, "BOB_TEST_SECRET", None)
        self.assertEqual(vault.secret("BOB_TEST_SECRET"), "from-env")
        v, _ = vault.Vault.create(self.vpath, self.seal, {"BOB_TEST_SECRET": "from-vault", "TOKEN_A": "aaaaaaaaa"})
        vault.set_active(v)
        self.assertEqual(vault.secret("BOB_TEST_SECRET"), "from-vault")
        self.assertEqual(vault.secret("NOT_THERE", "dflt"), "dflt")
        self.assertEqual(vault.secrets_with_prefix("TOKEN_"), {"TOKEN_A": "aaaaaaaaa"})

    def test_bob_carries_on_without_a_vault_and_says_why_when_one_will_not_open(self):
        self.assertIn("no secret vault", vault.open_for_bob(self.vpath, self.seal))
        self.assertIsNone(vault.active())
        vault.Vault.create(self.vpath, self.seal, {"A": "1"})
        self.assertIn("vault open", vault.open_for_bob(self.vpath, self.seal))
        self.assertEqual(vault.secret("A"), "1")
        self.seal.remove()
        said = vault.open_for_bob(self.vpath, self.seal)
        self.assertIn("NOT OPEN", said)
        self.assertIsNone(vault.active())
        self.assertIn("NOT open", vault.describe())

    def test_describe_never_shows_a_value(self):
        v, _ = vault.Vault.create(self.vpath, self.seal, {"ANTHROPIC_API_KEY": "sk-ant-zzz"})
        vault.set_active(v)
        self.assertIn("ANTHROPIC_API_KEY", vault.describe())
        self.assertNotIn("sk-ant-zzz", vault.describe())

    def test_people_tokens_from_the_vault_work_for_the_dashboard(self):
        from access import AccessPolicy
        env = self.dir / ".env"
        env.write_text("WIFI[Home]=KAI\n")
        p = AccessPolicy.load(env, "owner-token-1", vault_tokens={"TOKEN_KAI": "kai-secret-long"}, wifi_reader=lambda: "Home", background=False)
        self.assertEqual(p.check("kai-secret-long"), "kai")
        self.assertEqual(p.check("owner-token-1"), "owner")

    def test_bluetooth_keys_live_in_the_vault_when_there_is_one(self):
        import appapi
        import blecodec
        v, _ = vault.Vault.create(self.vpath, self.seal)
        vault.set_active(v)
        store = appapi.DeviceStore(self.dir / "devices.json")
        ident, _ = store.add("Adam's Mac")
        key = store.ble_key(ident)
        self.assertEqual(v.get(appapi.ble_vault_name(ident)), key)
        self.assertNotIn(key, (self.dir / "devices.json").read_text())
        self.assertEqual(store.ble_lookup(blecodec.short_id(ident)), (ident, key))
        self.assertEqual(store.ble_key(ident), key)                                     # the same one next time
        store.remove(ident)
        self.assertIsNone(v.get(appapi.ble_vault_name(ident)))                                    # and gone when the device is

    def test_a_key_left_in_devices_json_moves_into_the_vault_when_used(self):
        import appapi
        (self.dir / "devices.json").write_text(json.dumps({"devices": {"Phone": {"token_hash": "h", "ble_key": "cd" * 32}}}))
        v, _ = vault.Vault.create(self.vpath, self.seal)
        vault.set_active(v)
        store = appapi.DeviceStore(self.dir / "devices.json")
        self.assertEqual(store.ble_key("Phone"), "cd" * 32)
        self.assertEqual(v.get(appapi.ble_vault_name("Phone")), "cd" * 32)
        self.assertNotIn("cd" * 32, (self.dir / "devices.json").read_text())


class TheCommandLine(Case):
    def run_cli(self, *args, stdin=""):
        env = {**os.environ, "BOB_VAULT_DIR": str(self.vpath.parent), "BOB_VAULT_KEYFILE": str(self.dir / "sealed" / "key")}
        return subprocess.run([sys.executable, str(ROOT / "vault.py"), *args, "--base", str(self.dir / "bob")], input=stdin, text=True,
                              capture_output=True, env=env, timeout=60)

    def test_migrate_list_set_delete_status_and_a_new_code(self):
        base = self.dir / "bob"
        base.mkdir()
        (base / ".env").write_text(ENV)
        r = self.run_cli("migrate", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("RECOVERY CODE", r.stdout)
        self.assertNotIn("sk-ant-test", r.stdout + r.stderr)
        names = self.run_cli("list").stdout.split()
        self.assertIn("ANTHROPIC_API_KEY", names)
        self.assertEqual(self.run_cli("set", "HA_TOKEN", "--stdin", stdin="ha-value\n").returncode, 0)
        self.assertIn("HA_TOKEN", self.run_cli("list").stdout)
        self.assertIn("deleted", self.run_cli("delete", "HA_TOKEN").stdout)
        st = self.run_cli("status").stdout
        self.assertIn("opens: yes", st)
        self.assertIn("weaker", st)                                                       # it says plainly that a key file is weaker
        self.assertIn("NEW RECOVERY CODE", self.run_cli("new-recovery-code").stdout)

    def test_errors_are_plain_and_never_a_traceback(self):
        r = self.run_cli("list")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no vault", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


class OnTheController(Case):
    def test_only_the_owner_sees_where_secrets_are_and_never_a_value(self):
        import bob
        import config
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        v, _ = vault.Vault.create(self.vpath, self.seal, {"ANTHROPIC_API_KEY": "sk-ant-from-the-vault"})
        vault.set_active(v)
        cfg = config.Config()
        cfg.stream.enabled = False
        c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(c.shutdown)
        out = c.handle("/secrets")
        self.assertIn("ANTHROPIC_API_KEY", out)
        self.assertNotIn("sk-ant-from-the-vault", out)
        self.assertIn("only the owner", c.handle("/secrets", by="kai", role="operator"))
        self.assertEqual(c.brain.client.api_key, "sk-ant-from-the-vault")              # Claude is called with the vault's key

    def test_claude_has_no_tool_for_secrets(self):
        import brain
        names = {t["name"] for t in brain.build_tools(3.0, colors=True, mecanum=True)}
        self.assertFalse({n for n in names if "secret" in n or "vault" in n or "key" in n})

    def test_the_service_unseals_the_key_for_bob_and_it_never_breaks_without_a_vault(self):
        text = (ROOT / "bob.service").read_text()
        self.assertIn("ImportCredential=bob-vault\n", text)                             # ImportCredential is skipped when there is nothing to import

    def test_the_vault_is_not_in_the_bob_folder_so_deploy_and_git_never_carry_it(self):
        self.assertFalse(str(vault.vault_dir()).startswith(str(ROOT)))


if __name__ == "__main__":
    unittest.main()
