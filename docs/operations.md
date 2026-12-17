# Operations

## Prepare the Framework

Use one deployment on a KVM-capable Framework. Run Ansible as the owner with
sudo available. The host role installs prerequisites and leaves system-wide
upgrades to the owner. Use a clean, committed checkout. Provisioning exports
the runtime from that commit and links to it in the welcome. Ensure the
commit is available at the configured public GitHub URL before activation.

Copy [deployment.example.yaml](../deployment.example.yaml) to
`../deployment.local.yaml` relative to the repository root. Set all null
fields and protect this file and `../.env` with mode 0600. Set
`FIREWORKS_API_KEY`, `BRAVE_API_KEY`, `KAGI_API_KEY`, `GMAIL_APP_PASSWORD`
and `BITWARDEN_MASTER_PASSWORD` in the dotenv file. Ansible parses it without
shell evaluation. Keep debug and diff logging off.

- Set `deployment.owner_user` to the guest SSH administrator, `unix_user` to
  the separate desktop administrator and `session_name` to the designated
  Standard session. Use the public HTTPS repository URL without a trailing
  slash for `deployment.repository_url`.
- For older private inputs, add the owner login, repository URL and model
  section. Copy the new dated image URL, digest, 12 vCPUs and 250 GiB capacity
  together from the example. Leave `activation.verified` false for installation.
- Use dedicated paths outside sync storage. Set `host.ssh_private_key` to an
  absolute path and `ssh_public_key_file` to that path plus `.pub`. A missing
  pair is generated without a passphrase. Load a protected existing P-384 key
  in an SSH agent first. Reserve the adjacent `.config` and `.known_hosts` files.
- Use a dedicated VM directory such as `/var/lib/libvirt/images/agent-vm` and
  separate backup destination such as `/var/lib/agent-vm-backups`. Budget for
  three backups, an in-progress replacement and a temporary live disk copy.
  Never point these settings at shared directories.
- Set `phone.usb_serial` using `python3 host/discover.py`. Attach the phone in
  USB debugging mode with tethering off. Isolate its Wi-Fi from the LAN and
  router management over both IP families.
- Inspect `ip -j address` and `ip -j route show table all`. Add public host and
  router addresses, including hairpin aliases, to `network.protected_cidrs`.
  Verify the selected bridge, subnet and static lease are available.

The host reserves project resources in `/etc/agent-vm/ownership.json`.
Existing installations without this record cannot be adopted or torn down
automatically. Preserve the old disk, keys and backups and resolve conflicting
legacy definitions and files under separate owner review before replacement.
Never fabricate ownership records to bypass a refusal.

## Install

From the repository root, run the [development checks](../README.md) and then
run the playbooks from `ansible/` so its configuration and filters are active.

```sh
cd ansible
../.venv/bin/ansible-playbook -i localhost, provision.yaml --ask-become-pass
```

The host verifies Canonical's signed manifest with the installed cloud image
keyring and checks the downloaded image against the pinned digest. When
changing releases, update the dated URL and SHA256 together. Cloud-init creates
the owner and starts QEMU Guest Agent. The host enrolls the SSH host key before
connecting. A new group membership may require logging out and back in.

The guest installation upgrades Ubuntu, checks unattended security updates and
reboots if required. It starts LightDM, Brave and DSH. It stops before the
welcome and watchdogs regardless of the verification flag. Retry an interrupted
initial install with the same playbook and inputs. It can start the VM.
Completed installations are protected from routine guest reinstallation.

## Access and acceptance

Use `virt-viewer --connect qemu:///system VM_NAME` or virt-manager locally.
Connect as the owner with `ssh -F KEY_PATH.config GUEST_IP`. Inside the desktop
use Wint's terminal. The DSH URL in `journalctl --user -u dsh.service` grants
access. Keep it private and keep ports 3080 and 9222 on guest loopback.

Before activation, check the following.

1. From the repository root, run
   `VM_ACCEPTANCE=1 uv run pytest -q tests/test_guest_acceptance.py`. Check
   SSH negotiation and downgrade refusal, host denial against a known listener,
   internet access, listeners, credential modes and the assigned devices.
   Inspect live filter rules and check LAN, VPN, router and phone isolation
   independently. Authorize the guest's ADB fingerprint on the phone and
   confirm `adb devices` works as Wint after a USB address change.
2. Confirm `systemctl is-enabled apt-daily-upgrade.timer` and
   `sudo unattended-upgrade --dry-run` succeed. Check the installed kernel
   and absence of `/var/run/reboot-required`. Confirm both watchdog timers are
   disabled before activation.
3. In a separate disposable Standard session with synthetic data, exercise
   streaming, a tool call, screenshot interpretation and `/compact` on the
   selected Fireworks model. Check actual behavior after compaction. Test
   desktop control through SPICE, the existing Brave profile, web search,
   local fetch, Kagi extraction, Office and PDF tools, and phone control.
   Verify the Bitwarden extension and CLI. Use the persistent terminal for
   login and read the private password file directly with the CLI. Keep
   verification challenges in that terminal. Avoid printing secrets.
4. Exercise each backup schedule twice and check failure preserves its previous
   copy. Verify a live backup thaws the guest, a stopped backup leaves it off
   and read-only inspection can see the saved workspace. Check the backup
   directory is owner-only. Test host maintenance in both power states.
5. Remove test sessions and check that the designated session name is free or
   already refers to the intended Standard session.

Additional opt-in tests use disposable local resources. Set `SSH_INTEGRATION=1`
and optionally `SSH_TEST_SSHD` for the loopback SSH test. Set
`LIBVIRT_INTEGRATION=1 BACKUP_INTEGRATION=1` for temporary inactive definitions
and a synthetic disk. Run these with `uv run pytest -q`.

## Activate once

After acceptance set `activation.verified: true` in the private file. From
`ansible/` run the following command.

```sh
../.venv/bin/ansible-playbook -i localhost, activate.yaml
```

Retry this command if interrupted. The same welcome request ID is reused.
The guest marker `/var/lib/agent-vm/activated` is written after both timers
start. Subsequent runs leave Wint's choices alone. Acknowledged messages can
be lost during shutdown. See [delivery observations](architecture.md#activation-and-delivery)
and check Gmail directly after downtime.

Wint's scripts are in `~/agent-vm/runtime/bootstrap/`, private settings in
`~/.config/SESSION_NAME/`, DSH credentials in `~/.dsh/.credentials.yaml` and
mail receipts in `~/.local/state/agent-vm/delivery.sqlite3`. The Bitwarden
password is `~/.config/SESSION_NAME/bitwarden-master-password`. As Wint, edit
units in `~/.config/systemd/user/` and reload the user manager after edits.

```sh
systemctl --user status dsh.service brave-agent.service agent-idle.timer agent-email.timer
journalctl --user -u dsh.service -u agent-idle.service -u agent-email.service
systemctl --user disable --now agent-idle.timer
systemctl --user disable --now agent-email.timer
systemctl --user daemon-reload
```

## Maintain the host

Use `virsh -c qemu:///system shutdown VM_NAME` for maintenance and wait for
`virsh -c qemu:///system domstate VM_NAME` to report shut off. To start
deliberately use `virsh -c qemu:///system start VM_NAME`. Ordinary shutdown
discards running processes. The [temporary stop trials](suspend-trials.md)
are still pending.

From `ansible/`, run the host playbook after changing hardware, network
policy, phone handling, backup schedules or host programs.

```sh
../.venv/bin/ansible-playbook -i localhost, maintain-host.yaml --ask-become-pass
```

This playbook never starts or stops the domain or connects to the guest.
It refuses changes with a managed save and flags hardware or topology changes
that need shutdown. Keep the enrolled IP and resource identities stable.
For growth, back up first, shut down, increase `host.disk_gib`, run maintenance,
then check partition and filesystem sizes inside the guest after boot. Expand
them as needed. Shrinking is refused. Recheck connectivity after changing
routes. To retry phone discovery, run
`sudo systemctl start agent-vm-phone-reattach.service`.

## Back up and inspect offline

Persistent Framework timers maintain one verified copy each in `daily/`,
`weekly/` and `monthly/`. Jobs serialize and allow five minutes of jitter.
Avoid startup, teardown or disk changes during a stopped backup. Treat all
copies as sensitive. From the repository root, inspect a retained copy with
the following commands, substituting your private destination.

```sh
systemctl list-timers 'agent-vm-backup-*'
sudo systemctl start agent-vm-backup@daily.service
sudo journalctl -u agent-vm-backup@daily.service
sudo python3 host/inspection.py /var/lib/agent-vm-backups/daily
```

The inspection command verifies the manifest and opens the disk read-only
with guestfish. Use `ls /home` and `exit` at its prompt. No restored domain
is defined or booted. Exit promptly to release the backup rotation lock.

## Deliberate return to service

Stop the original and disable its backup timers. Prepare a stopped replacement
in a fresh private directory with
`sudo python3 host/restore.py BACKUP NEW_DIRECTORY --name NEW_NAME --connected`.
The command leaves the definition in `NEW_DIRECTORY/domain.xml`. Review the
network and filter, refresh the phone address and check SSH enrollment before
any explicit return to service. Never connect two copies with the same
identity. A restored domain has a new UUID and needs separate ownership review.
The initial installer must never be run against the restored guest.

## Teardown

Shut down cleanly first. Specify both `teardown_scope` and `disk_action`.
The example keeps the disk and leaves Framework infrastructure for replacement.

```sh
../.venv/bin/ansible-playbook -i localhost, teardown-host.yaml --ask-become-pass -e teardown_scope=vm -e disk_action=retain
```

The retained disk is renamed to `retained-UUID.qcow2` beside the old disk.
Backup timers stop until replacement. Use `teardown_scope=all` to remove the
project network, filter, systemd units, USB rule, generated SSH configuration
and installed helpers too. Only `disk_action=delete` deletes the working disk.
Historical backups, previously retained disks, dedicated keys and shared
packages remain. Archive any historical slots you want to keep before starting
a replacement that uses the same rotating backup destination.
