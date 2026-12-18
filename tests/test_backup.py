import json
import errno
from pathlib import Path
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
        for name in module.CONTENTS:
            (stage / name).write_text("new")

    monkeypatch.setattr(module, "copy_vm", copy)
    monkeypatch.setattr(module, "check_disk", Mock(side_effect=RuntimeError("corrupt")))
    with pytest.raises(RuntimeError):
        module.backup({"destination": str(root)}, "daily", connect=Mock())
    assert (old / "disk.qcow2").read_text() == "previous"
    monkeypatch.setattr(module, "check_disk", lambda stage, size: None)
    for period in module.SCHEDULES:
        module.backup({"destination": str(root)}, period, connect=Mock())
    assert sorted(p.name for p in root.iterdir() if p.is_dir()) == ["daily", "monthly", "weekly"]
    assert (old / "disk.qcow2").read_text() == "new"


@pytest.mark.parametrize("failure", ["freeze", "begin", "job", None])
def test_live_backup_thaws_and_preserves_domain(tmp_path, monkeypatch, failure):
    libvirt = SimpleNamespace(
        VIR_DOMAIN_XML_INACTIVE=1,
        VIR_DOMAIN_JOB_STATS_COMPLETED=2,
        VIR_DOMAIN_JOB_COMPLETED=3,
        libvirtError=RuntimeError,
    )
    monkeypatch.setitem(sys.modules, "libvirt", libvirt)
    source = tmp_path / "live.qcow2"
    source.write_text("live")
    seed = tmp_path / "seed.iso"
    seed.write_bytes(b"seed")
    xml = f"<domain><os/><devices><disk device='disk'><source file='{source}'/><target dev='vda'/></disk><disk device='cdrom'><source file='{seed}'/><readonly/></disk><interface><source network='net'/><filterref filter='policy'/></interface></devices></domain>"
    domain = Mock()
    domain.XMLDesc.return_value = xml
    domain.isActive.return_value = True
    domain.fsFreeze.return_value = 1
    domain.jobStats.side_effect = [{"type": 0}, {"type": 3}]
    if failure == "job":
        domain.jobStats.side_effect = RuntimeError("job interrupted")
    if failure == "freeze":
        domain.fsFreeze.side_effect = RuntimeError()
    if failure == "begin":
        domain.backupBegin.side_effect = RuntimeError()
    conn = Mock()
    conn.lookupByName.return_value = domain
    conn.networkLookupByName.return_value.XMLDesc.return_value = "<network/>"
    conn.nwfilterLookupByName.return_value.XMLDesc.return_value = "<filter/>"

    def command(*args):
        return json.dumps({"virtual-size": 1024, "format": "qcow2"})

    monkeypatch.setattr(module, "command", command)
    monkeypatch.setattr(module.pwd, "getpwnam", lambda _: SimpleNamespace(pw_uid=0, pw_gid=0))
    monkeypatch.setattr(module.os, "chown", lambda *args: None)
    stage = tmp_path / "stage"
    stage.mkdir()
    config = {"vm_name": "test", "qemu_user": "qemu"}
    if failure:
        with pytest.raises(RuntimeError):
            module.copy_vm(conn, config, stage)
    else:

        def begin(xml, *args):
            domain.fsThaw.assert_not_called()
            target = module.ET.fromstring(xml).find("./disks/disk/target")
            Path(target.get("file")).write_bytes(b"point-in-time")

        domain.backupBegin.side_effect = begin
        assert module.copy_vm(conn, config, stage) == 1024
        calls = [call[0] for call in domain.method_calls]
        assert calls.index("backupBegin") < calls.index("fsThaw") < calls.index("jobStats")
        assert (stage / "disk.qcow2").read_bytes() == b"point-in-time"
        assert not list(tmp_path.glob(".backup-*"))
    domain.fsThaw.assert_called_once()
    domain.destroy.assert_not_called()
    domain.create.assert_not_called()
    if failure == "job":
        domain.abortJob.assert_called_once()


def test_stopped_backup_never_starts_guest(tmp_path, monkeypatch):
    libvirt = SimpleNamespace(VIR_DOMAIN_XML_INACTIVE=1, VIR_DOMAIN_SHUTOFF=5)
    monkeypatch.setitem(sys.modules, "libvirt", libvirt)
    source = tmp_path / "live.qcow2"
    source.write_text("disk")
    seed = tmp_path / "seed.iso"
    seed.write_bytes(b"seed")
    xml = f"<domain><devices><disk device='disk'><source file='{source}'/><target dev='vda'/></disk><disk device='cdrom'><source file='{seed}'/><readonly/></disk><interface><source network='net'/><filterref filter='policy'/></interface></devices></domain>"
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
        return json.dumps({"virtual-size": 1024, "format": "qcow2"})

    monkeypatch.setattr(module, "command", command)
    stage = tmp_path / "stage"
    stage.mkdir()
    size = module.copy_vm(conn, {"vm_name": "test"}, stage)
    module.seal(stage, size)
    assert (stage / "manifest.json").exists()
    domain.create.assert_not_called()
    domain.fsFreeze.assert_not_called()
    domain.backupBegin.assert_not_called()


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


def test_hash_once_on_creation_and_verify_before_use(tmp_path, monkeypatch):
    for name in ("disk.qcow2", "domain.xml", "network.xml", "filter.xml", "seed.iso"):
        (tmp_path / name).write_bytes(b"synthetic")
    digest = Mock(wraps=module.digest)
    monkeypatch.setattr(module, "digest", digest)
    monkeypatch.setattr(module, "command", lambda *args: json.dumps({"format": "qcow2", "virtual-size": 512}))
    module.seal(tmp_path, 512)
    assert digest.call_count == 5
    module.verify(tmp_path)
    assert digest.call_count == 10
    (tmp_path / "disk.qcow2").write_bytes(b"corrupted")
    with pytest.raises(RuntimeError, match="checksum"):
        module.verify(tmp_path)


def test_same_filesystem_moves_single_image_privately(tmp_path, monkeypatch):
    image = tmp_path / "transient/disk.qcow2"
    image.parent.mkdir()
    image.write_bytes(b"synthetic")
    inode = image.stat().st_ino
    stage = tmp_path / "private"
    stage.mkdir(mode=0o700)
    chown = Mock()
    monkeypatch.setattr(module.os, "chown", chown)
    module.collect_live_image(image, stage)
    final = stage / "disk.qcow2"
    assert final.stat().st_ino == inode and not image.exists()
    assert final.stat().st_mode & 0o777 == 0o600
    chown.assert_any_call(image, 0, 0)


@pytest.mark.parametrize("error", [InterruptedError(), OSError(errno.ENOSPC, "disk full")])
def test_failed_staging_keeps_previous_copy(tmp_path, monkeypatch, error):
    root = tmp_path / "backup"
    root.mkdir(mode=0o700)
    slot = root / "daily"
    slot.mkdir()
    old = slot / "disk.qcow2"
    for name in module.CONTENTS:
        (slot / name).write_bytes(b"retained")
    monkeypatch.setattr(module, "check_disk", Mock())
    module.seal(slot, 512)

    def partial(conn, config, stage):
        (stage / "disk.qcow2").write_bytes(b"partial")
        raise error

    monkeypatch.setattr(module, "copy_vm", partial)
    with pytest.raises(type(error)):
        module.backup({"destination": str(root)}, "daily", connect=Mock())
    module.verify(slot)
    assert old.read_bytes() == b"retained"
    assert not list(root.glob(".replacement-*"))


def test_live_copy_falls_back_only_across_volumes(tmp_path, monkeypatch):
    image = tmp_path / "transient/disk.qcow2"
    image.parent.mkdir()
    image.touch()
    stage = tmp_path / "private"
    stage.mkdir(mode=0o700)
    monkeypatch.setattr(module.os, "chown", Mock())
    command = Mock()
    monkeypatch.setattr(module, "command", command)
    rename = Mock(side_effect=OSError(errno.ENOSPC, "full"))
    monkeypatch.setattr(Path, "rename", rename)
    with pytest.raises(OSError):
        module.collect_live_image(image, stage)
    command.assert_not_called()
    rename.side_effect = OSError(errno.EXDEV, "separate mounts")
    module.collect_live_image(image, stage)
    command.assert_called_once_with(
        "qemu-img", "convert", "-O", "qcow2", str(image), str(stage / "disk.qcow2")
    )


@pytest.mark.parametrize(
    "extra",
    [
        {"backing-filename": "base.qcow2"},
        {"format-specific": {"data": {"data-file": "external.raw"}}},
        {"virtual-size": 513},
        {"format": "raw"},
    ],
)
def test_disk_must_be_independent_and_expected_size(tmp_path, monkeypatch, extra):
    info = {"format": "qcow2", "virtual-size": 512, **extra}
    monkeypatch.setattr(module, "command", Mock(return_value=json.dumps(info)))
    with pytest.raises(RuntimeError):
        module.check_disk(tmp_path, 512)
