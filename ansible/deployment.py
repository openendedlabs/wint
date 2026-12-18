"""Pure input validation, shared by Ansible and synthetic rendering tests."""

import ipaddress
import re
from pathlib import Path
from zoneinfo import ZoneInfo

IDENTITY = {
    "agent": ("name", "nickname", "email", "phone_number", "signup_birthdate", "signup_gender_preferences"),
    "owner": ("name", "email", "managed_domain"),
    "vault": ("owner_managed_folder", "self_managed_folder"),
    "deployment": ("unix_user", "owner_user", "session_name", "timezone"),
}
# Conservatively block complete special-purpose ranges, including globally
# reachable anycast exceptions inside them. This is one destination policy.
SPECIAL = [
    "0.0.0.0/8",
    "10.0.0.0/8",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.0.0.0/24",
    "192.0.2.0/24",
    "192.88.99.0/24",
    "192.168.0.0/16",
    "198.18.0.0/15",
    "198.51.100.0/24",
    "203.0.113.0/24",
    "224.0.0.0/4",
    "240.0.0.0/4",
]


def identity(config):
    for section, keys in IDENTITY.items():
        for key in keys:
            value = config.get(section, {}).get(key)
            if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
                raise ValueError(f"Required deployment input: {section}.{key}")
    for s, k in [("agent", "email"), ("owner", "email")]:
        if not re.fullmatch(r"[A-Za-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+", config[s][k]):
            raise ValueError(f"Invalid {s}.{k}")
    deployment = config["deployment"]
    users = {deployment["unix_user"], deployment["owner_user"]}
    if (
        len(users) != 2
        or "root" in users
        or not all(re.fullmatch(r"[a-z_][a-z0-9_-]{0,30}", u) for u in users)
    ):
        raise ValueError("Use distinct non-root Linux accounts")
    repo = deployment.get("repository_url")
    if repo is not None and (
        not isinstance(repo, str)
        or not re.fullmatch(r"https://github[.]com/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", repo)
    ):
        raise ValueError("Supply the public GitHub repository URL")
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", config["deployment"]["session_name"]):
        raise ValueError("Invalid session identity")
    ZoneInfo(config["deployment"]["timezone"])
    return config


def validate(config):
    identity(config)
    model = config.get("model", {})
    if model.get("provider") != "fireworks" or not re.fullmatch(
        r"accounts/fireworks/models/[a-zA-Z0-9_.-]+", model.get("id") or ""
    ):
        raise ValueError("Specify a Fireworks model")
    for section, keys in {
        "host": [
            "vm_name",
            "disk_dir",
            "cloud_image_url",
            "cloud_image_sha256",
            "ssh_private_key",
            "ssh_public_key_file",
        ],
        "phone": ["usb_serial"],
        "backup": ["destination", "daily", "weekly", "monthly"],
    }.items():
        for key in keys:
            if not config.get(section, {}).get(key):
                raise ValueError(f"Required deployment input: {section}.{key}")
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", config["host"]["vm_name"]):
        raise ValueError("Invalid VM name")
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", config["network"]["name"]):
        raise ValueError("Invalid network name")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,15}", config["network"]["bridge"]):
        raise ValueError("Invalid bridge name")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", config["phone"]["usb_serial"]):
        raise ValueError("Invalid phone serial")
    if not re.fullmatch("[a-fA-F0-9]{64}", config["host"]["cloud_image_sha256"]):
        raise ValueError("Cloud image requires a verified SHA256")
    if not re.fullmatch(
        r"https://cloud-images[.]ubuntu[.]com/releases/resolute/release-[0-9]{8}/ubuntu-26[.]04-server-cloudimg-amd64[.]img",
        config["host"]["cloud_image_url"],
    ):
        raise ValueError("Pin a dated Ubuntu 26.04 amd64 cloud image")
    private_key = Path(config["host"]["ssh_private_key"])
    if not private_key.is_absolute() or any(
        p.lower() in {"dropbox", "insync", "onedrive"} for p in private_key.resolve().parts
    ):
        raise ValueError("The owner SSH private key requires an absolute path outside synchronized storage")
    if config["host"]["ssh_public_key_file"] != str(private_key) + ".pub":
        raise ValueError("The owner SSH public key must be the private key path followed by .pub")
    net = config["network"]
    subnet = ipaddress.IPv4Network(f"{net['gateway']}/{net['netmask']}", strict=False)
    if ipaddress.IPv4Address(net["guest_ip"]) not in subnet or net["guest_ip"] == net["gateway"]:
        raise ValueError("Guest/gateway addresses conflict")
    if not re.fullmatch(r"52:54:00(:[a-fA-F0-9]{2}){3}", net["guest_mac"]):
        raise ValueError("Invalid guest MAC")
    for cidr in net["protected_cidrs"]:
        if ipaddress.IPv4Network(cidr).prefixlen == 0:
            raise ValueError("Protected set cannot contain default route")
    for value in [config["host"]["disk_dir"], config["backup"]["destination"]]:
        p = Path(value).expanduser().resolve()
        if any(v.lower() in {"dropbox", "insync", "onedrive"} for v in p.parts):
            raise ValueError("Disks and backups require absolute paths outside synchronized storage")
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+", value):
            raise ValueError(
                "VM/backup paths require simple absolute paths without shell or systemd metacharacters"
            )
        source = Path(__file__).resolve().parents[1]
        if p == source or source in p.parents:
            raise ValueError("Disks and backups must be outside the source checkout")
    disk = Path(config["host"]["disk_dir"]).resolve()
    backup = Path(config["backup"]["destination"]).resolve()
    if disk == backup or disk in backup.parents or backup in disk.parents:
        raise ValueError("Separate disk and backup directories are required")
    for k in ["memory_mib", "vcpus", "disk_gib"]:
        if not isinstance(config["host"][k], int) or config["host"][k] <= 0:
            raise ValueError(f"Invalid hardware input {k}")
    return config


def protected(config, addresses, routes):
    values = SPECIAL + config["network"]["protected_cidrs"] + [config["network"]["gateway"] + "/32"]
    for interface in addresses:
        for address in interface.get("addr_info", []):
            if address["family"] == "inet":
                values.append(address["local"] + "/32")
    for route in routes:
        dst = route.get("dst", "default")
        if dst != "default" and ":" not in dst and ipaddress.IPv4Network(dst, strict=False).prefixlen:
            values.append(dst)
        if route.get("gateway") and ":" not in route["gateway"]:
            values.append(route["gateway"] + "/32")
    return [
        str(n) for n in ipaddress.collapse_addresses(ipaddress.IPv4Network(v, strict=False) for v in values)
    ]
