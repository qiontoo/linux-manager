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
