"""Security contracts for first boot and host-key enrollment, with real OpenSSH keys."""

import base64
import importlib.util
import json
from pathlib import Path
import subprocess

from jinja2 import Environment, StrictUndefined
import pytest
import yaml

from deployment import validate
from conftest import ROOT

spec = importlib.util.spec_from_file_location(
    "host_key_reader", ROOT / "ansible/roles/host/files/read-host-key.py"
)
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


def render(path, settings, policy):
    env = Environment(undefined=StrictUndefined, keep_trailing_newline=True)
    env.filters["to_json"] = json.dumps
    owner_kex = {"stdout_lines": subprocess.check_output(["ssh", "-Q", "kex"], text=True).splitlines()}
    context = {
        "owned": {"ids": {"domain": "synthetic"}},
        "owner_kex": owner_kex,
        "settings": settings,
        "playbook_dir": str(ROOT / "ansible"),
        **policy,
    }

    def lookup(kind, path):
        if kind == "ansible.builtin.file":
            return Path(path).read_text().strip()
        assert kind == "ansible.builtin.template"
        return env.from_string(Path(path).read_text()).render(**context)

    context["lookup"] = lookup
    return env.from_string((ROOT / path).read_text()).render(**context)


def test_first_boot_uses_owner_only_policy(settings, ssh_policy, ssh_keys):
    settings["host"]["ssh_public_key_file"] = str(ssh_keys["p384"]) + ".pub"
    boot = yaml.safe_load(render("ansible/roles/host/templates/user-data.j2", settings, ssh_policy))
    server = render("ansible/roles/host/templates/sshd.conf.j2", settings, ssh_policy)
    assert boot["ssh_keys"] == {}  # No cloud-init default P-256 host key.
    assert "ssh_genkeytypes" not in boot
    assert boot["ssh_deletekeys"] is True
    assert boot["write_files"][0]["path"] == "/etc/ssh/sshd_config.d/00-agent-vm.conf"
    assert boot["write_files"][0]["content"] == server
    assert boot["users"][0]["ssh_authorized_keys"] == [
        Path(settings["host"]["ssh_public_key_file"]).read_text().strip()
    ]
    script = boot["runcmd"][0][2]
    assert "-t ecdsa -b 384" in script
    assert script.index("install -d -m 0755 /run/sshd") < script.index("sshd -t")
    assert script.index("sshd -t") < script.index("restart ssh.service")
    assert script.index("restart ssh.service") < script.index("qemu-guest-agent.service")
    server_values = dict(line.split(None, 1) for line in server.splitlines() if not line.startswith("#"))
    assert server_values["KexAlgorithms"].split(",") == ssh_policy["ssh_hybrids"]
    assert server_values["AllowUsers"] == boot["users"][0]["name"] == "owner"
    assert server_values["PermitRootLogin"] == server_values["PasswordAuthentication"] == "no"


def test_real_client_config_has_no_algorithm_fallback(settings, ssh_policy, ssh_keys, tmp_path):
    settings["host"]["ssh_private_key"] = str(ssh_keys["p384"])
    config = tmp_path / "ssh.config"
    config.write_text(render("ansible/roles/host/templates/ssh-client.conf.j2", settings, ssh_policy))
    result = subprocess.run(
        ["ssh", "-G", "-F", str(config), settings["network"]["guest_ip"]],
        capture_output=True,
        text=True,
        check=True,
    )
    effective = dict(line.split(None, 1) for line in result.stdout.splitlines())
    assert effective["user"] == "owner"
    assert effective["identityfile"] == str(ssh_keys["p384"])
    assert effective["identitiesonly"] == "yes"
    assert effective["stricthostkeychecking"] == "true"
    assert effective["passwordauthentication"] == "no"
    assert effective["controlmaster"] == "false"
    supported = subprocess.check_output(["ssh", "-Q", "kex"], text=True).splitlines()
    assert effective["kexalgorithms"].split(",") == [k for k in ssh_policy["ssh_hybrids"] if k in supported]


def test_host_key_reader_checks_blob_as_well_as_label(ssh_keys):
    good = Path(str(ssh_keys["p384"]) + ".pub").read_text()
    assert reader.known_host("192.0.2.2", good) == "192.0.2.2 " + " ".join(good.split()[:2])
    for name in ["p256", "ed25519"]:
        bad = Path(str(ssh_keys[name]) + ".pub").read_text()
        with pytest.raises(RuntimeError, match="P-384"):
            reader.known_host("192.0.2.2", bad)
        # Replacing the label does not turn a different curve into P-384.
        mislabeled = "ecdsa-sha2-nistp384 " + bad.split()[1]
        with pytest.raises(RuntimeError, match="P-384"):
            reader.known_host("192.0.2.2", mislabeled)
    with pytest.raises(RuntimeError, match="Invalid"):
        reader.known_host("192.0.2.2", "ecdsa-sha2-nistp384 not-base64")


def test_guest_agent_enrollment_reads_only_public_key(ssh_keys, ssh_policy, monkeypatch):
    public = Path(str(ssh_keys["p384"]) + ".pub").read_bytes()
    replies = iter(
        [
            {"pid": 1},
            {"exited": False},
            {"exited": True, "exitcode": 0, "out-data": base64.b64encode(public).decode()},
        ]
    )
    requests = []

    def qga(domain, request):
        assert domain == "synthetic-vm"
        requests.append(request)
        return next(replies)

    monkeypatch.setattr(reader, "qga", qga)
    monkeypatch.setattr(reader.time, "sleep", lambda seconds: None)
    key_file = ssh_policy["ssh_host_key_file"] + ".pub"
    assert reader.read_key("synthetic-vm", "192.0.2.2", key_file).startswith("192.0.2.2 ecdsa-sha2-nistp384 ")
    assert requests[0]["arguments"]["arg"] == [key_file]
    assert requests[1]["execute"] == "guest-exec-status"


def test_guest_agent_failed_read_is_not_enrolled(monkeypatch, ssh_policy):
    replies = iter([{"pid": 2}, {"exited": True, "exitcode": 1, "out-data": "not-a-key"}])
    monkeypatch.setattr(reader, "qga", lambda *args: next(replies))
    with pytest.raises(RuntimeError, match="Cannot read"):
        reader.read_key("synthetic-vm", "192.0.2.2", ssh_policy["ssh_host_key_file"] + ".pub")


@pytest.mark.parametrize(
    "private,public",
    [
        ("relative", "relative.pub"),
        ("/srv/Dropbox/keys/key", "/srv/Dropbox/keys/key.pub"),
        ("/tmp/key", "/tmp/some-other-key.pub"),
    ],
)
def test_controller_key_inputs_cannot_point_into_sync_or_mismatch(settings, private, public):
    settings["host"].update(ssh_private_key=private, ssh_public_key_file=public)
    with pytest.raises(ValueError, match="SSH"):
        validate(settings)
