# Architecture

The Framework owns the boundary. The Ubuntu 26.04 guest owns its environment:
the agent has sudo, can inspect its services and logs, and can change its working
methods. Ansible supplies the starting environment rather than a second agent
framework. The source repository is separate from original specifications,
personal inputs, archives, runtime state and VM storage.

The VM has configurable defaults of 11 GiB RAM, four CPUs and a 100 GiB sparse
standalone disk. Xfce on Xorg keeps the desktop visible through a local SPICE
socket. Brave uses one persistent profile for both desktop use and CDP. Neither
DSH nor CDP binds outside loopback. Ordinary owner SSH supplies terminal access;
the DSH browser opens inside the desktop. There is no host-folder, clipboard,
USB-redirection or host-control socket sharing. The owner chooses when to run
the VM; domain autostart is disabled.

SSH uses a dedicated P-384 owner key and a guest-generated P-384 host key as an
interim classical authentication policy. Both endpoints require the supported
SNTRUP/X25519 hybrid key exchange for session confidentiality. The controller
enrolls the public host key through QEMU Guest Agent before connecting. First
boot and later provisioning share one SSH policy; no weaker algorithm fallback
is enabled. This does not make the P-384 signatures post-quantum signatures.

A dedicated NAT network has one guest and one authoritative libvirt NIC filter.
It admits gateway ARP/DHCP/DNS, Framework-initiated SSH, return traffic, and
guest-initiated public IPv4 traffic. Its protected destination set combines
standard special-purpose ranges, discovered host addresses/local routes and
explicit deployment topology. IPv6 and unsolicited inbound traffic are denied.
The policy lives outside the sudo-capable guest. Reapply it after topology
changes; public router management/hairpin addresses belong in the same set.
A public endpoint cannot be identified as a router merely from its IP address,
so router configuration still needs inspection. Disable public management if
it defeats the intended boundary.

Only the phone matching the recorded USB serial is assigned. ADB uses a guest
key and needs authorization on the phone. A host udev-triggered oneshot refreshes
that phone's libvirt assignment after its USB address changes; it never starts
a stopped VM. The phone's independent Wi-Fi path
requires router-side guest/client isolation and blocked management on both
IPv4 and IPv6. USB tethering must stay disabled and be checked during acceptance.
The VM NIC filter cannot enforce the phone's separate network path.

DSH 0.2.3-alpha.4 is pinned with compatible Cordis dependencies. The deployment
extends its Standard Web preset, retaining its session storage, compaction,
coding/image/document tools and terminal backend. The machine-auth plugin only
recognizes one persistent owner credential; DSH owns API access and session
execution. Crawl4AI runs locally in a bounded subprocess. Hosted Kagi extraction
is a separate callable tool. Brave Search is maintained as a vendored plugin
with its original license and local review, without an upstream runtime dependency.

Credentials and rendered prompts live in private guest configuration outside
the source tree. The four startup credential files let DSH and mail polling run
while Bitwarden is locked. The vault retains the authoritative account credentials;
provisioning does not move the Workspace password from its existing vault item.
Files owned by the agent cannot hide secrets from that agent's Linux account;
the prompt and terminal workflow must keep plaintext secrets out of model context.

Two guest-user timers are initial conveniences: one checks activity each minute,
and one forwards primary-human mail every thirty seconds. DSH's durable input
identities plus small delivery receipts handle retries. The agent can disable
or replace these services, and reprovision preserves intentional disabling.

The Framework schedules daily, weekly and monthly backups. Each schedule holds
one verified independent disk copy plus restoration configuration. Libvirt's
live backup API establishes a filesystem-consistent point through QEMU Guest
Agent, then the VM keeps running while the copy completes. Stopped guests stay
stopped. A verified replacement is published atomically; failure preserves the
previous copy. Restore boots saved disk state, without processes or RAM.
