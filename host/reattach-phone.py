#!/usr/bin/env python3
"""Attach the verified phone to the running VM only. Never change its boot definition."""

import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

from discover import phones

ALIAS = "ua-agent-vm-phone"


def attached(domain):
    nodes = ET.fromstring(domain.XMLDesc(0)).findall("./devices/hostdev")
    if not nodes:
        return None
    if len(nodes) != 1 or nodes[0].get("type") != "usb" or nodes[0].find(f"alias[@name='{ALIAS}']") is None:
        raise RuntimeError("Refusing to alter a domain with other assigned devices")
    return nodes[0]


def device(phone):
    node = ET.Element("hostdev", mode="subsystem", type="usb", managed="yes")
    source = ET.SubElement(node, "source")
    ET.SubElement(source, "vendor", id="0x" + phone["vendor"])
    ET.SubElement(source, "product", id="0x" + phone["product"])
    ET.SubElement(source, "address", bus=str(phone["bus"]), device=str(phone["device"]))
    ET.SubElement(node, "alias", name=ALIAS)
    return ET.tostring(node, encoding="unicode")


def matches(node, phone):
    source = node.find("source")
    address = source.find("address")
    return (
        int(address.get("bus")) == phone["bus"]
        and int(address.get("device")) == phone["device"]
        and int(source.find("vendor").get("id"), 16) == int(phone["vendor"], 16)
        and int(source.find("product").get("id"), 16) == int(phone["product"], 16)
    )


def reconcile(conn, config, libvirt):
    try:
        domain = conn.lookupByUUIDString(config["vm_uuid"])
    except libvirt.libvirtError as error:
        if error.get_error_code() != libvirt.VIR_ERR_NO_DOMAIN:
            raise
        return False

    if not domain.isActive() or domain.hasManagedSaveImage(0):
        return False

    serial = config["usb_serial"]
    old = attached(domain)
    try:
        phone = phones(serial, optional=True)
    except (RuntimeError, OSError):
        # A duplicate serial, tethering or unreadable USB attributes invalidate the old grant.
        if old is not None:
            domain.detachDeviceFlags(ET.tostring(old, encoding="unicode"), libvirt.VIR_DOMAIN_AFFECT_LIVE)
        raise
    if old is not None:
        if phone and matches(old, phone):
            return False
        domain.detachDeviceFlags(ET.tostring(old, encoding="unicode"), libvirt.VIR_DOMAIN_AFFECT_LIVE)
        for _ in range(50):
            if not domain.isActive():
                return True
            if attached(domain) is None:
                break
            time.sleep(0.1)
        else:
            raise TimeoutError("Old phone assignment did not detach")
        # A USB mode change or unplug can invalidate the address while detaching.
        phone = phones(serial, optional=True)

    if not phone or not domain.isActive():
        return old is not None
    domain.attachDeviceFlags(device(phone), libvirt.VIR_DOMAIN_AFFECT_LIVE)
    return True


def main():
    import libvirt

    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="/etc/agent-vm/phone.json")
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    conn = libvirt.open("qemu:///system")
    try:
        print(json.dumps({"changed": reconcile(conn, config, libvirt)}))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
