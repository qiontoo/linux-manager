from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from linux_mgr.core.backup import create_backup, list_backups, rollback_backup
from linux_mgr.core.config import ensure_initialized, load_config
from linux_mgr.core.toml_io import dump_toml, load_toml
from linux_mgr.modules.power.rmechrevo import normalize_mode
from linux_mgr.modules.power.sensors import parse_kscreen_active_mode
from linux_mgr.modules.scripts.service import list_items, register_item, remove_item
from linux_mgr.modules.services.service import control_service, register_service, remove_service
from linux_mgr.modules.apps.service import (
    discover_unmanaged_apps,
    launch_app,
    register_app,
    remove_app,
    run_update,
)


class TestCoreAndModules(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._prev_env = os.environ.get("LINUX_MGR_CONFIG_DIR")
        os.environ["LINUX_MGR_CONFIG_DIR"] = self._tmp.name

    def tearDown(self) -> None:
        if self._prev_env is None:
            os.environ.pop("LINUX_MGR_CONFIG_DIR", None)
        else:
            os.environ["LINUX_MGR_CONFIG_DIR"] = self._prev_env
        self._tmp.cleanup()

    def test_toml_roundtrip(self) -> None:
        target = Path(self._tmp.name) / "sample.toml"
        payload = {
            "general": {"poll_interval_ms": 2000, "exit_on_close": True},
            "items": [
                {"id": "a", "name": "脚本 A", "tags": ["power", "test"]},
                {"id": "b", "name": "脚本 B", "tags": []},
            ],
        }
        dump_toml(target, payload)
        loaded = load_toml(target)
        self.assertEqual(loaded, payload)

    def test_backup_and_rollback(self) -> None:
        sample = Path(self._tmp.name) / "test.conf"
        sample.write_text("v1\n", encoding="utf-8")
        rec = create_backup(sample, reason="unit-test")
        sample.write_text("v2\n", encoding="utf-8")

        records = list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].id, rec.id)

        rollback_backup(rec.id, dry_run=True)
        self.assertEqual(len(list_backups()), 1)
        self.assertEqual(sample.read_text(), "v2\n")
        restored = rollback_backup(rec.id, dry_run=False)
        self.assertEqual(sample.read_text(encoding="utf-8"), "v1\n")
        rollback_backup(restored["previous_backup_id"])
        self.assertEqual(sample.read_text(), "v2\n")

    def test_rollback_rejects_bad_snapshot(self) -> None:
        sample = Path(self._tmp.name) / "config.toml"
        sample.write_text("bad = [")
        record = create_backup(sample)
        sample.write_text("valid = true")
        for identifier in (record.id, "../outside"):
            with self.assertRaises(ValueError):
                rollback_backup(identifier)
        self.assertEqual(sample.read_text(), "valid = true")
        self.assertEqual(len(list_backups()), 1)

    def test_scripts_registry_crud(self) -> None:
        ensure_initialized()
        cfg = load_config()
        self.assertTrue(cfg["power"]["forbid_nvidia_smi"])

        before = len(list_items(include_systemd_status=False))
        self.assertGreaterEqual(before, 5)

        register_item(
            item_id="demo-script",
            name="Demo",
            kind="script",
            path="/tmp/demo.sh",
            group="系统工具",
            description="test",
            tags=["demo"],
        )
        after_add = len(list_items(include_systemd_status=False))
        self.assertEqual(after_add, before + 1)

        remove_item("demo-script")
        after_rm = len(list_items(include_systemd_status=False))
        self.assertEqual(after_rm, before)

    def test_services_registry_and_dry_run(self) -> None:
        ensure_initialized()
        res = register_service(
            service_id="demo-svc",
            name="Demo Service",
            unit="demo.service",
            scope="user",
            group="AI 与开发",
        )
        self.assertEqual(res["action"], "added")

        act = control_service("restart", "demo-svc", dry_run=True)
        self.assertTrue(act["ok"])
        self.assertTrue(act["dry_run"])
        self.assertEqual(act["unit"], "demo.service")
        self.assertEqual(act["scope"], "user")

        rm = remove_service("demo-svc")
        self.assertEqual(rm["action"], "removed")

    def test_apps_registry_and_dry_run(self) -> None:
        ensure_initialized()
        res = register_app(
            app_id="demo-app",
            name="Demo App",
            source="opt",
            group="办公与开发",
            install_dir="/tmp",
            launch_cmd="/bin/true",
            update_cmd="echo updated",
        )
        self.assertEqual(res["action"], "added")

        launched = launch_app("demo-app", dry_run=True)
        self.assertTrue(launched["ok"])
        self.assertTrue(launched["dry_run"])

        updated = run_update("demo-app", dry_run=True)
        self.assertTrue(updated["ok"])
        self.assertTrue(updated["dry_run"])

        apt_upd = run_update("apt", dry_run=True)
        self.assertTrue(apt_upd["ok"])

        rm = remove_app("demo-app")
        self.assertEqual(rm["action"], "removed")

    def test_apps_discovery_and_diff(self) -> None:
        ensure_initialized()
        fake_home = Path(self._tmp.name) / "fake_home"
        fake_opt = fake_home / ".local" / "opt"
        fake_opt.mkdir(parents=True)
        (fake_opt / "new-tool").mkdir()
        downloads = fake_home / "Downloads"
        downloads.mkdir(parents=True)
        appimage = downloads / "CoolApp-1.0.AppImage"
        appimage.write_text("#!/bin/sh\n", encoding="utf-8")

        found = discover_unmanaged_apps(home_dir=fake_home, opt_dir=fake_opt, include_deb=False)
        found_ids = {item["id"] for item in found}
        self.assertIn("new-tool", found_ids)
        self.assertIn("coolapp-1.0", found_ids)

        register_app(
            app_id="new-tool",
            name="New Tool",
            source="opt",
            install_dir=str(fake_opt / "new-tool"),
        )
        after = discover_unmanaged_apps(home_dir=fake_home, opt_dir=fake_opt, include_deb=False)
        after_ids = {item["id"] for item in after}
        self.assertNotIn("new-tool", after_ids)
        self.assertIn("coolapp-1.0", after_ids)

    def test_power_helpers(self) -> None:
        self.assertEqual(normalize_mode("turbo"), 0)
        self.assertEqual(normalize_mode("balanced"), 1)
        self.assertEqual(normalize_mode("office"), 2)
        with self.assertRaises(ValueError):
            normalize_mode("invalid")

        sample = "Modes: 1:2560x1600@240.00! 2:2560x1600@60.00* 3:1920x1200@60.00"
        self.assertEqual(parse_kscreen_active_mode(sample), "2560x1600@60.00")


if __name__ == "__main__":
    unittest.main()
