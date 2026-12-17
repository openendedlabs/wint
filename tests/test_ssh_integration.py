"""Opt-in real OpenSSH handshake; no host service or real key is used.

SSH_INTEGRATION=1 SSH_TEST_SSHD=/path/to/sshd uv run pytest tests/test_ssh_integration.py -q
Needs permission to bind loopback sockets. An unpacked openssh-server package
is sufficient: no root, package installation, or service changes are needed.
"""

import os
from pathlib import Path
import pwd
import shutil
import socket
import subprocess
import time

import pytest

from test_ssh_policy import render

pytestmark = pytest.mark.skipif(os.environ.get("SSH_INTEGRATION") != "1", reason="opt-in real SSH daemon")


def test_real_handshake_requires_p384_and_hybrid(settings, ssh_policy, ssh_keys, tmp_path):
    daemon = os.environ.get("SSH_TEST_SSHD") or shutil.which("sshd")
    assert daemon, "Set SSH_TEST_SSHD to an OpenSSH server binary"
    # Reserve an ephemeral loopback port, then release it for sshd.
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    settings["deployment"]["owner_user"] = pwd.getpwuid(os.getuid()).pw_name
    settings["network"]["guest_ip"] = "127.0.0.1"
    settings["host"]["ssh_private_key"] = str(ssh_keys["p384"])
    host_key = tmp_path / "host"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ecdsa", "-b", "384", "-N", "", "-f", str(host_key)], check=True
    )
    policy = {**ssh_policy, "ssh_host_key_file": str(host_key)}
    policy["ssh_hybrids"] = [
        k
        for k in policy["ssh_hybrids"]
        if k in subprocess.check_output(["ssh", "-Q", "kex"], text=True).splitlines()
    ]
    server_config = tmp_path / "sshd.config"
    # StrictModes is relaxed only for this unprivileged temporary fixture's
    # authorized_keys location. Production retains OpenSSH's default checks.
    server_config.write_text(
        render("ansible/roles/host/templates/sshd.conf.j2", settings, policy)
        + f"\nPort {port}\nListenAddress 127.0.0.1\nUsePAM no\n"
        + f"PidFile {tmp_path}/pid\nAuthorizedKeysFile {ssh_keys['p384']}.pub\nStrictModes no\n"
    )
    client_config = tmp_path / "client.config"
    client_config.write_text(render("ansible/roles/host/templates/ssh-client.conf.j2", settings, policy))
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text(f"[127.0.0.1]:{port} " + Path(str(host_key) + ".pub").read_text())
    command = [
        "ssh",
        "-F",
        str(client_config),
        "-p",
        str(port),
        "-o",
        f"UserKnownHostsFile={known_hosts}",
        "-o",
        "ConnectTimeout=3",
        "-vvv",
    ]
    with (tmp_path / "sshd.log").open("w+") as log:
        process = subprocess.Popen([daemon, "-D", "-e", "-f", str(server_config)], stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 10
            while True:
                assert process.poll() is None, "Synthetic SSH startup failed: " + Path(log.name).read_text()
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    assert time.monotonic() < deadline, "Synthetic SSH startup timed out"
                    time.sleep(0.05)
            result = subprocess.run(
                command + ["127.0.0.1", "true"], capture_output=True, text=True, timeout=15
            )
            assert result.returncode == 0, result.stderr
            for expected in [
                "kex: algorithm: " + policy["ssh_hybrids"][0],
                "kex: host key algorithm: " + policy["ssh_auth_algorithm"],
                "signing using " + policy["ssh_auth_algorithm"],
            ]:
                assert expected in result.stderr
            for option, failure in [
                ("KexAlgorithms=curve25519-sha256", "no matching key exchange method"),
                ("HostKeyAlgorithms=ssh-ed25519", "no matching host key type"),
            ]:
                rejected = subprocess.run(
                    command + ["-o", option, "127.0.0.1", "true"], capture_output=True, text=True, timeout=15
                )
                assert rejected.returncode != 0
                assert failure in rejected.stderr, rejected.stderr
        finally:
            process.terminate()
            process.wait(timeout=10)
