#!/usr/bin/env python3
"""Full disk copies only; never snapshots, backing chains, RAM or VM startup.

The QEMU-writable temporary image lives beside the VM disk. Completed copies
are imported into a root-private destination, verified, fsynced, then exchanged
atomically using Linux renameat2. Failure cannot remove the prior schedule.
Only our disk topology (one qcow2 disk, BIOS, one read-only NoCloud seed) is
accepted; silent omission of an added disk/NVRAM is unacceptable.
"""

import argparse
import ctypes
import fcntl
import hashlib
import json
import os
import pwd
import shutil
import signal
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path


SCHEDULES = ("daily", "weekly", "monthly")


def command(*args):
    return subprocess.check_output(args, text=True, timeout=3600)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(directory):
    info = json.loads(command("qemu-img", "info", "--output=json", str(directory / "disk.qcow2")))
    if info.get("backing-filename") or info["format"] != "qcow2":
        raise RuntimeError("Backup is not self-contained qcow2")
    command("qemu-img", "check", str(directory / "disk.qcow2"))
    manifest = json.loads((directory / "manifest.json").read_text())
    if info["virtual-size"] != manifest["virtual_size"]:
        raise RuntimeError("Backup disk size mismatch")
    for name, expected in manifest["sha256"].items():
        if digest(directory / name) != expected:
            raise RuntimeError("Backup checksum mismatch")


def publish(stage, target):
    """Both directories are on the backup filesystem; exchange is crash-atomic.

    After exchange, stage names the previous backup. A crash before cleanup can
    leave that hidden stage, which a later serialized run safely removes.
    """
    if target.exists():
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(target), 2) != 0:
            raise OSError(ctypes.get_errno(), "Atomic backup exchange failed")
        shutil.rmtree(stage)
    else:
        os.rename(stage, target)
    fd = os.open(target.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def copy_vm(conn, config, stage, clock=time.monotonic, sleep=time.sleep):
    import libvirt

    domain = conn.lookupByName(config["vm_name"])
    if "vm_uuid" in config and domain.UUIDString() != config["vm_uuid"]:
        raise RuntimeError("The VM identity differs from the backup configuration")
    xml = domain.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)
    root = ET.fromstring(xml)
    disks = root.findall("./devices/disk[@device='disk']")
    if len(disks) != 1 or root.find("./os/nvram") is not None:
        raise RuntimeError("Unsupported disk/NVRAM topology")
    disk = disks[0]
    source = Path(disk.find("source").attrib["file"])
    target = disk.find("target").attrib["dev"]
    size = json.loads(command("qemu-img", "info", "--force-share", "--output=json", str(source)))[
        "virtual-size"
    ]
    (stage / "domain.xml").write_text(xml)
    nic = root.find("./devices/interface/source").attrib["network"]
    (stage / "network.xml").write_text(conn.networkLookupByName(nic).XMLDesc(0))
    policy = root.find("./devices/interface/filterref").attrib["filter"]
    (stage / "filter.xml").write_text(conn.nwfilterLookupByName(policy).XMLDesc(0))
    for cd in root.findall("./devices/disk[@device='cdrom']"):
        seed = cd.find("source")
        if seed is not None:
            shutil.copyfile(seed.attrib["file"], stage / "seed.iso")
    if domain.isActive():
        # QEMU needs its own temporary directory. Never grant it traversal into
        # the retained backup tree, which contains all guest credentials.
        with tempfile.TemporaryDirectory(prefix=".backup-", dir=source.parent) as temp:
            qemu = pwd.getpwnam(config["qemu_user"])
            os.chown(temp, qemu.pw_uid, qemu.pw_gid)
            image = Path(temp) / "disk.qcow2"
            backup = ET.Element("domainbackup", mode="push")
            ds = ET.SubElement(backup, "disks")
            d = ET.SubElement(ds, "disk", name=target, type="file", backup="yes")
            ET.SubElement(d, "driver", type="qcow2")
            ET.SubElement(d, "target", file=str(image))
            begun = False
            try:
                # Thaw even when freeze partially fails. libvirt's synchronous
                # backupBegin establishes the point; copying continues after it.
                try:
                    if domain.fsFreeze([], 0) < 1:
                        raise RuntimeError("Guest agent did not freeze a filesystem")
                    domain.backupBegin(ET.tostring(backup, encoding="unicode"), None, 0)
                    begun = True
                finally:
                    domain.fsThaw([], 0)
                deadline = clock() + config.get("timeout_seconds", 7200)
                while domain.jobStats(0).get("type", 0) in (1, 2):
                    if clock() >= deadline:
                        raise TimeoutError("Live backup exceeded time limit")
                    sleep(1)
                stats = domain.jobStats(libvirt.VIR_DOMAIN_JOB_STATS_COMPLETED)
                if stats.get("type") != libvirt.VIR_DOMAIN_JOB_COMPLETED:
                    raise RuntimeError("Live backup did not complete successfully")
                command("qemu-img", "convert", "-O", "qcow2", str(image), str(stage / "disk.qcow2"))
            except BaseException:
                if begun:
                    try:
                        domain.abortJob()
                    except libvirt.libvirtError:
                        pass  # A finished/failed job no longer has an abort target.
                raise
    else:
        # Refuse paused/shutting-down guests; isActive covers them above.
        if domain.state()[0] != libvirt.VIR_DOMAIN_SHUTOFF:
            raise RuntimeError("VM is not safely stopped")
        command("qemu-img", "convert", "-O", "qcow2", str(source), str(stage / "disk.qcow2"))
        if domain.isActive():
            raise RuntimeError("VM started during stopped backup; discard copy")
    files = [p for p in stage.iterdir() if p.is_file()]
    manifest = {"virtual_size": size, "sha256": {p.name: digest(p) for p in files}}
    (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def backup(config, schedule, connect=None):
    os.umask(0o077)
    root = Path(config["destination"])
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise RuntimeError("Backup destination must be owner-only")
    if schedule not in SCHEDULES:
        raise ValueError("Unknown schedule")
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for old in root.glob(".replacement-*"):
            if old.is_dir() and not old.is_symlink():
                shutil.rmtree(old)
        stage = Path(tempfile.mkdtemp(prefix=".replacement-", dir=root))
        try:
            if connect is None:
                import libvirt

                connect = libvirt.open
            conn = connect("qemu:///system")
            try:
                copy_vm(conn, config, stage)
            finally:
                conn.close()
            verify(stage)
            for path in stage.iterdir():
                os.chmod(path, 0o600)
                with path.open("rb") as f:
                    os.fsync(f.fileno())
            fd = os.open(stage, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            publish(stage, root / schedule)
        finally:
            if stage.exists():
                shutil.rmtree(stage)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("schedule", choices=SCHEDULES)
    parser.add_argument("--config", default="/etc/agent-vm/backup.json")
    args = parser.parse_args()

    # Python finally blocks must run on systemd stop/timeout too.
    def interrupted(_signum, _frame):
        raise InterruptedError("Backup interrupted")

    signal.signal(signal.SIGTERM, interrupted)
    backup(json.loads(Path(args.config).read_text()), args.schedule)


if __name__ == "__main__":
    main()
