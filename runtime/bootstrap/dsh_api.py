"""The alpha.4 Connection envelope; no session storage or engine lives here.

Verified against da0d984's rpc-schema.ts, gateway remoteRequest(), and
api/session-controller. requestId, not the transport rpcId, deduplicates prompts.
Never print HTTP bodies/errors: they can include mail, prompts, or credentials.
"""

import contextlib
import fcntl
import json
import os
import sqlite3
import uuid
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("DSH redirect refused")


class API:
    def __init__(self, config):
        self.config = config
        self.url = "http://127.0.0.1:3080"
        self.token = Path(config["token_file"]).read_text().strip()
        self.opener = build_opener(NoRedirect(), ProxyHandler({}))

    def call(self, method, request):
        key = "_request" if method == "session/list" else "request"
        return self.call_args(method, {key: request})

    def call_args(self, method, args):
        rpc_id = str(uuid.uuid4())
        body = {
            "type": "client-request",
            "rpcId": rpc_id,
            "method": method,
            "payload": {"args": args},
        }
        req = Request(
            f"{self.url}/api/{method}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"},
        )
        with self.opener.open(req, timeout=25) as response:
            data = json.load(response)
        if data.get("type") != "server-response" or data.get("rpcId") != rpc_id:
            raise RuntimeError("Invalid DSH response")
        result = data["result"]
        if result.get("ok") is not True:
            raise RuntimeError("DSH rejected request")
        return result["value"]

    def prompt(self, request_id, text, mode="queue"):
        result = self.call(
            "session/prompt",
            {
                "sessionId": self.config["session_name"],
                "requestId": request_id,
                "mode": mode,
                "content": [{"type": "text", "text": text}],
                "clientTimeZone": self.config["timezone"],
            },
        )
        if result.get("accepted") is not True:
            raise RuntimeError("DSH did not accept input")


def load_config():
    return json.loads(Path(os.environ["AGENT_VM_CONFIG"]).read_text())


@contextlib.contextmanager
def database(config):
    """One local producer at a time; SQLite commits only after API acceptance.

    Retries reuse the request ID. Upstream acceptance does not guarantee
    persistence or processing. The lock only serializes the two timers.
    """
    os.umask(0o077)
    root = Path(config["state_dir"])
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / "delivery.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with contextlib.closing(sqlite3.connect(root / "delivery.sqlite3")) as db:
            db.execute("CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY)")
            db.execute("CREATE TABLE IF NOT EXISTS values_store (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            yield db


def delivered(db, key):
    return db.execute("SELECT 1 FROM receipts WHERE id=?", (key,)).fetchone() is not None


def receipt(db, key):
    db.execute("INSERT OR IGNORE INTO receipts VALUES (?)", (key,))
    db.commit()


def run(action):
    try:
        config = load_config()
        with database(config) as db:
            action(API(config), db, config)
    except Exception as error:
        # Class alone is enough for the journal; exception strings may include secrets.
        print(f"watchdog failed ({type(error).__name__}); retry on next timer", flush=True)
        raise SystemExit(1) from None
