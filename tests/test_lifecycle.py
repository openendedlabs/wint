from unittest.mock import Mock
import importlib.util
import json
import pytest
from conftest import ROOT

spec = importlib.util.spec_from_file_location("lifecycle", ROOT / "ansible/roles/host/files/lifecycle.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def test_hardware_changes_require_cold_guest():
    old = dict(vcpus=4, disk_gib=100)
    new = dict(vcpus=12, disk_gib=250)
    assert host.check_changes(old, old, True, False) == []
    assert host.check_changes(old, new, False, False) == ["vcpus", "disk_gib"]
    with pytest.raises(RuntimeError, match="Shut down"):
        host.check_changes(old, new, True, False)
    with pytest.raises(RuntimeError, match="Managed save"):
        host.check_changes(old, new, False, True)
    with pytest.raises(RuntimeError, match="shrink"):
        host.check_changes(new, old, False, False)


@pytest.fixture
def deployment(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(host, "STATE", tmp_path / "etc/ownership.json")
    monkeypatch.setattr(host, "SYSTEMD", tmp_path / "units")
    monkeypatch.setattr(host, "PROGRAMS", tmp_path / "programs")
    monkeypatch.setattr(host, "FILES", [tmp_path / "helper"])
    monkeypatch.setattr(host, "run", Mock())
    settings["host"].update(disk_dir=str(tmp_path), ssh_private_key=str(tmp_path / "key"))
    args = dict(host=settings["host"], network=settings["network"], templates="current", mode="provision")
    conn = Mock()
    conn.listAllDomains.return_value = []
    conn.listAllNetworks.return_value = []
    conn.listAllNWFilters.return_value = []
    plan = host.manage(conn, args)
    disk = tmp_path / "disk.qcow2"
    disk.write_text("original")
    domain = Mock()
    domain.name.return_value = args["host"]["vm_name"]
    domain.XMLDesc.return_value = (
        f"<domain><devices><disk device='disk'><source file='{disk}'/></disk></devices></domain>"
    )
    domain.UUIDString.return_value = plan["ids"]["domain"]
    domain.isActive.return_value = domain.hasManagedSaveImage.return_value = False
    conn.listAllDomains.return_value = [domain]
    host.manage(conn, dict(args, mode="record"))
    host.manage(conn, dict(args, mode="installed"))
    return conn, args, domain, disk


def test_reject_reprovision_and_unowned_objects(deployment):
    conn, args, domain, disk = deployment
    with pytest.raises(RuntimeError, match="Already installed"):
        host.manage(conn, args)
    domain.UUIDString.return_value = "other"
    for mode in ["teardown", "maintain"]:
        with pytest.raises(RuntimeError, match="Unowned"):
            host.manage(conn, dict(args, mode=mode, scope="all", choice="delete"))
    assert disk.read_text() == "original"
    domain.undefine.assert_not_called()


@pytest.mark.parametrize("scope, choice", [("vm", "retain"), ("all", "delete")])
def test_teardown_only_owned_resources(deployment, scope, choice):
    conn, args, domain, disk = deployment
    helper = host.FILES[0]
    helper.touch()
    unrelated = disk.with_name("historical-backup")
    unrelated.touch()
    options = dict(args, mode="teardown", scope=scope, choice=choice)
    with pytest.raises(ValueError):
        host.manage(conn, dict(options, choice=""))
    domain.isActive.return_value = True
    with pytest.raises(RuntimeError, match="Shut down"):
        host.manage(conn, options)
    assert disk.exists()
    domain.undefine.assert_not_called()
    domain.isActive.return_value = False
    host.manage(conn, options)
    domain.undefine.assert_called_once()
    domain.create.assert_not_called()
    assert unrelated.exists() and not disk.exists()
    assert host.STATE.exists() == helper.exists() == (scope == "vm")
    retained = disk.with_name(f"retained-{domain.UUIDString()}.qcow2")
    if choice == "retain":
        assert retained.read_text() == "original"
        assert not json.loads(host.STATE.read_text())["installed"]
    else:
        assert not retained.exists()


def test_replacement_does_not_claim_an_unrelated_disk(deployment):
    conn, args, domain, disk = deployment
    host.manage(conn, dict(args, mode="teardown", scope="vm", choice="retain"))
    conn.listAllDomains.return_value = []
    disk.write_text("foreign")
    with pytest.raises(RuntimeError, match="waiting for replacement"):
        host.manage(conn, dict(args, mode="teardown", scope="all", choice="delete"))
    assert disk.read_text() == "foreign"


def test_maintenance_leaves_live_domain_running(deployment):
    conn, args, domain, _ = deployment
    domain.isActive.return_value = True
    args["network"]["protected_cidrs"].append("198.51.100.1/32")
    plan = host.manage(conn, dict(args, mode="maintain"))
    assert plan["active"] and not plan["changes"]
    domain.create.assert_not_called()
    domain.destroy.assert_not_called()
    domain.shutdown.assert_not_called()


def test_backup_rejects_reused_domain_name(monkeypatch, tmp_path):
    import sys
    from host.backup import copy_vm

    monkeypatch.setitem(sys.modules, "libvirt", Mock())
    conn = Mock()
    domain = conn.lookupByName.return_value
    domain.UUIDString.return_value = "other"
    with pytest.raises(RuntimeError, match="identity"):
        copy_vm(conn, {"vm_name": "agent-vm", "vm_uuid": "reserved"}, tmp_path)
    domain.XMLDesc.assert_not_called()
