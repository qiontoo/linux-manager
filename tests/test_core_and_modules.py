from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from linux_mgr.core.backup import create_backup, list_backups, rollback_backup
from linux_mgr.core.config import ensure_initialized, load_config
from linux_mgr.core.toml_io import dump_toml, load_toml
from linux_mgr.modules.power.rmechrevo import normalize_mode
from linux_mgr.modules.power.sensors import (
    compute_cpu_percent,
    parse_kscreen_active_mode,
    parse_kscreen_internal_output,
    read_cpu_boost,
    read_cpu_metrics,
    read_disk_metrics,
    read_hardware_info,
    read_hwmon_metrics,
    read_igpu_metrics,
    read_memory_metrics,
)
from linux_mgr.modules.scripts.service import list_items, register_item, remove_item, run_item
from linux_mgr.modules.services.service import control_service, register_service, remove_service
from linux_mgr.modules.apps.service import (
    discover_unmanaged_apps,
    fetch_release_notes,
    format_release_notes,
    launch_app,
    pick_amd64_deb_asset,
    register_app,
    remove_app,
    resolve_app_icon,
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

    def test_run_script_item(self) -> None:
        ensure_initialized()
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "hello.sh"
            script.write_text("#!/usr/bin/env bash\necho hi-from-script\n")
            script.chmod(0o755)
            register_item(
                item_id="demo-run",
                name="Demo Run",
                kind="script",
                path=str(script),
                group="系统工具",
            )
            try:
                res = run_item("demo-run")
                self.assertEqual(res["returncode"], 0)
                self.assertIn("hi-from-script", res["stdout"])
            finally:
                remove_item("demo-run")
        with self.assertRaises(KeyError):
            run_item("missing-item")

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

    def test_apps_icon_and_github_deb_updates(self) -> None:
        from unittest.mock import patch

        icons = {
            "md.obsidian.Obsidian.desktop": "obsidian",
            "magpie": "magpie",
            "org.telegram.desktop": "telegram",
        }
        self.assertEqual(resolve_app_icon({"id": "obsidian", "desktop_id": "md.obsidian.Obsidian.desktop"}, icons), "obsidian")
        self.assertEqual(resolve_app_icon({"id": "magpie-app", "source": "bin"}, icons), "magpie")
        self.assertEqual(resolve_app_icon({"id": "telegram", "source": "opt"}, icons), "telegram")
        self.assertEqual(resolve_app_icon({"id": "tailscale", "source": "deb"}, icons), "network-vpn")
        self.assertEqual(resolve_app_icon({"id": "unknown-tool", "source": "opt"}, icons), "application-x-executable")

        assets = [
            {"name": "app_1.2.3_arm64.deb", "browser_download_url": "https://github.com/o/r/releases/download/v1/app_arm64.deb", "size": 100},
            {"name": "app_1.2.3_amd64.AppImage", "browser_download_url": "https://github.com/o/r/releases/download/v1/app.AppImage", "size": 200},
            {"name": "app_1.2.3_ubuntu_24.04_amd64.deb", "browser_download_url": "https://github.com/o/r/releases/download/v1/app_ubuntu.deb", "size": 300},
            {"name": "app_1.2.3_amd64.deb", "browser_download_url": "https://evil.example/app.deb", "size": 400},
        ]
        picked = pick_amd64_deb_asset(assets)
        self.assertIsNotNone(picked)
        self.assertEqual(picked["name"], "app_1.2.3_ubuntu_24.04_amd64.deb")

        # APT batch upgrade dry-run
        apt_all = run_update("apt", dry_run=True)
        self.assertTrue(apt_all["ok"])
        self.assertIn("--with-new-pkgs", apt_all["command"][-1])
        self.assertIn("DEBIAN_FRONTEND=noninteractive", apt_all["command"][-1])

        # Single APT package dry-run
        apt_single = run_update("apt:curl", dry_run=True)
        self.assertTrue(apt_single["ok"])
        self.assertEqual(
            apt_single["command"],
            ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "--only-upgrade", "curl"],
        )
        with self.assertRaises(ValueError):
            run_update("apt:bad;rm -rf /", dry_run=True)

        # GitHub .deb managed app dry-run
        ensure_initialized()
        register_app(
            app_id="demo-deb",
            name="Demo Deb",
            source="deb",
            group="测试",
            github_repo="owner/demo-deb",
        )
        try:
            with patch(
                "linux_mgr.modules.apps.service._fetch_github_latest_release",
                return_value={"assets": assets},
            ):
                res = run_update("demo-deb", dry_run=True)
                self.assertTrue(res["ok"])
                self.assertEqual(res["method"], "github-deb")
                self.assertEqual(res["asset"]["name"], "app_1.2.3_ubuntu_24.04_amd64.deb")

            # Release notes formatting & caching
            sample_rel = {
                "tag_name": "v1.2.3",
                "published_at": "2026-12-28T10:20:30Z",
                "html_url": "https://github.com/owner/demo-deb/releases/tag/v1.2.3",
                "body": "- 修复了启动卡顿问题\n- 优化了内存占用",
                "assets": assets,
            }
            formatted = format_release_notes("Demo Deb", "owner/demo-deb", sample_rel, deb_asset=picked)
            self.assertIn("【Demo Deb 最新更新内容】", formatted)
            self.assertIn("v1.2.3", formatted)
            self.assertIn("2026-12-28", formatted)
            self.assertIn("修复了启动卡顿问题", formatted)

            with patch(
                "linux_mgr.modules.apps.service._fetch_github_latest_release",
                return_value=sample_rel,
            ) as mock_fetch:
                n1 = fetch_release_notes("demo-deb", use_cache=False)
                n2 = fetch_release_notes("demo-deb", use_cache=True)
                self.assertEqual(n1["tag"], "v1.2.3")
                self.assertEqual(n2["formatted"], n1["formatted"])
                self.assertEqual(mock_fetch.call_count, 1)

            # build_privileged_command & run_update progress callbacks (mocked download + install)
            from linux_mgr.core.privilege import build_privileged_command

            cmd = build_privileged_command(["apt-get", "update"], mode="cli")
            self.assertIsInstance(cmd, list)
            self.assertIn("apt-get", cmd)

            events: list[dict] = []

            class _FakeResp:
                def __init__(self) -> None:
                    self._chunks = [b"debdata1234", b""]
                    self.headers = {"Content-Length": "11"}

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self, size: int = -1) -> bytes:
                    return self._chunks.pop(0)

            with (
                patch("linux_mgr.modules.apps.service._fetch_github_latest_release", return_value=sample_rel),
                patch("urllib.request.urlopen", return_value=_FakeResp()),
                patch("linux_mgr.modules.apps.service.build_privileged_command", return_value=["echo", "installed"]),
                patch(
                    "linux_mgr.modules.apps.service._run_streaming",
                    return_value=(0, "Unpacking demo-deb...\nSetting up demo-deb..."),
                ),
            ):
                up_res = run_update("demo-deb", privilege_mode="gui", dry_run=False, progress_cb=events.append)
                self.assertTrue(up_res["ok"])
                self.assertEqual(up_res["method"], "github-deb")
                stages = [e["stage"] for e in events]
                self.assertIn("查询最新版本", stages)
                self.assertIn("下载安装包", stages)
                self.assertIn("安装更新包", stages)
                self.assertEqual(events[-1]["percent"], 100.0)
        finally:
            remove_app("demo-deb")

        # Privileged built-in update_cmd (e.g. Tailscale)
        ensure_initialized()
        register_app(
            app_id="demo-ts",
            name="Demo Tailscale",
            source="deb",
            group="网络",
            github_repo="tailscale/tailscale",
            update_cmd="tailscale update --yes",
        )
        try:
            from linux_mgr.core.paths import registry_file
            from linux_mgr.core.toml_io import dump_toml, load_toml

            reg_path = registry_file("apps")
            reg = load_toml(reg_path)
            for entry in reg["items"]:
                if entry.get("id") == "demo-ts":
                    entry["update_privileged"] = True
            dump_toml(reg_path, reg)

            ts_res = run_update("demo-ts", dry_run=True)
            self.assertTrue(ts_res["ok"])
            self.assertTrue(ts_res["privileged"])
            self.assertIn("tailscale update --yes", ts_res["command"])
        finally:
            remove_app("demo-ts")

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

        kscreen_json = (
            '{"outputs": ['
            '{"name": "eDP-1", "connected": false, "enabled": false},'
            '{"name": "eDP-2", "connected": true, "enabled": true}'
            "]}"
        )
        self.assertEqual(parse_kscreen_internal_output(kscreen_json), "eDP-2")

        cpufreq_dir = Path(self._tmp.name) / "cpufreq"
        p0 = cpufreq_dir / "policy0"
        p1 = cpufreq_dir / "policy1"
        p0.mkdir(parents=True)
        p1.mkdir(parents=True)
        global_boost = cpufreq_dir / "boost"

        global_boost.write_text("1\n", encoding="utf-8")
        (p0 / "boost").write_text("0\n", encoding="utf-8")
        (p1 / "boost").write_text("0\n", encoding="utf-8")
        self.assertIs(read_cpu_boost(global_boost, cpufreq_dir), False)

        (p1 / "boost").write_text("1\n", encoding="utf-8")
        self.assertIs(read_cpu_boost(global_boost, cpufreq_dir), True)

        global_boost.write_text("0\n", encoding="utf-8")
        self.assertIs(read_cpu_boost(global_boost, cpufreq_dir), False)

        global_only_dir = Path(self._tmp.name) / "cpufreq_global_only"
        global_only_dir.mkdir(parents=True)
        global_only_boost = global_only_dir / "boost"
        global_only_boost.write_text("1\n", encoding="utf-8")
        self.assertIs(read_cpu_boost(global_only_boost, global_only_dir), True)

    def test_system_resource_and_sensor_readers(self) -> None:
        base = Path(self._tmp.name) / "sys_readers"
        base.mkdir(parents=True)

        # CPU
        self.assertEqual(compute_cpu_percent((100, 40), (200, 90)), 50.0)
        self.assertIsNone(compute_cpu_percent((100, 40), (100, 40)))
        stat_file = base / "stat"
        stat_file.write_text("cpu  100 0 50 300 50 0 0 0 0 0\ncpu0 50 0 25 150 25 0 0 0 0 0\n", encoding="utf-8")
        load_file = base / "loadavg"
        load_file.write_text("0.42 0.85 1.12 1/500 12345\n", encoding="utf-8")
        cpu = read_cpu_metrics(proc_stat=stat_file, loadavg_path=load_file, sample_interval_s=0.0)
        self.assertEqual(cpu["load_1m"], 0.42)
        self.assertEqual(cpu["load_5m"], 0.85)
        self.assertEqual(cpu["load_15m"], 1.12)
        self.assertIsNone(cpu["usage_percent"])

        # Memory
        mem_file = base / "meminfo"
        mem_file.write_text(
            "MemTotal:       33554432 kB\n"
            "MemFree:        10485760 kB\n"
            "MemAvailable:   25165824 kB\n"
            "SwapTotal:       4194304 kB\n"
            "SwapFree:        3145728 kB\n",
            encoding="utf-8",
        )
        mem = read_memory_metrics(meminfo_path=mem_file)
        self.assertEqual(mem["total_gb"], 32.0)
        self.assertEqual(mem["used_gb"], 8.0)
        self.assertEqual(mem["available_gb"], 24.0)
        self.assertEqual(mem["used_percent"], 25.0)
        self.assertEqual(mem["swap_total_gb"], 4.0)
        self.assertEqual(mem["swap_used_gb"], 1.0)
        self.assertEqual(mem["swap_used_percent"], 25.0)

        # AMD iGPU
        drm_root = base / "drm"
        card1_dev = drm_root / "card1" / "device"
        card2_dev = drm_root / "card2" / "device"
        card1_dev.mkdir(parents=True)
        card2_dev.mkdir(parents=True)
        (card1_dev / "vendor").write_text("0x10de\n", encoding="utf-8")
        (card2_dev / "vendor").write_text("0x1002\n", encoding="utf-8")
        (card2_dev / "gpu_busy_percent").write_text("37\n", encoding="utf-8")
        (card2_dev / "mem_info_vram_used").write_text(str(256 * 1024 * 1024), encoding="utf-8")
        (card2_dev / "mem_info_vram_total").write_text(str(512 * 1024 * 1024), encoding="utf-8")
        (card2_dev / "mem_info_gtt_used").write_text(str(128 * 1024 * 1024), encoding="utf-8")
        (card2_dev / "mem_info_gtt_total").write_text(str(4096 * 1024 * 1024), encoding="utf-8")
        igpu = read_igpu_metrics(drm_root=drm_root)
        self.assertTrue(igpu["available"])
        self.assertEqual(igpu["card"], "card2")
        self.assertEqual(igpu["usage_percent"], 37)
        self.assertEqual(igpu["vram_used_mb"], 256)
        self.assertEqual(igpu["vram_total_mb"], 512)
        self.assertEqual(igpu["vram_percent"], 50.0)
        self.assertEqual(igpu["gtt_used_mb"], 128)
        self.assertEqual(igpu["gtt_total_mb"], 4096)

        # Expanded hwmon temperatures
        hwmon_root = base / "hwmon"
        specs = {
            "hwmon0": ("k10temp", {"temp1_input": "54200"}),
            "hwmon1": ("amdgpu", {"temp1_input": "48500", "power1_input": "25500000"}),
            "hwmon2": ("uniwill", {"fan1_input": "2000", "fan2_input": "2100", "temp2_input": "41000"}),
            "hwmon3": ("nvme", {"temp1_input": "32100"}),
            "hwmon4": ("spd5118", {"temp1_input": "42500"}),
            "hwmon5": ("mt7921_phy0", {"temp1_input": "38000"}),
        }
        for entry, (name, files) in specs.items():
            d = hwmon_root / entry
            d.mkdir(parents=True)
            (d / "name").write_text(name + "\n", encoding="utf-8")
            for fname, val in files.items():
                (d / fname).write_text(val + "\n", encoding="utf-8")
        hw = read_hwmon_metrics(hwmon_root=hwmon_root)
        self.assertEqual(hw["cpu_temp_c"], 54.2)
        self.assertEqual(hw["igpu_temp_c"], 48.5)
        self.assertEqual(hw["apu_ppt_w"], 25.5)
        self.assertEqual(hw["uniwill_gpu_temp_c"], 41.0)
        self.assertEqual(hw["nvme_temp_c"], 32.1)
        self.assertEqual(hw["ram_temp_c"], 42.5)
        self.assertEqual(hw["wifi_temp_c"], 38.0)
        temp_ids = [item["id"] for item in hw["temperatures"]]
        self.assertEqual(temp_ids, ["cpu", "igpu", "dgpu_ec", "nvme", "ram", "wifi"])

        # Disk mounts filtering
        mounts_file = base / "mounts"
        mounts_file.write_text(
            "/dev/nvme0n1p5 / ext4 rw 0 0\n"
            "/dev/loop0 /snap/core/1 squashfs ro 0 0\n"
            "tmpfs /run tmpfs rw 0 0\n",
            encoding="utf-8",
        )
        disks = read_disk_metrics(mounts_path=mounts_file)
        self.assertEqual(len(disks), 1)
        self.assertEqual(disks[0]["mountpoint"], "/")
        self.assertEqual(disks[0]["device"], "/dev/nvme0n1p5")
        self.assertEqual(disks[0]["fstype"], "ext4")
        self.assertGreater(disks[0]["total_gb"], 0.0)

        # Hardware info merges rmechrevo metadata with cached sysfs/proc fallbacks
        hw_info = read_hardware_info(
            {
                "product_name": "MECHREVO JIAOLONG Series",
                "cpu_model": "AMD Ryzen 9 8945HX",
                "gpu_model": "NVIDIA GeForce RTX 5070 Ti Mobile",
                "bios_version": "N.1.16MRO14",
                "ec_version": "1.20",
            }
        )
        self.assertEqual(hw_info["product_name"], "MECHREVO JIAOLONG Series")
        self.assertEqual(hw_info["cpu_model"], "AMD Ryzen 9 8945HX")
        self.assertEqual(hw_info["dgpu_model"], "NVIDIA GeForce RTX 5070 Ti Mobile")
        self.assertIn("os_name", hw_info)
        self.assertIn("nvme_model", hw_info)

    def test_wave2_processes_cleanup_folding_and_presets(self) -> None:
        from linux_mgr.modules.apps.service import fold_apt_updates
        from linux_mgr.modules.power.cleanup import run_cleanup, scan_cleanup_targets
        from linux_mgr.modules.power.rmechrevo import set_battery_limit
        from linux_mgr.modules.power.sensors import (
            parse_windows_boot_entry,
            read_dgpu_processes,
            read_top_processes,
        )
        from linux_mgr.modules.power.service import apply_scene_preset, terminate_process

        # Windows boot entry parser
        efi_sample = (
            "BootCurrent: 0000\n"
            "BootOrder: 0000,0003\n"
            "Boot0000* Kubuntu\tHD(1,GPT,abc)/\\EFI\\ubuntu\\shimx64.efi\n"
            "Boot0003* Windows Boot Manager\tHD(1,GPT,abc)/\\EFI\\Microsoft\\Boot\\bootmgfw.efi\n"
        )
        win = parse_windows_boot_entry(efi_sample)
        self.assertEqual(win, {"boot_num": "0003", "label": "Windows Boot Manager"})
        self.assertIsNone(parse_windows_boot_entry("Boot0000* Kubuntu\tfoo"))

        # dGPU /proc/<pid>/fd scanner (never calls nvidia-smi)
        fake_proc = Path(self._tmp.name) / "fake_proc"
        fd_dir = fake_proc / "1234" / "fd"
        fd_dir.mkdir(parents=True)
        (fake_proc / "1234" / "comm").write_text("blender\n", encoding="utf-8")
        (fd_dir / "3").symlink_to("/dev/nvidia0")
        fd_dir2 = fake_proc / "5678" / "fd"
        fd_dir2.mkdir(parents=True)
        (fake_proc / "5678" / "comm").write_text("bash\n", encoding="utf-8")
        (fd_dir2 / "3").symlink_to("/dev/null")
        dgpu_procs = read_dgpu_processes(proc_root=fake_proc)
        self.assertEqual(dgpu_procs, [{"pid": 1234, "name": "blender"}])

        # Top processes sanity check
        procs = read_top_processes(limit=3)
        self.assertIn("by_memory", procs)
        self.assertIn("by_cpu", procs)

        # Safe disk cleanup scan & run on temp home
        fake_home = Path(self._tmp.name) / "cleanup_home"
        thumbs = fake_home / ".cache" / "thumbnails"
        trash = fake_home / ".local" / "share" / "Trash" / "files"
        thumbs.mkdir(parents=True)
        trash.mkdir(parents=True)
        (thumbs / "a.png").write_bytes(b"x" * 2048)
        (trash / "old.bin").write_bytes(b"y" * 4096)
        scan = scan_cleanup_targets(home_dir=fake_home)
        self.assertEqual(len(scan["items"]), 4)
        self.assertTrue(run_cleanup(["thumbnails"], dry_run=True, home_dir=fake_home)["ok"])
        cleaned = run_cleanup(["thumbnails", "trash"], dry_run=False, home_dir=fake_home)
        self.assertEqual(set(cleaned["cleaned"]), {"thumbnails", "trash"})
        self.assertFalse((thumbs / "a.png").exists())
        self.assertFalse((trash / "old.bin").exists())

        # APT folding: 4 NVIDIA packages collapse into 1, standalone stays separate
        sample_apt = [
            {"id": "apt:nvidia-driver-620-open", "name": "nvidia-driver-620-open", "latest_version": "620.85.02", "description": "620.73 -> 620.85"},
            {"id": "apt:libnvidia-gl-620", "name": "libnvidia-gl-620", "latest_version": "620.85.02", "description": "620.73 -> 620.85"},
            {"id": "apt:libnvidia-decode-620", "name": "libnvidia-decode-620", "latest_version": "620.85.02", "description": "620.73 -> 620.85"},
            {"id": "apt:libnvidia-encode-620", "name": "libnvidia-encode-620", "latest_version": "620.85.02", "description": "620.73 -> 620.85"},
            {"id": "apt:curl", "name": "curl", "latest_version": "8.5.1", "description": "8.5.0 -> 8.5.1"},
        ]
        folded = fold_apt_updates(sample_apt)
        self.assertEqual(len(folded), 2)
        nv_group = next(x for x in folded if x["id"] == "apt-group:nvidia")
        self.assertEqual(nv_group["update_target"], "apt")
        self.assertIn("4 项", nv_group["name"])
        curl_item = next(x for x in folded if x["id"] == "apt:curl")
        self.assertEqual(curl_item["update_target"], "apt:curl")

        # Battery limit, scene preset, and safe terminate dry-runs
        self.assertTrue(set_battery_limit(1, dry_run=True)["ok"])
        with self.assertRaises(ValueError):
            set_battery_limit(9, dry_run=True)
        preset = apply_scene_preset("battery_saver", dry_run=True)
        self.assertEqual((preset["chassis_mode"], preset["refresh_hz"], preset["cpu_boost"]), ("office", 60, False))
        with self.assertRaises(ValueError):
            terminate_process(1, dry_run=True)
        self.assertTrue(terminate_process(99999, dry_run=True)["ok"])

    def test_fwupd_check_and_run_update(self) -> None:
        import json
        import subprocess
        from unittest.mock import patch
        from linux_mgr.modules.apps.service import check_updates, list_fwupd_updates

        payload = {
            "Devices": [
                {
                    "DeviceId": "dev-01",
                    "Name": "System Firmware",
                    "Version": "1.0.0",
                    "Vendor": "Mechrevo",
                    "Flags": ["internal", "needs-reboot"],
                    "Icons": ["computer"],
                    "Releases": [{"Version": "1.1.0", "Summary": "BIOS security update"}],
                },
                {
                    "DeviceId": "dev-02",
                    "Name": "No Release Device",
                    "Version": "2.0",
                    "Releases": [],
                },
            ]
        }
        fake_proc = subprocess.CompletedProcess(
            args=["fwupdmgr", "get-updates", "--json", "--no-authenticate"],
            returncode=0,
            stdout=json.dumps(payload),
            stderr="",
        )
        with (
            patch("linux_mgr.modules.apps.service.shutil.which", return_value="/usr/bin/fwupdmgr"),
            patch("linux_mgr.modules.apps.service.subprocess.run", return_value=fake_proc),
        ):
            items = list_fwupd_updates()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["device_id"], "dev-01")
            self.assertEqual(items[0]["latest_version"], "1.1.0")
            self.assertTrue(items[0]["needs_reboot"])

            report = check_updates(source="fwupd")
            self.assertEqual(report["summary"]["fwupd_count"], 1)
            self.assertEqual(len(report["fwupd_updates"]), 1)

        fw_all = run_update("fwupd", dry_run=True)
        self.assertTrue(fw_all["ok"])
        self.assertEqual(fw_all["command"], ["fwupdmgr", "update", "-y", "--no-reboot-check"])

        fw_one = run_update("fwupd:dev-01", dry_run=True)
        self.assertTrue(fw_one["ok"])
        self.assertEqual(fw_one["command"], ["fwupdmgr", "update", "-y", "--no-reboot-check", "dev-01"])

        with self.assertRaises(ValueError):
            run_update("fwupd:bad;rm -rf /", dry_run=True)


if __name__ == "__main__":
    unittest.main()
