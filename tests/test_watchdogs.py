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


VALID = b"From: Owner <owner@example.net>\r\nSubject: Hello\r\n\r\nSynthetic mail"


class Mail:
    def __init__(self):
        self.validity = b"1"
        self.messages = {7: (2**64 - 1, VALID)}
        self.fetches = []
        self.searches = []
        self.fail_body = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def login(self, *args):
        pass

    def select(self, folder, readonly):
        assert folder == "INBOX" and readonly
        return "OK", [b"1"]

    def response(self, name):
        assert name == "UIDVALIDITY"
        return name, [self.validity]

    def uid(self, operation, *args):
        if operation == "search":
            assert args[:2] == (None, "UID") and args[3:] == ("FROM", '"owner@example.net"')
            self.searches.append(args[2])
            # Include old UIDs, in reverse order, even when the range is empty.
            return "OK", [" ".join(map(str, sorted(self.messages, reverse=True))).encode()]
        assert operation == "fetch"
        uid = int(args[0])
        self.fetches.append((uid, args[1]))
        msgid, body = self.messages[uid]
        if args[1] == "(X-GM-MSGID)":
            return "OK", [f"1 (X-GM-MSGID {msgid} UID {uid})".encode()]
        assert args[1] == "(BODY.PEEK[])"
        if uid == self.fail_body:
            return "NO", []
        return "OK", [(b"1", body)]

    def tick(self, db, runtime, api):
        poll(api, db, runtime, connect=lambda *a, **k: self)


def test_email_steers_during_activity_and_retries_after_crash(db, runtime):
    api = Mock()
    mail = Mail()
    mail.messages[12] = (21, VALID)
    api.prompt.side_effect = [ConnectionError(), None, None]
    with pytest.raises(ConnectionError):
        mail.tick(db, runtime, api)
    key = "mail:agent@example.org:18446744073709551615"
    assert not delivered(db, key)
    assert api.prompt.call_count == 1
    mail.tick(db, runtime, api)
    assert delivered(db, key)
    assert api.prompt.call_args_list[0].args[0] == key
    assert api.prompt.call_args_list[0] == api.prompt.call_args_list[1]
    assert api.prompt.call_args_list[2].args[0].endswith(":21")
    assert api.prompt.call_args.kwargs["mode"] == "steer"
    api.call.assert_not_called()
    mail.fetches.clear()
    mail.tick(db, runtime, api)
    assert mail.searches == ["1:*", "1:*", "13:*"]
    assert mail.fetches == []
    assert api.prompt.call_count == 3


def test_uidvalidity_change_preserves_receipts_and_isolates_mailboxes(db, runtime):
    mail, api = Mail(), Mock()
    mail.tick(db, runtime, api)
    mail.validity = b"2"
    mail.messages = {3: mail.messages[7]}
    mail.fetches.clear()
    mail.tick(db, runtime, api)
    assert mail.fetches == [(3, "(X-GM-MSGID)")]
    mail.tick(db, runtime, api)
    assert mail.searches == ["1:*", "1:*", "4:*"]
    api.prompt.assert_called_once()
    mail.tick(db, dict(runtime, mailbox="other@example.org"), api)
    assert mail.searches[-1] == "1:*"
    assert api.prompt.call_count == 2


def test_imap_failure_stops_at_failed_uid(db, runtime):
    mail, api = Mail(), Mock()
    mail.messages.update({9: (90, VALID), 10: (100, VALID)})
    mail.fail_body = 9
    with pytest.raises(RuntimeError, match="IMAP fetch"):
        mail.tick(db, runtime, api)
    api.prompt.assert_called_once()
    mail.fail_body = None
    mail.tick(db, runtime, api)
    assert mail.searches[-1] == "8:*"
    assert api.prompt.call_count == 3


def test_bad_encoding_and_unrelated_sender_do_not_block_later_mail(db, runtime, capsys):
    mail, api = Mail(), Mock()
    bad = b'Content-Type: text/plain; charset="unknown-private-encoding"\r\n' + VALID
    mail.messages = {1: (111, bad), 2: (222, VALID.replace(b"owner@", b"nonowner@")), 10: (333, VALID)}
    mail.tick(db, runtime, api)
    assert capsys.readouterr().out == "Skipped Gmail message 111 (LookupError)\n"
    api.prompt.assert_called_once()
    assert db.execute("SELECT id FROM receipts").fetchall() == [("mail:agent@example.org:333",)]
    mail.fetches.clear()
    mail.tick(db, runtime, api)
    assert mail.fetches == []
    api.prompt.assert_called_once()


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
