"""Exercise the guest-to-host installation handoff without provisioning a VM."""

import json
import os
import subprocess
import sys

import pytest
import yaml

from conftest import ROOT


@pytest.mark.parametrize("session", ["observatory", "other", None])
def test_provision_retry(tmp_path, session):
    marker = tmp_path / "installed"
    if session is not None:
        marker.write_text(session + "\n")

    # Run only the real marker check. A temporary file stands in for guest setup.
    ansible = ROOT / "ansible"
    tasks = yaml.safe_load((ansible / "roles/agent/tasks/main.yaml").read_text())
    check, retry = tasks[1:3]
    assert check["ansible.builtin.stat"]["path"] == "/var/lib/agent-vm/installed"
    check["ansible.builtin.stat"]["path"] = str(marker)
    sentinel = tmp_path / "setup-ran"
    role = tmp_path / "roles/agent/tasks"
    role.mkdir(parents=True)
    (role / "main.yaml").write_text(
        yaml.safe_dump([check, retry, {"ansible.builtin.copy": {"dest": str(sentinel), "content": "yes"}}])
    )

    # Keep the actual final play, including its cross-host completion condition.
    record = tmp_path / "ownership.json"
    owned = {"installed": False, "ids": {"domain": "vm"}}
    record.write_text(json.dumps(owned))
    close = yaml.safe_load((ansible / "provision.yaml").read_text())[-1]
    close.pop("vars_files")
    close["tasks"][0]["become"] = False
    close["vars"] = {"owned": owned, "ownership_file": str(record)}
    guest = {
        "hosts": "agent_guest",
        "gather_facts": False,
        "vars": {"deployment": {"session_name": "observatory"}},
        "tasks": [{"ansible.builtin.import_role": {"name": "agent"}}],
    }
    play = tmp_path / "retry.yaml"
    play.write_text(yaml.safe_dump([guest, close]))
    result = subprocess.run(
        ["ansible-playbook", "-i", "agent_guest,localhost,", "-c", "local", str(play)],
        env={
            **os.environ,
            "ANSIBLE_CONFIG": str(ansible / "ansible.cfg"),
            "ANSIBLE_HOME": str(tmp_path / "ansible-home"),
            "ANSIBLE_PYTHON_INTERPRETER": sys.executable,
        },
        capture_output=True,
        text=True,
        timeout=45,
    )
    output = result.stdout + result.stderr
    if session == "other":
        assert result.returncode and "does not match the requested session" in output, output
    else:
        assert result.returncode == 0, output
    assert sentinel.exists() == (session is None)
    assert json.loads(record.read_text()) == {**owned, "installed": session == "observatory"}
