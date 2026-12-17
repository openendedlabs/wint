"""Conservative activity checks include persisted inboxes of cold sessions.

Alpha.4's selectModel resumes an Agent without waking its driver. Use DSH's
pinned session-auto-resume plugin for interrupted execution; never invent a
second continuation engine or add an idle message on top of pending input.
"""

import uuid
from .dsh_api import delivered, run


def idle(api, db, config):
    if not delivered(db, f"welcome:{config['session_name']}:v1"):
        return
    sessions = api.call("session/list", {})["items"]
    for session in sessions:
        sid = session["sessionId"]
        state = api.call("session/state", {"sessionId": sid})
        if state["running"] or state["pendingInput"] or state["queue"]:
            return
        if state["queue"] is None:
            p = api.call("session/projections", {"sessionId": sid})
            if not p or p["kind"] != "sequenced":
                raise RuntimeError("Cannot establish cold session activity")
            values = p["values"]
            inbox = values.get("inbox")
            if inbox is None:
                raise RuntimeError("Missing inbox projection")
            if inbox["next-turn"] or inbox["next-step"]:
                return
    # Persist an outstanding wake identity before sending. Ambiguous failures
    # retry it; only a confirmed acceptance permits a later, fresh wake.
    row = db.execute("SELECT value FROM values_store WHERE key='idle-request'").fetchone()
    request_id = row[0] if row else f"idle:{uuid.uuid4()}"
    db.execute("INSERT OR REPLACE INTO values_store VALUES ('idle-request', ?)", (request_id,))
    db.commit()
    api.prompt(request_id, "Resume your work. Check whether downtime affected any commitments.")
    db.execute("DELETE FROM values_store WHERE key='idle-request'")
    db.commit()


if __name__ == "__main__":
    run(idle)
