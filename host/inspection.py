#!/usr/bin/env python3
"""Read a verified backup through a read-only libguestfs appliance."""

import argparse
import fcntl
from pathlib import Path
import subprocess

if __package__:
    from .backup import verify
else:
    from backup import verify


def inspect_backup(directory):
    directory = Path(directory).resolve(strict=True)
    # Keep a scheduled replacement from swapping the verified disk underneath us.
    with (directory.parent / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        verify(directory)
        subprocess.run(
            ["guestfish", "--ro", "--format=qcow2", "-a", str(directory / "disk.qcow2"), "-i"], check=True
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup")
    inspect_backup(parser.parse_args().backup)
