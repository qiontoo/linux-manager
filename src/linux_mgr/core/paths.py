from __future__ import annotations

import os
from pathlib import Path


def config_root() -> Path:
    override = os.environ.get("LINUX_MGR_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "linux-manager"


def config_file() -> Path:
    return config_root() / "config.toml"


def registry_dir() -> Path:
    return config_root() / "registry"


def registry_file(name: str) -> Path:
    return registry_dir() / f"{name}.toml"


def backup_dir() -> Path:
    return config_root() / "backups"
