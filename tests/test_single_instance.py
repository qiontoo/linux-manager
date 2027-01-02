from __future__ import annotations

import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

try:
    from PyQt6.QtCore import QLockFile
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

    def test_lock_file_held_for_lifetime_blocks_second_holder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = str(Path(tmp) / "linux-manager.lock")
            first = QLockFile(lock_path)
            first.setStaleLockTime(0)
            second = QLockFile(lock_path)
            second.setStaleLockTime(0)
            try:
                self.assertTrue(first.tryLock(100))
                self.assertFalse(second.tryLock(100))
                first.unlock()
                self.assertTrue(second.tryLock(100))
            finally:
                if first.isLocked():
                    first.unlock()
                if second.isLocked():
                    second.unlock()

    def test_guard_tab_activation_and_ipc_message(self) -> None:
        server_name = f"linux-mgr-ipc-{uuid.uuid4().hex}"
        tabs: list[str | None] = []
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            app = QGuiApplication.instance() or QGuiApplication([])
            guard = SingleInstanceGuard(server_name=server_name)
            client = SingleInstanceGuard(server_name=server_name)
            try:
                self.assertTrue(
                    guard.start_server(
                        lambda tab=None: tabs.append(tab),
                        parent=app,
                        on_message=lambda raw: b'{"ok":true}' if raw == b"RESIDENT_GET" else None,
                    )
                )
                self.assertTrue(client.try_activate_existing(timeout_ms=250, tab="Peripherals"))
                app.processEvents()
                self.assertEqual(tabs, ["Peripherals"])

                from PyQt6.QtNetwork import QLocalSocket
                sock = QLocalSocket()
                sock.connectToServer(server_name)
                self.assertTrue(sock.waitForConnected(250))
                sock.write(b"RESIDENT_GET\n")
                sock.waitForBytesWritten(250)
                for _ in range(10):
                    app.processEvents()
                    if sock.bytesAvailable() > 0:
                        break
                    sock.waitForReadyRead(25)
                self.assertEqual(bytes(sock.readAll()).strip(), b'{"ok":true}')
                sock.disconnectFromServer()
            finally:
                guard.close()
