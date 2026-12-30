#!/usr/bin/python3 -I
"""Sync the internal eDP panel with rmechrevo mode and Mains power state."""

from __future__ import annotations

import json
import select
import shutil
import socket
import subprocess
import syslog
import threading
import time
from pathlib import Path
from typing import Any, Callable

SOCK_PATH = "/run/rmechrevo/daemon.sock"
POWER_SUPPLY_ROOT = Path("/sys/class/power_supply")
DRM_ROOT = Path("/sys/class/drm")
NVIDIA_DRIVERS = frozenset({"nvidia", "nvidia-drm"})
BUS_DEST = "org.kde.Solid.PowerManagement"
BUS_PATH = "/org/kde/Solid/PowerManagement/Actions/BrightnessControl"
BUS_IFACE = "org.kde.Solid.PowerManagement.Actions.BrightnessControl"
MODE_240 = "2560x1600@240"
MODE_60 = "2560x1600@60"
MAINS_POLL_SECONDS = 0.25
MAINS_DEBOUNCE_SECONDS = 0.5
MODE_SETTLE_SECONDS = 1.5
VERIFY_RETRY_DELAY_SECONDS = 1.5
RECONNECT_SECONDS = 2.0

Logger = Callable[[int, str], None]
DisplayApplier = Callable[[str, bool], str | None]
BrightnessReader = Callable[[], tuple[int | None, int | None]]
BrightnessWriter = Callable[[int], Any]
MainsReader = Callable[[], bool | None]


def _log(level: int, message: str) -> None:
    syslog.syslog(level, message)


def _extract_current_mode_name(output: dict[str, Any]) -> str | None:
    current_id = output.get("currentModeId")
    if current_id is None:
        return None
    current_id_str = str(current_id)
    for mode in output.get("modes", []):
        if isinstance(mode, dict) and str(mode.get("id")) == current_id_str:
            name = mode.get("name")
            if isinstance(name, str) and name:
                return name
    return None


def _mode_matches(current_mode: str | None, target_mode: str) -> bool:
    if not current_mode:
        return False
    if current_mode == target_mode:
        return True
    if "@" in current_mode and "@" in target_mode:
        cur_res, cur_hz = current_mode.split("@", 1)
        tgt_res, tgt_hz = target_mode.split("@", 1)
        if cur_res == tgt_res:
            try:
                return round(float(cur_hz)) == round(float(tgt_hz))
            except ValueError:
                return False
    return False


def detect_internal_output_info(kscreen: str) -> tuple[str | None, str | None]:
    try:
        proc = subprocess.run(
            [kscreen, "-j"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return None, None
        data = json.loads(proc.stdout)
    except Exception:
        return None, None
    fallback: tuple[str, str | None] | None = None
    for out in data.get("outputs", []):
        name = out.get("name", "")
        if not name.startswith("eDP-"):
            continue
        if out.get("connected"):
            mode_name = _extract_current_mode_name(out)
            if out.get("enabled"):
                return name, mode_name
            if fallback is None:
                fallback = (name, mode_name)
    return fallback if fallback is not None else (None, None)


def detect_internal_output(kscreen: str) -> str | None:
    output_name, _ = detect_internal_output_info(kscreen)
    return output_name


def detect_output_driver(output_name: str, drm_root: Path = DRM_ROOT) -> str | None:
    """Return the kernel DRM driver name (e.g. 'nvidia', 'amdgpu') for an output."""
    if not output_name:
        return None
    try:
        candidates = sorted(drm_root.glob(f"card*-{output_name}"))
    except OSError:
        return None
    chosen: Path | None = None
    fallback: Path | None = None
    for entry in candidates:
        try:
            status = (entry / "status").read_text(encoding="utf-8").strip()
        except OSError:
            status = ""
        try:
            enabled = (entry / "enabled").read_text(encoding="utf-8").strip()
        except OSError:
            enabled = ""
        if status == "connected" and enabled == "enabled":
            chosen = entry
            break
        if status == "connected" and fallback is None:
            fallback = entry
        elif fallback is None:
            fallback = entry
    target = chosen or fallback
    if target is None:
        return None
    card_name = target.name.split("-", 1)[0]
    driver_link = drm_root / card_name / "device" / "driver"
    try:
        if not driver_link.exists():
            return None
        return driver_link.resolve().name.lower()
    except OSError:
        return None


def set_refresh(
    mode_str: str,
    hdr_enabled: bool,
    logger: Logger = _log,
    *,
    drm_root: Path = DRM_ROOT,
    sleep_fn: Callable[[float], Any] = time.sleep,
    verify_retry_delay: float = VERIFY_RETRY_DELAY_SECONDS,
) -> str | None:
    kscreen = shutil.which("kscreen-doctor")
    if not kscreen:
        logger(syslog.LOG_WARNING, "kscreen-doctor not found")
        return None
    output_name, prev_mode = detect_internal_output_info(kscreen)
    if not output_name:
        logger(syslog.LOG_WARNING, f"no connected eDP output for {mode_str}")
        return None
    driver = detect_output_driver(output_name, drm_root=drm_root)
    hdr_state = "enable" if hdr_enabled else "disable"
    mode_arg = f"output.{output_name}.mode.{mode_str}"
    if driver in NVIDIA_DRIVERS:
        cmd = [kscreen, mode_arg]
        logger(
            syslog.LOG_INFO,
            f"skipping hdr/wcg on {driver} output {output_name} for {mode_str}",
        )
    else:
        cmd = [
            kscreen,
            mode_arg,
            f"output.{output_name}.hdr.{hdr_state}",
            f"output.{output_name}.wcg.{hdr_state}",
        ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except Exception as exc:
        logger(
            syslog.LOG_WARNING,
            f"display {output_name} {mode_str} hdr={hdr_state} failed: {exc}",
        )
        return None
    if proc.returncode != 0:
        if len(cmd) > 2:
            detail = (proc.stderr or proc.stdout).strip()
            logger(
                syslog.LOG_WARNING,
                f"display {output_name} {mode_str} hdr={hdr_state} failed "
                f"({proc.returncode}): {detail}; retrying mode only",
            )
            try:
                fallback_proc = subprocess.run(
                    [kscreen, mode_arg],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            except Exception as exc:
                logger(
                    syslog.LOG_WARNING,
                    f"display {output_name} {mode_str} mode-only retry failed: {exc}",
                )
                return None
            if fallback_proc.returncode == 0:
                return output_name
            proc = fallback_proc
        detail = (proc.stderr or proc.stdout).strip()
        logger(
            syslog.LOG_WARNING,
            f"display {output_name} {mode_str} hdr={hdr_state} failed "
            f"({proc.returncode}): {detail}",
        )
        return None
    if driver in NVIDIA_DRIVERS:
        _, active_mode = detect_internal_output_info(kscreen)
        if active_mode is not None and not _mode_matches(active_mode, mode_str):
            logger(
                syslog.LOG_WARNING,
                f"display {output_name} stayed at {active_mode} instead of {mode_str}; "
                f"waiting {verify_retry_delay:.1f}s and retrying",
            )
            if verify_retry_delay > 0:
                sleep_fn(verify_retry_delay)
            try:
                retry_proc = subprocess.run(
                    [kscreen, mode_arg],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            except Exception as exc:
                logger(
                    syslog.LOG_WARNING,
                    f"display {output_name} {mode_str} verify-retry raised: {exc}",
                )
                retry_proc = None
            _, active_mode = detect_internal_output_info(kscreen)
            if (
                retry_proc is None
                or retry_proc.returncode != 0
                or (active_mode is not None and not _mode_matches(active_mode, mode_str))
            ):
                heal_mode = prev_mode or active_mode
                logger(
                    syslog.LOG_WARNING,
                    f"display {output_name} failed to apply {mode_str} after retry; "
                    f"healing with {heal_mode}",
                )
                if heal_mode:
                    try:
                        subprocess.run(
                            [kscreen, f"output.{output_name}.mode.{heal_mode}"],
                            capture_output=True,
                            text=True,
                            timeout=5,
                        )
                    except Exception as exc:
                        logger(
                            syslog.LOG_WARNING,
                            f"display {output_name} heal {heal_mode} failed: {exc}",
                        )
                return None
    return output_name


def get_brightness(logger: Logger = _log) -> tuple[int | None, int | None]:
    try:
        cur = subprocess.run(
            ["busctl", "--user", "call", BUS_DEST, BUS_PATH, BUS_IFACE, "brightness"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        mx = subprocess.run(
            ["busctl", "--user", "call", BUS_DEST, BUS_PATH, BUS_IFACE, "brightnessMax"],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except Exception as exc:
        logger(syslog.LOG_WARNING, f"brightness read failed: {exc}")
        return None, None
    if cur.returncode == 0 and mx.returncode == 0:
        try:
            return int(cur.stdout.split()[-1]), int(mx.stdout.split()[-1])
        except (IndexError, ValueError):
            logger(syslog.LOG_WARNING, "brightness read returned invalid output")
    return None, None


def set_brightness(value: int, logger: Logger = _log) -> bool:
    try:
        proc = subprocess.run(
            [
                "busctl",
                "--user",
                "call",
                BUS_DEST,
                BUS_PATH,
                BUS_IFACE,
                "setBrightnessSilent",
                "i",
                str(value),
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except Exception as exc:
        logger(syslog.LOG_WARNING, f"brightness write failed: {exc}")
        return False
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        logger(
            syslog.LOG_WARNING,
            f"brightness write failed ({proc.returncode}): {detail}",
        )
        return False
    return True


def read_mains_online(power_supply_root: Path = POWER_SUPPLY_ROOT) -> bool | None:
    try:
        entries = sorted(power_supply_root.iterdir())
    except OSError:
        return None
    saw_valid = False
    for entry in entries:
        try:
            supply_type = (entry / "type").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if supply_type != "Mains":
            continue
        try:
            online = int((entry / "online").read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        saw_valid = True
        if online > 0:
            return True
    return False if saw_valid else None


def mains_from_status_payload(payload: dict[str, Any]) -> bool | None:
    battery_info = payload.get("battery_info")
    if not isinstance(battery_info, dict):
        return None
    if battery_info.get("ac_known") is not True:
        return None
    online = battery_info.get("is_ac_online")
    if isinstance(online, bool):
        return online
    return None


class MainsDebouncer:
    def __init__(self, debounce_seconds: float = MAINS_DEBOUNCE_SECONDS, initial: bool | None = None) -> None:
        self.debounce_seconds = max(0.0, float(debounce_seconds))
        self.stable = initial
        self._candidate: bool | None = None
        self._candidate_since: float | None = None

    def update(self, raw: bool | None, now: float) -> bool | None:
        if raw is None:
            return None
        raw = bool(raw)
        if self.stable is None:
            self.stable = raw
            self._candidate = None
            self._candidate_since = None
            return raw
        if raw == self.stable:
            self._candidate = None
            self._candidate_since = None
            return None
        if raw != self._candidate:
            self._candidate = raw
            self._candidate_since = now
        if (
            self.debounce_seconds <= 0
            or self._candidate_since is None
            or now - self._candidate_since >= self.debounce_seconds
        ):
            self.stable = raw
            self._candidate = None
            self._candidate_since = None
            return raw
        return None


class DisplaySyncController:
    def __init__(
        self,
        *,
        apply_display: DisplayApplier = set_refresh,
        get_brightness_value: BrightnessReader = get_brightness,
        set_brightness_value: BrightnessWriter = set_brightness,
        logger: Logger = _log,
        settle_seconds: float = 0.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._apply_display = apply_display
        self._get_brightness = get_brightness_value
        self._set_brightness = set_brightness_value
        self._logger = logger
        self._settle_seconds = max(0.0, float(settle_seconds))
        self._clock = clock
        self.mode: int | None = None
        self.mains_online: bool | None = None
        self._last_display_low_power: bool | None = None
        self._office_active: bool | None = None
        self._saved_brightness: int | None = None
        self._pending_display_at: float | None = None

    def _desired_low_power(self) -> bool | None:
        if self.mains_online is False:
            return True
        if self.mode is None:
            return None
        return self.mode == 2

    def _sync_display(self) -> bool:
        low_power = self._desired_low_power()
        if low_power is None or low_power == self._last_display_low_power:
            return False
        if low_power:
            mode_str, hdr_enabled = MODE_60, False
        else:
            mode_str, hdr_enabled = MODE_240, True
        try:
            output_name = self._apply_display(mode_str, hdr_enabled)
        except Exception as exc:
            output_name = None
            self._logger(
                syslog.LOG_WARNING,
                f"display apply {mode_str} hdr={hdr_enabled} raised: {exc}",
            )
        if output_name is not None:
            self._last_display_low_power = low_power
        hdr_label = "on" if hdr_enabled else "off"
        self._logger(
            syslog.LOG_INFO,
            f"mode={self.mode} mains={self.mains_online} -> "
            f"{output_name or 'unknown'} {mode_str} + hdr={hdr_label}",
        )
        return True

    def flush_pending_display(self, now: float | None = None) -> bool:
        if self._pending_display_at is None:
            return False
        current = self._clock() if now is None else now
        if current < self._pending_display_at:
            return False
        self._pending_display_at = None
        return self._sync_display()

    def _sync_brightness(self) -> bool:
        office = self.mode == 2
        if office == self._office_active:
            return False
        previous = self._office_active
        self._office_active = office
        if office:
            cur, mx = self._get_brightness()
            if cur is not None and mx and mx > 0:
                target = mx // 2
                if cur > target:
                    self._saved_brightness = cur
                    self._set_brightness(target)
                    self._logger(
                        syslog.LOG_INFO,
                        f"office -> 50% brightness cap ({cur} -> {target}/{mx})",
                    )
                    return True
            return False
        if previous is True and self._saved_brightness is not None:
            restore = self._saved_brightness
            self._saved_brightness = None
            self._set_brightness(restore)
            self._logger(syslog.LOG_INFO, f"left office -> restore brightness {restore}")
            return True
        return False

    def set_mode(self, mode: int | str, *, defer_display: bool = False) -> bool:
        try:
            parsed_mode = int(mode)
        except (TypeError, ValueError):
            return False
        self.mode = parsed_mode
        if defer_display and self._settle_seconds > 0:
            desired = self._desired_low_power()
            if desired is not None and desired != self._last_display_low_power:
                self._pending_display_at = self._clock() + self._settle_seconds
            else:
                self._pending_display_at = None
            display_changed = False
        else:
            self._pending_display_at = None
            display_changed = self._sync_display()
        brightness_changed = self._sync_brightness()
        return display_changed or brightness_changed

    def update_mains(self, online: bool | None) -> bool:
        if online is None:
            return False
        self.mains_online = bool(online)
        if self._pending_display_at is not None:
            desired = self._desired_low_power()
            if desired is None or desired == self._last_display_low_power:
                self._pending_display_at = None
            return False
        return self._sync_display()

    def handle_message(self, msg: dict[str, Any]) -> bool:
        mtype = msg.get("type")
        payload = msg.get("payload") or {}
        if mtype == "FullStatus":
            if "mode" not in payload:
                return False
            return self.set_mode(payload["mode"], defer_display=False)
        if mtype == "ModeChanged":
            if not payload.get("success", True) or "mode" not in payload:
                return False
            return self.set_mode(payload["mode"], defer_display=True)
        return False


def _poll_mains(
    controller: DisplaySyncController,
    debouncer: MainsDebouncer,
    reader: MainsReader,
    clock: Callable[[], float],
) -> bool:
    stable = debouncer.update(reader(), clock())
    if stable is None:
        return False
    return controller.update_mains(stable)


def _serve_connection(
    client: socket.socket,
    controller: DisplaySyncController,
    debouncer: MainsDebouncer,
    stop_event: threading.Event,
    *,
    reader: MainsReader,
    clock: Callable[[], float],
    poll_seconds: float,
    logger: Logger,
) -> None:
    buffer = bytearray()
    client.setblocking(False)
    while not stop_event.is_set():
        _poll_mains(controller, debouncer, reader, clock)
        controller.flush_pending_display(clock())
        try:
            readable, _, _ = select.select([client], [], [], poll_seconds)
        except InterruptedError:
            continue
        if not readable:
            controller.flush_pending_display(clock())
            continue
        try:
            chunk = client.recv(65536)
        except BlockingIOError:
            continue
        if not chunk:
            raise ConnectionError("rmechrevo daemon closed the socket")
        buffer.extend(chunk)
        while b"\n" in buffer:
            raw, _, remainder = buffer.partition(b"\n")
            buffer = bytearray(remainder)
            if not raw.strip():
                continue
            try:
                msg = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                logger(syslog.LOG_WARNING, f"invalid daemon message: {exc}")
                continue
            if isinstance(msg, dict):
                payload = msg.get("payload") or {}
                if msg.get("type") == "FullStatus" and isinstance(payload, dict):
                    mains_online = mains_from_status_payload(payload)
                    if mains_online is not None:
                        stable = debouncer.update(mains_online, clock())
                        if stable is not None:
                            controller.update_mains(stable)
                controller.handle_message(msg)
        controller.flush_pending_display(clock())


def run_sync(
    stop_event: threading.Event | None = None,
    *,
    socket_path: str = SOCK_PATH,
    power_supply_root: Path = POWER_SUPPLY_ROOT,
    poll_seconds: float = MAINS_POLL_SECONDS,
    debounce_seconds: float = MAINS_DEBOUNCE_SECONDS,
    mode_settle_seconds: float = MODE_SETTLE_SECONDS,
    reconnect_seconds: float = RECONNECT_SECONDS,
    controller: DisplaySyncController | None = None,
    reader: MainsReader | None = None,
    clock: Callable[[], float] = time.monotonic,
    logger: Logger = _log,
) -> None:
    stop = stop_event or threading.Event()
    mains_reader = reader or (lambda: read_mains_online(power_supply_root))
    initial = mains_reader()
    debouncer = MainsDebouncer(debounce_seconds, initial=initial)
    sync = controller or DisplaySyncController(
        logger=logger,
        settle_seconds=mode_settle_seconds,
        clock=clock,
    )
    if initial is not None:
        sync.update_mains(initial)

    while not stop.is_set():
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.settimeout(3.0)
            client.connect(socket_path)
            client.settimeout(None)
            _serve_connection(
                client,
                sync,
                debouncer,
                stop,
                reader=mains_reader,
                clock=clock,
                poll_seconds=poll_seconds,
                logger=logger,
            )
        except Exception as exc:
            if not stop.is_set():
                logger(syslog.LOG_WARNING, f"reconnecting after error: {exc}")
        finally:
            client.close()

        deadline = clock() + reconnect_seconds
        while not stop.is_set():
            _poll_mains(sync, debouncer, mains_reader, clock)
            sync.flush_pending_display(clock())
            remaining = deadline - clock()
            if remaining <= 0:
                break
            stop.wait(min(poll_seconds, remaining))


def main() -> None:
    syslog.openlog("rmechrevo-display-sync")
    try:
        run_sync()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
