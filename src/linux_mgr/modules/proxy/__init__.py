"""Local mihomo (Clash.Meta) proxy management module."""
from __future__ import annotations

from .service import (
    get_proxy_delay,
    load_proxy_config,
    proxy_service_action,
    proxy_status,
    save_proxy_config,
    select_proxy,
    set_proxy_mode,
    update_subscription,
)

__all__ = [
    "get_proxy_delay",
    "load_proxy_config",
    "proxy_service_action",
    "proxy_status",
    "save_proxy_config",
    "select_proxy",
    "set_proxy_mode",
    "update_subscription",
]
