"""Submit the welcome once during activation. Retry with the identical request ID."""

from pathlib import Path
from .dsh_api import API, load_config


def activate(api, config):
    name = config["session_name"]
    sessions = api.call("session/list", {})["items"]
    if any(s["sessionId"] == name for s in sessions):
        projection = api.call("session/projections", {"sessionId": name})
        preset = projection["values"].get("agentPreset")
    else:
        result = api.call(
            "session/create", {"sessionId": name, "cwd": config["workspace"], "agentPreset": "standard"}
        )
        if result["sessionId"] != name:
            raise RuntimeError("DSH created a different session")
        preset = result.get("agentPreset")
    if preset != "standard":
        raise RuntimeError("Expected a Standard session")
    api.call("session/rename", {"sessionId": name, "title": name})
    api.prompt(f"welcome:{name}:v1", Path(config["welcome_file"]).read_text())


if __name__ == "__main__":
    config = load_config()
    activate(API(config), config)
