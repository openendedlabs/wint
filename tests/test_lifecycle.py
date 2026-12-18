"""Ownership guards inspect real files and synthetic libvirt XML without mutations."""

import importlib.util
import json
import os
import sys
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from jinja2 import Environment, StrictUndefined
from conftest import ROOT

ROLE = ROOT / "ansible/roles/host"
spec = importlib.util.spec_from_file_location("inspect_host", ROLE / "files/inspect_host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def test_reserved_path_cannot_authorize_deletion(tmp_path):
    disk = tmp_path / "disk.qcow2"
    assert host.owned_files([disk], tmp_path, "id") == []
    disk.write_bytes(b"foreign")
    with pytest.raises(RuntimeError, match="identity"):
        host.owned_files([disk], tmp_path, "id")
    os.setxattr(disk, "user.agent-vm", b"id:disk.qcow2")
    assert host.owned_files([disk], tmp_path, "id") == [str(disk)]
    disk.rename(tmp_path / "retained.qcow2")
    disk.write_bytes(b"replacement")
    with pytest.raises(RuntimeError, match="identity"):
        host.owned_files([disk], tmp_path, "id")
    assert disk.read_bytes() == b"replacement"


def test_interrupted_workspace_requires_marker_and_known_files(tmp_path):
    staging = tmp_path / ".install-id"
    staging.mkdir()
    (staging / "disk.qcow2").touch()
    with pytest.raises(RuntimeError, match="workspace"):
        host.installation_workspace(tmp_path, "id")
    (staging / ".owner").write_text("id\n")
    assert host.installation_workspace(tmp_path, "id") == str(staging)
    (staging / "unrelated").touch()
    with pytest.raises(RuntimeError, match="workspace"):
        host.installation_workspace(tmp_path, "id")


def test_reject_foreign_files_and_symlinks(tmp_path):
    config = tmp_path / "ssh.config"
    config.write_text("# agent-vm id\n")
    assert host.owned_files([config], tmp_path / "vm", "id") == [str(config)]
    with pytest.raises(RuntimeError):
        host.owned_files([config], tmp_path / "vm", "other")
    link = tmp_path / "link"
    link.symlink_to(config)
    with pytest.raises(RuntimeError):
        host.owned_files([link], tmp_path / "vm", "id")


@pytest.mark.parametrize(
    "device",
    [
        "<interface><source network='net'/></interface>",
        "<interface><source bridge='br1'/></interface>",
        "<interface><filterref filter='vm-internet'/></interface>",
        "<disk><source file='/vm/disk.qcow2'/></disk>",
        "<disk><backingStore><source file='/vm/disk.qcow2'/></backingStore></disk>",
    ],
)
def test_shared_resources_are_refused(device):
    from pathlib import Path

    root = ET.fromstring(f"<domain><devices>{device}</devices></domain>")
    with pytest.raises(RuntimeError, match="Another VM"):
        host.check_other_domain(root, "net", "br1", "vm-internet", {Path("/vm/disk.qcow2")})


@pytest.fixture
def inventory(settings, monkeypatch, tmp_path):
    settings["host"]["disk_dir"] = str(tmp_path / "vm")
    monkeypatch.setitem(
        sys.modules,
        "libvirt",
        SimpleNamespace(
            VIR_DOMAIN_XML_INACTIVE=2,
            VIR_NETWORK_XML_INACTIVE=1,
            VIR_DOMAIN_SHUTOFF=5,
            VIR_DOMAIN_SHUTOFF_UNKNOWN=0,
            VIR_DOMAIN_SHUTOFF_SHUTDOWN=1,
            VIR_DOMAIN_SHUTOFF_FAILED=6,
        ),
    )

    def definition(name):
        return (
            Environment(undefined=StrictUndefined)
            .from_string((ROLE / "templates" / f"{name}.xml.j2").read_text())
            .render(settings=settings)
        )

    vm, net = Mock(), Mock()
    vm.name.return_value = settings["host"]["vm_name"]
    vm.UUIDString.return_value = "vm"
    vm.isActive.return_value = False
    vm.state.return_value = (5, 1)
    vm.hasManagedSaveImage.return_value = False
    vm.XMLDesc.return_value = definition("domain")
    net.isActive.return_value = True
    net.name.return_value = settings["network"]["name"]
    net.UUIDString.return_value = "net"
    net.XMLDesc.return_value = definition("network")
    conn = Mock()
    conn.listAllDomains.return_value = [vm]
    conn.listAllNetworks.return_value = [net]
    conn.listAllNWFilters.return_value = []

    record = tmp_path / "ownership.json"
    h = settings["host"]
    record.write_text(
        json.dumps(
            {
                "identity": [h["vm_name"], net.name(), h["disk_dir"], h["ssh_private_key"]],
                "ids": {"domain": "vm", "network": "net", "filter": "filter"},
                "installed": False,
            }
        )
    )
    record.chmod(0o600)

    def inspect():
        return host.inspect(conn, h, settings["network"], record, [])

    return vm, inspect


def test_record_must_be_private_and_match_deployment(inventory, settings, tmp_path):
    _, inspect = inventory
    record = tmp_path / "ownership.json"
    record.chmod(0o644)
    with pytest.raises(RuntimeError, match="private"):
        inspect()
    record.chmod(0o600)
    settings["host"]["ssh_private_key"] += ".other"
    with pytest.raises(RuntimeError, match="identities"):
        inspect()


def test_failed_launch_allows_retry_or_reset(inventory):
    domain, inspect = inventory
    domain.state.return_value = (5, 6)
    assert not inspect()["active"]
    domain.hasManagedSaveImage.return_value = True
    with pytest.raises(RuntimeError, match="saved"):
        inspect()


@pytest.mark.parametrize("changed", [0, 2])
def test_live_and_next_boot_nic_must_match(inventory, changed):
    domain, inspect = inventory
    domain.isActive.return_value = True
    xml = domain.XMLDesc.return_value
    domain.XMLDesc.side_effect = lambda flag: xml.replace("-internet", "-other") if flag == changed else xml
    with pytest.raises(RuntimeError, match="dedicated NIC"):
        inspect()


def test_only_live_phone_assignments_are_allowed(inventory):
    domain, inspect = inventory
    domain.isActive.return_value = True
    clean = domain.XMLDesc.return_value
    phone = "<hostdev type='usb'><alias name='ua-agent-vm-phone'/></hostdev>"
    connected = clean.replace("</devices>", phone + "</devices>")
    domain.XMLDesc.side_effect = lambda flag: clean if flag else connected
    assert inspect()["active"]
    domain.XMLDesc.side_effect = lambda flag: connected
    with pytest.raises(RuntimeError, match="maintain-host"):
        inspect()
    domain.isActive.return_value = False
    assert not inspect()["active"]


def test_enrollment_rejects_live_host_sharing(inventory):
    domain, inspect = inventory
    domain.isActive.return_value = True
    domain.XMLDesc.return_value = domain.XMLDesc.return_value.replace("<devices>", "<devices><filesystem/>")
    with pytest.raises(RuntimeError, match="sharing"):
        inspect()


def test_libvirt_is_the_current_hardware_inventory(settings, inventory):
    domain, inspect = inventory
    domain.isActive.return_value = True
    settings["network"]["protected_cidrs"].append("198.51.100.1/32")
    state = inspect()
    assert state["active"] and not state["network_changed"]
    settings["host"]["vcpus"] += 1
    with pytest.raises(RuntimeError, match="hardware"):
        inspect()
    settings["host"]["vcpus"] -= 1
    settings["network"]["gateway"] = "192.168.127.10"
    with pytest.raises(RuntimeError, match="topology"):
        inspect()
    domain.isActive.return_value = False
    assert inspect()["network_changed"]
    domain.create.assert_not_called()
    domain.destroy.assert_not_called()


def test_refuse_saved_ram_unclean_shutdown_and_foreign_domain(inventory):
    domain, inspect = inventory
    domain.hasManagedSaveImage.return_value = True
    with pytest.raises(RuntimeError, match="saved"):
        inspect()
    domain.hasManagedSaveImage.return_value = False
    for reason in (2, 3):
        domain.state.return_value = (5, reason)
        with pytest.raises(RuntimeError, match="shutdown"):
            inspect()
    domain.UUIDString.return_value = "other"
    with pytest.raises(RuntimeError, match="Unowned"):
        inspect()


def test_backup_rejects_reused_domain_name(monkeypatch, tmp_path):
    from host.backup import copy_vm

    monkeypatch.setitem(sys.modules, "libvirt", Mock())
    conn = Mock()
    domain = conn.lookupByName.return_value
    domain.UUIDString.return_value = "other"
    with pytest.raises(RuntimeError, match="identity"):
        copy_vm(conn, {"vm_name": "agent-vm", "vm_uuid": "reserved"}, tmp_path)
    domain.XMLDesc.assert_not_called()
