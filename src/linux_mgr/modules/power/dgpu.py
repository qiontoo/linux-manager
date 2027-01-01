"""Short-lived NVIDIA utilization and power samples, gated by passive PCI state."""
from __future__ import annotations

import ctypes as ct
from pathlib import Path
from typing import Any

from .sensors import read_dgpu_power_state


class _Utilization(ct.Structure):
    _fields_ = [("gpu", ct.c_uint), ("memory", ct.c_uint)]


def _active(address: str) -> bool:
    try:
        status = Path("/sys/bus/pci/devices", address, "power/runtime_status").read_text().strip()
    except OSError:
        return False
    return status == "active" and read_dgpu_power_state(address) == "D0"


def _gated(address: str, state: str, mode: str | None, power_unknown: bool) -> bool:
    if state != "D0" or mode not in ("direct", "hybrid") or power_unknown:
        return False
    return mode != "hybrid" or _active(address)


def read_metrics(address: str, state: str, mode: str | None, power_unknown: bool) -> dict[str, Any]:
    """Read utilization and board power in one short NVML session."""
    metrics: dict[str, Any] = {"usage_percent": None, "power_w": None}
    if not _gated(address, state, mode, power_unknown):
        return metrics
    try:
        lib = ct.CDLL("libnvidia-ml.so.1")
        init = lib.nvmlInit_v2
        shutdown = lib.nvmlShutdown
        get_handle = lib.nvmlDeviceGetHandleByPciBusId_v2
        get_rates = lib.nvmlDeviceGetUtilizationRates
        get_power = lib.nvmlDeviceGetPowerUsage
        init.argtypes = shutdown.argtypes = []
        get_handle.argtypes = [ct.c_char_p, ct.POINTER(ct.c_void_p)]
        get_rates.argtypes = [ct.c_void_p, ct.POINTER(_Utilization)]
        get_power.argtypes = [ct.c_void_p, ct.POINTER(ct.c_uint)]
        if init() != 0:
            return metrics
        try:
            # Recheck after library initialization, before acquiring a device.
            if mode == "hybrid" and not _active(address):
                return metrics
            device = ct.c_void_p()
            rates = _Utilization()
            if get_handle(address.encode(), ct.byref(device)) != 0:
                return metrics
            if get_rates(device, ct.byref(rates)) == 0 and rates.gpu <= 100:
                metrics["usage_percent"] = rates.gpu
            milliwatts = ct.c_uint()
            if get_power(device, ct.byref(milliwatts)) == 0 and milliwatts.value <= 1_000_000:
                metrics["power_w"] = round(milliwatts.value / 1000.0, 1)
        finally:
            shutdown()
    except (OSError, AttributeError):
        # Driver absent or NVML API unavailable. Never substitute a zero.
        return metrics
    return metrics


def read_usage(address: str, state: str, mode: str | None, power_unknown: bool) -> int | None:
    return read_metrics(address, state, mode, power_unknown)["usage_percent"]
