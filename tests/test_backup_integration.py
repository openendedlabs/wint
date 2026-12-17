"""BACKUP_INTEGRATION=1 uv run pytest -q tests/test_backup_integration.py

Needs local libvirt access, python3-libvirt, qemu-img and qemu-io. Uses only
synthetic inactive definitions and temporary files, with no production config.
"""

import os
import subprocess

import pytest

from conftest import ROOT


@pytest.mark.skipif(os.environ.get("BACKUP_INTEGRATION") != "1", reason="opt-in real libvirt backup test")
def test_real_stopped_backup_rotation_and_failed_replacement(tmp_path):
    result = subprocess.run(
        ["/usr/bin/python3", str(ROOT / "tests/fixtures/native_backup.py"), str(ROOT), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
