# Architecture

## Virtualization host

The host role manages a single libvirt deployment. It owns NoCloud, QEMU Guest
Agent, SSH enrollment, phone assignment, network policy and disk backups. Defaults
are 11 GiB RAM, 12 vCPUs and a standalone sparse 250 GiB qcow2 disk. Domain
autostart stays disabled. The private ownership record holds the resource names,
paths, libvirt UUIDs and an installation flag. Before publication the installer
marks the working disk and seed with a deployment-specific extended attribute.
Their filesystem must support user extended attributes. Reset checks those
markers and other VMs' storage and network references. The same read-only
inspection checks the running VM and its next-boot definition before SSH
enrollment and maintenance. Ansible checks disk capacity with `qemu-img`.
Only offline maintenance can change hardware or network topology.

An isolated NAT network admits gateway ARP, DHCP and DNS, owner-initiated SSH,
return traffic and public IPv4 egress. The NIC filter denies IPv6, unsolicited
inbound connections, special destinations, host addresses, local and VPN routes,
and configured public management or hairpin addresses. Refresh it when topology
changes. A router's public management address needs explicit configuration.

The persistent VM definition has no USB passthrough. On VM start, a libvirt
QEMU hook checks the domain UUID and queues a systemd oneshot without waiting
for it. A udev rule triggers the same service on phone connection and removal.
The service reads the VM UUID and USB serial from `/etc/agent-vm/phone.json`.
It looks up the running VM by UUID and checks the phone's current USB address
and interfaces. Only a single matching serial with tethering off is eligible
for live attachment. A missing phone leaves the VM usable without it.

The USB serial is reported by the device and can be spoofed. The phone needs
its own isolated Wi-Fi and guest ADB authorization. The VM filter cannot
protect the phone's separate network path.

The [power helper](../host/power.py) serializes temporary stops with phone
events and disk backups. It detaches the live phone before a libvirt managed
save. Libvirt owns the saved image. The helper selects the installed domain
from the ownership record, verifies the saved XML against its UUID and checks
for unexpected host devices. It requires libvirt to report a restored VM
before synchronizing the guest clock through QEMU Guest Agent to within one
second of host time. This checks how libvirt started the domain. It cannot
detect a later reboot inside the guest.

The helper runs the existing phone reconciler and checks ADB using the
guest account configured in `phone.json`. It prints a reminder for the
operator to message the agent manually. The helper has no DSH dependency
and keeps no separate suspension or retry record. Libvirt's
`running (restored)` state allows the operator to repeat clock and phone
recovery after an interruption.

The owner and Ansible use the same dedicated P-384 key. NoCloud generates a
P-384 host key in the guest. The controller reads the public key through QEMU
Guest Agent before enforcing strict SSH verification. The client offers only
supported [OpenSSH hybrids](https://www.openssh.org/pq.html) from the ML-KEM
and SNTRUP761 X25519 families. Authentication signatures remain classical.
SSH admits only the owner. Both accounts have sudo, so the separation identifies
ordinary activity and provides no security boundary between administrators.

## Guest

The agent role starts with verified owner SSH, sudo and Python. It upgrades
Ubuntu packages once, checks automated security updates, sets up the agent's local
account and installs the runtime. The agent controls the Xorg desktop and user
services. SPICE uses a local Unix socket with clipboard and file transfer off.
Brave uses one persistent profile. CDP and DSH listen on loopback only. No host
folders, USB redirection or shared clipboard are configured.

Every Standard session receives the private system prompt. Composition reads
the installed upstream preset and retains compaction, document, image and
coding tools. The machine-auth plugin gives a local token holder owner access
to the DSH API. Brave Search resolves its credential per call, Crawl4AI runs
locally, and Kagi extraction sends requested URLs to a separate hosted service.
The agent can read its own secrets. Avoid printing credentials in tool output.

The Pi adapter replaces the Fireworks catalog with the configured model. The
[1214 model](https://fireworks.ai/models/deepseek-ai/deepseek-v4p1-flash-1214)
uses a 1,040,000-token context, a 65,536-token output cap and high reasoning by
default. Review these settings when changing the model ID. DSH keeps history
locally and sends relevant history and inline images through
[Messages](https://docs.fireworks.ai/tools-sdks/anthropic-compatibility.md).
Message threads are disabled. The integration test checks the request path,
streaming, tool result, image encoding, history replay and compaction.
[Fireworks' retention policy](https://fireworks.ai/blog/what-zero-data-retention-means-at-fireworks)
allows account-specific prefix hashes and key-value caches for up to 24 hours
and retains operational metadata. Separate uploads would need their own review.

## Activation and delivery

Activation verifies the designated Standard session, submits the welcome with
a stable request ID, waits for acceptance, enables both user timers, then
records completion. DSH's native resumption handles ordinary boots. The idle
timer checks every minute for running sessions, pending input and cold inboxes.
Every 30 seconds the email timer checks the owner's mail and steers the
designated session even when busy. A local lock serializes the two timers.

SQLite tracks INBOX UIDVALIDITY and the last processed UID per mailbox.
A validity change resets the cursor and keeps receipts. Polls search from
the next UID and ignore repeated older results. The mailbox and full unsigned decimal
[Gmail message ID](https://developers.google.com/workspace/gmail/imap/imap-extensions)
identify each DSH request and SQLite receipt across UID changes. A receipt means
DSH acknowledged the request. Processing and durable storage can happen later.
IMAP or DSH errors stop the poll before the failed UID. The watcher skips
sender mismatches and undecodable messages without issuing receipts, logging
only the Gmail message ID and error class for malformed mail. The originals
remain in Gmail.

In synthetic Node 24.22.3 tests on unmodified DSH 0.2.3-alpha.4, a welcome
reached inference once. With the stream held open, two sends of the same
steering ID produced one queued item. After SIGTERM the email produced no
user message, even after retrying that ID. After an immediate SIGKILL the email
was absent on restart and a same-ID retry produced one message in the observed
run. Timing affects persistence. A watcher that already committed acceptance
will skip the message. Check Gmail itself after interruptions.

## Recovery

Host timers maintain one verified independent disk per schedule. Live backups
use a brief guest filesystem freeze around libvirt backup start. Stopped
backups never start the domain. QEMU writes into a temporary directory
beside the working disk. After the job finishes, the backup program restores
root-only permissions and moves the image into private staging. It converts
the image when crossing filesystems. QEMU never needs access to retained
copies. The program checks disk structure, independence and capacity, hashes
each file once, flushes the files and directory, then publishes atomically.
Inspection takes the same lock, verifies the stored hashes and opens the disk
in a read-only libguestfs appliance. Backups contain credentials and omit
RAM and running processes.

A backup trial used a disposable, networkless KVM domain with AppArmor
and DAC labels. QEMU had access to temporary staging and no access to the
owner-only history directory. Cancelling a live job left the previous file
intact. Libvirt returned a completed image to root with mode 0600. A second
job reused a test-owned target so the unprivileged test account could check
its structure and read back a known 32 MiB pattern after moving it. The trial
used a synthetic disk without a guest OS. Tests simulate disk exhaustion and
freeze failures. Verify actual guest freeze and thaw during acceptance.
