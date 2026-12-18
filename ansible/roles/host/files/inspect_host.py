"""Read-only libvirt and file ownership checks for the Framework playbooks."""

import json
import os
from pathlib import Path
import stat
import sys
import xml.etree.ElementTree as ET


def owned_files(paths, directory, identifier):
    """Check actual files, including media published before a domain was defined."""
    if directory.resolve() != directory:
        raise RuntimeError("VM storage must not use symlinks")
    present = []
    for path in map(Path, paths):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not identifier or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RuntimeError(f"Unowned or unsafe file: {path.name}")
        if path.parent == directory:
            # The installer tags each new inode before it reaches its final name.
            try:
                owned = os.getxattr(path, "user.agent-vm") == f"{identifier}:{path.name}".encode()
            except OSError:
                owned = False
        elif path.suffix == ".json":
            owned = json.loads(path.read_text()).get("vm_uuid") == identifier
        else:
            with path.open("rb") as stream:
                header = stream.readline(128)
                if header == b"#!/usr/bin/python3\n":
                    header = stream.readline(128)
                owned = header.rstrip() == f"# agent-vm {identifier}".encode()
        if not owned:
            raise RuntimeError(f"Missing deployment identity on {path.name}")
        present.append(str(path))
    return present


def installation_workspace(directory, identifier):
    if not identifier:
        return None
    path = directory / f".install-{identifier}"
    if path.is_symlink():
        raise RuntimeError("Unsafe workspace link")
    if not path.exists() or (path.is_dir() and not any(path.iterdir())):
        return None
    marker = path / ".owner"
    allowed = {
        ".owner",
        "base.img",
        "disk.qcow2",
        "seed.iso",
        "SHA256SUMS",
        "SHA256SUMS.gpg",
        "meta-data",
        "user-data",
    }
    if (
        not path.is_dir()
        or marker.is_symlink()
        or not marker.is_file()
        or marker.read_text().strip() != identifier
        or any(p.name not in allowed or p.is_symlink() or not p.is_file() for p in path.iterdir())
    ):
        raise RuntimeError("Unverified installation workspace")
    return str(path)


def check_other_domain(root, network, bridge, policy, storage):
    for source in root.findall("./devices/interface/source"):
        if source.get("network") == network or source.get("bridge") == bridge:
            raise RuntimeError("Another VM uses this network")
    if any(n.get("filter") == policy for n in root.findall(".//filterref")):
        raise RuntimeError("Another VM uses this filter")
    for source in root.findall("./devices/disk//source"):
        if source.get("file") and Path(source.get("file")).resolve() in storage:
            raise RuntimeError("Another VM uses this disk or installation media")


def hardware_matches(root, host, net):
    memory = root.find("memory")
    factor = {"KiB": 1, "MiB": 1024, "GiB": 1024**2}.get(memory.get("unit", "KiB"), 0)
    nics = root.findall("./devices/interface")
    return (
        int(memory.text) * factor == host["memory_mib"] * 1024
        and int(root.findtext("vcpu")) == host["vcpus"]
        and len(nics) == 1
        and nics[0].find("mac") is not None
        and nics[0].find("mac").get("address", "").lower() == net["guest_mac"].lower()
        and nics[0].find("source") is not None
        and nics[0].find("source").get("network") == net["name"]
        and nics[0].find("filterref") is not None
        and nics[0].find("filterref").get("filter") == host["vm_name"] + "-internet"
        and nics[0].find("filterref/parameter[@name='IP']") is not None
        and nics[0].find("filterref/parameter[@name='IP']").get("value") == net["guest_ip"]
    )


def topology_matches(root, net):
    hosts = root.findall("./ip/dhcp/host")
    return (
        root.find("forward") is not None
        and root.find("forward").get("mode") == "nat"
        and root.find("bridge").get("name") == net["bridge"]
        and len(root.findall("ip")) == 1
        and root.find("ip").get("address") == net["gateway"]
        and root.find("ip").get("netmask") == net["netmask"]
        and len(hosts) == 1
        and hosts[0].get("mac").lower() == net["guest_mac"].lower()
        and hosts[0].get("ip") == net["guest_ip"]
    )


def inspect(conn, host, net, ids, paths):
    import libvirt

    vm = host["vm_name"]
    directory = Path(host["disk_dir"])
    disk = directory / "disk.qcow2"
    files = owned_files(paths, directory, ids.get("domain"))
    workspace = installation_workspace(directory, ids.get("domain"))
    storage = {disk, directory / "seed.iso"}
    if workspace:
        storage.update(Path(workspace).iterdir())
    policy = vm + "-internet"
    domains = conn.listAllDomains(0)
    networks = conn.listAllNetworks(0)
    filters = conn.listAllNWFilters(0)

    def lookup(objects, kind, name):
        for obj in objects:
            if obj.name() == name:
                if obj.UUIDString() != ids.get(kind):
                    raise RuntimeError(f"Unowned libvirt {kind}")
                return obj
            if obj.UUIDString() == ids.get(kind):
                raise RuntimeError(f"Renamed libvirt {kind}")
        return None

    domain = lookup(domains, "domain", vm)
    network = lookup(networks, "network", net["name"])
    rule = lookup(filters, "filter", policy)
    active = bool(domain and domain.isActive())
    if domain and domain.hasManagedSaveImage(0):
        raise RuntimeError("Resume the saved VM and shut it down cleanly first")
    if domain and not active:
        state, reason = domain.state()
        if state != libvirt.VIR_DOMAIN_SHUTOFF or reason not in (
            libvirt.VIR_DOMAIN_SHUTOFF_UNKNOWN,
            libvirt.VIR_DOMAIN_SHUTOFF_SHUTDOWN,
        ):
            raise RuntimeError("A clean shutdown is required")

    network_active = bool(network and network.isActive())
    network_changed = False
    bridge = net["bridge"]
    if network:
        tree = ET.fromstring(network.XMLDesc(0))
        bridge = tree.find("bridge").get("name")
        network_changed = not topology_matches(tree, net)
        if network_active:
            inactive = ET.fromstring(network.XMLDesc(libvirt.VIR_NETWORK_XML_INACTIVE))
            network_changed |= not topology_matches(inactive, net)

    hardware_changed = False
    for other in domains:
        flags = {0, libvirt.VIR_DOMAIN_XML_INACTIVE} if other.isPersistent() else {0}
        for flag in flags:
            root = ET.fromstring(other.XMLDesc(flag))
            if other.name() != vm:
                check_other_domain(root, net["name"], bridge, policy, storage)
                continue
            disks = root.findall("./devices/disk[@device='disk']/source")
            if len(disks) != 1 or disks[0].get("file") != str(disk):
                raise RuntimeError("Domain storage differs from the deployment")
            hardware_changed |= not hardware_matches(root, host, net)
    return dict(
        domain=bool(domain),
        network=bool(network),
        filter=bool(rule),
        active=active,
        network_active=network_active,
        network_changed=network_changed,
        hardware_changed=hardware_changed,
        files=files,
        workspace=workspace,
    )


if __name__ == "__main__":
    import libvirt

    conn = libvirt.openReadOnly("qemu:///system")
    try:
        print(json.dumps(inspect(conn, **json.load(sys.stdin))))
    finally:
        conn.close()
