"""Opt-in real alpha.4 HTTP/credential/session contract, using no real account.

DSH_INTEGRATION=1 uv run pytest tests/test_dsh_integration.py -q
Needs Node 24.22.3 on PATH, npm ci, and permission to bind loopback sockets.
No Fireworks, Gmail, browser or phone connection is made by this fixture.
"""

import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError

import pytest
import yaml
from bootstrap.dsh_api import API, database, receipt
from bootstrap.initialize import initialize
from bootstrap.idle import idle
from conftest import ROOT

pytestmark = pytest.mark.skipif(os.environ.get("DSH_INTEGRATION") != "1", reason="opt-in real DSH process")


class ScriptedInference(BaseHTTPRequestHandler):
    release = threading.Event()
    requested = threading.Event()

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.requested.set()
        self.release.wait(15)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        chunks = [
            {
                "id": "scripted",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "scripted",
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": "Synthetic reply"},
                        "finish_reason": None,
                    }
                ],
            },
            {
                "id": "scripted",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "scripted",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        ]
        try:
            for chunk in chunks:
                self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def wait_for(check, seconds=30):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            value = check()
            if value:
                return value
        except (OSError, RuntimeError) as error:
            last = error
        time.sleep(0.1)
    raise AssertionError(f"DSH condition timed out ({type(last).__name__})")


@pytest.fixture
def running_dsh(tmp_path):
    subprocess.run(["python3", str(ROOT / "config/patch-dsh.py")], check=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedInference)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    home = tmp_path / "dsh"
    home.mkdir()
    (home / ".credentials.yaml").write_text("version: 1\nrefs:\n  TEST_KEY: synthetic\n")
    os.chmod(home / ".credentials.yaml", 0o600)
    token = tmp_path / "token"
    token.write_text("a" * 64)
    os.chmod(token, 0o600)
    welcome = tmp_path / "welcome.md"
    welcome.write_text("Welcome synthetic test agent")
    config = {
        "token_file": str(token),
        "session_name": "synthetic",
        "workspace": str(tmp_path),
        "state_dir": str(tmp_path / "receipts"),
        "welcome_file": str(welcome),
        "timezone": "Etc/UTC",
        "owner_email": "owner@example.net",
        "mailbox": "agent@example.org",
        "model": {"provider": "script", "model": "scripted"},
    }
    patch = [
        {"id": "agent-default-model", "config": config["model"]},
        {"id": "session-title-llm", "disabled": True},
        {
            "insert": [
                {
                    "id": "session-auto-resume",
                    "name": "@deepseek-ai/dsh-session-auto-resume",
                    "config": {"policy": "resume", "unsettledPolicy": "resume", "concurrency": 1},
                }
            ]
        },
        {
            "id": "llm-pi-ai",
            "config": {
                "providers": {
                    "script": {
                        "apiKeyEnv": "TEST_KEY",
                        "api": "openai-completions",
                        "baseURL": f"http://127.0.0.1:{server.server_port}/v1",
                        "models": [
                            {
                                "id": "scripted",
                                "name": "Scripted",
                                "input": ["text", "image"],
                                "contextWindow": 32000,
                                "maxTokens": 1000,
                                "reasoning": False,
                            }
                        ],
                    }
                }
            },
        },
        {
            "insert": [
                {
                    "id": "machine-auth",
                    "name": str(ROOT / "plugins/machine-auth/index.js"),
                    "config": {"tokenFile": str(token)},
                }
            ]
        },
    ]
    patch_file = tmp_path / "test.patch.yml"
    patch_file.write_text(yaml.safe_dump(patch))
    env = {**os.environ, "DSH_HOME": str(home), "DSH_PERMISSION_MODE": "danger-full-access"}
    log = (tmp_path / "dsh.log").open("w+")
    process = None

    def start():
        nonlocal process
        process = subprocess.Popen(
            [
                str(ROOT / "node_modules/.bin/dsh"),
                "--profile",
                "web",
                "--patch",
                str(patch_file),
                "--no-open",
                "--host",
                "127.0.0.1",
                "--port",
                "3080",
            ],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )

        def ready():
            if process.poll() is not None:
                log.flush()
                raise AssertionError("Synthetic DSH startup failed: " + Path(log.name).read_text()[-3000:])
            return API(config).call("session/list", {}) is not None

        wait_for(ready)

    def stop(crash=False):
        if process and process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL if crash else signal.SIGTERM)
            process.wait(timeout=15)

    try:
        start()
        yield API(config), config, start, stop
    finally:
        stop()
        server.shutdown()
        log.close()


@pytest.mark.parametrize("crash", [False, True])
def test_real_owner_welcome_idle_steering_and_restart(running_dsh, crash):
    api, config, start, stop = running_dsh
    # Source policy and the built-in browser authentication are still DSH-owned.
    wrong = dict(config)
    wrong_token = Path(config["token_file"]).with_name("wrong-token")
    wrong_token.write_text("b" * 64)
    wrong["token_file"] = str(wrong_token)
    with pytest.raises(HTTPError) as error:
        API(wrong).call("session/list", {})
    assert error.value.code == 401
    ScriptedInference.requested.clear()
    ScriptedInference.release.clear()
    with database(config) as db:
        initialize(api, db, config)
        assert ScriptedInference.requested.wait(20), "Welcome did not reach actual inference"
        before = api.call("session/state", {"sessionId": "synthetic"})
        assert before["running"]
        initialize(api, db, config)
        idle(api, db, config)
        # Steering while active is accepted. Retry an ambiguous delivery with
        # the same durable identity; the real API must not queue it twice.
        api.prompt("mail:synthetic", "Synthetic urgent email", mode="steer")
        api.prompt("mail:synthetic", "Synthetic urgent email", mode="steer")
        state = api.call("session/state", {"sessionId": "synthetic"})
        queued = [item for item in state["queue"] if item.get("rpcId") == "mail:synthetic"]
        assert len(queued) == 1
        stop(crash=crash)
        ScriptedInference.requested.clear()
        start()
        assert ScriptedInference.requested.wait(20), "Interrupted session driver did not resume"
        # DSH restores the pending inbox. The idle watcher must recover it,
        # never append an extra idle prompt while it exists.
        receipt(db, "welcome:synthetic:v1")
        idle(api, db, config)
        ScriptedInference.release.set()
        wait_for(lambda: not api.call("session/state", {"sessionId": "synthetic"})["running"], seconds=45)
        api.prompt("mail:synthetic", "Synthetic urgent email", mode="steer")
        page = api.call(
            "session/page", {"address": {"kind": "session", "sessionId": "synthetic"}, "maxMessages": 100}
        )
        messages = [
            row["event"]["data"]
            for row in page["records"]
            if row["type"] == "event" and row["event"]["type"] == "user/message"
        ]
        for text in ["Synthetic urgent email", "Welcome synthetic test agent"]:
            ids = {message["id"] for message in messages if text in json.dumps(message.get("content", []))}
            assert len(ids) == 1, f"Input was lost or accepted twice: {text}"
