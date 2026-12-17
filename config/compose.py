"""Preserve the pinned Standard preset; change its persona and add capabilities.

Loader patches replace whole configs. Rather than copying the Standard preset
into this repo (and silently diverging), read the installed release's preset and
preserve its tagged JS expressions. Output is private guest configuration only.
"""

import argparse
import json
import os
from pathlib import Path
import yaml


class JS(str):
    pass


class Loader(yaml.SafeLoader):
    pass


class Dumper(yaml.SafeDumper):
    pass


Loader.add_constructor("tag:yaml.org,2002:js", lambda loader, node: JS(loader.construct_scalar(node)))
Dumper.add_representer(JS, lambda dumper, value: dumper.represent_scalar("tag:yaml.org,2002:js", value))


def compose(standard, overlay, prompt):
    preset = next(r for r in standard[0]["insert"] if r["id"] == "preset-standard")
    rows = preset["config"]["plugins"]
    persona = next(r for r in rows if r["id"] == "persona")
    persona["config"] = {"prefix": prompt}
    rows.extend(
        [
            {"id": "tool-terminal", "name": "@deepseek-ai/dsh-tool-terminal"},
            {"id": "kagi-extract", "name": overlay.pop("_kagi_package")},
            {
                "id": "office",
                "name": "@deepseek-ai/dsh-skill-office",
                "config": {"pythonEnvironment": "user"},
            },
        ]
    )
    return overlay["patch"] + [{"id": preset["id"], "config": preset["config"]}]


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("standard")
    parser.add_argument("overlay")
    parser.add_argument("prompt")
    parser.add_argument("destination")
    args = parser.parse_args()
    standard = yaml.load(Path(args.standard).read_text(), Loader=Loader)
    overlay = json.loads(Path(args.overlay).read_text())
    output = compose(standard, overlay, Path(args.prompt).read_text())
    Path(args.destination).write_text(yaml.dump(output, Dumper=Dumper, sort_keys=False, allow_unicode=True))
