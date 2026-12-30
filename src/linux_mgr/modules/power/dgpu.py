"""Short-lived NVIDIA utilization samples, gated by passive PCI state."""
from __future__ import annotations

import ctypes as ct
from pathlib import Path

from .sensors import read_dgpu_power_state


class _Utilization(ct.Structure):
    _fields_ = [("gpu", ct.c_uint), ("memory", ct.c_uint)]


def _active(address: str) -> bool:
    try:
        status = Path("/sys/bus/pci/devices", address, "power/runtime_status").read_text().strip()
    except OSError:
        return False
    return status == "active" and read_dgpu_power_state(address) == "D0"


def read_usage(address: str, state: str, mode: str | None, power_unknown: bool) -> int | None:
    if state != "D0" or mode not in ("direct", "hybrid") or power_unknown:
        return None
    if mode == "hybrid" and not _active(address):
        return None
    try:
        lib = ct.CDLL("libnvidia-ml.so.1")
        init = lib.nvmlInit_v2
        shutdown = lib.nvmlShutdown
        get_handle = lib.nvmlDeviceGetHandleByPciBusId_v2
        get_rates = lib.nvmlDeviceGetUtilizationRates
        init.argtypes = shutdown.argtypes = []
        get_handle.argtypes = [ct.c_char_p, ct.POINTER(ct.c_void_p)]
        get_rates.argtypes = [ct.c_void_p, ct.POINTER(_Utilization)]
        if init() != 0:
            return None
        try:
            # Recheck after library initialization, before acquiring a device.
            if mode == "hybrid" and not _active(address):
                return None
            device = ct.c_void_p()
            rates = _Utilization()
            if get_handle(address.encode(), ct.byref(device)) != 0:
                return None
            if get_rates(device, ct.byref(rates)) == 0 and rates.gpu <= 100:
                return rates.gpu
        finally:
            shutdown()
    except (OSError, AttributeError):
        # Driver absent or NVML API unavailable. Never substitute a zero.
        return None
    return None
