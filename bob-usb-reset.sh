#!/bin/sh
# Resets the USB chip of a Raspberry Pi 4 Model B, when everything on USB has dropped out. Bob runs it (usbguard.py).
#
# It runs as root, so it takes no instructions and checks everything itself. It does nothing unless
#   - this is a Pi 4 Model B with its usual USB chip,
#   - the hub soldered to its board really is missing (that is the fault; unplugging things never does it), and
#   - no USB disk is in use.
# Put in place by ./install_usb_reset.sh as /usr/local/sbin/bob-usb-reset. Changing this copy changes nothing until you run that again.
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
SYS=/sys
MODEL=/proc/device-tree/model
CHIP=0000:01:00.0
DRIVER=$SYS/bus/pci/drivers/xhci_hcd

no() { echo "bob-usb-reset: $1; nothing was done"; exit 3; }

hub() {
    for v in "$SYS"/bus/usb/devices/*/idVendor; do
        [ "$(cat "$v" 2>/dev/null)" = 2109 ] && [ "$(cat "${v%idVendor}idProduct" 2>/dev/null)" = 3431 ] && return 0
    done
    return 1
}

[ $# -eq 0 ] || no "it takes no arguments"
case "$(tr -d '\000' < "$MODEL" 2>/dev/null)" in
    "Raspberry Pi 4 Model B"*) ;;
    *) no "this isn't a Raspberry Pi 4 Model B" ;;
esac
[ "$(cat "$SYS/bus/pci/devices/$CHIP/vendor" 2>/dev/null):$(cat "$SYS/bus/pci/devices/$CHIP/device" 2>/dev/null)" = "0x1106:0x3483" ] ||
    no "the USB chip isn't where it should be"
[ -e "$DRIVER/bind" ] || no "the USB driver isn't loaded"
for disk in "$SYS"/block/sd*; do
    [ -e "$disk" ] && no "a USB disk is in use"
done
hub && no "USB is working"

trap '' HUP INT TERM PIPE        # never stop halfway, with the chip switched off
[ -e "$DRIVER/$CHIP" ] && echo "$CHIP" > "$DRIVER/unbind"
sleep 2
for try in 1 2 3; do             # (it may also have been left off by something else: then this alone switches it on)
    [ -e "$DRIVER/$CHIP" ] && break
    echo "$CHIP" > "$DRIVER/bind"
    sleep 2
done
[ -e "$DRIVER/$CHIP" ] || { echo "bob-usb-reset: the USB chip didn't come back on"; exit 1; }

n=0
while [ $n -lt 15 ]; do
    hub && { echo "bob-usb-reset: USB is back"; exit 0; }
    sleep 1
    n=$((n + 1))
done
echo "bob-usb-reset: the chip was reset, but the hub didn't come back"
exit 1
