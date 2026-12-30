from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from linux_mgr.modules.power.sensors import read_top_processes
from linux_mgr.modules.power.top_apps import (
    DesktopAppIndex,
    ProcessSample,
    _index,
    get_desktop_index,
    group_top_processes,
    group_gpu_clients,
    is_generic_runtime,
    normalize_icon_value,
    parse_ps_output,
)


class TopAppsTests(unittest.TestCase):
    def setUp(self) -> None:
        _index.cache_clear()

    def tearDown(self) -> None:
        _index.cache_clear()

    def test_parse_ps_output_preserves_spaces_in_comm(self) -> None:
        raw = "\n".join(
            [
                "  101     1  1.5  0.8  102400 Web Content",
                "  102     2  0.0  0.0       0 UVM deferred release queue",
                "  103   101 12.3  2.4  204800 My Cool   App Helper  ",
                "  bad   line",
            ]
        )
        samples = parse_ps_output(raw)
        self.assertEqual(len(samples), 3)
        self.assertEqual(samples[0].comm, "Web Content")
        self.assertEqual(samples[1].comm, "UVM deferred release queue")
        self.assertEqual(samples[2].comm, "My Cool   App Helper")
        self.assertEqual(samples[2].rss_kb, 204800)

    def test_group_before_sort_and_slice_with_root_pid_and_deleted_exe(self) -> None:
        samples = [
            ProcessSample(pid=10, ppid=1, cpu_percent=1.0, mem_percent=1.0, rss_kb=100 * 1024, comm="ChatGPT"),
            ProcessSample(pid=11, ppid=10, cpu_percent=2.0, mem_percent=1.5, rss_kb=150 * 1024, comm="ChatGPT"),
            ProcessSample(pid=12, ppid=11, cpu_percent=3.0, mem_percent=2.0, rss_kb=200 * 1024, comm="ChatGPT"),
            ProcessSample(pid=20, ppid=1, cpu_percent=4.0, mem_percent=3.0, rss_kb=300 * 1024, comm="SingleHeavy"),
            ProcessSample(pid=30, ppid=1, cpu_percent=9.5, mem_percent=0.5, rss_kb=50 * 1024, comm="CpuBurst"),
        ]
        exe_map = {
            10: "/usr/lib/chatgpt/ChatGPT",
            11: "/usr/lib/chatgpt/ChatGPT (deleted)",
            12: "/usr/lib/chatgpt/ChatGPT",
            20: "/opt/single/SingleHeavy",
            30: "/opt/burst/CpuBurst",
        }
        result = group_top_processes(
            samples,
            limit=2,
            exe_resolver=lambda pid: exe_map.get(pid, ""),
            desktop_index=DesktopAppIndex(),
        )
        self.assertEqual(len(result["by_memory"]), 2)
        top_mem = result["by_memory"][0]
        self.assertEqual(top_mem["name"], "ChatGPT")
        self.assertEqual(top_mem["pid"], 10)
        self.assertEqual([m["pid"] for m in top_mem["members"]], [10, 11, 12])
        self.assertEqual(top_mem["count"], 3)
        self.assertEqual(top_mem["rss_mb"], 450.0)
        self.assertEqual(top_mem["cpu_percent"], 6.0)
        self.assertEqual(top_mem["mem_percent"], 4.5)
        self.assertEqual(top_mem["icon"], "")

        self.assertEqual(result["by_memory"][1]["name"], "SingleHeavy")
        self.assertEqual([item["name"] for item in result["by_cpu"]], ["CpuBurst", "ChatGPT"])

    def test_gpu_clients_preserve_members_without_inventing_usage(self) -> None:
        clients = [{"pid": pid, "name": "ChatGPT"} for pid in (10000001, 10000002)]
        with patch("linux_mgr.modules.power.top_apps.get_desktop_index", return_value=DesktopAppIndex()):
            rows = group_gpu_clients(clients)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["count"], 2)
        self.assertEqual(rows[0]["members"], clients)
        self.assertNotIn("cpu_percent", rows[0])
        self.assertEqual(group_gpu_clients([]), [])

    def test_generic_runtimes_do_not_merge(self) -> None:
        self.assertTrue(is_generic_runtime("python3.14"))
        self.assertTrue(is_generic_runtime("bash"))
        self.assertTrue(is_generic_runtime("node"))
        self.assertFalse(is_generic_runtime("ChatGPT"))

        samples = [
            ProcessSample(pid=201, ppid=1, cpu_percent=8.0, mem_percent=1.0, rss_kb=200 * 1024, comm="python3"),
            ProcessSample(pid=202, ppid=1, cpu_percent=6.0, mem_percent=0.8, rss_kb=180 * 1024, comm="python3"),
            ProcessSample(pid=203, ppid=1, cpu_percent=1.0, mem_percent=0.2, rss_kb=20 * 1024, comm="bash"),
            ProcessSample(pid=204, ppid=1, cpu_percent=1.0, mem_percent=0.2, rss_kb=20 * 1024, comm="bash"),
        ]
        exe_map = {
            201: "/usr/bin/python3.14",
            202: "/usr/bin/python3.14",
            203: "/usr/bin/bash",
            204: "",
        }
        result = group_top_processes(
            samples,
            limit=5,
            exe_resolver=lambda pid: exe_map.get(pid, ""),
            desktop_index=DesktopAppIndex(),
        )
        self.assertEqual(len(result["by_memory"]), 4)
        self.assertEqual([item["pid"] for item in result["by_memory"][:2]], [201, 202])
        for item in result["by_memory"]:
            self.assertEqual(item["count"], 1)
            self.assertEqual(item["icon"], "")

    def test_desktop_mapping_wrappers_priority_and_icon_uri(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            user_apps = root / "user_apps"
            sys_apps = root / "sys_apps"
            pixmaps = root / "pixmaps"
            chatgpt_dir = root / "lib" / "chatgpt"
            chatgpt_res = chatgpt_dir / "resources"
            qq_dir = root / "opt" / "QQ"
            flclash_dir = root / "opt" / "FlClash"
            wps_dir = root / "opt" / "wps"
            for folder in (user_apps, sys_apps, pixmaps, chatgpt_res, qq_dir, flclash_dir, wps_dir):
                folder.mkdir(parents=True)

            launcher = chatgpt_dir / "codex-launcher"
            launcher.write_text("#!/bin/sh\n", encoding="utf-8")
            qq_icon = root / "qq.png"
            qq_icon.write_bytes(b"png")
            pixmap_icon = pixmaps / "custom.png"
            pixmap_icon.write_bytes(b"png")
            wps_icon = wps_dir / "wps.png"
            wps_icon.write_bytes(b"png")

            (user_apps / "chatgpt.desktop").write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=ChatGPT\n"
                "Exec=/home/user/.local/bin/lm-gpu chatgpt chatgpt %U\n"
                "Icon=chatgpt\n",
                encoding="utf-8",
            )
            (user_apps / "flclash-url-handler.desktop").write_text(
                "[Desktop Entry]\n"
                "Name=FlClash\n"
                "NoDisplay=true\n"
                f'Exec="{flclash_dir / "FlClash"}" %u\n',
                encoding="utf-8",
            )
            (sys_apps / "com.follow.clash.desktop").write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=FlClash\n"
                "Exec=FlClash %U\n"
                "Icon=FlClash\n"
                "StartupWMClass=com.follow.clash\n",
                encoding="utf-8",
            )
            (sys_apps / "qq.desktop").write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=QQ\n"
                f"Exec={qq_dir / 'qq'} %U\n"
                f"Icon={qq_icon}\n",
                encoding="utf-8",
            )
            (sys_apps / "broken-icon.desktop").write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=BrokenIconApp\n"
                "Exec=/opt/broken/brokenapp\n"
                f"Icon={root / 'missing.png'}\n",
                encoding="utf-8",
            )
            (user_apps / "wps-local-wps.desktop").write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=WPS Writer\n"
                f"Exec=/usr/bin/systemd-run --user -p ExitType=cgroup -- {wps_dir / 'wps'} %F\n"
                f"Icon={wps_icon}\n",
                encoding="utf-8",
            )
            (sys_apps / "org.kde.plasmashell.desktop").write_text(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=Plasma Desktop Workspace\n"
                "Exec=/usr/bin/plasmashell\n"
                "Icon=plasmashell\n"
                "NoDisplay=true\n",
                encoding="utf-8",
            )

            index = DesktopAppIndex.from_directories(
                [user_apps, sys_apps],
                resolve_which=lambda cmd: str(launcher) if cmd == "chatgpt" else None,
                pixmaps_dir=pixmaps,
            )

            chatgpt = index.match(str(chatgpt_dir / "ChatGPT"), "ChatGPT")
            self.assertIsNotNone(chatgpt)
            assert chatgpt is not None
            self.assertEqual(chatgpt.name, "ChatGPT")
            self.assertEqual(chatgpt.icon, "chatgpt")

            codex = index.match(str(chatgpt_res / "codex"), "codex")
            self.assertIsNone(codex)

            flclash = index.match(str(flclash_dir / "FlClash"), "FlClash")
            self.assertIsNotNone(flclash)
            assert flclash is not None
            self.assertEqual(flclash.name, "FlClash")
            self.assertEqual(flclash.icon, "FlClash")

            qq = index.match(str(qq_dir / "qq"), "qq")
            self.assertIsNotNone(qq)
            assert qq is not None
            self.assertEqual(qq.name, "QQ")
            self.assertEqual(qq.icon, qq_icon.resolve().as_uri())

            broken = index.match("/opt/broken/brokenapp", "brokenapp")
            self.assertIsNotNone(broken)
            assert broken is not None
            self.assertEqual(broken.icon, "")

            wps = index.match(str(wps_dir / "wps"), "wps")
            self.assertIsNotNone(wps)
            assert wps is not None
            self.assertEqual(wps.name, "WPS Writer")
            self.assertEqual(wps.icon, wps_icon.resolve().as_uri())

            plasma = index.match("/usr/bin/plasmashell", "plasmashell")
            self.assertIsNotNone(plasma)
            assert plasma is not None
            self.assertEqual(plasma.icon, "plasmashell")

            self.assertEqual(
                normalize_icon_value("custom.png", pixmaps_dir=pixmaps),
                pixmap_icon.resolve().as_uri(),
            )
            self.assertEqual(normalize_icon_value("missing.png", pixmaps_dir=pixmaps), "missing")
            self.assertEqual(normalize_icon_value("file:///tmp/example.svg"), "file:///tmp/example.svg")

    def test_desktop_index_cache_reuses_and_refreshes_on_mtime_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            apps_dir = Path(tmp) / "applications"
            apps_dir.mkdir()
            with patch.object(DesktopAppIndex, "from_directories", wraps=DesktopAppIndex.from_directories) as spy:
                first = get_desktop_index([apps_dir])
                second = get_desktop_index([apps_dir])
                self.assertIs(first, second)
                self.assertEqual(spy.call_count, 1)

                desktop_file = apps_dir / "demo.desktop"
                desktop_file.write_text(
                    "[Desktop Entry]\nType=Application\nName=Demo\nExec=/opt/demo/demo\nIcon=demo\n",
                    encoding="utf-8",
                )
                stat = apps_dir.stat()
                os.utime(apps_dir, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
                third = get_desktop_index([apps_dir])
                self.assertEqual(spy.call_count, 2)
                matched = third.match("/opt/demo/demo", "demo")
                self.assertIsNotNone(matched)
                assert matched is not None
                self.assertEqual(matched.icon, "demo")

    def test_live_read_top_processes_contract(self) -> None:
        result = read_top_processes(limit=5)
        self.assertIn("by_memory", result)
        self.assertIn("by_cpu", result)
        for key in ("by_memory", "by_cpu"):
            items = result[key]
            self.assertLessEqual(len(items), 5)
            self.assertGreater(len(items), 0)
            for item in items:
                self.assertEqual(
                    set(item.keys()),
                    {"pid", "name", "cpu_percent", "mem_percent", "rss_mb", "count", "icon", "members"},
                )
                self.assertIsInstance(item["pid"], int)
                self.assertIsInstance(item["name"], str)
                self.assertIsInstance(item["count"], int)
                self.assertGreaterEqual(item["count"], 1)
                self.assertIsInstance(item["icon"], str)
                if item["icon"]:
                    self.assertFalse(item["icon"].startswith("/"))


if __name__ == "__main__":
    unittest.main()
