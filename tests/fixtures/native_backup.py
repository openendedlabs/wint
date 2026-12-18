"""Exercise the stopped path against real inactive libvirt objects and qcow2 files.

Called only by the explicit integration test. No production config is read,
and the disposable domain/network are never started.
"""

import hashlib
from pathlib import Path
import subprocess
import sys
import uuid

import libvirt

sys.path.insert(0, sys.argv[1])
import host.backup as backup  # noqa: E402

work = Path(sys.argv[2])
name = "agent-vm-backup-test-" + uuid.uuid4().hex[:8]
disk = work / "source.qcow2"
destination = work / "retained"
seed = work / "seed.iso"
seed.write_bytes(b"synthetic seed")
subprocess.run(["qemu-img", "create", "-f", "qcow2", str(disk), "64M"], check=True, capture_output=True)
conn = libvirt.open("qemu:///system")
domain = network = policy = None
try:
    policy = conn.nwfilterDefineXML(
        f"<filter name='{name}' chain='root'><rule action='drop' direction='inout'/></filter>"
    )
    network = conn.networkDefineXML(f"<network><name>{name}</name></network>")
    domain = conn.defineXML(f"""<domain type='kvm'><name>{name}</name>
      <memory unit='MiB'>128</memory><vcpu>1</vcpu>
      <os><type arch='x86_64' machine='q35'>hvm</type></os><devices>
      <emulator>/usr/bin/qemu-system-x86_64</emulator>
      <disk type='file' device='disk'><driver name='qemu' type='qcow2'/>
      <source file='{disk}'/><target dev='vda' bus='virtio'/></disk>
      <disk type='file' device='cdrom'><driver name='qemu' type='raw'/>
      <source file='{seed}'/><target dev='sda' bus='sata'/><readonly/></disk>
      <interface type='network'><source network='{name}'/><filterref filter='{name}'/></interface>
      </devices></domain>""")
    config = {"vm_name": name, "destination": str(destination)}
    for generation in (1, 2):
        subprocess.run(
            ["qemu-io", "-f", "qcow2", "-c", f"write -P {generation} 0 4096", str(disk)],
            check=True,
            capture_output=True,
        )
        for period in backup.SCHEDULES:
            backup.backup(config, period, connect=lambda _: conn)
            # backup() closes its connection, so open a fresh one for observation
            # and the next cycle, exactly as independent scheduled jobs do.
            conn = libvirt.open("qemu:///system")
            domain = conn.lookupByName(name)
            network = conn.networkLookupByName(name)
            policy = conn.nwfilterLookupByName(name)
            assert not domain.isActive() and not network.isActive()
            backup.verify(destination / period)
            assert (destination / period / "seed.iso").read_bytes() == seed.read_bytes()
            subprocess.run(
                [
                    "qemu-io",
                    "-f",
                    "qcow2",
                    "-c",
                    f"read -P {generation} 0 4096",
                    str(destination / period / "disk.qcow2"),
                ],
                check=True,
                capture_output=True,
            )
        assert sorted(p.name for p in destination.iterdir() if p.is_dir()) == ["daily", "monthly", "weekly"]

    target = destination / "daily/disk.qcow2"
    before = hashlib.sha256(target.read_bytes()).digest()
    original_check = backup.check_disk

    def reject(_directory, _size):
        raise RuntimeError("Injected verification failure")

    backup.check_disk = reject
    try:
        try:
            backup.backup(config, "daily", connect=lambda _: conn)
        except RuntimeError as error:
            assert str(error) == "Injected verification failure"
        else:
            raise AssertionError("Injected failure was not raised")
    finally:
        backup.check_disk = original_check
        conn = libvirt.open("qemu:///system")
        domain = conn.lookupByName(name)
        network = conn.networkLookupByName(name)
        policy = conn.nwfilterLookupByName(name)
    assert hashlib.sha256(target.read_bytes()).digest() == before
    assert not list(destination.glob(".replacement-*"))
    assert not domain.isActive()
    print("Real stopped-VM backups: all three periods replaced once, one copy each retained;")
    print("verification failure preserved the prior copy; VM/network stayed stopped.")
finally:
    if domain is not None:
        if domain.isActive():
            domain.destroy()
        domain.undefine()
    if network is not None:
        if network.isActive():
            network.destroy()
        network.undefine()
    if policy is not None:
        policy.undefine()
    conn.close()
