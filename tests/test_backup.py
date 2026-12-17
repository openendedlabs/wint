import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET
from types import SimpleNamespace
import sys
from unittest.mock import Mock
import pytest
import host.backup as module


def test_atomic_replacement_and_failed_verification_preserve_old(tmp_path, monkeypatch):
    root = tmp_path / "backups"
    root.mkdir(mode=0o700)
    old = root / "daily"
    old.mkdir()
    (old / "disk.qcow2").write_text("previous")

    def copy(conn, config, stage):
        (stage / "disk.qcow2").write_text("new")

    monkeypatch.setattr(module, "copy_vm", copy)
    monkeypatch.setattr(module, "verify", Mock(side_effect=RuntimeError("corrupt")))
    with pytest.raises(RuntimeError):
        module.backup({"destination": str(root)}, "daily", connect=Mock())
    assert (old / "disk.qcow2").read_text() == "previous"
    monkeypatch.setattr(module, "verify", lambda stage: None)
    for period in module.SCHEDULES:
        module.backup({"destination": str(root)}, period, connect=Mock())
    assert sorted(p.name for p in root.iterdir() if p.is_dir()) == ["daily", "monthly", "weekly"]
    assert (old / "disk.qcow2").read_text() == "new"


@pytest.mark.parametrize("failure", ["freeze", "begin", "copy"])
def test_live_failure_thaws_and_preserves_domain(tmp_path, monkeypatch, failure):
    libvirt = SimpleNamespace(
        VIR_DOMAIN_XML_INACTIVE=1,
        VIR_DOMAIN_JOB_STATS_COMPLETED=2,
        VIR_DOMAIN_JOB_COMPLETED=3,
        libvirtError=RuntimeError,
    )
    monkeypatch.setitem(sys.modules, "libvirt", libvirt)
    source = tmp_path / "live.qcow2"
    source.write_text("live")
    xml = f"<domain><os/><devices><disk device='disk'><source file='{source}'/><target dev='vda'/></disk><interface><source network='net'/><filterref filter='policy'/></interface></devices></domain>"
    domain = Mock()
    domain.XMLDesc.return_value = xml
    domain.isActive.return_value = True
    domain.fsFreeze.return_value = 1
    domain.jobStats.side_effect = [{"type": 0}, {"type": 3}]
    if failure == "freeze":
        domain.fsFreeze.side_effect = RuntimeError()
    if failure == "begin":
        domain.backupBegin.side_effect = RuntimeError()
    conn = Mock()
    conn.lookupByName.return_value = domain
    conn.networkLookupByName.return_value.XMLDesc.return_value = "<network/>"
    conn.nwfilterLookupByName.return_value.XMLDesc.return_value = "<filter/>"

    def command(*args):
        if failure == "copy" and "convert" in args:
            raise RuntimeError("Injected copy failure")
        return json.dumps({"virtual-size": 1024})

    monkeypatch.setattr(module, "command", command)
    monkeypatch.setattr(module.pwd, "getpwnam", lambda _: SimpleNamespace(pw_uid=0, pw_gid=0))
    monkeypatch.setattr(module.os, "chown", lambda *args: None)
    stage = tmp_path / "stage"
    stage.mkdir()
    with pytest.raises((RuntimeError, FileNotFoundError)):
        module.copy_vm(conn, {"vm_name": "test", "qemu_user": "qemu"}, stage)
    domain.fsThaw.assert_called_once()
    domain.destroy.assert_not_called()
    domain.create.assert_not_called()
    if failure == "copy":
        domain.abortJob.assert_called_once()


def test_stopped_backup_never_starts_guest(tmp_path, monkeypatch):
    libvirt = SimpleNamespace(VIR_DOMAIN_XML_INACTIVE=1, VIR_DOMAIN_SHUTOFF=5)
    monkeypatch.setitem(sys.modules, "libvirt", libvirt)
    source = tmp_path / "live.qcow2"
    source.write_text("disk")
    xml = f"<domain><devices><disk device='disk'><source file='{source}'/><target dev='vda'/></disk><interface><source network='net'/><filterref filter='policy'/></interface></devices></domain>"
    domain = Mock()
    domain.XMLDesc.return_value = xml
    domain.isActive.return_value = False
    domain.state.return_value = (5, 0)
    conn = Mock()
    conn.lookupByName.return_value = domain
    conn.networkLookupByName.return_value.XMLDesc.return_value = "<network/>"
    conn.nwfilterLookupByName.return_value.XMLDesc.return_value = "<filter/>"

    def command(*args):
        if "convert" in args:
            __import__("pathlib").Path(args[-1]).write_text("disk")
            return ""
        return json.dumps({"virtual-size": 1024})

    monkeypatch.setattr(module, "command", command)
    stage = tmp_path / "stage"
    stage.mkdir()
    module.copy_vm(conn, {"vm_name": "test"}, stage)
    assert (stage / "manifest.json").exists()
    domain.create.assert_not_called()
    domain.fsFreeze.assert_not_called()
    domain.backupBegin.assert_not_called()


def test_restore_candidate_removes_network_and_phone(tmp_path, monkeypatch):
    import host.restore as restore

    source = tmp_path / "saved"
    source.mkdir()
    (source / "domain.xml").write_text(
        "<domain><name>original</name><uuid>11111111-1111-1111-1111-111111111111</uuid><devices><disk device='disk'><source file='/original/disk.qcow2'/></disk><interface/><hostdev/><graphics socket='/old/spice.sock'><listen type='socket' socket='/old/spice.sock'/></graphics></devices></domain>"
    )
    monkeypatch.setattr(restore, "verify", lambda path: None)
    monkeypatch.setattr(
        restore.pwd, "getpwnam", lambda _: SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
    )
    monkeypatch.setattr(restore.os, "chown", lambda *args: None)
    monkeypatch.setattr(restore, "command", lambda *args: Path(args[-1]).write_text("restored"))
    destination = tmp_path / "restore"
    prior_umask = os.umask(0o077)  # Match the real CLI, independently of other tests.
    try:
        result = restore.prepare(source, destination, "test-restore")
    finally:
        os.umask(prior_umask)
    assert destination.stat().st_mode & 0o777 == 0o710
    root = ET.fromstring(result.read_text())
    assert root.findtext("name") == "test-restore"
    assert not root.findall("./devices/interface") and not root.findall("./devices/hostdev")
    assert root.find("./devices/disk/source").get("file") == str(destination / "disk.qcow2")
    assert "socket" not in root.find("./devices/graphics").attrib
    assert root.find("./devices/graphics/listen").attrib == {"type": "socket"}
    assert (source / "domain.xml").exists()


def test_inspection_only_opens_verified_disk_read_only(tmp_path, monkeypatch):
    from host import inspection

    saved = tmp_path / "daily"
    saved.mkdir()
    run = Mock()
    monkeypatch.setattr(inspection.subprocess, "run", run)
    monkeypatch.setattr(inspection, "verify", Mock(side_effect=RuntimeError("corrupt")))
    with pytest.raises(RuntimeError):
        inspection.inspect_backup(saved)
    run.assert_not_called()
    monkeypatch.setattr(inspection, "verify", Mock())
    inspection.inspect_backup(saved)
    run.assert_called_once_with(
        ["guestfish", "--ro", "--format=qcow2", "-a", str(saved / "disk.qcow2"), "-i"], check=True
    )
