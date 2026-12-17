import importlib.util
from io import StringIO
from pathlib import Path
from dotenv import dotenv_values

spec = importlib.util.spec_from_file_location(
    "deployment_validation", Path(__file__).parents[2] / "config/deployment.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def secrets(text):
    # Parse dotenv as data, never source shell code or export credentials.
    values = dotenv_values(stream=StringIO(text), interpolate=False)
    required = (
        "FIREWORKS_API_KEY",
        "BRAVE_API_KEY",
        "KAGI_API_KEY",
        "GMAIL_APP_PASSWORD",
        "BITWARDEN_MASTER_PASSWORD",
    )
    if any(not values.get(key) for key in required):
        raise ValueError("Missing required secret in external dotenv file")
    return {key: values[key] for key in required}


class FilterModule:
    def filters(self):
        return {
            "validate_deployment": module.validate,
            "protected_networks": module.protected,
            "deployment_secrets": secrets,
        }
