"""Peripherals management module (Rapoo VT series mice over hidraw)."""
from __future__ import annotations

from .protocol import (
    KEY_SCAN_RATE_ALLOWED,
    KEY_SCAN_RATE_VALUES,
    LABEL_TO_POLLING_RATE,
    LOD_SCALE_LV,
    LOD_SCALE_MV,
    POLLING_RATE_LABELS,
    POLLING_RATE_SLOTS,
    POLLING_SLOTS_FOR_SENSOR_MODE,
    SENSOR_MODE_VALUES,
)
from .service import (
    apply_power_link,
    default_backup_path,
    list_mice,
    load_power_link,
    mouse_apply_settings,
    mouse_backup,
    mouse_restore,
    mouse_status,
    save_power_link,
)

__all__ = [
    "KEY_SCAN_RATE_ALLOWED",
    "KEY_SCAN_RATE_VALUES",
    "LABEL_TO_POLLING_RATE",
    "LOD_SCALE_LV",
    "LOD_SCALE_MV",
    "POLLING_RATE_LABELS",
    "POLLING_RATE_SLOTS",
    "POLLING_SLOTS_FOR_SENSOR_MODE",
    "SENSOR_MODE_VALUES",
    "apply_power_link",
    "default_backup_path",
    "list_mice",
    "load_power_link",
    "mouse_apply_settings",
    "mouse_backup",
    "mouse_restore",
    "mouse_status",
    "save_power_link",
]
