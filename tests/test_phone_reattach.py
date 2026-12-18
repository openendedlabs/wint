"""Exercise the actual USB serial checks with synthetic sysfs and live-only libvirt."""

import importlib.util
import io
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock
import xml.etree.ElementTree as ET

import pytest
from jinja2 import Environment, StrictUndefined

from conftest import ROOT

directory = ROOT / "host"
spec = importlib.util.spec_from_file_location("discover", directory / "discover.py")
discovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(discovery)
previous = sys.modules.get("discover")
sys.modules["discover"] = discovery
try:
    spec = importlib.util.spec_from_file_location("phone_reattach", directory / "reattach-phone.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
finally:
    if previous is None:
        sys.modules.pop("discover")
    else:
        sys.modules["discover"] = previous

CONFIG = dict(vm_uuid="11111111-1111-1111-1111-111111111111", usb_serial="SYNTHETIC123")
NATIVE = SimpleNamespace(VIR_DOMAIN_AFFECT_LIVE=1, libvirtError=LookupError, VIR_ERR_NO_DOMAIN=42)


@pytest.fixture
def usb(tmp_path, monkeypatch):
    monkeypatch.setattr(discovery, "Path", lambda path: tmp_path)

    def connect(serial=CONFIG["usb_serial"], port="1-1", address=7):
        device = tmp_path / port
        device.mkdir(exist_ok=True)
        for key, value in dict(
            serial=serial, idVendor="18d1", idProduct="4ee7", busnum=3, devnum=address
        ).items():
            (device / key).write_text(str(value))
        return device

    return connect


class Domain:
    active = True
    saved = False

    def __init__(self):
        self.devices = ET.fromstring("<devices/>")
        self.calls = []

    def XMLDesc(self, flags):
        assert flags == 0
        return "<domain>" + ET.tostring(self.devices, encoding="unicode") + "</domain>"

    def isActive(self):
        return self.active

    def hasManagedSaveImage(self, flags):
        return self.saved

    def detachDeviceFlags(self, xml, flags):
        assert flags == NATIVE.VIR_DOMAIN_AFFECT_LIVE
        self.calls.append("detach")
        self.devices.remove(self.devices.find("hostdev"))

    def attachDeviceFlags(self, xml, flags):
        assert flags == NATIVE.VIR_DOMAIN_AFFECT_LIVE
        self.calls.append("attach")
        self.devices.append(ET.fromstring(xml))

    def run(self):
        conn = SimpleNamespace(lookupByUUIDString=Mock(return_value=self))
        changed = module.reconcile(conn, CONFIG, NATIVE)
        conn.lookupByUUIDString.assert_called_once_with(CONFIG["vm_uuid"])
        return changed


def test_start_reconnect_and_repeat(usb):
    vm = Domain()
    usb()
    assert vm.run()
    assert vm.devices.find("hostdev/alias").get("name") == module.ALIAS
    assert not vm.run()
    usb(address=10)
    assert vm.run()
    assert vm.devices.find("hostdev/source/address").attrib == {"bus": "3", "device": "10"}
    assert vm.calls == ["attach", "detach", "attach"]


def test_same_model_at_previous_address_gets_no_access(usb):
    vm = Domain()
    usb(serial="OTHER")
    assert not vm.run()
    usb()
    assert vm.run()
    usb(serial="OTHER")
    assert vm.run()
    assert vm.calls == ["attach", "detach"]
    assert vm.devices.find("hostdev") is None


def test_phone_missing_or_vm_stopped_or_saved(usb):
    vm = Domain()
    assert not vm.run()
    usb()
    vm.active = False
    assert not vm.run()
    vm.active = vm.saved = True
    assert not vm.run()
    assert not vm.calls


def test_missing_uuid_has_no_name_fallback():
    error = LookupError()
    error.get_error_code = lambda: NATIVE.VIR_ERR_NO_DOMAIN
    conn = SimpleNamespace(lookupByUUIDString=Mock(side_effect=error))
    assert not module.reconcile(conn, CONFIG, NATIVE)


@pytest.mark.parametrize("other", ["<hostdev type='usb'/>", "<hostdev type='pci'/>"])
def test_foreign_assignment_is_untouched(usb, other):
    vm = Domain()
    usb()
    vm.devices.append(ET.fromstring(other))
    with pytest.raises(RuntimeError, match="other assigned devices"):
        vm.run()
    assert not vm.calls


@pytest.mark.parametrize("duplicate", [True, False])
def test_duplicate_serial_or_tethering_revokes_assignment(usb, duplicate):
    vm = Domain()
    device = usb()
    vm.run()
    if duplicate:
        usb(port="1-2", address=9)
    else:
        interface = device.with_name("1-1:1.0")
        interface.mkdir()
        (interface / "bInterfaceClass").write_text("e0")
    with pytest.raises(RuntimeError, match="exactly one|tethering"):
        vm.run()
    assert vm.calls == ["attach", "detach"]


@pytest.mark.parametrize("stop", [False, True])
def test_stop_or_swap_during_detach_never_attaches_stale_address(usb, stop):
    vm = Domain()
    usb()
    vm.run()
    usb(address=10)
    detach = vm.detachDeviceFlags

    def interrupt(*args):
        detach(*args)
        if stop:
            vm.active = False
        else:
            usb(serial="OTHER", address=10)

    vm.detachDeviceFlags = interrupt
    assert vm.run()
    assert vm.calls == ["attach", "detach"]


def test_hook_queues_only_target_start(monkeypatch, capsys):
    template = ROOT / "ansible/roles/host/templates/phone-start.j2"
    source = (
        Environment(undefined=StrictUndefined)
        .from_string(template.read_text())
        .render(owned={"ids": {"domain": CONFIG["vm_uuid"]}})
    )
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)

    def hook(action, uuid):
        monkeypatch.setattr(sys, "argv", ["hook", "name", action, "begin", "-"])
        xml = f"<domain><uuid>{uuid}</uuid></domain>".encode()
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(xml)))
        exec(compile(source, str(template), "exec"), {})

    hook("start", CONFIG["vm_uuid"])
    hook("stopped", CONFIG["vm_uuid"])
    hook("started", "another-vm")
    run.assert_not_called()
    hook("started", CONFIG["vm_uuid"])
    run.assert_called_once_with(
        ["/usr/bin/systemctl", "--no-block", "start", "agent-vm-phone-reattach.service"]
    )
    assert not capsys.readouterr().out
