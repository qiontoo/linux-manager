from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from linux_mgr.core.config import ensure_initialized
from linux_mgr.core.paths import registry_file
from linux_mgr.core.toml_io import dump_toml, load_toml

try:
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQml import QQmlEngine, QQmlExpression
    from PyQt6.QtQuick import QQuickView

    from linux_mgr.ui.registry_bridge import RegistryBridge
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    raise unittest.SkipTest(str(error)) from error


class TestRegistryGui(unittest.TestCase):
    def setUp(self) -> None:
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LINUX_MGR_CONFIG_DIR=directory))
        ensure_initialized()
        for section in ("scripts", "services"):
            dump_toml(registry_file(section), {"items": []})
        self.bridge = RegistryBridge()
        self.changes = []
        self.bridge.changed.connect(lambda: self.changes.append(True))
        self.errors = []
        self.bridge.failed.connect(self.errors.append)

    def test_script_edit_remove_rollback(self) -> None:
        entry = {"id": "demo", "name": "脚本", "kind": "script", "path": "/tmp/demo",
                 "unit": "demo.service", "scope": "system", "tags": ["one", "two"]}
        self.assertTrue(self.bridge.save("scripts", "", entry))
        path = registry_file("scripts")
        data = load_toml(path)
        data["items"][0]["extra"] = {"enabled": True}
        data["schema"] = 42
        dump_toml(path, data)
        self.assertTrue(self.bridge.save("scripts", "demo", {"id": "demo", "unit": "", "name": "新名称"}))
        edited = load_toml(path)
        self.assertEqual(edited["schema"], 42)
        item = edited["items"][0]
        self.assertEqual(item["extra"], {"enabled": True})
        self.assertEqual(item["tags"], entry["tags"])
        self.assertNotIn("unit", item)
        self.assertNotIn("scope", item)
        self.assertTrue(self.bridge.remove("scripts", "demo"))
        self.assertEqual(self.bridge.load("scripts"), [])
        backups = self.bridge.load("backups")
        self.assertEqual(len(backups), 3)
        self.assertTrue(self.bridge.rollback(backups[0]["id"]))
        self.assertEqual(load_toml(path), edited)
        self.assertEqual(len(self.changes), 4)
        self.assertFalse(self.errors)

    def test_service_preserves_unexposed_fields(self) -> None:
        entry = {"id": "demo", "name": "服务", "unit": "demo.service", "scope": "user"}
        self.assertTrue(self.bridge.save("services", "", entry))
        path = registry_file("services")
        data = load_toml(path)
        data["items"][0].update(version_cmd="false", custom=["keep"])
        dump_toml(path, data)
        with patch("subprocess.run", side_effect=AssertionError):
            form = self.bridge.load("services")[0]
            self.assertNotIn("version_cmd", form)
            form["scope"] = "system"
            self.assertTrue(self.bridge.save("services", "demo", form))
        data["items"][0]["scope"] = "system"
        self.assertEqual(load_toml(path), data)
        self.assertTrue(self.bridge.remove("services", "demo"))
        self.assertEqual(self.bridge.load("services"), [])
        self.assertEqual(len(self.changes), 3)
        self.assertFalse(self.errors)

    def test_invalid_requests_do_not_write(self) -> None:
        entry = {"id": "demo", "name": "服务", "unit": "demo.service"}
        self.assertTrue(self.bridge.save("services", "", entry))
        self.assertFalse(self.bridge.save("services", "", entry))
        self.assertFalse(self.bridge.save("services", "demo", dict(entry, id="other")))
        self.assertFalse(self.bridge.save("services", "demo", dict(entry, unit="")))
        self.assertFalse(self.bridge.save("scripts", "", entry))
        self.assertFalse(self.bridge.rollback("../missing"))
        self.assertEqual(len(self.errors), 5)
        self.assertEqual(len(self.changes), 1)
        self.assertEqual(len(self.bridge.load("backups")), 1)

    def test_narrow_page_and_confirmation(self) -> None:
        self.enterContext(patch.dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"))
        app = QGuiApplication.instance() or QGuiApplication([])
        view = QQuickView()
        view.rootContext().setContextProperty("registryBridge", self.bridge)
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        view.resize(420, 380)
        page = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml/RegistryPage.qml"
        view.setSource(QUrl.fromLocalFile(str(page)))
        self.assertEqual(view.status(), QQuickView.Status.Ready, [error.toString() for error in view.errors()])
        view.show()
        app.processEvents()
        root = view.rootObject()
        context = QQmlEngine.contextForObject(root)

        def evaluate(code):
            expression = QQmlExpression(context, root, code)
            value, _ = expression.evaluate()
            self.assertFalse(expression.hasError(), expression.error().toString())
            app.processEvents()
            return value

        try:
            evaluate("editor.edit({})")
            self.assertTrue(evaluate("editor.visible && editor.width <= 420 && editor.height <= 380"))
            evaluate("identifier.text = 'demo'; itemName.text = '脚本'; path.text = '/tmp/demo'; editor.save()")
            self.assertEqual(evaluate("entries.count"), 1, self.errors)
            evaluate("confirmation.request(entries.model[0]); confirmation.reject()")
            self.assertEqual(evaluate("entries.count"), 1)
            evaluate("confirmation.request(entries.model[0]); confirmation.accept()")
            self.assertEqual(evaluate("entries.count"), 0)
            evaluate("sectionKey = 'backups'; reload(); confirmation.request(entries.model[0]); confirmation.reject()")
            self.assertEqual(self.bridge.load("scripts"), [])
            evaluate("confirmation.request(entries.model[0]); confirmation.accept()")
            self.assertEqual(self.bridge.load("scripts")[0]["id"], "demo")
            self.assertEqual(len(self.changes), 3)
        finally:
            view.close()
            view.setSource(QUrl())
