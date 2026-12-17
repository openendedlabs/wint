#!/usr/bin/env python3
"""Fail before guest provisioning if active hardware differs from the boundary.

Redefining a running libvirt domain updates next-boot XML, not its live devices.
Never treat that alone as proof that the current guest is isolated.
"""

import sys
import xml.etree.ElementTree as ET


def check_live(xml, name, network):
    root = ET.fromstring(xml)
    devices = root.find("devices")
    nics = root.findall("./devices/interface")
    if len(nics) != 1 or nics[0].find("source").get("network") != network:
        raise RuntimeError("Active VM must have exactly the dedicated NAT NIC")
    policy = nics[0].find("filterref")
    if policy is None or policy.get("filter") != name + "-internet":
        raise RuntimeError("Active NIC must reference the authoritative filter")
    if any(node.tag in {"filesystem", "redirdev"} for node in devices):
        raise RuntimeError("Host sharing/USB redirection is not permitted")
    hosts = root.findall("./devices/hostdev")
    if len(hosts) > 1 or any(node.get("type") != "usb" for node in hosts):
        raise RuntimeError("Only the dedicated USB phone may be assigned")
    for graphics in root.findall("./devices/graphics"):
        if graphics.get("type") != "spice" or any(
            n.get("type") != "socket" for n in graphics.findall("listen")
        ):
            raise RuntimeError("SPICE must use a local Unix socket")
    for channel in root.findall("./devices/channel"):
        if channel.find("target").get("name") != "org.qemu.guest_agent.0":
            raise RuntimeError("No shared host control/clipboard channels")


def main(name, network, verify):
    import libvirt

    conn = libvirt.open("qemu:///system")
    try:
        for domain in conn.listAllDomains(0):
            for flags in {libvirt.VIR_DOMAIN_XML_INACTIVE, 0}:
                root = ET.fromstring(domain.XMLDesc(flags))
                if domain.name() != name and any(
                    n.get("network") == network for n in root.findall("./devices/interface/source")
                ):
                    raise RuntimeError("The NAT network is already used by another domain")
            if verify and domain.name() == name and domain.isActive():
                check_live(domain.XMLDesc(0), name, network)
    finally:
        conn.close()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], len(sys.argv) > 3)
