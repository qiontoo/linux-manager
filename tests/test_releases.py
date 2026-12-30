import unittest
from unittest.mock import patch

from linux_mgr.modules.apps import service


class TestReleases(unittest.TestCase):
    def setUp(self) -> None:
        self.app = {
            "id": "demo",
            "name": "Demo App",
            "github_repo": "Octo-Org/Demo_App.v2",
            "version_cmd": "demo --version",
            "update_cmd": "demo update",
        }
        registry = {"items": [self.app, {"id": "local"}]}
        self.enterContext(patch.object(service, "_load_registry", return_value=registry))

    def test_release_url_only_resolves_the_page(self) -> None:
        with patch.object(service, "_fetch_github_latest_tag") as fetch, \
                patch.object(service, "_run_short_cmd") as version, \
                patch.object(service, "run_update") as update:
            self.assertEqual(
                service.release_url("demo"),
                "https://github.com/Octo-Org/Demo_App.v2/releases/latest",
            )
            fetch.assert_not_called()
            version.assert_not_called()
            update.assert_not_called()

    def test_requires_exact_managed_id(self) -> None:
        for target in ("Demo App", "Octo-Org/Demo_App.v2", "unknown", ""):
            with self.subTest(target=target), self.assertRaises(KeyError):
                service.release_url(target)

    def test_missing_repo(self) -> None:
        with self.assertRaises(ValueError):
            service.release_url("local")

    def test_rejects_invalid_repositories(self) -> None:
        for repo in (
            "", None, "repo", "/repo", "owner/", "owner/.", "owner/..", "owner/../repo",
            "https://github.com/owner/repo", "owner/repo?x", "owner/repo#tag", "owner/repo\n",
            "owner/repo%2Ftag", "owner/repo.git", "owner/repo\\tag", "-owner/repo",
            "owner-/repo", "bad--owner/repo", "a" * 40 + "/repo", "owner/" + "a" * 101,
        ):
            with self.subTest(repo=repo), self.assertRaises(ValueError):
                self.app["github_repo"] = repo
                service.release_url("demo")

    def test_gitea_release_url_and_validation(self) -> None:
        self.app.pop("github_repo", None)
        self.app["gitea_repo"] = "git.gtahub.st/watoomz/Sabre"
        self.assertEqual(
            service.release_url("demo"),
            "https://git.gtahub.st/watoomz/Sabre/releases/latest",
        )
        for bad in (
            "https://git.gtahub.st/watoomz/Sabre",
            "localhost/watoomz/Sabre",
            "127.0.0.1/watoomz/Sabre",
            "git.gtahub.st/watoomz/Sabre.git",
            "git.gtahub.st/watoomz/..",
            "git.gtahub.st/watoomz/Sabre?x=1",
            "GIT.GTAHUB.ST/watoomz/Sabre",
            "owner/repo",
        ):
            with self.subTest(gitea_repo=bad), self.assertRaises(ValueError):
                self.app["gitea_repo"] = bad
                service.release_url("demo")

    def test_gitea_release_notes_and_check_updates(self) -> None:
        self.app.pop("github_repo", None)
        self.app["gitea_repo"] = "git.gtahub.st/watoomz/Sabre"
        self.app["source"] = "appimage"
        sample_rel = {
            "tag_name": "v0.2.8",
            "published_at": "2026-12-30T08:00:00Z",
            "html_url": "https://git.gtahub.st/watoomz/Sabre/releases/tag/v0.2.8",
            "body": "VRAM improvements",
            "assets": [],
        }
        with patch.object(service, "_fetch_gitea_latest_release", return_value=sample_rel) as fetch_rel:
            notes = service.fetch_release_notes("demo", use_cache=False)
        fetch_rel.assert_called_once_with("git.gtahub.st/watoomz/Sabre")
        self.assertEqual(notes["tag"], "v0.2.8")
        self.assertIn("VRAM improvements", notes["formatted"])

        with patch.object(service, "_fetch_gitea_latest_tag", return_value="v0.2.8") as fetch_tag, \
                patch.object(service, "_run_short_cmd", return_value="Sabre launcher 0.2.7.1"):
            report = service.check_updates(source="managed")
        fetch_tag.assert_called_once_with("git.gtahub.st/watoomz/Sabre")
        self.assertEqual(len(report["managed_updates"]), 1)
        m = report["managed_updates"][0]
        self.assertEqual(m["gitea_repo"], "git.gtahub.st/watoomz/Sabre")
        self.assertTrue(m["has_update"])
        self.assertNotIn("Authorization", service._gitea_headers())
