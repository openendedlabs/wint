import sqlite3
from unittest.mock import Mock
import pytest
from bootstrap.dsh_api import delivered
from bootstrap.activate import activate
from bootstrap.idle import idle
from bootstrap.email import poll, mail_text, delivery_id


@pytest.fixture
def db():
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE receipts (id TEXT PRIMARY KEY)")
    connection.execute("CREATE TABLE values_store (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return connection


@pytest.fixture
def runtime(tmp_path):
    note = tmp_path / "welcome"
    note.write_text("Welcome synthetic agent")
    password = tmp_path / "password"
    password.write_text("synthetic")
    return {
        "session_name": "test",
        "welcome_file": str(note),
        "workspace": str(tmp_path),
        "owner_email": "owner@example.net",
        "mailbox": "agent@example.org",
        "gmail_password_file": str(password),
    }


def test_welcome_retries_ambiguous_acceptance_once(db, runtime):
    api = Mock()
    api.call.side_effect = (
        lambda method, request: {"items": []}
        if method == "session/list"
        else {"sessionId": "test", "agentPreset": "standard"}
    )
    api.prompt.side_effect = [OSError("lost reply"), None]
    with pytest.raises(OSError):
        activate(api, runtime)
    assert db.execute("SELECT * FROM receipts").fetchall() == []
    activate(api, runtime)
    assert api.prompt.call_count == 2
    assert api.prompt.call_args_list[0] == api.prompt.call_args_list[1]


@pytest.mark.parametrize(
    "state",
    [
        {"running": True, "pendingInput": [], "queue": []},
        {"running": False, "pendingInput": ["question"], "queue": []},
        {"running": False, "pendingInput": [], "queue": [{"rpcId": "mail"}]},
    ],
)
def test_any_other_session_suppresses_idle(db, runtime, state):
    api = Mock()
    api.call.side_effect = [{"items": [{"sessionId": "other"}]}, state]
    idle(api, db, runtime)
    api.prompt.assert_not_called()


def test_cold_pending_mail_is_left_for_dsh_native_recovery(db, runtime):
    api = Mock()
    api.call.side_effect = [
        {"items": [{"sessionId": "test"}]},
        {"running": False, "pendingInput": [], "queue": None},
        {"kind": "sequenced", "values": {"inbox": {"next-turn": [{"rpcId": "mail"}], "next-step": []}}},
        {},
    ]
    idle(api, db, runtime)
    api.prompt.assert_not_called()
    assert api.call.call_args[0][0] == "session/projections"


def test_idle_reuses_id_after_uncertain_acceptance(db, runtime):
    api = Mock()
    api.call.return_value = {"items": []}
    api.prompt.side_effect = [TimeoutError(), None]
    with pytest.raises(TimeoutError):
        idle(api, db, runtime)
    idle(api, db, runtime)
    assert api.prompt.call_args_list[0] == api.prompt.call_args_list[1]


class Mail:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def login(self, *args):
        pass

    def select(self, *args, **kwargs):
        return "OK", [b"1"]

    def uid(self, operation, *args):
        if operation == "search":
            return "OK", [b"7"]
        if args[1] == "(X-GM-MSGID)":
            return "OK", [b"7 (X-GM-MSGID 18446744073709551615 UID 7)"]
        return "OK", [(b"7", b"From: Owner <owner@example.net>\r\nSubject: Hello\r\n\r\nSynthetic mail")]


def test_email_steers_during_activity_and_retries_after_crash(db, runtime):
    api = Mock()
    api.prompt.side_effect = [ConnectionError(), None]
    with pytest.raises(ConnectionError):
        poll(api, db, runtime, connect=lambda *a, **k: Mail())
    key = "mail:agent@example.org:18446744073709551615"
    assert not delivered(db, key)
    poll(api, db, runtime, connect=lambda *a, **k: Mail())
    assert delivered(db, key)
    assert api.prompt.call_args.args[0] == key
    poll(api, db, runtime, connect=lambda *a, **k: Mail())
    poll(api, db, runtime, connect=lambda *a, **k: Mail())
    assert api.prompt.call_count == 2
    assert api.prompt.call_args_list[0] == api.prompt.call_args_list[1]
    assert api.prompt.call_args.kwargs["mode"] == "steer"
    api.call.assert_not_called()  # No activity check blocks urgent mail.


def test_exact_sender_filter():
    raw = b"From: owner@example.net.attacker.org\r\n\r\nmessage"
    assert mail_text(raw, "owner@example.net") is None
    assert (
        mail_text(
            b"From: owner@example.net\r\nFrom: attacker@example.org\r\n\r\nmessage", "owner@example.net"
        )
        is None
    )


def test_mail_identity_ignores_uid_and_scopes_to_mailbox():
    a = [b"8 (UID 4 X-GM-MSGID 98765)"]
    b = [b"1 (X-GM-MSGID 98765 UID 57)"]
    assert delivery_id("A", a) == delivery_id("a", b) != delivery_id("b", b)
    for malformed in [b"UID 7", b"X-GM-MSGID 18446744073709551616)", b"X-GM-MSGID -1)"]:
        with pytest.raises(ValueError):
            delivery_id("a", [malformed])


def test_wrong_preset_blocks_activation(runtime):
    api = Mock()
    api.call.side_effect = [{"items": [{"sessionId": "test"}]}, {"values": {"agentPreset": "other"}}]
    with pytest.raises(RuntimeError, match="Standard"):
        activate(api, runtime)
    api.prompt.assert_not_called()
