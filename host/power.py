#!/usr/bin/env python3
"""Save or resume the installed VM. Never discard saved memory or request a cold boot."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


def agent(vm, operation, **args):
    import libvirt_qemu

    request = json.dumps({"execute": operation, "arguments": args})
    response = json.loads(libvirt_qemu.qemuAgentCommand(vm, request, 5, 0))
    if "return" not in response:
        raise RuntimeError(f"Guest agent rejected {operation}")
    return response["return"]


def recover_guest(vm):
    import libvirt

    deadline = time.monotonic() + 45
    while True:
        try:
            agent(vm, "guest-ping")
            break
        except libvirt.libvirtError:
            if time.monotonic() >= deadline:
                raise TimeoutError("Guest agent unavailable after resume") from None
            time.sleep(1)
    for _ in range(3):
        agent(vm, "guest-set-time", time=time.time_ns())
        before = time.time_ns()
        stamp = agent(vm, "guest-get-time")
        after = time.time_ns()
        if max(abs(stamp - before), abs(stamp - after)) <= 1_000_000_000:
            return
    raise RuntimeError("Could not verify the guest clock within one second")


def detach_phone(vm):
    import libvirt

    devices = ET.fromstring(vm.XMLDesc(0)).findall("./devices/hostdev")
    if not devices:
        return
    alias = "ua-agent-vm-phone"
    if (
        len(devices) != 1
        or devices[0].get("type") != "usb"
        or devices[0].find(f"alias[@name='{alias}']") is None
    ):
        raise RuntimeError("Unexpected device assignment, refusing to suspend")
    vm.detachDeviceAlias(alias, libvirt.VIR_DOMAIN_AFFECT_LIVE)
    for _ in range(50):
        if ET.fromstring(vm.XMLDesc(0)).find("./devices/hostdev") is None:
            return
        time.sleep(0.1)
    raise TimeoutError("Phone did not detach, refusing to suspend")


def verify_adb(vm, phone):
    proc = agent(
        vm,
        "guest-exec",
        path="/usr/sbin/runuser",
        arg=[
            "-u",
            phone["unix_user"],
            "--",
            "/usr/bin/timeout",
            "15",
            "/usr/bin/adb",
            "-s",
            phone["usb_serial"],
            "wait-for-device",
            "shell",
            "true",
        ],
    )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        status = agent(vm, "guest-exec-status", pid=proc["pid"])
        if status["exited"]:
            return status.get("exitcode") == 0
        time.sleep(0.1)
    return False


def restore_phone(vm, config, phone, script):
    # The systemd triggers wait on our phone lock. Run the same reconciler directly.
    import libvirt

    try:
        subprocess.run(
            ["/usr/bin/python3", str(script), "--config", str(config)],
            stdout=subprocess.DEVNULL,
            check=True,
            timeout=20,
        )
        if ET.fromstring(vm.XMLDesc(0)).find("./devices/hostdev") is None:
            print("Phone absent. USB events will retry attachment.")
            return
        print("Checking ADB. Approve the guest key on the phone if prompted.", flush=True)
        if verify_adb(vm, phone):
            print("Phone verified through ADB.")
            return
    except (OSError, RuntimeError, subprocess.SubprocessError, libvirt.libvirtError):
        pass
    print("Warning: phone not verified. Check USB debugging and ADB authorization.", file=sys.stderr)


def suspend(vm, restore):
    import libvirt

    if vm.hasManagedSaveImage(0) or vm.state()[0] != libvirt.VIR_DOMAIN_RUNNING:
        raise RuntimeError("Suspend requires a running guest without a managed save")
    if ET.fromstring(vm.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE)).find("./devices/hostdev") is not None:
        raise RuntimeError("Remove persistent device assignments before suspending")
    try:
        detach_phone(vm)
        vm.managedSave(0)
        if vm.isActive() or not vm.hasManagedSaveImage(0):
            raise RuntimeError("Managed save not confirmed")
    except (Exception, KeyboardInterrupt):
        if vm.isActive() and not vm.hasManagedSaveImage(0):
            restore()
        raise
    print("Suspended. Run sudo agent-vm-power resume to restore the VM.")


def resume(vm, network, restore):
    import libvirt

    if not vm.isActive():
        if not vm.hasManagedSaveImage(0):
            raise RuntimeError("No managed save. Refusing to start a fresh guest.")
        saved = ET.fromstring(vm.managedSaveGetXMLDesc(0))
        if saved.findtext("uuid") != vm.UUIDString() or saved.find("./devices/hostdev") is not None:
            raise RuntimeError("Unexpected saved identity or USB assignment")
        if not network.isActive():
            network.create()
        vm.create()
    # A running VM has no managed save after either a restore or a fresh start.
    status, reason = vm.state()
    if status != libvirt.VIR_DOMAIN_RUNNING or reason != libvirt.VIR_DOMAIN_RUNNING_RESTORED:
        raise RuntimeError("Libvirt did not confirm a restored guest. Check VM state before retrying.")
    recover_guest(vm)
    print("Libvirt restored the saved VM. Guest clock synchronized.")
    restore()
    print("Please send the agent a message saying the VM has resumed from suspension.")


def operate(conn, action, directory, script):
    owned = json.loads((directory / "ownership.json").read_text())
    config = directory / "phone.json"
    backup = json.loads((directory / "backup.json").read_text())
    vm_id = owned["ids"]["domain"]
    with config.open() as phone_file:
        fcntl.flock(phone_file, fcntl.LOCK_EX)
        phone = json.load(phone_file)
        if not owned["installed"] or any(item["vm_uuid"] != vm_id for item in (backup, phone)):
            raise RuntimeError("Incomplete installation or mixed deployment identities")
        with (Path(backup["destination"]) / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            vm = conn.lookupByUUIDString(vm_id)
            network = conn.networkLookupByUUIDString(owned["ids"]["network"])
            if [vm.name(), network.name()] != owned["identity"][:2]:
                raise RuntimeError("VM or network identity changed")

            def restore():
                restore_phone(vm, config, phone, script)

            if action == "suspend":
                suspend(vm, restore)
            elif action == "resume":
                resume(vm, network, restore)
            else:
                raise ValueError("Unknown power action")


def main():
    import libvirt

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["suspend", "resume"])
    args = parser.parse_args()
    os.umask(0o077)
    conn = libvirt.open("qemu:///system")
    try:
        operate(
            conn, args.action, Path("/etc/agent-vm"), Path("/usr/local/lib/agent-vm/phone/reattach-phone.py")
        )
    except BlockingIOError:
        sys.exit("Backup or inspection in progress. Retry when it finishes.")
    except (OSError, RuntimeError, libvirt.libvirtError) as error:
        sys.exit(str(error))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
