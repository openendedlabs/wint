"""Opt-in real definition/reprovision contract, with no guest ever started.

LIBVIRT_INTEGRATION=1 uv run pytest tests/test_libvirt_integration.py -q
Needs system libvirt access, python3-libvirt, and Ansible.
Only uniquely named disposable definitions are created, updated and removed.
No disk, network, USB device or inference service is started by this test.
"""

import json
import os
import shutil
import subprocess
import uuid
import xml.etree.ElementTree as ET

import pytest
import yaml

from conftest import ROOT

pytestmark = pytest.mark.skipif(
    os.environ.get("LIBVIRT_INTEGRATION") != "1", reason="opt-in real libvirt definitions"
)


@pytest.fixture
def disposable(settings, tmp_path):
    """Run the host role with only private files and inactive libvirt definitions."""
    name = "agent-vm-retry-test-" + uuid.uuid4().hex[:8]
    disk_dir = tmp_path / "vm"
    key = tmp_path / "key"
    record = tmp_path / "etc/ownership.json"
    settings["host"].update(vm_name=name, disk_dir=str(disk_dir), disk_gib=1, ssh_private_key=str(key))
    settings["network"].update(name=name, bridge="avt" + uuid.uuid4().hex[:6])
    role = tmp_path / "roles/trial_host"
    shutil.copytree(ROOT / "ansible/roles/host", role)
    tasks = role / "tasks"
    # No host services, devices or network activation. Keep real definition,
    # verification, media publication, confirmation checks and removal tasks.
    configure = tasks / "configure.yaml"
    config_tasks = yaml.safe_load(configure.read_text())
    definitions = [
        ["virsh", "-c", "qemu:///system", action, "/dev/stdin"]
        for action in ("nwfilter-define", "net-define", "define")
    ]
    selected = [
        task
        for task in config_tasks
        if isinstance(command := task.get("ansible.builtin.command"), dict)
        and command.get("argv") in definitions
    ]
    assert len(selected) == len(definitions)
    helper = next(
        t for t in config_tasks if t.get("ansible.builtin.copy", {}).get("dest") == "{{ item.dest }}"
    )
    helpers = {"backup.py": "backup-helper", "power.py": "power-helper"}
    helper["loop"] = [
        {"src": item["src"], "dest": str(tmp_path / helpers[item["src"]])}
        for item in helper["loop"]
        if item["src"] in helpers
    ]
    phone = next(
        task
        for task in config_tasks
        if task.get("ansible.builtin.copy", {}).get("dest") == "/etc/agent-vm/phone.json"
    )
    phone["ansible.builtin.copy"]["dest"] = str(tmp_path / "etc/phone.json")
    configure.write_text(yaml.safe_dump([*selected, helper, phone]))
    teardown = tasks / "teardown.yaml"
    reset = []
    for task in yaml.safe_load(teardown.read_text()):
        if "ansible.builtin.pause" in task:
            task = {"ansible.builtin.set_fact": {"confirmation": {"user_input": "{{ answer }}"}}}
        if (
            "ansible.builtin.systemd_service" in task
            or task.get("ansible.builtin.command") == "udevadm control --reload-rules"
        ):
            continue
        if task.get("ansible.builtin.file", {}).get("path", "").startswith("/etc/"):
            continue
        reset.append(task)
    teardown.write_text(yaml.safe_dump(reset))
    disk = tasks / "disk.yaml"
    build = yaml.safe_load(disk.read_text())
    for task in build:
        for field in ("owner", "group"):
            task.get("ansible.builtin.file", {}).pop(field, None)
    disk.write_text(yaml.safe_dump(build))
    (tasks / "media.yaml").write_text("""
- ansible.builtin.command:
    argv: [qemu-img, create, -f, qcow2, "{{ install_dir }}/disk.qcow2", 1G]
- ansible.builtin.copy:
    content: synthetic
    dest: "{{ install_dir }}/seed.iso"
""")
    play = tmp_path / "play.yaml"
    protected = ["10.0.0.0/8"]

    def apply(*steps, answer="DELETE", error=None):
        play.write_text(
            yaml.safe_dump(
                [
                    {
                        "hosts": "localhost",
                        "connection": "local",
                        "gather_facts": False,
                        "vars": {
                            "ansible_python_interpreter": "/usr/bin/python3",
                            "settings": settings,
                            "source_root": str(ROOT),
                            **yaml.safe_load((ROOT / "ansible/vars/ssh.yaml").read_text()),
                            "ownership_file": str(record),
                            "host_files": [str(disk_dir / path) for path in ("disk.qcow2", "seed.iso")]
                            + [str(tmp_path / path) for path in (*helpers.values(), "etc/phone.json")],
                            "protected_cidrs": protected,
                            "answer": answer,
                        },
                        "tasks": [
                            {"ansible.builtin.import_role": {"name": "trial_host", "tasks_from": step}}
                            for step in steps
                        ],
                    }
                ]
            )
        )
        result = subprocess.run(
            ["ansible-playbook", "-i", "localhost,", str(play)],
            env={
                **os.environ,
                "ANSIBLE_HOME": str(tmp_path / "ansible-home"),
                "ANSIBLE_CONFIG": str(ROOT / "ansible/ansible.cfg"),
            },
            capture_output=True,
            text=True,
            timeout=100,
        )
        output = result.stdout + result.stderr
        if error:
            assert result.returncode and error in output, output[-2600:]
        else:
            assert result.returncode == 0, output[-2600:]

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
        yield apply, inspect, protected, record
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


def test_actual_ansible_redefinition_preserves_all_uuids(settings, disposable, tmp_path):
    apply, inspect, protected, _ = disposable
    apply("ownership", "reserve", "disk", "configure")
    initial = inspect()
    known = tmp_path / "key.known_hosts"
    known.write_text(f"# agent-vm {initial[2][0]}\n192.168.127.2 ecdsa-sha2-nistp384 synthetic\n")
    protected.append("203.0.113.0/24")
    settings["host"]["vcpus"] = 2
    settings["network"]["guest_ip"] = "192.168.127.3"
    apply("ownership", "capacity", "configure", "ssh-client")
    assert known.read_text().endswith("192.168.127.3 ecdsa-sha2-nistp384 synthetic\n")
    assert "HostName 192.168.127.3" in (tmp_path / "key.config").read_text()
    updated = inspect()
    assert [row[0] for row in initial] == [row[0] for row in updated]
    assert "203.0.113.0" in updated[0][1]
    assert ET.fromstring(updated[1][1]).find("./ip/dhcp/host").get("ip") == "192.168.127.3"
    assert ET.fromstring(updated[2][1]).findtext("vcpu") == "2"
    apply("ownership", "configure")
    assert [row[0] for row in inspect()] == [row[0] for row in initial]


def test_reset_interrupted_then_completed_install(disposable, tmp_path):
    apply, inspect, _, record = disposable
    disk = tmp_path / "vm/disk.qcow2"
    seed = disk.with_name("seed.iso")
    preserved = [tmp_path / name for name in ("key", "key.pub", "previous.qcow2", "backup")]
    for path in preserved:
        path.write_text("keep")
    apply("ownership", "reserve", "disk")
    interrupted = json.loads(record.read_text())
    apply("teardown", answer="cancel", error="Reset cancelled")
    assert disk.exists() and seed.exists()
    apply("teardown")
    assert not any(path.exists() for path in (disk, seed, record))
    install = ("ownership", "reserve", "disk", "configure", "ssh-client", "installed")
    apply(*install)
    completed = json.loads(record.read_text())
    assert completed["installed"] and completed["ids"] != interrupted["ids"]
    assert inspect()[2][0] == completed["ids"]["domain"]
    apply("ownership", "reserve", error="Use host maintenance")
    config = tmp_path / "key.config"
    helper = tmp_path / "backup-helper"
    assert helper.read_text().splitlines()[2:] == (ROOT / "host/backup.py").read_text().splitlines()[1:]
    power = tmp_path / "power-helper"
    assert power.read_text().splitlines()[2:] == (ROOT / "host/power.py").read_text().splitlines()[1:]
    phone_config = record.with_name("phone.json")
    assert json.loads(phone_config.read_text()) == dict(
        vm_uuid=completed["ids"]["domain"], unix_user="river", usb_serial="SYNTHETIC123"
    )
    assert config.exists()
    seed.unlink()  # retry a partially completed reset
    apply("teardown")
    assert not any(path.exists() for path in (disk, config, helper, power, record, phone_config))
    apply("teardown")
    apply(*install)
    assert inspect()[2][0] != completed["ids"]["domain"]
    assert all(path.read_text() == "keep" for path in preserved)
