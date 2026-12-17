#!/usr/bin/env python3
"""Obtain the guest's public SSH host key through the trusted hypervisor path.

Do not trust an unauthenticated ssh-keyscan across the new network. The guest
agent is installed by our checksum-verified image's NoCloud configuration.
"""

import base64
import json
import subprocess
import sys
import time


def qga(domain, request):
    return json.loads(
        subprocess.check_output(
            ["virsh", "-c", "qemu:///system", "qemu-agent-command", domain, json.dumps(request)],
            text=True,
            timeout=10,
        )
    )["return"]


def known_host(ip, public_key):
    """Check both the label and actual key blob, not a filename or key comment.

    ssh-keygen rejects malformed or mislabeled blobs. The 384-bit fingerprint
    check prevents an ordinary cloud-image ECDSA P-256 key being accepted.
    This receives a public key only; private keys never leave the guest.
    """
    value = public_key.split()
    if len(value) < 2 or value[0] != "ecdsa-sha2-nistp384":
        raise RuntimeError("Guest must present an ECDSA P-384 host key")
    public_key = f"{value[0]} {value[1]}\n"
    info = subprocess.run(
        ["ssh-keygen", "-l", "-f", "/dev/stdin"],
        input=public_key,
        capture_output=True,
        text=True,
        timeout=10,
    )
    fingerprint = info.stdout.split()
    if info.returncode != 0 or not fingerprint or fingerprint[0] != "384":
        raise RuntimeError("Invalid ECDSA P-384 host public key")
    return f"{ip} {value[0]} {value[1]}"


def read_key(domain, ip, key_file):
    result = qga(
        domain,
        {
            "execute": "guest-exec",
            "arguments": {
                "path": "/usr/bin/cat",
                "arg": [key_file],
                "capture-output": True,
            },
        },
    )
    for _ in range(20):
        status = qga(domain, {"execute": "guest-exec-status", "arguments": {"pid": result["pid"]}})
        if status.get("exited"):
            if status.get("exitcode") != 0:
                raise RuntimeError("Cannot read guest SSH public host key")
            return known_host(ip, base64.b64decode(status["out-data"], validate=True).decode())
        time.sleep(0.25)
    raise TimeoutError("Guest host key read timed out")


if __name__ == "__main__":
    print(read_key(sys.argv[1], sys.argv[2], sys.argv[3]))
