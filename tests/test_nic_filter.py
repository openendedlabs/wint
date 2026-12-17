"""Regression contracts for libvirt's two sequential filtering stages.

Schema validity alone cannot catch an Ethernet DROP hiding a later UDP/SSH
allow. Physical tests establish actual connectivity and host/LAN denial.
"""

import xml.etree.ElementTree as ET

from jinja2 import Environment, StrictUndefined
import pytest

from conftest import ROOT


@pytest.fixture
def rules(settings):
    xml = (
        Environment(undefined=StrictUndefined)
        .from_string((ROOT / "ansible/roles/host/templates/filter.xml.j2").read_text())
        .render(settings=settings, protected_cidrs=[settings["network"]["gateway"] + "/32", "10.0.0.0/8"])
    )
    return sorted(ET.fromstring(xml).findall("rule"), key=lambda rule: int(rule.get("priority", "500")))


@pytest.mark.parametrize("direction,source,destination", [("out", "68", "67"), ("in", "67", "68")])
def test_dhcp_has_matching_admission_at_both_stages(rules, direction, source, destination, settings):
    for tag in ["ip", "udp"]:
        admitted = [
            rule
            for rule in rules
            if rule.get("action") == "accept"
            and rule.get("direction") == direction
            and rule.find(tag) is not None
            and rule.find(tag).get("srcportstart") == source
            and rule.find(tag).get("dstportstart") == destination
        ]
        assert admitted, f"DHCP is blocked at the {tag} stage"
        packet = admitted[0].find(tag)
        if direction == "out":
            assert packet.get("srcipaddr") == "0.0.0.0"
            assert packet.get("dstipaddr") == "255.255.255.255"
        else:
            assert packet.get("srcipaddr") == settings["network"]["gateway"]
        if tag == "udp":
            # Offers need not be the reverse tuple of a broadcast discover.
            assert admitted[0].get("statematch") == "false"


def test_ipv4_boundary_runs_after_ethernet_admission(rules, settings):
    for direction, field in [("out", "srcipaddr"), ("in", "dstipaddr")]:
        assert any(
            rule.get("action") == "accept"
            and rule.get("direction") == direction
            and rule.find("ip") is not None
            and rule.find("ip").attrib == {field: "$IP"}
            for rule in rules
        )
    protected = next(rule for rule in rules if rule.find("all[@dstipaddr='10.0.0.0']") is not None)
    public = next(rule for rule in rules if rule.find("all[@srcipaddr='$IP']") is not None)
    ssh = next(rule for rule in rules if rule.find("tcp[@srcportstart='22']") is not None)
    # Gateway SSH replies must reach the IPv4 exception before protected drops.
    assert rules.index(ssh) < rules.index(protected) < rules.index(public)
    assert protected.get("action") == "drop" and protected.get("direction") == "out"
    assert public.find("all").get("state") == "NEW,ESTABLISHED,RELATED"
    assert any(rule.get("action") == "drop" and rule.find("all") is not None for rule in rules)
    assert rules[-1].get("action") == "drop" and len(rules[-1]) == 0  # Ethernet default.
    assert not any(rule.find("ipv6") is not None or rule.find("vlan") is not None for rule in rules)
