from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Sequence


def find_qroot() -> str | None:
    candidate = Path.home() / ".local" / "bin" / "qroot"
    if candidate.is_file():
        return str(candidate)
    return shutil.which("qroot")


def build_privileged_command(command: Sequence[str], mode: str = "cli") -> list[str]:
    """Build an elevated command list using qroot (CLI) or pkexec (GUI)."""
    if mode == "gui":
        pkexec = shutil.which("pkexec")
        if pkexec:
            return [pkexec, *command]
        qroot = find_qroot()
        if not qroot:
            raise RuntimeError("Neither pkexec nor qroot is available for elevation.")
        return [qroot, *command]

    qroot = find_qroot()
    if qroot:
        return [qroot, *command]
    pkexec = shutil.which("pkexec")
    if not pkexec:
        raise RuntimeError("Neither qroot nor pkexec is available for elevation.")
    return [pkexec, *command]


def run_privileged(command: Sequence[str], mode: str = "cli", timeout: float = 15.0) -> subprocess.CompletedProcess[str]:
    """Run a command with elevated privileges using qroot (CLI) or pkexec (GUI)."""
    full_cmd = build_privileged_command(command, mode=mode)
    return subprocess.run(
        full_cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
