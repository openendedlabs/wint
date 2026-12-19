"""Exercise managed saves with fake libvirt and real host-side locks."""

import fcntl
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from host import power


UUID = "c0661881-e88e-4e51-98a4-c4631a91c6aa"
OTHER_UUID = "642e14bf-7bf1-4adb-83a8-041b585d509e"
PHONE = "<hostdev type='usb'><alias name='ua-agent-vm-phone'/></hostdev>"
EMPTY = f"<domain><uuid>{UUID}</uuid><devices/></domain>"


@pytest.fixture
def trial(tmp_path, monkeypatch):
    native = SimpleNamespace(
        VIR_DOMAIN_RUNNING=1,
        VIR_DOMAIN_RUNNING_RESTORED=3,
        VIR_DOMAIN_XML_INACTIVE=2,
        VIR_DOMAIN_AFFECT_LIVE=1,
        libvirtError=OSError,
    )
    monkeypatch.setitem(sys.modules, "libvirt", native)
    monkeypatch.setattr(power.time, "sleep", lambda _: None)
    owned = dict(installed=True, ids=dict(domain=UUID, network="net-id"), identity=["machine", "net"])
    for filename, values in {
        "ownership": owned,
        "phone": dict(vm_uuid=UUID, usb_serial="TEST", unix_user="river"),
        "backup": dict(vm_uuid=UUID, destination=str(tmp_path)),
    }.items():
        (tmp_path / f"{filename}.json").write_text(json.dumps(values))

    conn = Mock()
    vm = conn.lookupByUUIDString.return_value
    vm.name.return_value = "machine"
    vm.UUIDString.return_value = UUID
    vm.state.return_value = (1, 0)
    vm.isActive.return_value = True
    vm.hasManagedSaveImage.return_value = False
    vm.managedSaveGetXMLDesc.return_value = EMPTY
    network = conn.networkLookupByUUIDString.return_value
    network.name.return_value = "net"
    network.isActive.return_value = False
    events = []

    def xml(flags):
        return EMPTY if flags or not vm.phone else EMPTY.replace("<devices/>", f"<devices>{PHONE}</devices>")

    def detach(alias, flags):
        assert alias == "ua-agent-vm-phone" and flags == native.VIR_DOMAIN_AFFECT_LIVE
        vm.phone = False
        events.append("detach")

    def save(flags):
        assert not vm.phone
        events.append("save")
        vm.isActive.return_value = False
        vm.hasManagedSaveImage.return_value = True

    def start():
        events.append("start")
        vm.state.return_value = (native.VIR_DOMAIN_RUNNING, vm.reason)
        vm.isActive.return_value = True
        vm.hasManagedSaveImage.return_value = False

    def reconcile(args, **kwargs):
        assert args[1:] == ["reconcile", "--config", str(tmp_path / "phone.json")]
        with (tmp_path / "phone.json").open() as phone:
            with pytest.raises(BlockingIOError):
                fcntl.flock(phone, fcntl.LOCK_EX | fcntl.LOCK_NB)
        vm.phone = vm.connected
        events.append("reconcile")

    def agent(domain, operation, **kwargs):
        events.append(operation)
        if operation == "guest-exec":
            assert kwargs["path"] == "/usr/sbin/runuser"
            assert kwargs["arg"] == [
                "-u",
                "river",
                "--",
                "/usr/bin/timeout",
                "15",
                "/usr/bin/adb",
                "-s",
                "TEST",
                "wait-for-device",
                "shell",
                "true",
            ]
            return {"pid": 42}
        if operation == "guest-exec-status":
            assert kwargs == {"pid": 42}
            return {"exited": True, "exitcode": vm.adb}
        if operation == "guest-get-time":
            return time.time_ns() - vm.lag

    vm.phone = vm.connected = True
    vm.reason = native.VIR_DOMAIN_RUNNING_RESTORED
    vm.adb = vm.lag = 0
    vm.XMLDesc.side_effect = xml
    vm.detachDeviceAlias.side_effect = detach
    vm.managedSave.side_effect = save
    vm.create.side_effect = start
    network.create.side_effect = lambda: events.append("network")
    monkeypatch.setattr(power, "agent", agent)
    monkeypatch.setattr(power.subprocess, "run", reconcile)

    def run(action):
        power.operate(conn, action, tmp_path, Path("reconcile"))

    return SimpleNamespace(run=run, conn=conn, vm=vm, events=events)


def test_save_resume_reminds_operator_without_sending_or_storing_a_notice(trial, tmp_path, capsys):
    files = set(tmp_path.glob("*.json"))
    trial.run("suspend")
    trial.conn.lookupByUUIDString.assert_called_once_with(UUID)
    trial.conn.networkLookupByUUIDString.assert_called_once_with("net-id")
    with pytest.raises(RuntimeError, match="running guest"):
        trial.run("suspend")
    assert set(tmp_path.glob("*.json")) == files
    assert "send the agent" not in capsys.readouterr().out
    trial.run("resume")
    assert trial.events == [
        "detach",
        "save",
        "network",
        "start",
        "guest-ping",
        "guest-set-time",
        "guest-get-time",
        "reconcile",
        "guest-exec",
        "guest-exec-status",
    ]
    assert (
        "Please send the agent a message saying the VM has resumed from suspension."
        in capsys.readouterr().out
    )
    assert set(tmp_path.glob("*.json")) == files


@pytest.mark.parametrize("connected", [True, False])
def test_unavailable_phone_still_prints_reminder(trial, capsys, connected):
    trial.run("suspend")
    trial.vm.connected = connected
    trial.vm.adb = 124
    trial.run("resume")
    result = capsys.readouterr()
    assert "send the agent a message" in result.out
    if connected:
        assert "ADB authorization" in result.err
    else:
        assert "Phone absent" in result.out and "guest-exec" not in trial.events


@pytest.mark.parametrize("problem", ["lost", "usb", "uuid", "manual"])
def test_never_cold_boot_or_adopt_unexpected_save(trial, problem, capsys):
    trial.run("suspend")
    if problem == "lost":
        trial.vm.hasManagedSaveImage.return_value = False
    if problem == "usb":
        trial.vm.managedSaveGetXMLDesc.return_value = EMPTY.replace(
            "<devices/>", f"<devices>{PHONE}</devices>"
        )
    if problem == "uuid":
        trial.vm.managedSaveGetXMLDesc.return_value = EMPTY.replace(UUID, OTHER_UUID)
    if problem == "manual":
        trial.vm.isActive.return_value = True
    with pytest.raises(RuntimeError):
        trial.run("resume")
    trial.vm.create.assert_not_called()
    trial.vm.managedSaveRemove.assert_not_called()
    assert "send the agent" not in capsys.readouterr().out


@pytest.mark.parametrize("reason", [0, 1, 5])
def test_unconfirmed_restore_stops_before_guest_changes(trial, reason):
    trial.run("suspend")
    trial.vm.reason = reason
    for _ in range(2):
        with pytest.raises(RuntimeError, match="did not confirm"):
            trial.run("resume")
    assert trial.events == ["detach", "save", "network", "start"]
    trial.vm.create.assert_called_once()


def test_failed_clock_recovery_is_retryable(trial, capsys):
    trial.run("suspend")
    trial.vm.lag = 3_000_000_000
    with pytest.raises(RuntimeError, match="clock"):
        trial.run("resume")
    assert "send the agent" not in capsys.readouterr().out
    trial.vm.lag = 0
    trial.run("resume")
    trial.vm.create.assert_called_once()
    assert "send the agent" in capsys.readouterr().out


def test_interrupted_start_checks_save_again(trial):
    trial.run("suspend")
    start = trial.vm.create.side_effect
    trial.vm.create.side_effect = OSError("interrupted")
    with pytest.raises(OSError):
        trial.run("resume")
    trial.vm.create.side_effect = start
    trial.vm.hasManagedSaveImage.return_value = False
    with pytest.raises(RuntimeError, match="No managed save"):
        trial.run("resume")
    trial.vm.create.assert_called_once()
    trial.vm.hasManagedSaveImage.return_value = True
    trial.run("resume")
    assert trial.vm.create.call_count == 2


def test_failure_restores_phone(trial):
    trial.vm.managedSave.side_effect = OSError("no space")
    with pytest.raises(OSError, match="no space"):
        trial.run("suspend")
    assert trial.events == ["detach", "reconcile", "guest-exec", "guest-exec-status"]


def test_backup_lock_and_identity_guard(trial, tmp_path):
    with (tmp_path / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            trial.run("suspend")
    (tmp_path / "phone.json").write_text(json.dumps({"vm_uuid": OTHER_UUID}))
    with pytest.raises(RuntimeError, match="identities"):
        trial.run("suspend")
    assert not trial.events


def test_stuck_detach_prevents_save(trial):
    trial.vm.detachDeviceAlias.side_effect = None
    with pytest.raises(TimeoutError):
        trial.run("suspend")
    trial.vm.managedSave.assert_not_called()
