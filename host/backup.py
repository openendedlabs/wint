#!/usr/bin/env python3
"""Full disk copies only; never snapshots, backing chains, RAM or VM startup.

The single live image stays outside private history until QEMU releases it.
On the same filesystem it is moved into staging, checked, fsynced, then exchanged
atomically using Linux renameat2. Failure cannot remove the prior schedule.
Only our disk topology (one qcow2 disk, BIOS, one read-only NoCloud seed) is
accepted; silent omission of an added disk/NVRAM is unacceptable.
"""

import argparse
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import pwd
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path


SCHEDULES = ("daily", "weekly", "monthly")
CONTENTS = {"domain.xml", "network.xml", "filter.xml", "disk.qcow2", "seed.iso"}


def command(*args):
    return subprocess.check_output(args, text=True, timeout=3600)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_disk(directory, expected_size):
    info = json.loads(command("qemu-img", "info", "--output=json", str(directory / "disk.qcow2")))
    external_data = info.get("format-specific", {}).get("data", {}).get("data-file")
    if info.get("backing-filename") or external_data or info["format"] != "qcow2":
        raise RuntimeError("Backup is not self-contained qcow2")
    command("qemu-img", "check", str(directory / "disk.qcow2"))
    if info["virtual-size"] != expected_size:
        raise RuntimeError("Backup disk size mismatch")


def seal(stage, size):
    check_disk(stage, size)
    checksums = {name: digest(stage / name) for name in sorted(CONTENTS)}
    manifest = {"virtual_size": size, "sha256": checksums}
    (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def verify(directory):
    """Re-read stored hashes only when opening a retained backup."""
    manifest = json.loads((directory / "manifest.json").read_text())
    checksums = manifest["sha256"]
    if checksums.keys() != CONTENTS:
        raise RuntimeError("Incomplete or unexpected backup manifest")
    for name, expected in checksums.items():
        if (directory / name).is_symlink() or digest(directory / name) != expected:
            raise RuntimeError("Backup checksum mismatch")
    check_disk(directory, manifest["virtual_size"])


def publish(stage, target):
    """Both directories are on the backup filesystem; exchange is crash-atomic.

    After exchange, stage names the previous backup. A crash before cleanup can
    leave that hidden stage, which a later serialized run safely removes.
    """
    if target.exists():
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(target), 2) != 0:
            raise OSError(ctypes.get_errno(), "Atomic backup exchange failed")
    else:
        os.rename(stage, target)
    fd = os.open(target.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def collect_live_image(image, stage):
    """Revoke write access before checking or moving anything from the temporary directory."""
    os.chown(image.parent, 0, 0)
    os.chmod(image.parent, 0o700)
    info = image.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise RuntimeError("Unexpected live backup file")
    os.chown(image, 0, 0)
    os.chmod(image, 0o600)
    destination = stage / "disk.qcow2"
    try:
        image.rename(destination)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        # A separate volume has no verified QEMU-writable staging area.
        command("qemu-img", "convert", "-O", "qcow2", str(image), str(destination))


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
    media = root.findall("./devices/disk[@device='cdrom']")
    if len(media) != 1 or media[0].find("readonly") is None or media[0].find("source") is None:
        raise RuntimeError("Expected one read-only NoCloud seed")
    shutil.copyfile(media[0].find("source").attrib["file"], stage / "seed.iso")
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
                begun = False
                collect_live_image(image, stage)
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
    return size


def backup(config, schedule, connect=None):
    os.umask(0o077)
    root = Path(config["destination"])
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink() or root.stat().st_uid != os.geteuid() or root.stat().st_mode & 0o077:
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
                size = copy_vm(conn, config, stage)
            finally:
                conn.close()
            seal(stage, size)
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
