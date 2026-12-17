"""Reserve project names before creation and verify ownership before mutations.

Runs on the Framework under Ansible. Never infer ownership from a name alone.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET

STATE = Path("/etc/agent-vm/ownership.json")
TIMERS = [f"agent-vm-backup-{period}.timer" for period in ("daily", "weekly", "monthly")]
SYSTEMD = Path("/etc/systemd/system")
PROGRAMS = Path("/usr/local/lib/agent-vm")
BACKUP_UNIT = "agent-vm-backup@.service"
PHONE_UNIT = "agent-vm-phone-reattach.service"
UNITS = [*TIMERS, BACKUP_UNIT, PHONE_UNIT]
FILES = [
    *(SYSTEMD / unit for unit in UNITS),
    Path("/etc/udev/rules.d/90-agent-vm-phone.rules"),
    Path("/usr/local/sbin/agent-vm-backup"),
    Path("/usr/local/lib/agent-vm/phone/discover.py"),
    Path("/usr/local/lib/agent-vm/phone/reattach-phone.py"),
    Path("/etc/agent-vm/backup.json"),
    Path("/etc/agent-vm/phone.json"),
]
MEDIA = ["disk.qcow2", "base.img", "user-data", "meta-data", "seed.iso", "SHA256SUMS", "SHA256SUMS.gpg"]


def persist(state):
    STATE.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=STATE.parent, delete=False) as handle:
        json.dump(state, handle)
    Path(handle.name).replace(STATE)


def check_objects(objects, ids):
    for kind, obj in objects.items():
        if obj and obj.UUIDString() != ids.get(kind):
            raise RuntimeError(f"Unowned libvirt {kind}. Refusing adoption or deletion.")


def check_changes(old, new, active, saved):
    if saved:
        raise RuntimeError("Managed save present. Resume and shut down before changing virtual hardware.")
    if old and new["disk_gib"] < old["disk_gib"]:
        raise RuntimeError("Disk shrink is unsupported")
    changes = [k for k in new if old and old[k] != new[k]]
    if active and changes:
        raise RuntimeError(f"Shut down for these changes before applying them: {changes}")
    return changes


def check_unused(conn, vm, network, disk):
    for domain in conn.listAllDomains(0):
        if domain.name() == vm:
            continue
        for flags in (0, 2):  # VIR_DOMAIN_XML_INACTIVE
            root = ET.fromstring(domain.XMLDesc(flags))
            if (
                any(n.get("network") == network for n in root.findall("./devices/interface/source"))
                or any(n.get("filter") == vm + "-internet" for n in root.findall(".//filterref"))
                or any(
                    Path(n.get("file", "/")).resolve() == disk for n in root.findall("./devices/disk/source")
                )
            ):
                raise RuntimeError("Another domain uses project resources")


def run(*args):
    subprocess.run(args, check=True, stdout=sys.stderr)


def teardown(objects, state, directory, scope, choice):
    if scope not in ("vm", "all") or choice not in ("retain", "delete"):
        raise ValueError("Specify teardown_scope=vm|all and disk_action=retain|delete")
    disk = directory / "disk.qcow2"
    retained = directory / f"retained-{state['ids']['domain']}.qcow2"
    if disk.exists() and choice == "retain" and retained.exists():
        raise RuntimeError("Retained disk already exists")
    for timer in TIMERS:
        if (SYSTEMD / timer).exists():
            run("systemctl", "disable", "--now", timer)
    if (SYSTEMD / BACKUP_UNIT).exists():
        for period in ("daily", "weekly", "monthly"):
            run("systemctl", "stop", f"agent-vm-backup@{period}.service")
    if (SYSTEMD / PHONE_UNIT).exists():
        run("systemctl", "stop", PHONE_UNIT)
    if objects["domain"]:
        objects["domain"].undefine()
    if disk.exists() and choice == "retain":
        disk.rename(retained)
    for name in MEDIA:
        (directory / name).unlink(missing_ok=True)
    if scope == "vm":
        state.update(installed=False, hardware={}, disk_inode=None, awaiting_replacement=True)
        state["ids"]["domain"] = str(uuid.uuid4())
        persist(state)
        return
    network = objects["network"]
    if network:
        if network.isActive():
            network.destroy()
        network.undefine()
    if objects["filter"]:
        objects["filter"].undefine()
    for path in FILES:
        path.unlink(missing_ok=True)
    run("systemctl", "daemon-reload")
    run("udevadm", "control", "--reload-rules")
    STATE.unlink()
    for path in [
        STATE.parent,
        PROGRAMS / "phone",
        PROGRAMS,
        directory,
    ]:
        if path.is_dir() and not any(path.iterdir()) and str(path) in state["created_dirs"]:
            path.rmdir()


def manage(conn, args):
    host, net = args["host"], args["network"]
    vm, network = host["vm_name"], net["name"]
    directory = Path(host["disk_dir"])
    disk = directory / "disk.qcow2"
    if directory.resolve() != directory or any((directory / f).is_symlink() for f in MEDIA):
        raise RuntimeError("VM storage must not use symlinks")
    mode = args["mode"]
    identity = [vm, network, str(directory), host["ssh_private_key"]]
    objects = {
        "domain": next((o for o in conn.listAllDomains(0) if o.name() == vm), None),
        "network": next((o for o in conn.listAllNetworks(0) if o.name() == network), None),
        "filter": next((o for o in conn.listAllNWFilters(0) if o.name() == vm + "-internet"), None),
    }
    check_unused(conn, vm, network, disk)
    new = not STATE.exists()
    if new:
        if mode != "provision":
            raise RuntimeError("Missing ownership record")
        paths = FILES + [directory / f for f in MEDIA]
        paths += [Path(host["ssh_private_key"] + suffix) for suffix in (".config", ".known_hosts")]
        if any(p.exists() or p.is_symlink() for p in paths):
            raise RuntimeError("Unowned host file or VM media already exists")
        dirs = [
            STATE.parent,
            PROGRAMS / "phone",
            PROGRAMS,
            directory,
        ]
        state = dict(
            identity=identity,
            ids={k: str(uuid.uuid4()) for k in objects},
            created_dirs=[str(p) for p in dirs if not p.exists()],
            hardware={},
            installed=False,
        )
    else:
        state = json.loads(STATE.read_text())
        if state["identity"] != identity:
            raise RuntimeError("Deployment name, network or disk path differs from ownership record")
    check_objects(objects, state["ids"])
    domain = objects["domain"]
    active = bool(domain and domain.isActive())
    saved = bool(domain and domain.hasManagedSaveImage(0))
    if domain:
        config = ET.fromstring(domain.XMLDesc(2))  # VIR_DOMAIN_XML_INACTIVE
        sources = config.findall("./devices/disk[@device='disk']/source")
        if len(sources) != 1 or sources[0].get("file") != str(disk):
            raise RuntimeError("Domain storage differs from the reserved disk")
    if state.get("disk_inode") and disk.exists() and disk.stat().st_ino != state["disk_inode"]:
        raise RuntimeError("Disk was replaced outside provisioning")
    if state.get("awaiting_replacement"):
        if domain or any((directory / f).exists() for f in MEDIA):
            raise RuntimeError("Unexpected VM or disk while waiting for replacement")
        if mode == "provision":
            state.pop("awaiting_replacement")
            persist(state)
    if mode == "teardown":
        if active or saved:
            raise RuntimeError("Shut down cleanly before teardown, including any saved execution state")
        teardown(objects, state, directory, args["scope"], args["choice"])
        return {}
    if mode == "provision" and state["installed"]:
        raise RuntimeError("Already installed. Use maintain-host.yaml.")
    if mode != "provision" and (not domain or not disk.exists()):
        raise RuntimeError("Expected an existing project VM")
    if (
        mode == "maintain"
        and state["hardware"]
        and state["hardware"]["network"]["guest_ip"] != net["guest_ip"]
    ):
        raise RuntimeError("Changing the enrolled guest IP requires a new SSH host binding")
    hardware = {k: host[k] for k in ("vcpus", "memory_mib", "disk_gib")}
    hardware["network"] = {k: v for k, v in net.items() if k != "protected_cidrs"}
    hardware["templates"] = args["templates"]
    changes = check_changes(state["hardware"], hardware, active, saved)
    if new:
        persist(state)
    if mode == "record":
        state.update(hardware=hardware, disk_inode=disk.stat().st_ino)
        persist(state)
    if mode == "installed":
        state["installed"] = True
        persist(state)
    return dict(
        ids=state["ids"],
        changes=changes,
        active=active,
        network_active=bool(objects["network"] and objects["network"].isActive()),
    )


if __name__ == "__main__":
    import libvirt

    os.umask(0o077)
    conn = libvirt.open("qemu:///system")
    try:
        print(json.dumps(manage(conn, json.load(sys.stdin))))
    finally:
        conn.close()
