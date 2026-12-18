"""Read-only checks shared by provisioning, maintenance and reset."""

import json
import os
from pathlib import Path
import stat
import sys
import xml.etree.ElementTree as ET


def read_record(path, identity):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {}
    if info.st_uid != os.geteuid() or info.st_mode != (stat.S_IFREG | 0o600) or info.st_nlink != 1:
        raise RuntimeError("Expected a private deployment record")
    record = json.loads(path.read_text())
    if record["identity"] != identity:
        raise RuntimeError("Deployment identities differ from the host record")
    return record


def owned_files(paths, directory, identifier):
    """Never adopt an existing file on the strength of its name alone."""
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
            try:
                owned = os.getxattr(path, "user.agent-vm") == f"{identifier}:{path.name}".encode()
            except OSError:
                owned = False
        elif path.suffix == ".json":
            owned = json.loads(path.read_text()).get("vm_uuid") == identifier
        else:
            with path.open("rb") as stream:
                header = stream.readline(128)
                if header.startswith(b"#!"):
                    header = stream.readline(128)
                owned = header.rstrip() == f"# agent-vm {identifier}".encode()
        if not owned:
            raise RuntimeError(f"Missing deployment identity on {path.name}")
        present.append(str(path))
    return present


def installation_workspace(directory, identifier):
    """Only clean up our own interrupted build and its known inputs."""
    path = directory / f".install-{identifier}"
    if not identifier or not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_dir():
        raise RuntimeError("Unsafe workspace")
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
    files = list(path.iterdir())
    if any(p.name not in allowed or p.is_symlink() or not p.is_file() for p in files):
        raise RuntimeError("Unverified installation workspace")
    if files and (path / ".owner" not in files or (path / ".owner").read_text().strip() != identifier):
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


def lookup(objects, name, identifier):
    for obj in objects:
        if obj.name() == name:
            if obj.UUIDString() != identifier:
                raise RuntimeError(f"Unowned libvirt object: {name}")
            return obj
        if obj.UUIDString() == identifier:
            raise RuntimeError(f"Renamed libvirt object: {name}")
    return None


def check_running_domain(root, host, net):
    """Check live and next-boot devices before enrolling or maintaining a running guest."""
    memory = root.find("memory")
    factor = {"KiB": 1, "MiB": 1024, "GiB": 1024**2}.get(memory.get("unit", "KiB"), 0)
    nics = root.findall("./devices/interface")
    matches = (
        int(memory.text) * factor == host["memory_mib"] * 1024
        and int(root.findtext("vcpu")) == host["vcpus"]
        and len(nics) == 1
        and nics[0].find(f"source[@network='{net['name']}']") is not None
        and nics[0].find("mac") is not None
        and nics[0].find("mac").get("address", "").lower() == net["guest_mac"].lower()
        and nics[0].find(
            f"filterref[@filter='{host['vm_name']}-internet']/parameter[@name='IP'][@value='{net['guest_ip']}']"
        )
        is not None
    )
    if not matches:
        raise RuntimeError("Shut down the VM before changing hardware or the dedicated NIC")
    devices = root.find("devices")
    if any(node.tag in {"filesystem", "redirdev"} for node in devices):
        raise RuntimeError("Host sharing/USB redirection is not permitted")
    hosts = root.findall("./devices/hostdev")
    if len(hosts) > 1 or any(
        node.get("type") != "usb" or node.find("alias[@name='ua-agent-vm-phone']") is None for node in hosts
    ):
        raise RuntimeError("Only the dedicated USB phone may be assigned")
    for graphics in root.findall("./devices/graphics"):
        if graphics.get("type") != "spice" or any(
            n.get("type") != "socket" for n in graphics.findall("listen")
        ):
            raise RuntimeError("SPICE must use a local Unix socket")
    for channel in root.findall("./devices/channel"):
        if channel.find("target").get("name") != "org.qemu.guest_agent.0":
            raise RuntimeError("No shared host control/clipboard channels")


def network_matches(root, net):
    leases = root.findall("ip/dhcp/host")
    return (
        root.find("forward[@mode='nat']") is not None
        and root.find("bridge").get("name") == net["bridge"]
        and len(root.findall("ip")) == len(leases) == 1
        and root.find("ip").get("address") == net["gateway"]
        and root.find("ip").get("netmask") == net["netmask"]
        and leases[0].get("mac").lower() == net["guest_mac"].lower()
        and leases[0].get("ip") == net["guest_ip"]
    )


def inspect(conn, host, net, record, paths):
    import libvirt

    identity = [host["vm_name"], net["name"], host["disk_dir"], host["ssh_private_key"]]
    owned = read_record(Path(record), identity)
    ids = owned.get("ids", {})
    vm = host["vm_name"]
    directory = Path(host["disk_dir"])
    disk = directory / "disk.qcow2"
    files = owned_files(paths, directory, ids.get("domain"))
    policy = vm + "-internet"
    domains = conn.listAllDomains(0)
    domain = lookup(domains, vm, ids.get("domain"))
    network = lookup(conn.listAllNetworks(0), net["name"], ids.get("network"))
    rule = lookup(conn.listAllNWFilters(0), policy, ids.get("filter"))
    active = bool(domain and domain.isActive())
    if domain and domain.hasManagedSaveImage(0):
        raise RuntimeError("Resume the saved VM and shut it down cleanly first")
    if domain and not active:
        state, reason = domain.state()
        # A failed launch leaves no running guest to shut down. Newly defined
        # domains also have no prior shutdown reason.
        if state != libvirt.VIR_DOMAIN_SHUTOFF or reason not in (
            libvirt.VIR_DOMAIN_SHUTOFF_UNKNOWN,
            libvirt.VIR_DOMAIN_SHUTOFF_SHUTDOWN,
            libvirt.VIR_DOMAIN_SHUTOFF_FAILED,
        ):
            raise RuntimeError("A clean shutdown is required")

    network_active = bool(network and network.isActive())
    bridge = net["bridge"]
    network_changed = False
    if network:
        root = ET.fromstring(network.XMLDesc(0))
        bridge = root.find("bridge").get("name")
        network_changed = not network_matches(root, net)
        if network_active:
            inactive = ET.fromstring(network.XMLDesc(libvirt.VIR_NETWORK_XML_INACTIVE))
            network_changed |= not network_matches(inactive, net)

    if active and (not network_active or network_changed):
        raise RuntimeError("Shut down the VM before changing network topology")

    workspace = installation_workspace(directory, ids.get("domain"))
    storage = {disk, directory / "seed.iso"}
    if workspace:
        storage.update(Path(workspace).iterdir())
    for other in domains:
        flags = [0, libvirt.VIR_DOMAIN_XML_INACTIVE] if other.isActive() and other.isPersistent() else [0]
        for flag in flags:
            root = ET.fromstring(other.XMLDesc(flag))
            if other.name() != vm:
                check_other_domain(root, net["name"], bridge, policy, storage)
                continue
            disks = root.findall("./devices/disk[@device='disk']/source")
            if len(disks) != 1 or disks[0].get("file") != str(disk):
                raise RuntimeError("Domain storage differs from the deployment")
            if active:
                if flag == libvirt.VIR_DOMAIN_XML_INACTIVE and root.find("./devices/hostdev") is not None:
                    raise RuntimeError(
                        "Shut down and run maintain-host.yaml to remove persistent USB passthrough"
                    )
                check_running_domain(root, host, net)
    return dict(
        identity=identity,
        owned=owned,
        workspace=workspace,
        network_changed=network_changed,
        domain=bool(domain),
        network=bool(network),
        filter=bool(rule),
        active=active,
        network_active=network_active,
        files=files,
    )


if __name__ == "__main__":
    import libvirt

    conn = libvirt.openReadOnly("qemu:///system")
    try:
        print(json.dumps(inspect(conn, **json.load(sys.stdin))))
    finally:
        conn.close()
