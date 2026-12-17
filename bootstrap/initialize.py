"""Welcome content and designated identity stay stable across ambiguous replies."""

from pathlib import Path
from .dsh_api import delivered, receipt, run


def initialize(api, db, config):
    name = config["session_name"]
    key = f"welcome:{name}:v1"
    if delivered(db, key):
        return
    sessions = api.call("session/list", {})["items"]
    if not any(s["sessionId"] == name for s in sessions):
        result = api.call(
            "session/create", {"sessionId": name, "cwd": config["workspace"], "agentPreset": "standard"}
        )
        if result["sessionId"] != name:
            raise RuntimeError("DSH reused a different session")
    api.call("session/rename", {"sessionId": name, "title": name})
    api.prompt(key, Path(config["welcome_file"]).read_text())
    receipt(db, key)


if __name__ == "__main__":
    run(initialize)
