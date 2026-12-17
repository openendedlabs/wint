# Operations

## Prepare and provision

Work from this repository on the Framework with KVM enabled. Close heavy host
applications; do not size the VM against swap. Source changes can be tested
without a VM, but activation requires the physical checks below.

Copy `deployment.example.yaml` outside the repository (normally
`../deployment.local.yaml`) and supply every required input. Keep its mode 0600.
Keep the five named secrets in the existing `../.env`, also mode 0600. Do not
source that file, enable Ansible debug logging, run `--diff`, or commit rendered
configuration. Disk and backup paths must be outside synchronized storage;
sensible locations are `/var/lib/libvirt/images/agent-vm` and
`/var/lib/agent-vm-backups`. Budget space for all three retained copies and a
replacement. The cloud image must be Ubuntu 26.04 amd64.

Set `host.ssh_private_key` to a dedicated key path outside synchronized storage,
and `host.ssh_public_key_file` to that path plus `.pub`. The role generates a
P-384 pair if absent, never overwrites an existing key, and rejects other key
types/curves. New deployment keys have mode 0600 and no passphrase for unattended
local provisioning. An existing passphrase-protected P-384 pair can be used if
you load it into your SSH agent first. The private key remains on the Framework.
The role writes a VM-specific client configuration beside it as `KEY_PATH.config`;
your general SSH keys and configuration are independent.

Verify the cloud-image checksum manifest before using its SHA256:

```sh
curl -fLO https://cloud-images.ubuntu.com/releases/26.04/release/SHA256SUMS
curl -fLO https://cloud-images.ubuntu.com/releases/26.04/release/SHA256SUMS.gpg
gpgv --keyring /usr/share/keyrings/ubuntu-cloudimage-keyring.gpg SHA256SUMS.gpg SHA256SUMS
```

Select the `ubuntu-26.04-server-cloudimg-amd64.img` line and store that checksum
with the image URL in private deployment inputs. A moved release image then
fails closed. Choose a dated URL when keeping the artifact long term.

Discover USB identities with `python3 ansible/roles/host/files/discover.py`.
The `serial` beside the phone's label is `phone.usb_serial`. Do not select a
camera, fingerprint reader or root hub. Turn off USB tethering and put the phone
on isolated guest Wi-Fi. Plug it in with USB debugging enabled. The role resolves
the serial into its current bus/device address and refuses USB network interfaces.

Inspect `ip -j address` and `ip -j route show table all`. Public host/router
management addresses and hairpin aliases must appear in
`network.protected_cidrs`; ordinary private LAN/VPN routes are already excluded.
Use one deployment set rather than per-application exceptions. Router guest
isolation must separately block phone-to-LAN and router administration over both
address families. These properties cannot be inferred from a failed curl.
Filter updates apply through libvirt's live lifecycle. Changes to the NAT
bridge, gateway or DHCP configuration update its persistent definition; plan
a network restart with the VM stopped before relying on changed topology.

```sh
uv sync --locked --group test --python 3.12
uv run ansible-galaxy collection install -r ansible/requirements.yaml
cd ansible
../.venv/bin/ansible-playbook -i localhost, site.yaml --ask-become-pass
```

The first run installs host packages, defines the filtered VM and starts it for
provisioning. Sign out and back in once if the host owner just gained libvirt/kvm
group membership. Host key checking remains enabled. The role obtains the guest's public SSH
P-384 host key through QEMU Guest Agent and enrolls it through that trusted hypervisor
path before connecting. Existing stopped VMs are not started
by reprovision: start them deliberately first. To retry an interrupted initial
provisioning run with an existing disk, add `-e start_vm_for_provisioning=true`
to the playbook command. This explicitly permits starting that VM without
recreating its disk, seed, or keys. SPICE uses a libvirt-managed local Unix socket;
QEMU does not need write access to the disk directory.
`activation.verified: false`
installs and runs DSH/Brave for checks without delivering the real welcome or
starting the two watchdogs. No inference is needed until you open a test session.

Use the VM desktop to confirm Bitwarden's extension is actually installed.
Authorize the guest's ADB fingerprint on the unlocked phone, then run `adb devices`
inside the guest. The host's existing ADB authorization is not inherited.
Log in to `bw` through the harness's persistent terminal. Have the terminal read
the master password directly from its file and pass it to `bw` through a private
process environment or input; never `cat` it into a tool result. Keep the same
terminal open while retrieving and entering any email verification challenge.
Do not relocate the Google Workspace password from its existing vault item.

## Acceptance and activation

Before changing `activation.verified` to true:

1. Run `uv run pytest -q` and `npm test`. Run
   `DSH_INTEGRATION=1 uv run pytest -q tests/test_dsh_integration.py` for actual
   alpha.4 authentication, delivery, steering and restart behavior with synthetic
   inference. These tests use no real service credentials.
   With system libvirt access, run
   `LIBVIRT_INTEGRATION=1 uv run pytest -q tests/test_libvirt_integration.py`
   to check creation, configuration changes and repeated provisioning through
   the real Ansible tasks using disposable inactive definitions.
   `BACKUP_INTEGRATION=1 uv run pytest -q tests/test_backup_integration.py`
   tests all three retention slots, replacement failure and the stopped-VM path
   against a tiny synthetic disk and real inactive libvirt objects.
2. With the provisioned VM running, run
   `VM_ACCEPTANCE=1 uv run pytest -q tests/test_guest_acceptance.py`. Check the
   negotiated P-384 host/client authentication and hybrid key exchange; this
   test also requires rejection of classical-only exchange and Ed25519 host keys.
   Check the
   router's LAN/management/public/hairpin addresses and phone guest-Wi-Fi
   isolation independently. Prove denied connections have reachable responders
   from the host, and inspect live filter rules with `virsh nwfilter-dumpxml`
   and the host's firewall tools. Repeat after LAN/VPN topology changes.
3. In a disposable DSH session, use the exact Fireworks model to interpret a
   synthetic image and call tools. Confirm CUA and the SPICE viewer share the
   same desktop, Brave CDP controls the existing profile, terminal login survives
   a verification challenge, and PDF/Office tools read and create sample files.
   Try `web_search`, `web_fetch`, and independent `kagi_extract`; confirm useful
   errors and credential rotation. Exercise phone disconnect/reconnect without
   enabling USB tethering. Verify `bw` and its browser extension before proceeding.
4. Exercise daily/weekly/monthly backup twice, an interrupted/failed replacement,
   a live backup (VM stays running and filesystems thaw), and a stopped backup
   (VM stays stopped). Boot an isolated restore candidate and inspect the saved
   DSH sessions before accepting the backup path. Instructions follow below.
5. Reprovision once and confirm disk, machine token, session and credential modes
   survive. Disable a watchdog intentionally, reprovision again, and confirm it
   remains disabled. Remove disposable sessions once checks finish.

Set `activation.verified: true` only after these checks and rerun provisioning.
The real welcome is accepted once before timers start. The private
`~/.config/SESSION_NAME/activated` marker prevents reprovision from re-enabling disabled
watchdogs. Do not remove that marker to perform routine updates.

## Access, inspect and stop

Use `virt-viewer --connect qemu:///system VM_NAME` locally, or open the domain in
virt-manager. Connect using `ssh -F KEY_PATH.config GUEST_IP`, substituting
`host.ssh_private_key` for `KEY_PATH`. Ansible uses that same client policy.
It requires P-384 authentication and `sntrup761x25519-sha512@openssh.com`, which
the Framework's OpenSSH 9.6 supports. Both key exchange and authentication are
checked independently; P-384 authentication remains classical.
Open DSH in the guest browser using the entry URL from the guest's
`journalctl --user -u dsh.service`. That URL grants access: keep it private.
Do not forward ports 3080 or 9222. Later remote access should terminate on the
Framework, for example through Tailscale, followed by its local viewer/SSH.

Inside the guest:

```sh
systemctl --user status dsh.service agent-initialize.service agent-idle.timer agent-email.timer
journalctl --user -u dsh.service -u agent-idle.service -u agent-email.service
systemctl --user disable --now agent-idle.timer
systemctl --user disable --now agent-email.timer
systemctl --user disable --now agent-initialize.service
```

To stop everything in the guest, stop `dsh.service` and `brave-agent.service` too.
Service definitions are in `~/.config/systemd/user/`, inputs in `~/.config/SESSION_NAME/`,
and delivery receipts in `~/.local/state/agent-vm/`. Edit them as the guest account
and run `systemctl --user daemon-reload`. Ordinary `enable --now` reverses an
intentional disabling; Ansible does not do it for the watchdogs after activation.

From the Framework, use `virsh -c qemu:///system shutdown VM_NAME`, wait for
`domstate` to report shut off, and later use `virsh start VM_NAME`. Avoid forced
power-off for ordinary stops. A graceful stop still discards running processes;
durable session data and pending prompts survive.

USB bus/device numbers change after reconnection. The exact-serial udev rule
starts `agent-vm-phone-reattach.service`, which rediscovers the recorded phone,
rejects USB network interfaces, and refreshes its live and next-boot assignment
through libvirt. Guest enumeration can take a few seconds. A stopped VM stays
stopped; its assignment is prepared for the owner's next start.

On an already provisioned Framework, install or update only this hook from
`ansible/` with:

```sh
ANSIBLE_COLLECTIONS_PATH=/tmp/agent-vm-collections ../.venv/bin/ansible-playbook -i localhost, site.yaml --limit localhost --tags phone-reconnect --ask-become-pass
```

For a manual retry, run `sudo systemctl start agent-vm-phone-reattach.service`;
inspect its journal if it fails. Never add wildcard USB redirection. Reauthorize
ADB when the guest's own key changes. To disable automatic reattachment, remove
the exact-serial rule in `/etc/udev/rules.d/90-agent-vm-phone.rules` and reload
rules with `sudo udevadm control --reload-rules`.

## Back up and restore

Host timers run at 03:15 daily, Sunday 04:15 weekly, and the first of each month
at 05:15, in the deployment timezone, with up to five minutes of jitter. Missed
runs catch up. The script serializes overlapping schedules. `daily/`, `weekly/`
and `monthly/` each contain one complete copy. Filesystems are thawed immediately
after the live backup point is established; a service cleanup also attempts thaw.
Do not start a stopped VM during its offline backup.

```sh
sudo systemctl start agent-vm-backup@daily.service
sudo systemctl status agent-vm-backup@daily.service
sudo journalctl -u agent-vm-backup@daily.service
systemctl list-timers 'agent-vm-backup-*'
sudo systemctl disable --now agent-vm-backup-daily.timer
sudo systemctl disable --now agent-vm-backup-weekly.timer
sudo systemctl disable --now agent-vm-backup-monthly.timer
```

Each completed directory contains `disk.qcow2`, `domain.xml`, `network.xml`,
`filter.xml`, `seed.iso` and `manifest.json`. Treat the entire directory as a
credential store. The backup has no backing-file dependencies. Checksums and
`qemu-img check` verify the disk before replacing the previous schedule; boot
acceptance verifies more than those file checks can establish.

Prepare an isolated restore candidate, using a fresh path outside synchronized
storage. The helper verifies the retained copy and creates a new disk; it never
changes the original VM or retained backup:

```sh
sudo python3 backup/restore.py /var/lib/agent-vm-backups/daily /var/lib/libvirt/images/agent-vm-restore --name agent-vm-restore
sudo virsh -c qemu:///system define /var/lib/libvirt/images/agent-vm-restore/domain.xml
sudo virsh -c qemu:///system start agent-vm-restore
sudo virsh -c qemu:///system qemu-agent-command agent-vm-restore '{"execute":"guest-ping"}'
```

The candidate has no NIC or phone. View its desktop/console and inspect session
data through QEMU Guest Agent or its console. Shut down and undefine the candidate
after the boot test. Its disk is expendable; remove only that fresh restore path.

For actual replacement, stop the original VM and all backup timers first. Use
the helper's `--connected` option with a fresh name and path; it refuses if the
original is active. Review/redefine the saved network and NIC filter on a new
host, then reapply the current topology policy before starting the replacement.
Reconnect only the recorded phone; its saved bus/device address may be stale.
Keep only one connected copy because both contain the same agent identity,
MAC/IP, credentials and schedules. Update private deployment VM/disk inputs to
match the replacement before reprovisioning. Verify session data, mail retries,
and device/network boundaries, then re-enable backup timers. RAM and processes
are not restored.

## Update or replace software

The SSH policy is applied by NoCloud before the first SSH connection. For an
older VM created with the previous Ed25519 policy, changing the private key path
alone is insufficient: use its trusted console to install the new owner public
key, generate the P-384 host key, and apply `00-agent-vm.conf` before rerunning
provisioning. Keep existing access until a new connection succeeds. Do not
regenerate the seed or reset cloud-init on an existing agent disk to change SSH.

Back up first and test changes with synthetic inputs. Reprovision temporarily
stops active guest runtime units and restores their prior activity afterward;
existing enablement is preserved. If provisioning fails, leave the runtime stopped
until the problem is fixed or the known-good backup is restored. Update dependency locks
and explicit external pins in a branch; keep DSH's tag/commit and compatible
Cordis family together. Never run an unrestricted `npm audit fix --force` across
this prerelease integration. Review advisories and upstream fixes, retest the
real API, desktop and model, and retain the known-good backup for rollback.
The vendored Brave Search code has local provenance and review beside its source;
review credential destinations, redirects and logging again when changing it.
Behavioral edits to the system prompt require explicit approval for that edit.
