# Local release maintenance

The harness is npm release 0.2.3-alpha.4, corresponding to upstream tag
`dsh-v0.2.3-alpha.4`, commit `da0d9842537f4ce472691d53ad9467eaa5a0b0a8`.
Dependency integrity is pinned in package-lock.json. Cordis/Schemastery overrides
keep the release family together; otherwise npm chooses newer, incompatible
prerelease peers even when DSH itself is pinned.

`preserve-inbox.json` contains two small fixes to alpha.4. The first fixes its factory teardown. Upstream
`machine.cancel({kind: 'disposed'}, {keepInbox: !ready})` clears accepted input
for a ready session during ordinary shutdown. Its durable request receipts
still exist, so retrying the same request ID does not restore the message.
`config/patch-dsh.py` changes that disposal to `keepInbox: true` in the shipped
JS and its matching source; whole-file hashes guard both before and after.
It is idempotent and fails on source drift. User cancellation semantics remain
DSH-owned. The second makes session/prompt await the admitted Session's own
persistence flush before returning acceptance, including deduplicated retries.
Without that barrier a SIGKILL can lose an accepted inbox append while the mail
watcher has already recorded a delivery receipt. Neither change adds an API. No API, session store or loop is reimplemented. The real DSH test
checks welcome acceptance, pending steering delivery and receipt deduplication
across SIGTERM and SIGKILL. Run it before removing or changing this fix.

DSH's own session-auto-resume plugin supplies the driver wake after restart;
loading a cold Agent through selectModel alone does not wake it. The idle
watchdog therefore only checks activity; it never creates a competing wake
while persisted input exists. Native continuation is configured to resume both
settled and unsettled processes.

Dependency review on 2026-12-11 found published high-severity advisories in
multer 2.4.0, node-forge 1.4.0, tar 7.5.24, tmp 0.0.33 and MCP server 2.2.0.
Explicit overrides select patched 2.5.0, 1.4.4, 8.1.7, 0.2.7 and 2.5.0 respectively.
The tar major override retains the x/c API the pinned harness consumes; test its
archive round trip and the real DSH API rather than forcing an unrelated DSH
upgrade. Re-run npm audit when updating; absence of an advisory is not a full
security review. Brave-specific provenance, credential/redirect/logging review
and test contracts live beside that plugin.

The remaining moderate sources were MCP client 2.2.0 (cross-origin redirect
credential forwarding) and fflate 0.8.2 (malformed ZIP64 denial of service).
They are pinned to 2.5.0 and 0.8.4. The resulting production lock has zero
reported npm advisories at this review. Bitwarden's CLI references external
node-forge, so the override applies to its actual runtime rather than merely
its dependency metadata. Keep archive/MCP/CLI smoke checks with future updates.

The upstream config-schema collector rejects shipped preset carriers as
"unrecognized Loader tree carrier" in alpha.4. Configuration dumping and actual
profile activation still work; plugin module resolution can be checked separately.
Do not treat that upstream schema-dump exit alone as a deployment failure.
