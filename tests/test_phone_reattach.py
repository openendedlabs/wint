"""Reconnect changes only the dedicated USB assignment, and never boots a VM."""

import importlib.util
import sys
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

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

NATIVE = SimpleNamespace(VIR_DOMAIN_XML_INACTIVE=2, VIR_DOMAIN_AFFECT_LIVE=1)
CONFIG = dict(vm_name="synthetic", usb_serial="SYNTHETIC123", vendor="18d1", product="4ee7")
PHONE = dict(serial="SYNTHETIC123", vendor="18d1", product="4ee7", bus=3, device=7)
XML = """<domain><name>synthetic</name><uuid>11111111-1111-1111-1111-111111111111</uuid>
<memory>4096</memory><devices>
<interface type='network'><source network='isolated'/><filterref filter='synthetic-internet'/></interface>
<hostdev mode='subsystem' type='usb' managed='yes'><source startupPolicy='optional'>
<vendor id='0x18d1'/><product id='0x4ee7'/><address bus='3' device='3'/></source>
<alias name='hostdev0'/><address type='usb' bus='0' port='1'/></hostdev>
</devices></domain>"""


class Domain:
    def __init__(self, active=True):
        self.active = active
        self.config = XML
        self.live = XML
        self.calls = []

    def XMLDesc(self, flags):
        return self.config if flags == NATIVE.VIR_DOMAIN_XML_INACTIVE else self.live

    def isActive(self):
        return self.active

    def detachDeviceFlags(self, xml, flags):
        assert flags == NATIVE.VIR_DOMAIN_AFFECT_LIVE
        self.calls.append("detach")
        root = ET.fromstring(self.live)
        root.find("devices").remove(root.find("./devices/hostdev"))
        self.live = ET.tostring(root, encoding="unicode")

    def attachDeviceFlags(self, xml, flags):
        assert flags == NATIVE.VIR_DOMAIN_AFFECT_LIVE
        self.calls.append("attach")
        root = ET.fromstring(self.live)
        root.find("devices").append(ET.fromstring(xml))
        self.live = ET.tostring(root, encoding="unicode")


class Connection:
    def __init__(self, domain):
        self.domain = domain
        self.definitions = []

    def lookupByName(self, name):
        assert name == CONFIG["vm_name"]
        return self.domain

    def defineXML(self, xml):
        self.definitions.append(xml)
        self.domain.config = xml


def test_stale_live_address_updates_only_phone_and_is_repeatable():
    domain = Domain()
    conn = Connection(domain)
    assert module.reconcile(conn, CONFIG, PHONE, NATIVE) == {"changed": True, "live": True}
    assert domain.calls == ["detach", "attach"]
    updated = ET.fromstring(domain.config)
    before = ET.fromstring(XML)
    for path in ["uuid", "memory", "./devices/interface"]:
        assert ET.tostring(updated.find(path)) == ET.tostring(before.find(path))
    assert module.signature(updated.find("./devices/hostdev")) == (0x18D1, 0x4EE7, 3, 7)
    assert updated.find("./devices/hostdev/alias").get("name") == module.ALIAS
    assert module.reconcile(conn, CONFIG, PHONE, NATIVE) == {"changed": False, "live": True}
    assert len(conn.definitions) == 1 and domain.calls == ["detach", "attach"]


def test_stopped_domain_updates_next_boot_without_starting_it():
    domain = Domain(active=False)
    conn = Connection(domain)
    assert module.reconcile(conn, CONFIG, PHONE, NATIVE) == {"changed": True, "live": False}
    assert not domain.active and not domain.calls
    assert len(conn.definitions) == 1


@pytest.mark.parametrize("other", ["<hostdev type='usb'/>", "<hostdev type='pci'/>"])
def test_other_assignments_are_refused_before_any_mutation(other):
    domain = Domain()
    domain.config = XML.replace("</devices>", other + "</devices>")
    conn = Connection(domain)
    with pytest.raises(RuntimeError, match="other assigned devices"):
        module.reconcile(conn, CONFIG, PHONE, NATIVE)
    assert not conn.definitions and not domain.calls


def test_wrong_serial_is_never_assigned():
    conn = Connection(Domain())
    with pytest.raises(RuntimeError, match="serial"):
        module.reconcile(conn, CONFIG, {**PHONE, "serial": "UNRELATED"}, NATIVE)
    assert not conn.definitions and not conn.domain.calls


def test_stop_during_detach_never_restarts_or_attaches():
    domain = Domain()
    detach = domain.detachDeviceFlags

    def stopping(xml, flags):
        detach(xml, flags)
        domain.active = False

    domain.detachDeviceFlags = stopping
    conn = Connection(domain)
    assert module.reconcile(conn, CONFIG, PHONE, NATIVE) == {"changed": True, "live": False}
    assert domain.calls == ["detach"]


def test_phone_rejects_reused_domain_name():
    from unittest.mock import Mock

    conn = Mock()
    domain = conn.lookupByName.return_value
    domain.UUIDString.return_value = "other"
    with pytest.raises(RuntimeError, match="identity"):
        module.reconcile(conn, dict(CONFIG, vm_uuid="reserved"), PHONE, NATIVE)
    domain.attachDeviceFlags.assert_not_called()
