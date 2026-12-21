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

from jinja2 import Environment, StrictUndefined
import pytest
import yaml
from bootstrap.dsh_api import API, database
from bootstrap.activate import activate
from bootstrap.idle import idle
from conftest import ROOT
from dsh.compose import compose, Loader, Dumper

pytestmark = pytest.mark.skipif(os.environ.get("DSH_INTEGRATION") != "1", reason="opt-in real DSH process")


class ScriptedInference(BaseHTTPRequestHandler):
    release = threading.Event()
    requested = threading.Event()

    posts = []
    use_tool = False

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.posts.append((self.path, body))
        self.requested.set()
        self.release.wait(15)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        tool = self.use_tool and len(self.posts) == 1
        block = (
            {"type": "tool_use", "name": "bash", "id": "tool_1", "input": {}}
            if tool
            else {"type": "text", "text": ""}
        )
        delta = (
            {
                "type": "input_json_delta",
                "partial_json": json.dumps(
                    {"command": "echo synthetic", "description": "Print synthetic output"}
                ),
            }
            if tool
            else {"type": "text_delta", "text": "Synthetic reply"}
        )
        chunks = [
            {
                "type": "message_start",
                "message": {
                    "id": "msg_test",
                    "type": "message",
                    "role": "assistant",
                    "model": body["model"],
                    "content": [],
                    "usage": {"input_tokens": 1, "output_tokens": 0},
                },
            },
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "thinking", "thinking": ""},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "thinking_delta", "thinking": "Synthetic reasoning"},
            },
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1, "content_block": block},
            {"type": "content_block_delta", "index": 1, "delta": delta},
            {"type": "content_block_stop", "index": 1},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "tool_use" if tool else "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 2},
            },
            {"type": "message_stop"},
        ]
        try:
            for chunk in chunks:
                self.wfile.write(
                    ("event: " + chunk["type"] + "\ndata: " + json.dumps(chunk) + "\n\n").encode()
                )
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
def running_dsh(tmp_path, settings):
    ScriptedInference.posts.clear()
    ScriptedInference.use_tool = False
    ScriptedInference.requested.clear()
    ScriptedInference.release.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedInference)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    home = tmp_path / "dsh"
    home.mkdir()
    (home / ".credentials.yaml").write_text("version: 1\nrefs:\n  FIREWORKS_API_KEY: synthetic\n")
    os.chmod(home / ".credentials.yaml", 0o600)
    token = tmp_path / "dsh-machine-token"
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
    }
    env = Environment(undefined=StrictUndefined)
    env.filters["to_nice_json"] = json.dumps
    template = env.from_string((ROOT / "dsh/web-profile.yaml.j2").read_text())
    overlay = json.loads(
        template.render(settings=settings, guest_source=str(ROOT / "runtime"), guest_config=str(tmp_path))
    )
    rows = overlay["patch"]
    provider = next(row for row in rows if row.get("id") == "llm-pi-ai")
    route = provider["config"]["providers"]["fireworks"]
    assert route["baseURL"] == "https://api.fireworks.ai/inference"
    route["baseURL"] = f"http://127.0.0.1:{server.server_port}/inference"
    # Run the composed Standard preset without physical desktop/phone dependencies.
    mcp = next(row for row in rows if row.get("id") == "mcp-manager")
    del mcp["config"]["servers"]["phone"]
    if not mcp["config"]["servers"]:
        rows.remove(mcp)
    desktop = {"computer-use", "cua-driver", "browser-use", "brave-control"}
    for row in rows:
        if "insert" in row:
            row["insert"] = [plugin for plugin in row["insert"] if plugin["id"] not in desktop]
    rows.append({"id": "session-title-llm", "disabled": True})
    standard = ROOT / "runtime/node_modules/@deepseek-ai/dsh-web-app/presets/standard.patch.yml"
    patch = compose(yaml.load(standard.read_text(), Loader=Loader), overlay, "Synthetic Standard persona")
    patch_file = tmp_path / "test.patch.yml"
    patch_file.write_text(yaml.dump(patch, Dumper=Dumper, sort_keys=False))
    env = {**os.environ, "DSH_HOME": str(home), "DSH_PERMISSION_MODE": "danger-full-access"}
    log = (tmp_path / "dsh.log").open("w+")
    process = None

    def start():
        nonlocal process
        process = subprocess.Popen(
            [
                str(ROOT / "runtime/node_modules/.bin/dsh"),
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
            cwd=ROOT / "runtime",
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
        activate(api, config)
        assert ScriptedInference.requested.wait(20), "Welcome did not reach actual inference"
        before = api.call("session/state", {"sessionId": "synthetic"})
        assert before["running"]
        activate(api, config)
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
        # Upstream acceptance can survive without the actual queued input.
        idle(api, db, config)
        ScriptedInference.release.set()
        wait_for(lambda: not api.call("session/state", {"sessionId": "synthetic"})["running"], seconds=45)

        def counts():
            page = api.call(
                "session/page", {"address": {"kind": "session", "sessionId": "synthetic"}, "maxMessages": 100}
            )
            messages = [
                json.dumps(row["event"]["data"].get("content", []))
                for row in page["records"]
                if row["type"] == "event" and row["event"]["type"] == "user/message"
            ]
            return [
                sum(text in msg for msg in messages)
                for text in ("Welcome synthetic", "Synthetic urgent email")
            ]

        before = counts()
        api.prompt("mail:synthetic", "Synthetic urgent email", mode="steer")
        wait_for(lambda: not api.call("session/state", {"sessionId": "synthetic"})["running"])
        after = counts()
        print("SIGKILL" if crash else "SIGTERM", "processed [welcome, mail]", before, "after retry", after)
        assert before[0] == after[0] == 1
        assert 0 <= before[1] <= after[1] <= 1


def test_messages_stream_tool_inline_image_and_compaction(running_dsh, settings):
    api, config, *_ = running_dsh
    ScriptedInference.use_tool = True
    ScriptedInference.release.set()
    activate(api, config)

    def settled():
        return not api.call("session/state", {"sessionId": "synthetic"})["running"]

    posts = ScriptedInference.posts
    wait_for(lambda: len(posts) >= 2 and settled())
    # Fireworks returns unsigned thinking. It must keep its type on the next request.
    replay = next(msg["content"] for msg in posts[1][1]["messages"] if msg["role"] == "assistant")
    assert [block["type"] for block in replay] == ["thinking", "tool_use"]
    assert replay[0]["thinking"] == "Synthetic reasoning"
    results = [
        p
        for msg in posts[1][1]["messages"]
        for p in msg["content"]
        if isinstance(p, dict) and p.get("type") == "tool_result"
    ]
    assert results and not results[0].get("is_error") and "synthetic" in str(results[0])
    screenshot = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    result = api.call(
        "session/prompt",
        {
            "sessionId": "synthetic",
            "requestId": "inline-image",
            "mode": "queue",
            "content": [
                {"type": "text", "text": "Describe the screenshot"},
                {"type": "image", "mediaType": "image/png", "data": screenshot},
            ],
        },
    )
    assert result["accepted"]
    wait_for(lambda: len(posts) >= 3 and settled())
    images = [
        part["source"]
        for msg in posts[-1][1]["messages"]
        for part in msg["content"]
        if isinstance(part, dict) and part.get("type") == "image"
    ]
    assert len(images) == 1 and images[0]["type"] == "base64" and images[0]["data"], str(
        posts[-1][1]["messages"]
    )[-1200:]
    assert "Welcome synthetic" in str(posts[-1])
    compact = api.call_args(
        "commands/execute", {"agentId": "synthetic", "line": "/compact", "submittedAttachments": []}
    )
    assert compact["result"]["kind"] == "success" and "sourceEventSeq" in compact["result"], compact
    assert len(posts) >= 4
    for path, body in posts:
        assert path.split("?")[0] == "/inference/v1/messages"
        assert body["stream"] and body["model"] == settings["model"]["id"]
        assert not {"thread_id", "thread", "store", "previous_response_id", "conversation"} & body.keys()
