from __future__ import annotations

import gc
import http.server
import os
import socketserver
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from PyQt6.QtCore import QCoreApplication, QtMsgType, QUrl, qInstallMessageHandler
    from PyQt6.QtGui import QColor, QGuiApplication, QImage
    from PyQt6.QtQml import QQmlApplicationEngine, QQmlEngine, QQmlExpression
    from PyQt6.QtQuick import QQuickView
except ModuleNotFoundError as error:
    if not error.name.startswith("PyQt6"):
        raise
    raise unittest.SkipTest(str(error)) from error


QML_DIR = Path(__file__).resolve().parents[1] / "src/linux_mgr/ui/qml"


def _make_png_bytes(r: int, g: int, b: int) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        path = tmp.name
    try:
        image = QImage(32, 32, QImage.Format.Format_RGBA8888)
        image.fill(QColor(r, g, b, 255))
        image.save(path, "PNG")
        return Path(path).read_bytes()
    finally:
        if os.path.exists(path):
            os.unlink(path)


def _write_png(path: Path, r: int, g: int, b: int) -> str:
    image = QImage(32, 32, QImage.Format.Format_RGBA8888)
    image.fill(QColor(r, g, b, 255))
    image.save(str(path), "PNG")
    return QUrl.fromLocalFile(str(path)).toString()


def _eval_qml(app: QGuiApplication, root, code: str):
    context = QQmlEngine.contextForObject(root)
    expr = QQmlExpression(context, root, code)
    value, _ = expr.evaluate()
    if expr.hasError():
        raise AssertionError(f"QML eval failed for `{code}`: {expr.error().toString()}")
    app.processEvents()
    return value


def _wait_until(app: QGuiApplication, predicate, timeout_s: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.015)
    app.processEvents()
    return bool(predicate())


class _LoopbackImageServer:
    def __init__(self, png_bytes: bytes) -> None:
        self.png_bytes = png_bytes
        self.requests: list[str] = []
        self._httpd: socketserver.TCPServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def __enter__(self) -> "_LoopbackImageServer":
        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parent.requests.append(self.path)
                if self.path.startswith("/fail"):
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(parent.png_bytes)))
                self.end_headers()
                try:
                    self.wfile.write(parent.png_bytes)
                except (BrokenPipeError, ConnectionResetError):
                    return

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

        class ReusableServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self._httpd = ReusableServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)


class TestAppearanceGui(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = self.enterContext(tempfile.TemporaryDirectory())
        self._xdg = os.path.join(self._tmp, "xdg-config")
        os.makedirs(self._xdg, exist_ok=True)
        self.enterContext(
            patch.dict(
                os.environ,
                QT_QPA_PLATFORM="offscreen",
                QT_QUICK_BACKEND="software",
                XDG_CONFIG_HOME=self._xdg,
            )
        )
        self.app = QGuiApplication.instance() or QGuiApplication([])
        self._warnings: list[str] = []

        def _handler(msg_type, _ctx, text) -> None:
            if msg_type in (
                QtMsgType.QtWarningMsg,
                QtMsgType.QtCriticalMsg,
                QtMsgType.QtFatalMsg,
            ):
                message = str(text)
                if "QBasicTimer::stop:" in message:
                    return
                self._warnings.append(message)

        self._prev_handler = qInstallMessageHandler(_handler)

    def tearDown(self) -> None:
        gc.collect()
        self.app.processEvents()
        qInstallMessageHandler(self._prev_handler)

    def _dispose_host(self, engine: QQmlApplicationEngine, root) -> None:
        root.close()
        root.deleteLater()
        engine.deleteLater()
        for _ in range(4):
            QCoreApplication.sendPostedEvents(None, 0)
            self.app.processEvents()
            time.sleep(0.01)
        gc.collect()
        QCoreApplication.sendPostedEvents(None, 0)
        self.app.processEvents()

    def _load_host(self) -> tuple[QQmlApplicationEngine, object]:
        host_path = Path(self._tmp) / "AppearanceHost.qml"
        qml_dir_url = QUrl.fromLocalFile(str(QML_DIR)).toString()
        host_path.write_text(
            f"""
import QtQuick
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami
import "{qml_dir_url}" as AppQml

Kirigami.ApplicationWindow {{
    id: root
    width: 960
    height: 640
    color: decor.windowBackgroundColor
    font.family: decor.fontFamily

    palette.window: decor.paletteWindow
    palette.windowText: decor.paletteWindowText
    palette.base: decor.paletteBase
    palette.text: decor.paletteText
    palette.button: decor.paletteButton
    palette.buttonText: decor.paletteButtonText
    palette.highlight: decor.paletteHighlight
    palette.highlightedText: decor.paletteHighlightedText

    pageStack.initialPage: Kirigami.Page {{
        id: stackContainer
        padding: 0
        globalToolBarStyle: Kirigami.ApplicationHeaderStyle.None
        background: Item {{}}

        AppQml.AppearanceBackground {{
            id: decor
            anchors.fill: parent
        }}

        Loader {{
            id: pageLoader
            anchors.fill: parent
            source: "{QUrl.fromLocalFile(str(QML_DIR / 'AppearancePage.qml')).toString()}"
            onLoaded: decor.applyToPage(item)
        }}
    }}

    readonly property alias decorRef: decor
    readonly property alias loadedPage: pageLoader.item
}}
""",
            encoding="utf-8",
        )
        engine = QQmlApplicationEngine()
        engine.load(QUrl.fromLocalFile(str(host_path)))
        self.app.processEvents()
        self.assertTrue(engine.rootObjects(), f"Failed to load host QML; warnings: {self._warnings}")
        root = engine.rootObjects()[0]
        root.show()
        self.app.processEvents()
        return engine, root

    def test_appearance_page_loads_desktop_and_narrow(self) -> None:
        page = QML_DIR / "AppearancePage.qml"
        for width, height in ((1080, 700), (420, 380)):
            view = QQuickView()
            view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
            view.resize(width, height)
            view.setSource(QUrl.fromLocalFile(str(page)))
            self.assertEqual(
                view.status(),
                QQuickView.Status.Ready,
                [error.toString() for error in view.errors()],
            )
            view.show()
            self.app.processEvents()
            self.assertEqual(len(view.errors()), 0, [error.toString() for error in view.errors()])
            view.close()
            view.setSource(QUrl())
            view.deleteLater()
            self.app.processEvents()
        gc.collect()
        self.app.processEvents()
        self.assertEqual(self._warnings, [])

    def test_native_defaults_and_zero_network_on_startup(self) -> None:
        engine, root = self._load_host()
        try:
            self.assertEqual(_eval_qml(self.app, root, "decorRef.settings.bgMode"), "native")
            self.assertEqual(_eval_qml(self.app, root, "decorRef.settings.theme"), "native")
            self.assertEqual(_eval_qml(self.app, root, "decorRef.settings.accent"), "native")
            self.assertEqual(_eval_qml(self.app, root, "decorRef.settings.fontMode"), "native")
            self.assertEqual(_eval_qml(self.app, root, "decorRef.settings.density"), "regular")
            self.assertTrue(_eval_qml(self.app, root, "decorRef.isNativeDefault"))
            self.assertFalse(_eval_qml(self.app, root, "decorRef.hasCustomBackdrop"))
            self.assertFalse(_eval_qml(self.app, root, "decorRef.hasCustomTheme"))
            self.assertEqual(_eval_qml(self.app, root, "decorRef.wallpaperSource"), "")
            self.assertFalse(_eval_qml(self.app, root, "decorRef.wallpaperLoading"))
            self.assertFalse(_eval_qml(self.app, root, "decorRef.wallpaperReady"))
            ini_path = Path(self._xdg) / "linux-manager" / "appearance.ini"
            self.assertFalse(ini_path.exists())
            self.assertEqual(self._warnings, [])
        finally:
            self._dispose_host(engine, root)

    def test_live_theme_accent_opacity_and_reset_restore_native(self) -> None:
        engine, root = self._load_host()
        try:
            native_highlight = _eval_qml(self.app, root, "loadedPage.Kirigami.Theme.highlightColor.toString()")
            native_bg = _eval_qml(self.app, root, "loadedPage.Kirigami.Theme.backgroundColor.toString()")

            _eval_qml(self.app, root, "decorRef.settings.setTheme('dark')")
            _eval_qml(self.app, root, "decorRef.settings.setAccent('sakura')")
            _eval_qml(self.app, root, "decorRef.settings.setGradientColors('#0e3a4d', '#0b1120')")
            _eval_qml(self.app, root, "decorRef.settings.setBlur(18)")
            _eval_qml(self.app, root, "decorRef.settings.setCardOpacity(52)")
            _eval_qml(self.app, root, "decorRef.settings.setOverlayOpacity(30)")
            _eval_qml(self.app, root, "decorRef.settings.setDensity('compact')")
            _eval_qml(self.app, root, "decorRef.settings.setFontMode('wenkai')")

            self.assertTrue(_eval_qml(self.app, root, "decorRef.hasCustomBackdrop"))
            self.assertTrue(_eval_qml(self.app, root, "decorRef.effectiveDark"))
            self.assertEqual(_eval_qml(self.app, root, "decorRef.accentColor.toString()"), "#f472b6")
            self.assertEqual(
                _eval_qml(self.app, root, "loadedPage.Kirigami.Theme.highlightColor.toString()"),
                "#f472b6",
            )
            self.assertEqual(_eval_qml(self.app, root, "decorRef.blurRadius"), 18)
            self.assertEqual(_eval_qml(self.app, root, "decorRef.cardOpacity"), 52)
            self.assertEqual(_eval_qml(self.app, root, "decorRef.overlayOpacity"), 30)
            self.assertTrue(_eval_qml(self.app, root, "decorRef.compactDensity"))
            self.assertIn("LXGW WenKai", _eval_qml(self.app, root, "decorRef.fontFamily"))

            _eval_qml(self.app, root, "decorRef.settings.setTheme('light')")
            self.assertTrue(_eval_qml(self.app, root, "decorRef.effectiveLight"))
            self.assertEqual(_eval_qml(self.app, root, "decorRef.accentColor.toString()"), "#af105b")

            self.assertTrue(_eval_qml(self.app, root, "decorRef.settings.setCustomAccent('#12ab34')"))
            self.assertEqual(_eval_qml(self.app, root, "decorRef.accentColor.toString()"), "#12ab34")
            self.assertFalse(_eval_qml(self.app, root, "decorRef.settings.setCustomAccent('invalid')"))

            _eval_qml(self.app, root, "loadedPage.resetDefaults()")
            self.assertTrue(_eval_qml(self.app, root, "decorRef.isNativeDefault"))
            self.assertFalse(_eval_qml(self.app, root, "decorRef.hasCustomBackdrop"))
            self.assertEqual(
                _eval_qml(self.app, root, "loadedPage.Kirigami.Theme.highlightColor.toString()"),
                native_highlight,
            )
            self.assertEqual(
                _eval_qml(self.app, root, "loadedPage.Kirigami.Theme.backgroundColor.toString()"),
                native_bg,
            )
            self.assertEqual(self._warnings, [])
        finally:
            self._dispose_host(engine, root)

    def test_local_image_brightness_and_adaptive_overlay(self) -> None:
        bright_url = _write_png(Path(self._tmp) / "bright.png", 240, 240, 240)
        dark_url = _write_png(Path(self._tmp) / "dark.png", 20, 20, 20)
        missing_url = QUrl.fromLocalFile(str(Path(self._tmp) / "missing.png")).toString()

        engine, root = self._load_host()
        try:
            _eval_qml(self.app, root, "decorRef.settings.setTheme('dark')")
            _eval_qml(self.app, root, "decorRef.settings.setOverlayOpacity(16)")
            _eval_qml(self.app, root, "decorRef.settings.setAdaptive(true)")
            self.assertTrue(_eval_qml(self.app, root, f"decorRef.settings.applyLocalImage('{bright_url}')"))

            self.assertTrue(
                _wait_until(
                    self.app,
                    lambda: _eval_qml(self.app, root, "decorRef.wallpaperReady")
                    and _eval_qml(self.app, root, "decorRef.wallpaperBrightness") > 0.85,
                )
            )
            boosted_alpha = float(_eval_qml(self.app, root, "decorRef.effectiveOverlayAlpha"))
            self.assertGreater(boosted_alpha, 0.30)

            _eval_qml(self.app, root, "decorRef.settings.setAdaptive(false)")
            base_alpha = float(_eval_qml(self.app, root, "decorRef.effectiveOverlayAlpha"))
            self.assertAlmostEqual(base_alpha, 0.16, places=2)

            _eval_qml(self.app, root, "decorRef.settings.setAdaptive(true)")
            self.assertTrue(_eval_qml(self.app, root, f"decorRef.settings.applyLocalImage('{dark_url}')"))
            self.assertTrue(
                _wait_until(
                    self.app,
                    lambda: _eval_qml(self.app, root, "decorRef.wallpaperReady")
                    and _eval_qml(self.app, root, "decorRef.wallpaperBrightness") < 0.15,
                )
            )
            dark_alpha = float(_eval_qml(self.app, root, "decorRef.effectiveOverlayAlpha"))
            self.assertAlmostEqual(dark_alpha, 0.16, places=2)

            self.assertTrue(_eval_qml(self.app, root, f"decorRef.settings.applyLocalImage('{missing_url}')"))
            self.assertTrue(
                _wait_until(
                    self.app,
                    lambda: bool(_eval_qml(self.app, root, "decorRef.wallpaperError")),
                )
            )
            self.assertFalse(_eval_qml(self.app, root, "decorRef.wallpaperReady"))
            self.assertIn("回退", _eval_qml(self.app, root, "decorRef.wallpaperError"))
        finally:
            self._dispose_host(engine, root)

    def test_url_and_random_api_loopback_fetch_and_validation(self) -> None:
        png_bytes = _make_png_bytes(60, 120, 200)
        with _LoopbackImageServer(png_bytes) as server:
            engine, root = self._load_host()
            try:
                self.assertEqual(server.requests, [])

                self.assertFalse(_eval_qml(self.app, root, "decorRef.settings.applyCustomUrl('ftp://bad/a.png')"))
                self.assertEqual(_eval_qml(self.app, root, "decorRef.wallpaperSource"), "")
                self.assertTrue(bool(_eval_qml(self.app, root, "decorRef.wallpaperError")))

                url = f"http://127.0.0.1:{server.port}/wall.png"
                self.assertTrue(_eval_qml(self.app, root, f"decorRef.settings.applyCustomUrl('{url}')"))
                self.assertTrue(_wait_until(self.app, lambda: _eval_qml(self.app, root, "decorRef.wallpaperReady")))
                self.assertIn("/wall.png", server.requests)

                api_url = f"http://127.0.0.1:{server.port}/random"
                self.assertTrue(_eval_qml(self.app, root, f"decorRef.settings.refreshRandomWallpaper('{api_url}')"))
                first_source = _eval_qml(self.app, root, "decorRef.wallpaperSource")
                self.assertIn("/random?_t=", first_source)
                self.assertTrue(
                    _wait_until(
                        self.app,
                        lambda: any(path.startswith("/random?_t=") for path in server.requests)
                        and _eval_qml(self.app, root, "decorRef.wallpaperReady"),
                    )
                )
                first_count = len([p for p in server.requests if p.startswith("/random?_t=")])

                self.assertTrue(_eval_qml(self.app, root, "decorRef.settings.refreshRandomWallpaper()"))
                second_source = _eval_qml(self.app, root, "decorRef.wallpaperSource")
                self.assertNotEqual(first_source, second_source)
                self.assertTrue(
                    _wait_until(
                        self.app,
                        lambda: len([p for p in server.requests if p.startswith("/random?_t=")]) > first_count,
                    )
                )

                _eval_qml(self.app, root, "decorRef.settings.setBgMode('native')")
                self.assertEqual(_eval_qml(self.app, root, "decorRef.wallpaperSource"), "")
            finally:
                self._dispose_host(engine, root)

    def test_persistence_across_restarts_and_invalid_ini_clamping(self) -> None:
        engine1, root1 = self._load_host()
        try:
            _eval_qml(self.app, root1, "decorRef.settings.setGradientColors('#3b1d5e', '#13182b')")
            _eval_qml(self.app, root1, "decorRef.settings.setTheme('dark')")
            _eval_qml(self.app, root1, "decorRef.settings.setAccent('iris')")
            _eval_qml(self.app, root1, "decorRef.settings.setFontMode('sans')")
            _eval_qml(self.app, root1, "decorRef.settings.setDensity('compact')")
            _eval_qml(self.app, root1, "decorRef.settings.setBlur(16)")
            _eval_qml(self.app, root1, "decorRef.settings.setCardOpacity(48)")
            _eval_qml(self.app, root1, "decorRef.settings.setOverlayOpacity(22)")
            _eval_qml(self.app, root1, "decorRef.settings.setAdaptive(false)")
        finally:
            self._dispose_host(engine1, root1)

        engine2, root2 = self._load_host()
        try:
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.bgMode"), "gradient")
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.gradientStart"), "#3b1d5e")
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.gradientEnd"), "#13182b")
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.theme"), "dark")
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.accent"), "iris")
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.fontMode"), "sans")
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.density"), "compact")
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.blur"), 16)
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.cardOpacity"), 48)
            self.assertEqual(_eval_qml(self.app, root2, "decorRef.settings.overlayOpacity"), 22)
            self.assertFalse(_eval_qml(self.app, root2, "decorRef.settings.adaptive"))
        finally:
            self._dispose_host(engine2, root2)

        ini_path = Path(self._xdg) / "linux-manager" / "appearance.ini"
        ini_path.write_text(
            "[appearance]\n"
            "bgMode=bogus\n"
            "theme=unknown\n"
            "accent=nope\n"
            "fontMode=weird\n"
            "density=huge\n"
            "blur=999\n"
            "cardOpacity=2\n"
            "overlayOpacity=-5\n"
            "gradientStart=nothex\n",
            encoding="utf-8",
        )
        engine3, root3 = self._load_host()
        try:
            self.assertEqual(_eval_qml(self.app, root3, "decorRef.settings.bgMode"), "native")
            self.assertEqual(_eval_qml(self.app, root3, "decorRef.settings.theme"), "native")
            self.assertEqual(_eval_qml(self.app, root3, "decorRef.settings.accent"), "native")
            self.assertEqual(_eval_qml(self.app, root3, "decorRef.settings.fontMode"), "native")
            self.assertEqual(_eval_qml(self.app, root3, "decorRef.settings.density"), "regular")
            self.assertEqual(_eval_qml(self.app, root3, "decorRef.settings.blur"), 24)
            self.assertEqual(_eval_qml(self.app, root3, "decorRef.settings.cardOpacity"), 15)
            self.assertEqual(_eval_qml(self.app, root3, "decorRef.settings.overlayOpacity"), 0)
            self.assertEqual(_eval_qml(self.app, root3, "decorRef.settings.gradientStart"), "#2b1b3d")
            self.assertEqual(self._warnings, [])
        finally:
            self._dispose_host(engine3, root3)

    def test_appearance_page_form_validation_and_draft_actions(self) -> None:
        engine, root = self._load_host()
        try:
            _eval_qml(self.app, root, "loadedPage.gradStartDraft = 'bad-hex'")
            self.assertFalse(_eval_qml(self.app, root, "loadedPage.applyGradientDrafts()"))
            self.assertTrue(bool(_eval_qml(self.app, root, "loadedPage.localInputError")))

            _eval_qml(self.app, root, "loadedPage.gradStartDraft = '#112233'; loadedPage.gradEndDraft = '#445566'")
            self.assertTrue(_eval_qml(self.app, root, "loadedPage.applyGradientDrafts()"))
            self.assertEqual(_eval_qml(self.app, root, "loadedPage.localInputError"), "")
            self.assertEqual(_eval_qml(self.app, root, "decorRef.settings.gradientStart"), "#112233")
            self.assertEqual(_eval_qml(self.app, root, "decorRef.settings.gradientEnd"), "#445566")
            self.assertEqual(_eval_qml(self.app, root, "decorRef.settings.bgMode"), "gradient")

            _eval_qml(self.app, root, "loadedPage.customAccentDraft = 'nope'")
            self.assertFalse(_eval_qml(self.app, root, "loadedPage.applyCustomAccentDraft()"))
            self.assertTrue(bool(_eval_qml(self.app, root, "loadedPage.localInputError")))

            _eval_qml(self.app, root, "loadedPage.customAccentDraft = '#ff5588'")
            self.assertTrue(_eval_qml(self.app, root, "loadedPage.applyCustomAccentDraft()"))
            self.assertEqual(_eval_qml(self.app, root, "decorRef.accentColor.toString()"), "#ff5588")

            _eval_qml(self.app, root, "loadedPage.urlDraft = 'javascript:alert(1)'")
            self.assertFalse(_eval_qml(self.app, root, "loadedPage.applyUrlDraft()"))
            self.assertTrue(bool(_eval_qml(self.app, root, "decorRef.wallpaperError")))

            _eval_qml(self.app, root, "loadedPage.resetDefaults()")
            self.assertTrue(_eval_qml(self.app, root, "decorRef.isNativeDefault"))
            self.assertEqual(_eval_qml(self.app, root, "loadedPage.localInputError"), "")
            self.assertEqual(self._warnings, [])
        finally:
            self._dispose_host(engine, root)


if __name__ == "__main__":
    unittest.main()
