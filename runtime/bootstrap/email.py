"""Use UIDs as locators only. Gmail message IDs survive IMAP UID changes."""

import re
import imaplib
import ssl
from email import policy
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


def poll(api, db, config, connect=imaplib.IMAP4_SSL):
    with connect("imap.gmail.com", ssl_context=ssl.create_default_context(), timeout=20) as mail:
        mail.login(config["mailbox"], Path(config["gmail_password_file"]).read_text().strip())
        if mail.select("INBOX", readonly=True)[0] != "OK":
            raise RuntimeError("IMAP select failed")
        sender = config["owner_email"]
        status, rows = mail.uid("search", None, "FROM", f'"{sender}"')
        if status != "OK":
            raise RuntimeError("IMAP search failed")
        for uid in rows[0].split():
            status, data = mail.uid("fetch", uid, "(X-GM-MSGID)")
            if status != "OK":
                raise RuntimeError("Gmail identity fetch failed")
            key = delivery_id(config["mailbox"], data)
            if delivered(db, key):
                continue
            status, data = mail.uid("fetch", uid, "(BODY.PEEK[])")
            if status != "OK":
                raise RuntimeError("IMAP fetch failed")
            raw = next(item[1] for item in data if isinstance(item, tuple))
            text = mail_text(raw, sender)
            if text is not None:
                api.prompt(key, text, mode="steer")
                receipt(db, key)


if __name__ == "__main__":
    run(poll)
