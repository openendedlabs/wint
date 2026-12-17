#!/usr/bin/env python3
"""Rebind one recorded USB serial after physical re-enumeration; never start a VM.

Run by a single systemd oneshot after the matching udev event has settled.
Only the designated USB node changes. Network policy and all other hardware
remain libvirt-owned. No polling daemon, wildcard USB redirection or guest hook.
"""

import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

from discover import phones

ALIAS = "ua-agent-vm-phone"


def signature(node):
    if node is None:
        return None
    source = node.find("source")
    return (
        int(source.find("vendor").get("id"), 16),
        int(source.find("product").get("id"), 16),
        int(source.find("address").get("bus")),
        int(source.find("address").get("device")),
    )


def dedicated(root, config):
    nodes = root.findall("./devices/hostdev")
    if not nodes:
        return None
    if len(nodes) != 1 or nodes[0].get("type") != "usb":
        raise RuntimeError("Refusing to alter a domain with other assigned devices")
    node = nodes[0]
    alias = node.find("alias")
    # Migrate the original unlabelled definition only when its recorded IDs
    # match. Later USB mode changes remain tied to the explicit dedicated alias.
    if alias is None or alias.get("name") != ALIAS:
        if not config.get("vendor") or signature(node)[:2] != (
            int(config["vendor"], 16),
            int(config["product"], 16),
        ):
            raise RuntimeError("Existing USB assignment is not the recorded phone")
    return node


def device(phone, previous):
    node = ET.Element("hostdev", mode="subsystem", type="usb", managed="yes")
    source = ET.SubElement(node, "source", startupPolicy="optional")
    ET.SubElement(source, "vendor", id="0x" + phone["vendor"])
    ET.SubElement(source, "product", id="0x" + phone["product"])
    ET.SubElement(source, "address", bus=str(phone["bus"]), device=str(phone["device"]))
    ET.SubElement(node, "alias", name=ALIAS)
    if previous is not None and previous.find("address") is not None:
        ET.SubElement(node, "address", **previous.find("address").attrib)
    return node


def reconcile(conn, config, phone, libvirt, sleep=time.sleep):
    if phone["serial"] != config["usb_serial"]:
        raise RuntimeError("USB serial does not match the deployment")
    domain = conn.lookupByName(config["vm_name"])
    if "vm_uuid" in config and domain.UUIDString() != config["vm_uuid"]:
        raise RuntimeError("The VM identity differs from the phone assignment")
    persistent = ET.fromstring(domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE))
    old_config = dedicated(persistent, config)
    live = ET.fromstring(domain.XMLDesc(0)) if domain.isActive() else None
    old_live = dedicated(live, config) if live is not None else None
    desired = device(phone, old_config if old_config is not None else old_live)

    def matches(node):
        return (
            signature(node) == signature(desired)
            and node.find("alias") is not None
            and node.find("alias").get("name") == ALIAS
        )

    changed = False
    if not matches(old_config):
        devices = persistent.find("devices")
        if old_config is not None:
            devices.remove(old_config)
        devices.append(desired)
        conn.defineXML(ET.tostring(persistent, encoding="unicode"))
        changed = True
    if live is not None and not matches(old_live):
        if old_live is not None:
            domain.detachDeviceFlags(
                ET.tostring(old_live, encoding="unicode"), libvirt.VIR_DOMAIN_AFFECT_LIVE
            )
            for _ in range(50):
                if not domain.isActive():
                    return {"changed": changed, "live": False}
                if not ET.fromstring(domain.XMLDesc(0)).findall("./devices/hostdev"):
                    break
                sleep(0.1)
            else:
                raise TimeoutError("Old phone assignment did not detach")
        if domain.isActive():
            domain.attachDeviceFlags(ET.tostring(desired, encoding="unicode"), libvirt.VIR_DOMAIN_AFFECT_LIVE)
            changed = True
    return {"changed": changed, "live": bool(domain.isActive())}


def main():
    import libvirt

    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="/etc/agent-vm/phone.json")
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    if not any(p["serial"] == config["usb_serial"] for p in phones()):
        print(json.dumps({"changed": False, "reason": "phone absent"}))
        return
    # Exact serial and USB-network rejection are shared with initial provisioning.
    phone = phones(config["usb_serial"])
    conn = libvirt.open("qemu:///system")
    try:
        try:
            if conn.lookupByName(config["vm_name"]).hasManagedSaveImage(0):
                result = {"changed": False, "reason": "saved execution state"}
            else:
                result = reconcile(conn, config, phone, libvirt)
        except libvirt.libvirtError as error:
            if error.get_error_code() != libvirt.VIR_ERR_NO_DOMAIN:
                raise
            result = {"changed": False, "reason": "VM not defined"}
        print(json.dumps(result))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
