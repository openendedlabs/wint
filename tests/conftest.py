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
            nickname="Brook",
            email="riv@example.org",
            phone_number="+15555550123",
            signup_birthdate="Jan 2, 1990",
            signup_gender_preferences='"agender", then "non-binary"',
        ),
        "owner": dict(name="Sample Owner", email="owner@example.net", managed_domain="managed.example"),
        "vault": dict(owner_managed_folder="owner-secrets", self_managed_folder="self-secrets"),
        "deployment": dict(
            owner_user="owner",
            repository_url="https://github.com/example/vm",
            unix_user="river",
            session_name="observatory",
            timezone="Europe/Berlin",
        ),
    }
    value.update(values)
    value["host"].update(
        disk_dir="/var/lib/libvirt/images/agent-vm",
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
