# Framework suspend and resume trials

Status is pending. No disposable guest was available during implementation.
No cold-boot outcomes have been established. Use ordinary shutdown in service.
Do not test on the working VM or a copy containing live credentials.

Use a separately named disposable guest with synthetic mail, prompts and a
test phone. Record host kernel, QEMU and libvirt versions, CPU and machine
type, domain XML, boot ID, UTC time on both sides, disk capacity, free space,
USB identity and addresses, and backup schedule. Keep RAM images private.

1. Establish a cold-boot control. Capture guest boot ID, desktop state, clock
   offset and an incrementing computation with a known result. Confirm the
   test workload and phone work before pausing.
2. On the disposable domain only, record UTC before and after
   `virsh -c qemu:///system managedsave TRIAL_NAME`. Check the QEMU process
   released RAM and CPUs and that the saved image exists. If USB blocks save,
   record the error and repeat with the test device detached.
3. Start the saved test domain. Verify the same boot ID and process state.
   Measure clock error before and after guest-agent clock synchronization and
   network time correction. Rediscover the phone by serial, check for tethering
   and verify ADB. Compare monotonic and wall-clock measurements.
4. Send actual elapsed downtime to a busy synthetic session as steering input.
   Check that the agent notices a missed deadline, reports it and checks for
   completed side effects before retrying an interrupted operation.
5. Repeat for every row below. Record observations, including failed saves,
   stale credentials, reconnect times and any need for a cold boot. Preserve
   failure evidence before discarding a saved state. Never boot a second copy
   against the same disk.

| Trial | Evidence to collect | Result |
| --- | --- | --- |
| Idle desktop and running computation | Boot ID, window state, counter and final result | Pending |
| Streaming inference and busy steering | Stream outcome, delivery ID and deadline response | Pending |
| Gmail polling across connection expiry | IMAP reconnect, Gmail IDs, receipts and missing notifications | Pending |
| Phone attached, unplugged and re-enumerated | Save errors, serial, changed address and ADB | Pending |
| Overnight pause spanning a backup | Clock offsets, missed timer, retained disk consistency and catch-up | Pending |
| Framework reboot while saved | State survival, network, guest clock and resume result | Pending |
| Host software or virtual hardware changes | Version and XML deltas, refusal or successful resume, cold boot needed | Pending |

Coordinate the host reboot and software changes with the owner. Use these
results to choose the save mechanism, USB removal order, clock tolerance,
retry policy and cold-boot fallback before building the helper.
