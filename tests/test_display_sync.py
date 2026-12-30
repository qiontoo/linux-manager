from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from linux_mgr.modules.power import display_sync as ds


class FakeProcess:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class TestDisplaySyncHelpers(unittest.TestCase):
    def test_detect_internal_output_prefers_enabled_edp2(self) -> None:
        payload = {
            "outputs": [
                {"name": "HDMI-1", "connected": True, "enabled": True},
                {"name": "eDP-1", "connected": True, "enabled": False},
                {"name": "eDP-2", "connected": True, "enabled": True},
            ]
        }
        with patch.object(
            ds.subprocess,
            "run",
            return_value=FakeProcess(stdout=json.dumps(payload)),
        ):
            self.assertEqual(ds.detect_internal_output("/usr/bin/kscreen-doctor"), "eDP-2")

    def test_detect_output_driver_reads_connected_card_driver(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            drivers = root / "drivers"
            (drivers / "amdgpu").mkdir(parents=True)
            (drivers / "nvidia").mkdir(parents=True)

            (root / "card1" / "device").mkdir(parents=True)
            (root / "card1" / "device" / "driver").symlink_to(drivers / "amdgpu")
            c1 = root / "card1-eDP-1"
            c1.mkdir()
            (c1 / "status").write_text("disconnected\n", encoding="utf-8")
            (c1 / "enabled").write_text("disabled\n", encoding="utf-8")

            (root / "card2" / "device").mkdir(parents=True)
            (root / "card2" / "device" / "driver").symlink_to(drivers / "nvidia")
            c2 = root / "card2-eDP-2"
            c2.mkdir()
            (c2 / "status").write_text("connected\n", encoding="utf-8")
            (c2 / "enabled").write_text("enabled\n", encoding="utf-8")

            self.assertEqual(ds.detect_output_driver("eDP-2", drm_root=root), "nvidia")
            self.assertEqual(ds.detect_output_driver("eDP-1", drm_root=root), "amdgpu")
            self.assertIsNone(ds.detect_output_driver("eDP-9", drm_root=root))

    def test_set_refresh_uses_one_atomic_kscreen_call_for_amdgpu(self) -> None:
        query = FakeProcess(
            stdout=json.dumps(
                {
                    "outputs": [
                        {"name": "eDP-1", "connected": True, "enabled": True},
                        {"name": "eDP-2", "connected": False, "enabled": False},
                    ]
                }
            )
        )
        apply_result = FakeProcess()
        calls: list[list[str]] = []

        def fake_run(args, **kwargs):
            calls.append(args)
            return query if args[-1] == "-j" else apply_result

        with (
            patch.object(ds.shutil, "which", return_value="/usr/bin/kscreen-doctor"),
            patch.object(ds, "detect_output_driver", return_value="amdgpu"),
            patch.object(ds.subprocess, "run", side_effect=fake_run),
        ):
            output = ds.set_refresh(ds.MODE_60, False, logger=lambda *_: None)

        self.assertEqual(output, "eDP-1")
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            calls[1],
            [
                "/usr/bin/kscreen-doctor",
                "output.eDP-1.mode.2560x1600@60",
                "output.eDP-1.hdr.disable",
                "output.eDP-1.wcg.disable",
            ],
        )

    def test_set_refresh_240_enables_hdr_and_wcg_on_amdgpu(self) -> None:
        query = FakeProcess(
            stdout=json.dumps(
                {"outputs": [{"name": "eDP-1", "connected": True, "enabled": True}]}
            )
        )
        calls: list[list[str]] = []

        def fake_run(args, **kwargs):
            calls.append(args)
            return query if args[-1] == "-j" else FakeProcess()

        with (
            patch.object(ds.shutil, "which", return_value="/usr/bin/kscreen-doctor"),
            patch.object(ds, "detect_output_driver", return_value="amdgpu"),
            patch.object(ds.subprocess, "run", side_effect=fake_run),
        ):
            ds.set_refresh(ds.MODE_240, True, logger=lambda *_: None)

        self.assertEqual(
            calls[1][1:],
            [
                "output.eDP-1.mode.2560x1600@240",
                "output.eDP-1.hdr.enable",
                "output.eDP-1.wcg.enable",
            ],
        )

    def test_set_refresh_skips_hdr_and_wcg_on_nvidia(self) -> None:
        query = FakeProcess(
            stdout=json.dumps(
                {"outputs": [{"name": "eDP-2", "connected": True, "enabled": True}]}
            )
        )
        calls: list[list[str]] = []

        def fake_run(args, **kwargs):
            calls.append(args)
            return query if args[-1] == "-j" else FakeProcess()

        with (
            patch.object(ds.shutil, "which", return_value="/usr/bin/kscreen-doctor"),
            patch.object(ds, "detect_output_driver", return_value="nvidia"),
            patch.object(ds.subprocess, "run", side_effect=fake_run),
        ):
            out240 = ds.set_refresh(ds.MODE_240, True, logger=lambda *_: None)
            out60 = ds.set_refresh(ds.MODE_60, False, logger=lambda *_: None)

        self.assertEqual(out240, "eDP-2")
        self.assertEqual(out60, "eDP-2")
        self.assertEqual(calls[1], ["/usr/bin/kscreen-doctor", "output.eDP-2.mode.2560x1600@240"])
        self.assertEqual(calls[4], ["/usr/bin/kscreen-doctor", "output.eDP-2.mode.2560x1600@60"])

    def test_set_refresh_on_nvidia_retries_when_mode_did_not_apply(self) -> None:
        def payload(mode_id: str) -> FakeProcess:
            return FakeProcess(
                stdout=json.dumps(
                    {
                        "outputs": [
                            {
                                "name": "eDP-2",
                                "connected": True,
                                "enabled": True,
                                "currentModeId": mode_id,
                                "modes": [
                                    {"id": "1", "name": "2560x1600@60"},
                                    {"id": "3", "name": "2560x1600@240"},
                                ],
                            }
                        ]
                    }
                )
            )

        queries = [payload("1"), payload("1"), payload("3")]
        calls: list[list[str]] = []
        sleeps: list[float] = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if args[-1] == "-j":
                return queries.pop(0)
            return FakeProcess()

        with (
            patch.object(ds.shutil, "which", return_value="/usr/bin/kscreen-doctor"),
            patch.object(ds, "detect_output_driver", return_value="nvidia"),
            patch.object(ds.subprocess, "run", side_effect=fake_run),
        ):
            out = ds.set_refresh(
                ds.MODE_240,
                True,
                logger=lambda *_: None,
                sleep_fn=sleeps.append,
                verify_retry_delay=1.5,
            )

        self.assertEqual(out, "eDP-2")
        self.assertEqual(sleeps, [1.5])
        self.assertEqual(
            [c for c in calls if c[-1] != "-j"],
            [
                ["/usr/bin/kscreen-doctor", "output.eDP-2.mode.2560x1600@240"],
                ["/usr/bin/kscreen-doctor", "output.eDP-2.mode.2560x1600@240"],
            ],
        )

    def test_set_refresh_on_nvidia_heals_previous_mode_if_retry_still_stuck(self) -> None:
        stuck = FakeProcess(
            stdout=json.dumps(
                {
                    "outputs": [
                        {
                            "name": "eDP-2",
                            "connected": True,
                            "enabled": True,
                            "currentModeId": "1",
                            "modes": [
                                {"id": "1", "name": "2560x1600@60"},
                                {"id": "3", "name": "2560x1600@240"},
                            ],
                        }
                    ]
                }
            )
        )
        calls: list[list[str]] = []

        def fake_run(args, **kwargs):
            calls.append(args)
            return stuck if args[-1] == "-j" else FakeProcess()

        with (
            patch.object(ds.shutil, "which", return_value="/usr/bin/kscreen-doctor"),
            patch.object(ds, "detect_output_driver", return_value="nvidia"),
            patch.object(ds.subprocess, "run", side_effect=fake_run),
        ):
            out = ds.set_refresh(
                ds.MODE_240,
                True,
                logger=lambda *_: None,
                sleep_fn=lambda _: None,
                verify_retry_delay=1.5,
            )

        self.assertIsNone(out)
        self.assertEqual(
            [c for c in calls if c[-1] != "-j"],
            [
                ["/usr/bin/kscreen-doctor", "output.eDP-2.mode.2560x1600@240"],
                ["/usr/bin/kscreen-doctor", "output.eDP-2.mode.2560x1600@240"],
                ["/usr/bin/kscreen-doctor", "output.eDP-2.mode.2560x1600@60"],
            ],
        )

    def test_set_refresh_falls_back_to_mode_only_when_hdr_call_fails(self) -> None:
        query = FakeProcess(
            stdout=json.dumps(
                {"outputs": [{"name": "eDP-1", "connected": True, "enabled": True}]}
            )
        )
        calls: list[list[str]] = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if args[-1] == "-j":
                return query
            if len(args) > 2:
                return FakeProcess(returncode=1, stderr="atomic test failed")
            return FakeProcess(returncode=0)

        with (
            patch.object(ds.shutil, "which", return_value="/usr/bin/kscreen-doctor"),
            patch.object(ds, "detect_output_driver", return_value="amdgpu"),
            patch.object(ds.subprocess, "run", side_effect=fake_run),
        ):
            output = ds.set_refresh(ds.MODE_240, True, logger=lambda *_: None)

        self.assertEqual(output, "eDP-1")
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[2], ["/usr/bin/kscreen-doctor", "output.eDP-1.mode.2560x1600@240"])

    def test_read_mains_online_scans_mains_type_not_fixed_name(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            battery = root / "BAT0"
            battery.mkdir()
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            (battery / "online").write_text("0\n", encoding="utf-8")

            adapter = root / "ADP1"
            adapter.mkdir()
            (adapter / "type").write_text("Mains\n", encoding="utf-8")
            (adapter / "online").write_text("0\n", encoding="utf-8")
            self.assertIs(ds.read_mains_online(root), False)

            (adapter / "online").write_text("1\n", encoding="utf-8")
            self.assertIs(ds.read_mains_online(root), True)

    def test_read_mains_online_returns_none_without_mains(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            battery = root / "BAT0"
            battery.mkdir()
            (battery / "type").write_text("Battery\n", encoding="utf-8")
            self.assertIsNone(ds.read_mains_online(root))

    def test_mains_from_full_status_uses_official_battery_info_fields(self) -> None:
        payload = {
            "battery_info": {
                "is_ac_online": False,
                "ac_known": True,
            }
        }
        self.assertIs(ds.mains_from_status_payload(payload), False)
        self.assertIsNone(
            ds.mains_from_status_payload(
                {"battery_info": {"is_ac_online": False, "ac_known": False}}
            )
        )

    def test_get_and_set_brightness_keep_busctl_contract(self) -> None:
        outputs = [
            FakeProcess(stdout="u 900\n"),
            FakeProcess(stdout="u 1000\n"),
        ]
        with patch.object(ds.subprocess, "run", side_effect=outputs) as run:
            self.assertEqual(ds.get_brightness(logger=lambda *_: None), (900, 1000))
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0][-1], "brightness")
        self.assertEqual(run.call_args_list[1].args[0][-1], "brightnessMax")

        with patch.object(
            ds.subprocess, "run", return_value=FakeProcess()
        ) as run:
            self.assertTrue(ds.set_brightness(500, logger=lambda *_: None))
        self.assertEqual(
            run.call_args.args[0],
            [
                "busctl",
                "--user",
                "call",
                ds.BUS_DEST,
                ds.BUS_PATH,
                ds.BUS_IFACE,
                "setBrightnessSilent",
                "i",
                "500",
            ],
        )

    def test_set_refresh_logs_failure_without_raising(self) -> None:
        query = FakeProcess(
            stdout=json.dumps(
                {"outputs": [{"name": "eDP-2", "connected": True, "enabled": True}]}
            )
        )
        calls: list[list[str]] = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if args[-1] == "-j":
                return query
            return FakeProcess(returncode=1, stderr="failed")

        logs: list[tuple[int, str]] = []
        with (
            patch.object(ds.shutil, "which", return_value="/usr/bin/kscreen-doctor"),
            patch.object(ds, "detect_output_driver", return_value="amdgpu"),
            patch.object(ds.subprocess, "run", side_effect=fake_run),
        ):
            self.assertIsNone(
                ds.set_refresh(ds.MODE_60, False, logger=lambda level, msg: logs.append((level, msg)))
            )
        self.assertEqual(calls[1][0], "/usr/bin/kscreen-doctor")
        self.assertTrue(any("failed (1): failed" in msg for _, msg in logs))


class TestMainsDebouncer(unittest.TestCase):
    def test_requires_stable_change_and_emits_once(self) -> None:
        debouncer = ds.MainsDebouncer(0.5, initial=True)
        self.assertIsNone(debouncer.update(False, 0.0))
        self.assertIsNone(debouncer.update(False, 0.49))
        self.assertIs(debouncer.update(False, 0.5), False)
        self.assertIsNone(debouncer.update(False, 1.0))

    def test_bounce_resets_candidate(self) -> None:
        debouncer = ds.MainsDebouncer(0.5, initial=True)
        self.assertIsNone(debouncer.update(False, 0.0))
        self.assertIsNone(debouncer.update(True, 0.2))
        self.assertIsNone(debouncer.update(False, 0.3))
        self.assertIsNone(debouncer.update(False, 0.7))
        self.assertIs(debouncer.update(False, 0.8), False)

    def test_none_readings_are_ignored(self) -> None:
        debouncer = ds.MainsDebouncer(0.5, initial=True)
        self.assertIsNone(debouncer.update(None, 0.0))
        self.assertIsNone(debouncer.update(False, 0.1))
        self.assertIsNone(debouncer.update(None, 0.3))
        self.assertIs(debouncer.update(False, 0.6), False)

    def test_first_known_value_is_accepted(self) -> None:
        debouncer = ds.MainsDebouncer(0.5)
        self.assertIs(debouncer.update(False, 0.0), False)
        self.assertIs(debouncer.stable, False)


class TestDisplaySyncController(unittest.TestCase):
    def make_controller(
        self,
        cur: int | None = 800,
        maximum: int | None = 1000,
    ) -> tuple[ds.DisplaySyncController, list[tuple[str, bool]], list[int]]:
        displays: list[tuple[str, bool]] = []
        writes: list[int] = []
        controller = ds.DisplaySyncController(
            apply_display=lambda mode, hdr: (displays.append((mode, hdr)) or "eDP-2"),
            get_brightness_value=lambda: (cur, maximum),
            set_brightness_value=lambda value: (writes.append(value) or True),
            logger=lambda *_: None,
        )
        return controller, displays, writes

    def test_low_power_if_unplugged_or_office(self) -> None:
        controller, displays, _ = self.make_controller()
        controller.update_mains(True)
        controller.handle_message({"type": "FullStatus", "payload": {"mode": 1}})
        self.assertEqual(displays, [(ds.MODE_240, True)])

        controller.update_mains(False)
        self.assertEqual(displays[-1], (ds.MODE_60, False))

        controller.set_mode(2)
        self.assertEqual(len(displays), 2)

        controller.update_mains(True)
        self.assertEqual(len(displays), 2)

        controller.set_mode(0)
        self.assertEqual(displays[-1], (ds.MODE_240, True))

    def test_office_while_unplugged_does_not_reapply_display(self) -> None:
        controller, displays, writes = self.make_controller()
        controller.update_mains(False)
        controller.handle_message({"type": "FullStatus", "payload": {"mode": 1}})
        self.assertEqual(displays, [(ds.MODE_60, False)])

        controller.set_mode(2)
        self.assertEqual(displays, [(ds.MODE_60, False)])
        self.assertEqual(writes, [500])

        controller.set_mode(1)
        self.assertEqual(displays, [(ds.MODE_60, False)])
        self.assertEqual(writes, [500, 800])

        controller.update_mains(True)
        self.assertEqual(displays[-1], (ds.MODE_240, True))

    def test_duplicate_events_and_successful_mode_changed_are_deduplicated(self) -> None:
        controller, displays, writes = self.make_controller()
        controller.update_mains(True)
        message = {"type": "ModeChanged", "payload": {"mode": 2, "success": True}}
        controller.handle_message(message)
        controller.handle_message(message)
        controller.handle_message({"type": "FullStatus", "payload": {"mode": 2}})
        self.assertEqual(displays, [(ds.MODE_60, False)])
        self.assertEqual(writes, [500])

        controller.handle_message({"type": "ModeChanged", "payload": {"mode": 0, "success": False}})
        self.assertEqual(len(displays), 1)
        self.assertEqual(writes, [500])

    def test_brightness_cap_only_when_above_half_and_restored_on_leaving_office(self) -> None:
        controller, _, writes = self.make_controller(cur=800, maximum=1000)
        controller.update_mains(True)
        controller.set_mode(2)
        controller.update_mains(False)
        controller.update_mains(True)
        self.assertEqual(writes, [500])
        controller.set_mode(0)
        self.assertEqual(writes, [500, 800])
        controller.set_mode(1)
        self.assertEqual(writes, [500, 800])

    def test_brightness_untouched_when_unplugged_outside_office(self) -> None:
        controller, _, writes = self.make_controller(cur=800, maximum=1000)
        controller.update_mains(True)
        controller.set_mode(1)
        controller.update_mains(False)
        controller.update_mains(True)
        self.assertEqual(writes, [])

    def test_brightness_at_or_below_half_is_not_saved_or_restored(self) -> None:
        controller, _, writes = self.make_controller(cur=500, maximum=1000)
        controller.set_mode(2)
        controller.set_mode(0)
        self.assertEqual(writes, [])

    def test_update_mains_before_mode_applies_low_power_only_when_offline(self) -> None:
        controller, displays, _ = self.make_controller()
        controller.update_mains(True)
        self.assertEqual(displays, [])
        controller.update_mains(False)
        self.assertEqual(displays, [(ds.MODE_60, False)])

    def test_module_exposes_standalone_main(self) -> None:
        self.assertTrue(callable(ds.main))

    def test_mode_changed_waits_for_settle_delay_and_coalesces_rapid_switches(self) -> None:
        now = [10.0]
        displays: list[tuple[str, bool]] = []
        controller = ds.DisplaySyncController(
            apply_display=lambda mode, hdr: (displays.append((mode, hdr)) or "eDP-2"),
            get_brightness_value=lambda: (None, None),
            set_brightness_value=lambda value: True,
            logger=lambda *_: None,
            settle_seconds=1.5,
            clock=lambda: now[0],
        )
        controller.update_mains(True)
        controller.handle_message({"type": "FullStatus", "payload": {"mode": 2}})
        self.assertEqual(displays, [(ds.MODE_60, False)])

        # Rapid ModeChanged 2 -> 0 -> 1 should defer and coalesce until 1.5s after last change.
        controller.handle_message({"type": "ModeChanged", "payload": {"mode": 0, "success": True}})
        now[0] = 10.8
        self.assertFalse(controller.flush_pending_display())
        controller.handle_message({"type": "ModeChanged", "payload": {"mode": 1, "success": True}})
        now[0] = 12.0
        self.assertFalse(controller.flush_pending_display())
        self.assertEqual(displays, [(ds.MODE_60, False)])

        now[0] = 12.3
        self.assertTrue(controller.flush_pending_display())
        self.assertEqual(displays, [(ds.MODE_60, False), (ds.MODE_240, True)])


class TestRunSyncSimulation(unittest.TestCase):
    def test_run_sync_applies_initial_status_and_mains_transition(self) -> None:
        class FakeSocket:
            def __init__(self) -> None:
                self.sent = [
                    (
                        json.dumps(
                            {"type": "FullStatus", "payload": {"mode": 1}}
                        )
                        + "\n"
                    ).encode()
                ]
                self.closed = False

            def settimeout(self, value) -> None:
                pass

            def connect(self, path) -> None:
                self.path = path

            def setblocking(self, value) -> None:
                pass

            def close(self) -> None:
                self.closed = True

            def recv(self, size: int) -> bytes:
                return self.sent.pop(0)

        displays: list[tuple[str, bool]] = []
        stop = threading.Event()
        now = [0.0]
        initial_read = [True]

        def reader():
            if initial_read:
                return initial_read.pop()
            return False

        def clock():
            now[0] += 0.5
            return now[0]

        def apply_display(mode: str, hdr: bool) -> str:
            displays.append((mode, hdr))
            if len(displays) == 2:
                stop.set()
            return "eDP-2"

        controller = ds.DisplaySyncController(
            apply_display=apply_display,
            get_brightness_value=lambda: (None, None),
            set_brightness_value=lambda value: True,
            logger=lambda *_: None,
        )
        fake_socket = FakeSocket()

        with (
            patch.object(ds.socket, "socket", return_value=fake_socket),
            patch.object(ds.select, "select", side_effect=[([object()], [], []), ([], [], [])]),
        ):
            ds.run_sync(
                stop,
                socket_path="/tmp/fake.sock",
                poll_seconds=0.25,
                debounce_seconds=0.5,
                reconnect_seconds=0.0,
                controller=controller,
                reader=reader,
                clock=clock,
                logger=lambda *_: None,
            )

        self.assertEqual(displays, [(ds.MODE_240, True), (ds.MODE_60, False)])
        self.assertTrue(fake_socket.closed)

    def test_full_status_battery_info_is_used_when_sysfs_is_unavailable(self) -> None:
        class FakeSocket:
            def __init__(self) -> None:
                self.sent = [
                    (
                        json.dumps(
                            {
                                "type": "FullStatus",
                                "payload": {
                                    "mode": 1,
                                    "battery_info": {
                                        "is_ac_online": False,
                                        "ac_known": True,
                                    },
                                },
                            }
                        )
                        + "\n"
                    ).encode()
                ]

            def settimeout(self, value) -> None:
                pass

            def connect(self, path) -> None:
                self.path = path

            def setblocking(self, value) -> None:
                pass

            def close(self) -> None:
                pass

            def recv(self, size: int) -> bytes:
                return self.sent.pop(0)

        displays: list[tuple[str, bool]] = []
        stop = threading.Event()
        fake_socket = FakeSocket()

        def apply_display(mode: str, hdr: bool) -> str:
            displays.append((mode, hdr))
            stop.set()
            return "eDP-2"

        controller = ds.DisplaySyncController(
            apply_display=apply_display,
            get_brightness_value=lambda: (None, None),
            set_brightness_value=lambda value: True,
            logger=lambda *_: None,
        )
        with (
            patch.object(ds.socket, "socket", return_value=fake_socket),
            patch.object(ds.select, "select", return_value=([object()], [], [])),
        ):
            ds.run_sync(
                stop,
                socket_path="/tmp/fake.sock",
                reconnect_seconds=0.0,
                controller=controller,
                reader=lambda: None,
                clock=lambda: 0.0,
                logger=lambda *_: None,
            )

        self.assertEqual(displays, [(ds.MODE_60, False)])


if __name__ == "__main__":
    unittest.main()
