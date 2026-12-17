#!/usr/bin/env python3
"""Prepare a stopped service replacement. Use inspection.py for read-only inspection."""

import argparse
import os
import pwd
import shutil
import uuid
from pathlib import Path
import xml.etree.ElementTree as ET

try:
    from .backup import command, verify
except ImportError:
    from backup import command, verify


def prepare(source, destination, name, isolated=True, qemu_user="libvirt-qemu"):
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError("Restore destination must not already exist")
    if source == destination or source in destination.parents:
        raise ValueError("Restore outside the retained backup")
    verify(source)
    qemu = pwd.getpwnam(qemu_user)
    destination.mkdir(mode=0o710, parents=False)
    os.chown(destination, 0, qemu.pw_gid)
    # The CLI's private umask strips group traversal from mkdir(mode=0710).
    # Restore exactly that traversal bit after assigning QEMU's group; never
    # grant it directory listing or write access.
    os.chmod(destination, 0o710)
    try:
        command(
            "qemu-img", "convert", "-O", "qcow2", str(source / "disk.qcow2"), str(destination / "disk.qcow2")
        )
        os.chown(destination / "disk.qcow2", qemu.pw_uid, qemu.pw_gid)
        os.chmod(destination / "disk.qcow2", 0o600)
        root = ET.fromstring((source / "domain.xml").read_text())
        root.find("name").text = name
        identifier = root.find("uuid")
        if identifier is not None:
            identifier.text = str(uuid.uuid4())
        devices = root.find("devices")
        root.find("./devices/disk[@device='disk']/source").set("file", str(destination / "disk.qcow2"))
        for cd in root.findall("./devices/disk[@device='cdrom']"):
            if (source / "seed.iso").exists():
                shutil.copyfile(source / "seed.iso", destination / "seed.iso")
                os.chown(destination / "seed.iso", qemu.pw_uid, qemu.pw_gid)
                os.chmod(destination / "seed.iso", 0o600)
                cd.find("source").set("file", str(destination / "seed.iso"))
        for graphics in root.findall("./devices/graphics"):
            # Saved runtime paths belong to the original domain. A restored VM
            # gets its own libvirt-managed socket, outside its disk directory.
            graphics.attrib.pop("socket", None)
            for listener in graphics.findall("listen"):
                if listener.get("type") == "socket":
                    listener.attrib.pop("socket", None)
        if isolated:
            for node in list(devices):
                if node.tag in {"interface", "hostdev"}:
                    devices.remove(node)
        else:
            # Never permit two connected copies with the saved MAC/IP/identity.
            import libvirt

            conn = libvirt.open("qemu:///system")
            try:
                original = conn.lookupByName(
                    ET.fromstring((source / "domain.xml").read_text()).findtext("name")
                )
            except libvirt.libvirtError as exc:
                if exc.get_error_code() != libvirt.VIR_ERR_NO_DOMAIN:
                    conn.close()
                    raise
                original = None
            try:
                if original is not None and (original.isActive() or original.hasManagedSaveImage(0)):
                    raise RuntimeError("Stop original VM before preparing a connected replacement")
            finally:
                conn.close()
        (destination / "domain.xml").write_text(ET.tostring(root, encoding="unicode"))
        os.chmod(destination / "domain.xml", 0o600)
        return destination / "domain.xml"
    except BaseException:
        shutil.rmtree(destination)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("backup")
    parser.add_argument("destination")
    parser.add_argument("--name", required=True)
    parser.add_argument("--connected", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    xml = prepare(args.backup, args.destination, args.name, isolated=not args.connected)
    print(
        f"Stopped replacement prepared at {xml}. Review identity, devices and network before return to service."
    )
