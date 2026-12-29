#!/usr/bin/env bash
# Lets Bob bring a Raspberry Pi 4's USB back by himself when everything on it drops out (webcam, microphone, controller).
#
#   ./install_usb_reset.sh          set it up (asks first)
#   ./install_usb_reset.sh --yes    set it up without asking
#   ./install_usb_reset.sh --undo   remove it again
#
# Only useful on a Raspberry Pi 4 Model B. Run it again if bob-usb-reset.sh ever changes.
#
# What it changes (so you know before you run it):
#   - copies bob-usb-reset.sh to /usr/local/sbin/bob-usb-reset, owned by root, so nobody but root can change what it does.
#     It resets the Pi's USB chip, and only when USB really has dropped out.
#   - adds ONE rule to /etc/sudoers.d/bob-usb-reset: your account may run exactly that program, with no arguments, without a
#     password. The file is checked with visudo first, because a broken sudoers file can lock you out of sudo.
set -euo pipefail
cd "$(dirname "$0")"

SUDO="${BOB_SUDO:-sudo}"
FILE="${BOB_SUDOERS_FILE:-/etc/sudoers.d/bob-usb-reset}"
HELPER="${BOB_USB_HELPER:-/usr/local/sbin/bob-usb-reset}"
OWNER="${BOB_OWNER:-$USER}"
INSTALL_OWNER="${BOB_INSTALL_OWNER-"-o root -g root"}"      # both files must belong to root (tests change this)

if [ "${1:-}" = "--undo" ]; then
    $SUDO rm -f "$FILE" "$HELPER"
    echo "Removed $FILE and $HELPER. Bob can no longer reset the USB chip."
    exit 0
fi
if [ "$(id -u)" = "0" ]; then
    echo "Run this as your normal user (the account Bob runs as), not with sudo."; exit 1
fi
case "$OWNER" in *[!A-Za-z0-9._-]*|"") echo "Unexpected account name '$OWNER'; refusing to write a sudoers rule."; exit 1;; esac

if [ "${1:-}" != "--yes" ]; then
    sed -n '/^# What it changes/,/^set /p' "$0" | sed -e '/^set /d' -e 's/^# \{0,1\}//'
    read -r -p "Go ahead? [y/N] " answer
    [ "$answer" = "y" ] || [ "$answer" = "Y" ] || { echo "Cancelled."; exit 0; }
fi

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT
printf '# Lets Bob (account %s) reset the USB chip of a Pi 4 when USB has dropped out. Added by install_usb_reset.sh.\n%s ALL=(root) NOPASSWD: %s ""\n' \
    "$OWNER" "$OWNER" "$HELPER" > "$TMP"

# Never install a sudoers file that sudo itself can't read: that could lock everyone out.
if ! $SUDO visudo -c -f "$TMP" >/dev/null; then
    echo "The rule didn't pass visudo's check, so nothing was installed."; exit 1
fi
# shellcheck disable=SC2086
$SUDO install -m 0755 $INSTALL_OWNER bob-usb-reset.sh "$HELPER"
# shellcheck disable=SC2086
$SUDO install -m 0440 $INSTALL_OWNER "$TMP" "$FILE"
echo "Done. If everything on USB drops out, Bob now resets the USB chip himself."
echo "Check it with  /check  in Bob's console (the 'usb rescue' line)."
