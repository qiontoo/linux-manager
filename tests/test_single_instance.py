from __future__ import annotations

import os
import unittest
import uuid
from unittest.mock import patch

try:
    from PyQt6.QtGui import QGuiApplication
    from linux_mgr.ui.app import SingleInstanceGuard
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    raise unittest.SkipTest(str(error)) from error


class TestSingleInstance(unittest.TestCase):
    def test_second_launch_activates_existing_and_cleanup(self) -> None:
        server_name = f"linux-mgr-test-{uuid.uuid4().hex}"
        activated: list[bool] = []

        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            app = QGuiApplication.instance() or QGuiApplication([])
            primary = SingleInstanceGuard(server_name=server_name)
            secondary = SingleInstanceGuard(server_name=server_name)
            try:
                self.assertFalse(primary.try_activate_existing(timeout_ms=100))
                self.assertTrue(primary.start_server(lambda: activated.append(True), parent=app))
                self.assertTrue(secondary.try_activate_existing(timeout_ms=250))
                app.processEvents()
                self.assertEqual(activated, [True])
            finally:
                primary.close()

            # After closing, a new instance can become primary cleanly
            tertiary = SingleInstanceGuard(server_name=server_name)
            try:
                self.assertFalse(tertiary.try_activate_existing(timeout_ms=100))
                self.assertTrue(tertiary.start_server(lambda: None, parent=app))
            finally:
                tertiary.close()
