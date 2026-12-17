"""Opt-in real definition/reprovision contract, with no guest ever started.

LIBVIRT_INTEGRATION=1 uv run pytest tests/test_libvirt_integration.py -q
Needs system libvirt access, python3-libvirt, and the pinned Ansible collections.
Only uniquely named disposable definitions are created, updated and removed.
No disk, network, USB device or inference service is started by this test.
"""

import json
import os
import subprocess
import uuid
import xml.etree.ElementTree as ET

import pytest
import yaml

from conftest import ROOT

pytestmark = pytest.mark.skipif(
    os.environ.get("LIBVIRT_INTEGRATION") != "1", reason="opt-in real libvirt definitions"
)


def test_actual_ansible_redefinition_preserves_all_uuids(settings, tmp_path):
    name = "agent-vm-retry-test-" + uuid.uuid4().hex[:8]
    settings["host"].update(vm_name=name, disk_dir=str(tmp_path / "unused-disk"))
    settings["network"].update(name=name, bridge="avt" + uuid.uuid4().hex[:6])
    tasks = yaml.safe_load((ROOT / "ansible/roles/host/tasks/main.yaml").read_text())
    names = {
        "Read existing libvirt identities before redefining resources",
        "Preserve the assigned filter, network and VM UUIDs",
        "Apply authoritative filter through libvirt lifecycle",
        "Define isolated NAT network",
        "Define VM with its filter and dedicated USB identity",
    }
    tasks = [task for task in tasks if task["name"] in names]
    assert len(tasks) == len(names)
    # Execute the real tasks outside the role without changing their behavior;
    # only resolve the role-relative template lookups for the temporary play.
    for task in tasks:
        for module in ["ansible.builtin.command", "community.libvirt.virt_net", "community.libvirt.virt"]:
            for key, value in task.get(module, {}).items():
                if isinstance(value, str):
                    for template in ["filter.xml.j2", "network.xml.j2", "domain.xml.j2"]:
                        value = value.replace(
                            f"'{template}'", repr(str(ROOT / "ansible/roles/host/templates" / template))
                        )
                    task[module][key] = value
    play = tmp_path / "play.yaml"
    env = {
        **os.environ,
        "ANSIBLE_HOME": os.environ.get("ANSIBLE_HOME", str(tmp_path / "ansible-home")),
        "ANSIBLE_CONFIG": str(ROOT / "ansible/ansible.cfg"),
    }
    protected = ["10.0.0.0/8"]

    def apply():
        play.write_text(
            yaml.safe_dump(
                [
                    {
                        "name": "Disposable libvirt reprovision test",
                        "hosts": "localhost",
                        "connection": "local",
                        "gather_facts": False,
                        "vars": {
                            "ansible_python_interpreter": "/usr/bin/python3",
                            "settings": settings,
                            "phone_device": dict(vendor="18d1", product="4ee7", bus=3, device=3),
                            "protected_cidrs": protected,
                        },
                        "tasks": tasks,
                    }
                ]
            )
        )
        result = subprocess.run(
            [str(ROOT / ".venv/bin/ansible-playbook"), "-i", "localhost,", str(play)],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    def inspect():
        return json.loads(
            subprocess.check_output(
                [
                    "/usr/bin/python3",
                    "-c",
                    "import json,libvirt,sys; c=libvirt.open('qemu:///system'); n=sys.argv[1]; "
                    "objects=[c.nwfilterLookupByName(n+'-internet'),c.networkLookupByName(n),c.lookupByName(n)]; "
                    "assert not objects[1].isActive() and not objects[2].isActive(); "
                    "print(json.dumps([(o.UUIDString(),o.XMLDesc(0)) for o in objects])); c.close()",
                    name,
                ],
                text=True,
            )
        )

    try:
        apply()
        initial = inspect()
        # A retry must apply actual configuration changes to the same objects.
        protected.append("203.0.113.0/24")
        settings["host"]["vcpus"] = 2
        settings["network"]["guest_ip"] = "192.168.127.3"
        apply()
        updated = inspect()
        assert [row[0] for row in initial] == [row[0] for row in updated]
        assert "203.0.113.0" in updated[0][1]
        assert ET.fromstring(updated[1][1]).find("./ip/dhcp/host").get("ip") == "192.168.127.3"
        assert ET.fromstring(updated[2][1]).findtext("vcpu") == "2"
        apply()
        assert [row[0] for row in inspect()] == [row[0] for row in initial]
    finally:
        subprocess.run(
            [
                "/usr/bin/python3",
                "-c",
                """
import libvirt, sys
c = libvirt.open('qemu:///system')
n = sys.argv[1]
try:
    for lookup, name, missing in [
        (c.lookupByName, n, libvirt.VIR_ERR_NO_DOMAIN),
        (c.networkLookupByName, n, libvirt.VIR_ERR_NO_NETWORK),
        (c.nwfilterLookupByName, n+'-internet', libvirt.VIR_ERR_NO_NWFILTER),
    ]:
        try:
            obj = lookup(name)
        except libvirt.libvirtError as e:
            if e.get_error_code() != missing:
                raise
        else:
            obj.undefine()
finally:
    c.close()
""",
                name,
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
