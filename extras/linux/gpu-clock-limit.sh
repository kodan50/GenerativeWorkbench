#!/bin/sh
# Caps the core clock of the AMD card (Radeon RX 580, PCI id 1002:67df) at LIMIT_MHZ.
# That card drops off the PCIe bus at 1282 MHz and above under an image-generation load and
# is stable at 1239 MHz (tested 2026-12-17). Memory and idle clocks stay under automatic control.
# To remove: sudo systemctl disable --now gpu-clock-limit && reboot (or set
# power_dpm_force_performance_level back to auto).
LIMIT_MHZ=1239
PCI_ID=1002:67df

dev=""
for i in $(seq 1 60); do   # the driver may still be loading
  for d in /sys/bus/pci/devices/*; do
    [ "$(cat "$d/vendor" 2>/dev/null):$(cat "$d/device" 2>/dev/null)" = "0x${PCI_ID%:*}:0x${PCI_ID#*:}" ] &&
      [ -e "$d/pp_dpm_sclk" ] && dev=$d
  done
  [ -n "$dev" ] && break
  sleep 1
done
[ -n "$dev" ] || { echo "gpu-clock-limit: card $PCI_ID not found" >&2; exit 1; }

# Allow every clock level at or below the limit.
levels=$(awk -v max="$LIMIT_MHZ" '{ mhz = $2; sub(/[Mm][Hh][Zz].*/, "", mhz); if (mhz + 0 <= max) printf "%s ", $1 }' "$dev/pp_dpm_sclk" | tr -d ':')
[ -n "$levels" ] || { echo "gpu-clock-limit: no clock level at or below $LIMIT_MHZ MHz" >&2; exit 1; }
# Keep the card from suspending while idle: a suspended card refuses these settings, and a wake-up may drop the level list.
echo on > "$dev/power/control" || exit 1
sleep 2
echo manual > "$dev/power_dpm_force_performance_level" || exit 1
echo "$levels" > "$dev/pp_dpm_sclk" || exit 1
echo "gpu-clock-limit: $dev limited to levels: $levels (up to $LIMIT_MHZ MHz)"
