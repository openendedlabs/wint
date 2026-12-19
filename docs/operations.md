# Operations

The commands below are examples. Substitute values from your own
`deployment.local.yaml` for these placeholders.

| Placeholder | Configuration field |
| --- | --- |
| `VM_NAME` | `host.vm_name` |
| `KEY_PATH` | `host.ssh_private_key` |
| `GUEST_IP` | `network.guest_ip` |
| `SESSION_NAME` | `deployment.session_name` |
| `BACKUP_DIR` | `backup.destination` |

The playbooks use `agent-vm` in service names, commands and installation
paths regardless of the VM name you choose.

## Prepare the accounts and phone

Give Wint its own accounts. Invite it as a collaborator on projects you
want to share. Keep billing and payment details under your control.

1. Create a Gmail mailbox for Wint. For example, Google Workspace lets
   you administer the account. Enable two-step verification and generate
   an app password for the email watcher (`GMAIL_APP_PASSWORD`).
2. Set up a factory-reset Android phone with a SIM. Connect it to an
   isolated guest Wi-Fi network with internet access and sign in with
   Wint's Google account. Enable USB debugging, leave tethering off and
   connect the phone to the Ubuntu host by USB.
3. Create a separate Bitwarden account for Wint using its email address.
   Create a Bitwarden organization and give Wint access to a shared vault.
   Set aside Wint's master password for `BITWARDEN_MASTER_PASSWORD`.
4. The supplied harness uses Fireworks, Brave Search and Kagi.
   Create accounts with all three and set spending limits.
   Generate a Fireworks service account key with the Inference User role
   (`FIREWORKS_API_KEY`), a Brave Search API key (`BRAVE_API_KEY`) and
   a Kagi key for web extraction (`KAGI_API_KEY`).

## Prepare the host

Use one deployment per KVM-capable Ubuntu host. Run Ansible on that host
as the owner with sudo available. The host role installs prerequisites and
leaves system-wide upgrades to the owner. Use a clean, committed checkout.
Provisioning exports the runtime from that commit and records its hash in
the welcome note.

In the repository root, copy [deployment.example.yaml](../deployment.example.yaml)
to `deployment.local.yaml`. Fill the required fields and review every
example value. Ansible reads the local file without inheriting missing
settings from the example.

Git ignores `deployment.local.yaml` and `.env`. Protect both files with mode 0600. Put
the five credentials listed above in `.env`. Ansible parses it without shell
evaluation. Keep debug and diff logging off.

- Set `agent.name` and `agent.nickname` for personal references. Set
  `deployment.owner_user` to the guest SSH administrator, `unix_user` to
  the separate desktop administrator and `session_name` to the designated
  Standard session.
- Leave `deployment.repository_url` unset until the commit is public. To
  include links in the welcome note, set the HTTPS GitHub repository URL
  without a trailing slash before provisioning.
- Choose `host.memory_mib` (MiB), `host.vcpus` and `host.disk_gib` (GiB)
  to fit the workload and leave resources for the host. Allow space for
  the disk to grow to its full capacity and for a suspended VM's memory.
- The installer requires `model.provider` to be `fireworks`. Choose a
  `model.id` that supports screenshots and tool calls and is available
  to your account. Set `activation.verified` to `false` for installation.
- Use dedicated paths outside sync storage. Set `host.ssh_private_key` to an
  absolute path and `ssh_public_key_file` to that path plus `.pub`. A missing
  pair is generated without a passphrase. Load a protected existing P-384 key
  in an SSH agent first. Reserve the adjacent `.config` and `.known_hosts` files.
- Set `host.disk_dir` and `backup.destination` to separate, dedicated
  directories, for example `/srv/example/guest` and `/srv/example/backups`.
  Choose the daily, weekly and monthly schedules under `backup`. Budget
  for three backups and one replacement on the same filesystem. A separate
  backup filesystem also needs temporary space on the working volume.
  Never point these settings at shared directories.
- Set `phone.usb_serial` using `python3 host/discover.py`. Verify that
  the phone cannot reach the LAN or router management over IPv4 or IPv6
  from its guest Wi-Fi network.
- Inspect `ip -j address` and `ip -j route show table all`. Add public host and
  router addresses, including hairpin aliases, to `network.protected_cidrs`.
  Verify the selected bridge, subnet and static lease are available.

The host reserves project resources in `/etc/agent-vm/ownership.json`.
Existing installations without this record cannot be adopted or torn down
automatically. Preserve the old disk, keys and backups and resolve conflicting
legacy definitions and files under separate owner review before replacement.
Never fabricate ownership records to bypass a refusal.

## Install

From the repository root, install the controller and acceptance test dependencies.
Run playbooks from `ansible/` so its configuration and filters are active.

```sh
uv sync --locked --group test --python 3.12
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
welcome and watchdogs. Provisioning requires `activation.verified: false` so
a previous acceptance cannot carry over to a fresh VM. Retry an interrupted
initial install with the same playbook and inputs. It can start the VM.
If the guest finished installation before the host recorded completion,
the retry checks the installed session name, skips guest installation and
updates the host record. A different session name stops the retry.
Once the host records completion, it refuses further provisioning.

## Access and acceptance

Use `virt-viewer --connect qemu:///system VM_NAME` or virt-manager locally.
Connect as the owner with `ssh -F KEY_PATH.config GUEST_IP`. Inside the desktop
use the agent's terminal. The DSH URL in `journalctl --user -u dsh.service` grants
access. Keep it private and keep ports 3080 and 9222 on guest loopback.

Before activation, connect the phone and authorize the guest's ADB key on it.
Run the acceptance checks against the installed VM from the repository root.

```sh
VM_ACCEPTANCE=1 .venv/bin/pytest -q tests/test_guest_acceptance.py
```

Finish the checks that depend on your network, accounts and hardware.

1. Inspect the live filter rules and verify LAN, VPN, router and phone
   isolation. Check the running guest kernel and confirm both watchdog
   timers are disabled.
2. In a disposable Standard session, use synthetic data to check tool calls,
   screenshot interpretation and context after `/compact` on the configured
   Fireworks model. Verify desktop and phone control, the Brave profile,
   search, local fetch, Kagi extraction, Office and PDF tools.
3. Verify the Bitwarden extension and CLI. Use the persistent terminal for
   login and verification challenges. Have the CLI read the private password
   file directly. Avoid printing secrets.
4. [Back up the running VM and inspect the copy](#back-up-and-inspect-offline).
   Confirm the guest filesystem thaws, the copy contains the expected
   workspace and only the owner can access the backup directory.
5. Remove test sessions and check that the designated session name is free or
   already refers to the intended Standard session.

## Activate once

After acceptance set `activation.verified: true` in the private file. From
`ansible/` run the following command.

```sh
../.venv/bin/ansible-playbook -i localhost, activate.yaml
```

Retry this command if interrupted. The same welcome request ID is reused.
The guest marker `/var/lib/agent-vm/activated` is written after both timers
start. Subsequent runs leave the agent's choices alone.

Check Gmail directly after downtime. The mail watcher can record a receipt
before DSH saves the message. A shutdown in that interval can lose the
notification and the receipt will prevent redelivery.

The agent's scripts are in `~/agent-vm/runtime/bootstrap/`, private settings in
`~/.config/SESSION_NAME/`, DSH credentials in `~/.dsh/.credentials.yaml` and
mail receipts in `~/.local/state/agent-vm/delivery.sqlite3`. The Bitwarden
password is `~/.config/SESSION_NAME/bitwarden-master-password`. As the agent, edit
units in `~/.config/systemd/user/` and reload the user manager after edits.

```sh
systemctl --user status dsh.service brave-agent.service agent-idle.timer agent-email.timer
journalctl --user -u dsh.service -u agent-idle.service -u agent-email.service
systemctl --user disable --now agent-idle.timer
systemctl --user disable --now agent-email.timer
systemctl --user daemon-reload
```

## Suspend and resume

Provisioning installs the helper on the host. For an existing installation,
run the [host maintenance playbook](#maintain-the-host) once to install it.
Allow enough free space for the guest's RAM on the libvirt save filesystem.
Keep the save private. It contains credentials and is separate from disk backups.

To free the host's RAM and CPUs while preserving a running desktop, run

```sh
sudo agent-vm-power suspend
```

Wait for confirmation before restarting the host. Leave the phone plugged
in if convenient. A scheduled backup can still copy the disk while saved.
When ready, including after a host restart, run

```sh
sudo agent-vm-power resume
```

After a successful resume, **send the agent a message** in the conversation
you want to continue. The command prints a reminder and sends nothing to
DSH. You can use this wording.

> The VM has resumed from suspension. While suspended, your execution was
> paused, but time continued to pass in the outside world. This may affect
> your understanding of the current situation.

The helper reads the VM identity from `/etc/agent-vm/ownership.json`.
Check the managed save location on your host, for example
`/var/lib/libvirt/qemu/save/`. To list VMs with a managed save, run

```sh
virsh -c qemu:///system list --all --with-managed-save
```

Use the helper for both steps. Starting a saved VM with virt-manager or
`virsh start` bypasses the helper's clock correction and reminder. The
helper starts the dedicated network if necessary, confirms libvirt reports
a restored VM, synchronizes its clock and reattaches the phone if present.
Unlock the phone and approve the guest ADB key if prompted. An ADB warning
leaves the VM usable. Check `adb devices` as the desktop user and retry
phone discovery if needed.

If a backup or inspection holds the lock, retry after it finishes. If clock
correction fails, leave the guest running and repeat the resume command.
While libvirt reports `running (restored)`, the helper can repeat clock and
phone checks without starting the VM again. It prints the reminder again
even if you already sent the message.

If the saved image is missing or incompatible, or libvirt cannot confirm
a restore, inspect `virsh -c qemu:///system domstate VM_NAME --reason`.
Preserve the disk and any managed save for inspection. The helper never
deletes a save to force a cold boot. Cold booting loses in-memory work.

## Maintain the host

Use `virsh -c qemu:///system shutdown VM_NAME` for maintenance and wait for
`virsh -c qemu:///system domstate VM_NAME` to report shut off. To start
after a clean shutdown use `virsh -c qemu:///system start VM_NAME`.
Ordinary shutdown discards running processes. Resume a saved VM and shut
it down cleanly before changing virtual hardware or updating the hypervisor.

From `ansible/`, run the host playbook after changing hardware, network
policy, phone handling, backup schedules or host programs.

```sh
../.venv/bin/ansible-playbook -i localhost, maintain-host.yaml --ask-become-pass
```

When upgrading a deployment with a saved USB assignment, shut down the VM
and run this playbook before the next start. This removes the old assignment
even if the phone is absent. Installing or changing the startup hook in
`/etc/libvirt/hooks/qemu.d/` restarts the host's `libvirtd` service so it
discovers the hook.

This playbook never starts or stops the domain or connects to the guest.
It refuses changes with a managed save and flags hardware or topology changes
that need shutdown. Keep the VM name, network name, disk directory and key
path stable.
For growth, back up first, shut down, increase `host.disk_gib`, run maintenance,
then check partition and filesystem sizes inside the guest after boot. Expand
them as needed. Shrinking is refused. Recheck connectivity after changing
routes. To retry phone discovery, run
`sudo systemctl start agent-vm-phone-reattach.service`.

## Update runtime dependencies

Review the [runtime pins](../runtime/package.json) before
changing the guest runtime. To check a fresh npm resolution, copy
`runtime/package.json` and the plugin workspaces into an empty directory,
preserving their relative paths. Leave out `node_modules` and the lockfile.
Run these commands in the copy.

```sh
npm install --package-lock-only --ignore-scripts
npm ci --ignore-scripts
```

Compare resolved versions and integrity hashes with the committed lockfile,
allowing for npm hoisting. Check native addon compatibility on the target
platform. Run the [DSH integration tests](../tests/test_dsh_integration.py)
on the target Node.js release before removing compatibility pins. Check archive
round trips, the Bitwarden CLI and MCP tools, especially across major
versions of tar. Review the [Brave fork](../runtime/plugins/brave-search/REVIEW.md)
when changing its code or credentials API.

Keep the controller and guest Python locks independent. Run `uv lock` from
the corresponding project directory. The guest uses both the extraction
and office dependency groups.

## Back up and inspect offline

Persistent systemd timers on the host keep one verified copy each in `daily/`,
`weekly/` and `monthly/`. Jobs serialize and allow five minutes of jitter.
Avoid startup, teardown or disk changes during a stopped backup. Treat all
copies as sensitive. From the repository root, inspect a retained copy with
the following commands, substituting your private destination.

```sh
systemctl list-timers 'agent-vm-backup-*'
sudo systemctl start agent-vm-backup@daily.service
sudo journalctl -u agent-vm-backup@daily.service
sudo python3 host/inspection.py BACKUP_DIR/daily
```

The inspection command verifies the manifest and opens the disk read-only
with guestfish. Use `ls /home` and `exit` at its prompt. No restored domain
is defined or booted. Exit promptly to release the backup rotation lock.

Each copy also contains the domain, network and filter XML, NoCloud seed
and SHA256 manifest. Keep them together for a deliberate return to service
later. If all copies share a drive, a single drive failure can destroy them.

## Reset the deployment

This permanently deletes the working disk and all of the agent's current
state on it. Check the latest backup first. If RAM was saved, resume the
VM and shut it down cleanly. Wait for the VM to stop. From `ansible/` run

```sh
../.venv/bin/ansible-playbook -i localhost, teardown-host.yaml --ask-become-pass
```

Check the displayed VM and disk path and type `DELETE` once to proceed.
Ansible stops the project's timers and services, removes the VM, media,
network, filter, phone rules, helpers and generated SSH files, then deletes
the ownership record. No guest login is needed. The same command handles
interrupted installations and can be retried after partial removal. A VM
that failed to launch can be reset directly. A forced stop or crash requires
a restart followed by a clean shutdown.
If ownership is uncertain or another VM uses a resource, resolve the conflict
before retrying.

Backups, previously retained disks, the SSH key pair, private deployment
inputs and shared packages remain. Archive any backup slots you want to keep
before the new installation resumes rotation. Set `activation.verified` back
to false, run `provision.yaml` again with the same names and paths, repeat
acceptance, then activate the new agent.
