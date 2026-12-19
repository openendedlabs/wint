"""Bounded physical checks on the real deployment; never run on default pytest.

VM_ACCEPTANCE=1 uv run pytest tests/test_guest_acceptance.py -q
Needs provisioned VM, its verified SSH key, and local virsh authorization.
The host listener proves a denied connection would otherwise have a responder;
a failed curl to a random closed port proves nothing about isolation.
"""

import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import xml.etree.ElementTree as ET
import pytest
import yaml
from conftest import ROOT

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("VM_ACCEPTANCE") != "1", reason="requires a real provisioned guest"),
]


@pytest.fixture
def live_settings():
    return yaml.safe_load(Path(os.environ.get("DEPLOYMENT_FILE", ROOT / "deployment.local.yaml")).read_text())


def guest(config, *args, timeout=30, ssh_options=()):
    return subprocess.run(
        [
            "ssh",
            "-F",
            config["host"]["ssh_private_key"] + ".config",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            *ssh_options,
            "-i",
            config["host"]["ssh_private_key"],
            config["deployment"]["owner_user"] + "@" + config["network"]["guest_ip"],
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def test_negotiated_ssh_policy_and_downgrade_rejection(live_settings):
    policy = yaml.safe_load((ROOT / "ansible/vars/ssh.yaml").read_text())
    connected = guest(live_settings, "true", ssh_options=["-vvv"])
    assert connected.returncode == 0
    assert any(f"kex: algorithm: {k}\n" in connected.stderr for k in policy["ssh_hybrids"])
    assert f"kex: host key algorithm: {policy['ssh_auth_algorithm']}" in connected.stderr
    assert f"signing using {policy['ssh_auth_algorithm']}" in connected.stderr

    # A responder was just proven reachable. Failure must be algorithm refusal,
    # not a closed port, unknown host key, or a wrong login key.
    classical = guest(live_settings, "true", ssh_options=["-o", "KexAlgorithms=curve25519-sha256"])
    assert classical.returncode != 0 and "no matching key exchange method" in classical.stderr
    legacy_host = guest(live_settings, "true", ssh_options=["-o", "HostKeyAlgorithms=ssh-ed25519"])
    assert legacy_host.returncode != 0 and "no matching host key type" in legacy_host.stderr


def test_ssh_public_internet_and_host_denial(live_settings):
    config = live_settings
    assert guest(config, "true").returncode == 0
    assert guest(config, "curl -fI --max-time 10 https://example.com").returncode == 0
    with socket.socket() as listener:
        listener.bind(("0.0.0.0", 0))
        listener.listen()
        port = listener.getsockname()[1]
        # Gateway and every LAN host address are denied except gateway DNS/SSH.
        addresses = json.loads(subprocess.check_output(["ip", "-j", "address"], text=True))
        targets = {config["network"]["gateway"]}
        targets.update(
            a["local"]
            for iface in addresses
            for a in iface.get("addr_info", [])
            if a["family"] == "inet" and not a["local"].startswith("127.")
        )
        for address in targets:
            # Test the TCP handshake itself. A listener without an HTTP server
            # would make curl time out even if the boundary wrongly admitted it.
            with socket.create_connection((address, port), timeout=1):
                pass
            probe = f"import socket; socket.create_connection(({address!r}, {port}), timeout=3).close()"
            assert guest(config, "python3 -c " + shlex.quote(probe)).returncode != 0
    assert guest(config, "curl -6 -I --max-time 3 https://example.com").returncode != 0


def test_only_allowed_devices_and_filter_are_attached(live_settings):
    name = live_settings["host"]["vm_name"]
    root = ET.fromstring(
        subprocess.check_output(["virsh", "-c", "qemu:///system", "dumpxml", name], text=True)
    )
    assert len(root.findall("./devices/interface")) == 1
    assert root.find("./devices/interface/filterref").get("filter") == name + "-internet"
    assert not root.findall("./devices/filesystem") and not root.findall("./devices/redirdev")
    inactive = ET.fromstring(
        subprocess.check_output(["virsh", "-c", "qemu:///system", "dumpxml", name, "--inactive"], text=True)
    )
    assert not inactive.findall("./devices/hostdev")
    [phone_node] = root.findall("./devices/hostdev")
    assert phone_node.get("type") == "usb"
    assert phone_node.find("alias").get("name") == "ua-agent-vm-phone"
    address = phone_node.find("source/address")
    devices = json.loads(subprocess.check_output([sys.executable, str(ROOT / "host/discover.py")]))
    assert [
        d["serial"]
        for d in devices
        if (d["bus"], d["device"]) == (int(address.get("bus")), int(address.get("device")))
    ] == [live_settings["phone"]["usb_serial"]]
    manual_start = subprocess.check_output(
        ["virsh", "-c", "qemu:///system", "list", "--all", "--no-autostart", "--name"], text=True
    )
    assert name in manual_start.splitlines()
    # Kernel/ADB enumeration follows libvirt hotplug asynchronously.
    phone = guest(
        live_settings,
        f"sudo -Hu {live_settings['deployment']['unix_user']} timeout 15 adb wait-for-device get-state",
    )
    assert phone.returncode == 0 and phone.stdout.strip() == "device"


def test_credential_modes_and_loopback_listeners(live_settings):
    home = "/home/" + live_settings["deployment"]["unix_user"]
    private = home + "/.config/" + live_settings["deployment"]["session_name"]
    result = guest(
        live_settings,
        f"sudo stat -c '%a' {home}/.dsh/.credentials.yaml {private}/gmail-app-password {private}/dsh-machine-token {private}/bitwarden-master-password",
    )
    assert result.returncode == 0 and result.stdout.split() == ["600"] * 4
    result = guest(live_settings, "ss -lntH")
    assert result.returncode == 0
    found = set()
    for line in result.stdout.splitlines():
        for port in (3080, 9222):
            if f":{port} " in line:
                assert f"127.0.0.1:{port} " in line
                found.add(port)
    assert found == {3080, 9222}, "DSH and Brave CDP must both be listening"


def test_only_owner_has_ssh_and_both_have_sudo(live_settings):
    owner = live_settings["deployment"]["owner_user"]
    user = live_settings["deployment"]["unix_user"]
    assert owner != user
    assert guest(live_settings, "id -un").stdout.strip() == owner
    assert guest(live_settings, "sudo -n true").returncode == 0
    assert guest(live_settings, f"sudo -Hu {user} sudo -n true").returncode == 0
    denied = guest(live_settings, "true", ssh_options=["-l", user])
    assert denied.returncode != 0 and "Permission denied" in denied.stderr
    assert guest(live_settings, "test ! -e /var/run/reboot-required").returncode == 0
    assert guest(live_settings, "systemctl is-enabled apt-daily-upgrade.timer").returncode == 0
