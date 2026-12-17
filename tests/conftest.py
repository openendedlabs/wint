import copy
import subprocess
from pathlib import Path
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings():
    value = yaml.safe_load((ROOT / "deployment.example.yaml").read_text())
    values = {
        "agent": dict(
            name="River Finch",
            nickname="Riv",
            email="riv@example.org",
            phone_number="+15555550123",
            signup_birthdate="Jan 2, 1990",
            signup_gender_preferences='"agender", then "non-binary"',
        ),
        "owner": dict(name="Sample Owner", email="owner@example.net", managed_domain="example.org"),
        "vault": dict(owner_managed_folder="owner-secrets", self_managed_folder="self-secrets"),
        "deployment": dict(unix_user="river", session_name="river", timezone="Europe/Berlin"),
    }
    value.update(values)
    value["host"].update(
        disk_dir="/var/lib/libvirt/images/agent-vm",
        cloud_image_url="https://cloud-images.ubuntu.com/releases/26.04/release/ubuntu-26.04-server-cloudimg-amd64.img",
        cloud_image_sha256="1" * 64,
        ssh_private_key="/tmp/key",
        ssh_public_key_file="/tmp/key.pub",
    )
    value["phone"]["usb_serial"] = "SYNTHETIC123"
    value["backup"]["destination"] = "/var/lib/agent-vm-backups"
    return copy.deepcopy(value)


@pytest.fixture
def ssh_policy():
    return yaml.safe_load((ROOT / "ansible/vars/ssh.yaml").read_text())


@pytest.fixture
def ssh_keys(tmp_path):
    result = {}
    for name, options in {
        "p384": ["-t", "ecdsa", "-b", "384"],
        "p256": ["-t", "ecdsa", "-b", "256"],
        "ed25519": ["-t", "ed25519"],
    }.items():
        path = tmp_path / name
        subprocess.run(["ssh-keygen", "-q", *options, "-N", "", "-f", str(path)], check=True)
        result[name] = path
    return result
