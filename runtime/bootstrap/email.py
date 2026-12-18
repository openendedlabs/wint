"""Use UIDs as locators only. Gmail message IDs survive IMAP UID changes."""

import imaplib
import re
import ssl
from email import policy
from email.errors import MessageError
from email.parser import BytesParser
from email.utils import parseaddr
from pathlib import Path
from .dsh_api import delivered, receipt, run


def delivery_id(mailbox, data):
    ids = [
        match
        for row in data
        if isinstance(row, bytes)
        for match in re.findall(rb"\bX-GM-MSGID\s+([0-9]{1,20})(?=[ )])", row, re.I)
    ]
    if len(ids) != 1 or int(ids[0]) >= 2**64:
        raise ValueError("Missing or invalid Gmail message identity")
    return f"mail:{mailbox.casefold()}:{int(ids[0])}"


def mail_text(raw, sender):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    if len(msg.get_all("From", [])) != 1 or parseaddr(str(msg["From"]))[1].casefold() != sender.casefold():
        return None
    body = msg.get_body(preferencelist=("plain", "html"))
    content = body.get_content() if body else "[No readable body; inspect Gmail for attachments]"
    return f"Email from your primary human\nSubject: {msg.get('Subject', '')}\nDate: {msg.get('Date', '')}\n\n{content}"


def inbox_cursor(db, mailbox, validity):
    prefix = f"{mailbox.casefold()}:INBOX:"
    version_key = prefix + "UIDVALIDITY"
    cursor_key = prefix + "last_processed_uid"
    values = dict(
        db.execute("SELECT key, value FROM values_store WHERE key IN (?, ?)", (version_key, cursor_key))
    )
    if values.get(version_key) != validity or cursor_key not in values:
        with db:
            db.executemany(
                "INSERT OR REPLACE INTO values_store VALUES (?, ?)",
                [(version_key, validity), (cursor_key, "0")],
            )
        return cursor_key, 0
    return cursor_key, int(values[cursor_key])


def process_message(mail, uid, sender, mailbox, db, api):
    status, data = mail.uid("fetch", uid, "(X-GM-MSGID)")
    if status != "OK":
        raise RuntimeError("Gmail identity fetch failed")
    key = delivery_id(mailbox, data)
    if delivered(db, key):
        return
    status, data = mail.uid("fetch", uid, "(BODY.PEEK[])")
    if status != "OK":
        raise RuntimeError("IMAP fetch failed")
    raw = next((item[1] for item in data if isinstance(item, tuple)), None)
    if not isinstance(raw, bytes):
        raise RuntimeError("Missing IMAP message body")
    try:
        text = mail_text(raw, sender)
    except (MessageError, LookupError, ValueError, TypeError, RecursionError) as error:
        # Keep mailbox, headers, body and exception detail out of the journal.
        print(f"Skipped Gmail message {key.rsplit(':', 1)[1]} ({type(error).__name__})", flush=True)
        return
    if text is not None:
        api.prompt(key, text, mode="steer")
        receipt(db, key)


def poll(api, db, config, connect=imaplib.IMAP4_SSL):
    with connect("imap.gmail.com", ssl_context=ssl.create_default_context(), timeout=20) as mail:
        mailbox = config["mailbox"]
        mail.login(mailbox, Path(config["gmail_password_file"]).read_text().strip())
        if mail.select("INBOX", readonly=True)[0] != "OK":
            raise RuntimeError("IMAP select failed")
        _, values = mail.response("UIDVALIDITY")
        if not values or not values[0] or not values[0].isdigit():
            raise RuntimeError("Missing IMAP UIDVALIDITY")
        cursor_key, cursor = inbox_cursor(db, mailbox, values[0].decode("ascii"))
        sender = config["owner_email"]
        status, rows = mail.uid("search", None, "UID", f"{cursor + 1}:*", "FROM", f'"{sender}"')
        if status != "OK":
            raise RuntimeError("IMAP search failed")
        for uid in sorted(map(int, rows[0].split())):
            # IMAP ranges are bidirectional. The server may repeat its last UID.
            if uid <= cursor:
                continue
            process_message(mail, str(uid).encode("ascii"), sender, mailbox, db, api)
            # If interrupted after receipt commit, the next poll skips its body.
            with db:
                db.execute("UPDATE values_store SET value=? WHERE key=?", (str(uid), cursor_key))
            cursor = uid


if __name__ == "__main__":
    run(poll)
