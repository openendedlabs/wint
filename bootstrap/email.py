"""Read INBOX with IMAP UIDs, never unread flags or unstable sequence numbers.

UIDVALIDITY + UID is the mailbox-scoped durable identity (Message-ID may be
missing or reused). Scan all matching UIDs, including read mail, so restarts
cannot lose a message. The initial poll deliberately forwards existing mail
from the owner. A UIDVALIDITY change rescans; no arbitrary time cutoff loses mail.
"""

import hashlib
import imaplib
import ssl
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from pathlib import Path
from .dsh_api import delivered, receipt, run


def mail_text(raw, sender):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    if len(msg.get_all("From", [])) != 1 or parseaddr(str(msg["From"]))[1].casefold() != sender.casefold():
        return None
    body = msg.get_body(preferencelist=("plain", "html"))
    content = body.get_content() if body else "[No readable body; inspect Gmail for attachments]"
    return f"Email from your primary human\nSubject: {msg.get('Subject', '')}\nDate: {msg.get('Date', '')}\n\n{content}"


def poll(api, db, config, connect=imaplib.IMAP4_SSL):
    if not delivered(db, f"welcome:{config['session_name']}:v1"):
        return
    with connect("imap.gmail.com", ssl_context=ssl.create_default_context(), timeout=20) as mail:
        mail.login(config["mailbox"], Path(config["gmail_password_file"]).read_text().strip())
        if mail.select("INBOX", readonly=True)[0] != "OK":
            raise RuntimeError("IMAP select failed")
        validity = mail.response("UIDVALIDITY")[1][0].decode()
        sender = config["owner_email"]
        status, rows = mail.uid("search", None, "FROM", f'"{sender}"')
        if status != "OK":
            raise RuntimeError("IMAP search failed")
        for uid in rows[0].split():
            identity = f"{config['mailbox']}:INBOX:{validity}:{uid.decode()}"
            key = "mail:" + hashlib.sha256(identity.encode()).hexdigest()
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
