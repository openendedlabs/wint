Vendored from https://github.com/ChrisDeadman/dsh-web-search-brave at
32886dfd69ed1c50fb22b39f24a2860306ff2660 (MIT, LICENSE retained).
The source is maintained here as @agent-vm/brave-search, version 0.1.0;
there is no upstream install or update hook. Review date: 2026-12-11.

Reviewed every fetch and log path. The original configurable base URL could
send a key to another origin; removed it, literal keys and ambient env fallback.
Keys resolve through credentials on each call and go only to
https://api.search.brave.com/res/v1/web/search. Redirects fail. Remote error
bodies and exception text are suppressed because they may reflect headers.
No code logs query, key, response or configuration. Request time is bounded;
rate limiting and three-attempt quota retry remain. The only imports are
pinned DSH libraries. Test fixtures assert destination, redirects, rotation,
and error-body suppression. Guest egress policy is the SSRF boundary.

Future changes must repeat these checks; the upstream project is not responsible
for this artifact. A source change changes the artifact installed from the
repository; provisioning uses the checked-in package-lock.json and npm ci.
