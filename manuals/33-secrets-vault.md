# Manual 33: The secret vault (keeping keys and passwords safe)

Bob needs some secrets: the Anthropic API key (and per-person keys, manual 32), the dashboard and stream tokens (people's "passwords"), the radio
secret, the Home Assistant token, the alert addresses, the micro:bit key, and the app's Bluetooth keys. They used to sit in plain text in `.env`
(and the micro:bit key in `config.local.toml`). The **vault** keeps them encrypted instead.

> **Status:** built and tested. The vault and the migration are tested with pretend files; **sealing the key with systemd and handing it to a
> systemd service were tested for real on a Raspberry Pi 3 (Lyra)**. Moving YOUR secrets is a step you run yourself (below).

## How it protects them

- The secrets are encrypted (AES-256-GCM) in **`~/.config/bob/vault.json`**, outside the Bob folder: a deploy, git, `/update` or a copy of the Bob
  folder never carries them, and the file on its own is useless.
- The key that opens it is **sealed to this Pi** with systemd's own credential store (`systemd-creds`). It lives in `/etc/credstore.encrypted`,
  which only root can read, encrypted with a secret that never leaves this Pi. Bob's service receives it when it starts (`ImportCredential=` in
  `bob.service`); Bob started by hand asks sudo to unseal it.
- A **recovery code** (shown **once**, when the vault is made) also opens it: for a new Pi, a re-flashed card, or a lost seal. It is the backup key.
  Write it on paper and keep it away from the Pi.
- Bob never shows a secret: `/secrets` (owner only) and `python3 vault.py list` show **names** only. Claude has no way to read or change any of it.

**What it does not protect against:** someone who can run programs as your account on the running Pi (or as root) can still reach the secrets,
because Bob has to use them. Copies made **before** you moved them (old `.env` backups, old SD-card images) still hold the old values: changing
those keys afterwards is the only certain cure.

## Moving your secrets in (once, on the Pi)

```bash
cd ~/bob
python3 vault.py status          # what is where now
python3 vault.py migrate         # move them (asks for sudo once, to seal the key)
./install.sh --service && sudo systemctl daemon-reload && sudo systemctl restart bob
```

`migrate` does it in this order, so nothing can be lost:
1. reads the secrets from `.env` (the names above, every `TOKEN_<NAME>`, every `ANTHROPIC_API_KEY_<NAME>`), the micro:bit key from
   `config.local.toml`, and Bluetooth keys from `devices.json`;
2. writes them into the vault and seals its key to this Pi;
3. **opens the vault again from scratch, through the seal, and with the recovery code, and compares every value**; if anything differs it
   stops and **changes nothing** else;
4. only then removes them from `.env`, `config.local.toml` and `devices.json` (it overwrites the old bytes first: on an SD card that is a best
   effort), leaving everything that isn't secret (like `WIFI[...]` lines) exactly as it was;
5. shows the **recovery code** and asks you to type its last group, to be sure you wrote it down.

Running `migrate` again later adds anything new from `.env` to the same vault (no new code). Without a vault Bob keeps reading `.env` as
before, so nothing breaks if you never migrate.

## Day to day

| Command | What it does |
|---|---|
| `python3 vault.py list` | the names in the vault |
| `python3 vault.py set NAME` | add or change one (typed without being shown; `--stdin` to pipe it in). Restart Bob after |
| `python3 vault.py delete NAME` | remove one |
| `python3 vault.py status` | is there a vault, is it sealed to this Pi, does it open, does `.env` still hold secrets |
| `python3 vault.py new-recovery-code` | a new recovery code; the old one stops working |
| `python3 vault.py recover` | new Pi or re-flashed card: put `vault.json` back in `~/.config/bob/`, then this asks for the recovery code and seals the vault to this Pi |
| `/secrets` (Bob's console, owner only) | where the secrets come from and their names |

Never type a secret into Bob's console or chat: the console is logged. Use `vault.py set`.

**Backups:** back up `~/.config/bob/vault.json` (it is encrypted) and keep the recovery code separately. Don't back up `.env` with secrets in it.
