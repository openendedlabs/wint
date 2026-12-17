# Architecture

## Framework

The host role manages a single libvirt deployment. It owns NoCloud, QEMU Guest
Agent, SSH enrollment, phone assignment, network policy and disk backups. Defaults
are 11 GiB RAM, 12 vCPUs and a standalone sparse 250 GiB qcow2 disk. Domain
autostart stays disabled. The deployment reserves UUIDs and records applied
hardware in a root-private ownership file. A matching name alone cannot authorize
replacement or removal.

An isolated NAT network admits gateway ARP, DHCP and DNS, owner-initiated SSH,
return traffic and public IPv4 egress. The NIC filter denies IPv6, unsolicited
inbound connections, special destinations, host addresses, local and VPN routes,
and configured public management or hairpin addresses. Refresh it when topology
changes. A router's public management address needs explicit configuration.

Only the recorded phone serial is eligible. A udev rule triggers a oneshot that
checks the device again, rejects USB networking and updates the USB assignment
without starting the VM. The phone needs its own isolated Wi-Fi and guest ADB
authorization. The VM filter cannot protect the phone's separate network path.

The owner and Ansible use the same dedicated P-384 key. NoCloud generates a
P-384 host key in the guest. The controller reads the public key through QEMU
Guest Agent before enforcing strict SSH verification. The client offers only
supported [OpenSSH hybrids](https://www.openssh.org/pq.html) from the ML-KEM
and SNTRUP761 X25519 families. Authentication signatures remain classical.
SSH admits only the owner. Both accounts have sudo, so the separation identifies
ordinary activity and provides no security boundary between administrators.

## Guest

The Wint role starts with verified owner SSH, sudo and Python. It upgrades
Ubuntu packages once, checks automated security updates, sets up Wint's local
account and installs the runtime. Wint controls the Xorg desktop and user
services. SPICE uses a local Unix socket with clipboard and file transfer off.
Brave uses one persistent profile. CDP and DSH listen on loopback only. No host
folders, USB redirection or shared clipboard are configured.

Every Standard session receives the private system prompt. Composition reads
the installed upstream preset and retains compaction, document, image and
coding tools. The machine-auth plugin gives a local token holder owner access
to the DSH API. Brave Search resolves its credential per call, Crawl4AI runs
locally, and Kagi extraction sends requested URLs to a separate hosted service.
Wint can read its own secrets. Avoid printing credentials in tool output.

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

IMAP UIDs locate messages. The mailbox and full unsigned decimal
[Gmail message ID](https://developers.google.com/workspace/gmail/imap/imap-extensions)
identify each DSH request and SQLite receipt across UID changes. A receipt means
DSH acknowledged the request. Processing and durable storage can happen later.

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
backups never start the domain. Atomic replacement preserves the previous
copy on verification failure. Inspection opens only the retained disk in a
read-only libguestfs appliance. Return to service is a separate operation.
Backups contain credentials and omit RAM and running processes.
