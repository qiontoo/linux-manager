from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from linux_mgr.core.config import ensure_initialized
from linux_mgr.modules.apps.service import (
    _infer_deb_update_source,
    _parse_repo_from_url,
    discover_unmanaged_apps,
    get_ignored_discover_ids,
    set_discover_ignored,
)
from linux_mgr.modules.services.service import list_services, resolve_service


class SmartDiscoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_cfg = os.environ.get("LINUX_MGR_CONFIG_DIR")
        os.environ["LINUX_MGR_CONFIG_DIR"] = str(Path(self._tmp.name) / "cfg")
        ensure_initialized()

    def tearDown(self) -> None:
        if self._old_cfg is None:
            os.environ.pop("LINUX_MGR_CONFIG_DIR", None)
        else:
            os.environ["LINUX_MGR_CONFIG_DIR"] = self._old_cfg
        self._tmp.cleanup()

    def test_parse_repo_from_url(self) -> None:
        self.assertEqual(
            _parse_repo_from_url("https://github.com/zhl-HFUT/vtype-linux.git"),
            ("github", "zhl-HFUT/vtype-linux"),
        )
        self.assertEqual(
            _parse_repo_from_url("git@github.com:Heroic-Games-Launcher/HeroicGamesLauncher.git"),
            ("github", "Heroic-Games-Launcher/HeroicGamesLauncher"),
        )
        self.assertEqual(
            _parse_repo_from_url("https://git.gtahub.st/watoomz/Sabre"),
            ("gitea", "git.gtahub.st/watoomz/Sabre"),
        )
        self.assertEqual(_parse_repo_from_url("https://example.com/foo/bar"), ("", ""))
        self.assertEqual(_parse_repo_from_url("https://github.com/only-owner"), ("", ""))

    def test_infer_deb_update_source(self) -> None:
        fake = subprocess.CompletedProcess(
            args=["dpkg-query", "-s", "heroic"],
            returncode=0,
            stdout="Package: heroic\nHomepage: https://github.com/Heroic-Games-Launcher/HeroicGamesLauncher\n",
            stderr="",
        )
        with patch("linux_mgr.modules.apps.service.subprocess.run", return_value=fake):
            gh, gt = _infer_deb_update_source("heroic")
        self.assertEqual(gh, "Heroic-Games-Launcher/HeroicGamesLauncher")
        self.assertEqual(gt, "")

    def test_discover_addon_git_bin_companion_and_ignore(self) -> None:
        home = Path(self._tmp.name) / "home"
        addon_dir = home / ".local" / "share" / "fcitx5" / "addon"
        addon_dir.mkdir(parents=True)
        (addon_dir / "myime.conf").write_text(
            "[Addon]\nName=MyIME\nComment=Test IME\nLibrary=/tmp/libfcitx5-myime\n",
            encoding="utf-8",
        )
        repo_dir = home / ".local" / "share" / "myime" / "source"
        repo_dir.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo_dir)], check=True)
        subprocess.run(
            ["git", "-C", str(repo_dir), "remote", "add", "origin", "https://github.com/demo/my-ime-linux.git"],
            check=True,
        )
        subprocess.run(["git", "-C", str(repo_dir), "config", "user.email", "t@example.com"], check=True)
        subprocess.run(["git", "-C", str(repo_dir), "config", "user.name", "t"], check=True)
        (repo_dir / "README.md").write_text("hi\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo_dir), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(repo_dir), "commit", "-q", "-m", "init"], check=True)
        subprocess.run(["git", "-C", str(repo_dir), "tag", "v1.2.3"], check=True)

        bin_dir = home / ".local" / "bin"
        bin_dir.mkdir(parents=True)
        cli_tool = repo_dir / "mytool"
        cli_tool.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        cli_tool.chmod(0o755)
        (bin_dir / "mytool").symlink_to(cli_tool)

        unit_dir = home / ".config" / "systemd" / "user"
        unit_dir.mkdir(parents=True)
        (unit_dir / "myime-sync.timer").write_text(
            "[Unit]\nDescription=MyIME sync timer\n[Timer]\nOnBootSec=1min\n",
            encoding="utf-8",
        )
        (unit_dir / "myime-clip.service").write_text(
            f"[Unit]\nDescription=MyIME clip\n[Service]\nExecStart=/usr/bin/python3 {repo_dir}/clip.py\n",
            encoding="utf-8",
        )

        opt_dir = home / ".local" / "opt"
        opt_dir.mkdir(parents=True)
        (opt_dir / "plain-dir").mkdir()

        found = discover_unmanaged_apps(home_dir=home, opt_dir=opt_dir, include_deb=False)
        # Ready item (my-ime-linux) sorts before plain-dir (local)
        self.assertEqual(found[0]["id"], "my-ime-linux")
        self.assertEqual(found[0]["ready_level"], "ready")
        self.assertEqual(found[0]["github_repo"], "demo/my-ime-linux")
        self.assertEqual(found[0]["version"], "v1.2.3")
        unit_names = {u["unit"] for u in found[0]["related_units"]}
        self.assertEqual(unit_names, {"myime-sync.timer", "myime-clip.service"})
        # plain-dir has no update source
        plain = next(x for x in found if x["id"] == "plain-dir")
        self.assertEqual(plain["ready_level"], "local")

        # Ignore & unignore
        set_discover_ignored("plain-dir", ignored=True)
        self.assertIn("plain-dir", get_ignored_discover_ids())
        after_ignore = discover_unmanaged_apps(home_dir=home, opt_dir=opt_dir, include_deb=False)
        self.assertNotIn("plain-dir", {x["id"] for x in after_ignore})
        with_ignored = discover_unmanaged_apps(home_dir=home, opt_dir=opt_dir, include_deb=False, include_ignored=True)
        plain_ign = next(x for x in with_ignored if x["id"] == "plain-dir")
        self.assertTrue(plain_ign["ignored"])
        set_discover_ignored("plain-dir", ignored=False)
        self.assertNotIn("plain-dir", get_ignored_discover_ids())

    def test_services_timer_resolution_and_listing(self) -> None:
        unit, scope, entry = resolve_service("demo-sync.timer", scope_hint="user")
        self.assertEqual((unit, scope, entry), ("demo-sync.timer", "user", None))

        fake = subprocess.CompletedProcess(
            args=["systemctl"],
            returncode=0,
            stdout=(
                "demo-sync.timer loaded active waiting Demo timer\n"
                "demo-app.service loaded active running Demo service\n"
            ),
            stderr="",
        )
        with patch("linux_mgr.modules.services.service.subprocess.run", return_value=fake):
            rows = list_services(view="user")
        by_unit = {r["unit"]: r for r in rows}
        self.assertEqual(by_unit["demo-sync.timer"]["kind"], "timer")
        self.assertEqual(by_unit["demo-sync.timer"]["name"], "demo-sync.timer")
        self.assertEqual(by_unit["demo-app.service"]["kind"], "service")


if __name__ == "__main__":
    unittest.main()
