#!/usr/bin/env python3
"""Read-only phone identity discovery. Reject USB network/tether interfaces."""

import json
from pathlib import Path
import sys


def phones(serial=None, optional=False):
    found = []
    for device in Path("/sys/bus/usb/devices").glob("*"):
        if not (device / "serial").exists() or not (device / "idVendor").exists():
            continue
        value = (device / "serial").read_text().strip()
        if serial is not None and value != serial:
            continue
        classes = [
            (p / "bInterfaceClass").read_text().strip()
            for p in device.parent.glob(device.name + ":*")
            if (p / "bInterfaceClass").exists()
        ]
        if serial is not None and any(v.lower() in {"02", "0a", "e0"} for v in classes):
            raise RuntimeError("Disable phone USB tethering before passthrough")
        found.append(
            {
                "serial": value,
                "vendor": (device / "idVendor").read_text().strip(),
                "product": (device / "idProduct").read_text().strip(),
                "label": (device / "product").read_text().strip() if (device / "product").exists() else "",
                "bus": int((device / "busnum").read_text()),
                "device": int((device / "devnum").read_text()),
            }
        )
    if serial is not None:
        if optional and not found:
            return {}
        if len(found) != 1:
            raise RuntimeError("Dedicated phone serial must match exactly one attached device")
        return found[0]
    return found


if __name__ == "__main__":
    print(
        json.dumps(phones(sys.argv[1] if len(sys.argv) > 1 else None, optional="--optional" in sys.argv[2:]))
    )
