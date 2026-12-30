# Linux extras

## `gpu-clock-limit` (an AMD RX 580 that hangs above 1239 MHz)

Copied from server2 (2026-12-21), where it has run since 2026-12-18. That card (PCI id 1002:67df) drops off the
PCIe bus at 1282 MHz and above under an image-generation load and is stable at 1239 MHz. Without the cap the first
graphics job hangs the card until a restart (see `HANDOFF.md`).

Also installed on TheAsylumDossiers (2026-12-25) for the same PCI id: it tops out at 1215 MHz there, and passed an hour of pictures and vision
requests (see `HANDOFF.md`). The script also keeps the card from suspending (`power/control` = `on`).

Install on a machine with the same card (needs root; the script finds the card by its PCI id and does nothing else):

    sudo install -m 755 extras/linux/gpu-clock-limit.sh /usr/local/sbin/gpu-clock-limit
    sudo install -m 644 extras/linux/gpu-clock-limit.service /etc/systemd/system/gpu-clock-limit.service
    sudo systemctl enable --now gpu-clock-limit

Remove: `sudo systemctl disable --now gpu-clock-limit`, then restart. Another card needs its own `PCI_ID` and a limit
found by testing; keep the service name per card. Not run by anything in the workbench yet.
