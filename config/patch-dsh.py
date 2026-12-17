#!/usr/bin/env python3
"""Two reviewed fixes to the pinned release; fail closed on any upstream drift.

alpha.4 clears accepted pending inbox input during graceful Host teardown.
Request-ID receipts then prevent retries from restoring that canceled input.
Preserve it on disposal, as the same factory already does on setup failure.
Prompt acceptance also waits for DSH's own Session flush; otherwise a crash
can lose input after the caller records acceptance. User-requested
cancellation/removal is unchanged. The real-API restart test
is the regression: an accepted steering message must reach inference once.
"""

import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
changes = json.loads((root / "patches/preserve-inbox.json").read_text())
for relative, change in changes.items():
    path = root / "node_modules" / relative
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest == change["after"]:
        continue
    if digest != change["before"] or data.count(change["old"].encode()) != 1:
        raise RuntimeError("Pinned DSH teardown changed; review inbox preservation before deployment")
    data = data.replace(change["old"].encode(), change["new"].encode())
    assert hashlib.sha256(data).hexdigest() == change["after"]
    path.write_bytes(data)
