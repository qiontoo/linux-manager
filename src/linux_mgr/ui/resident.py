"""KDE tray and session-owned power rules. No GUI polling while hidden."""
import json
import os
from pathlib import Path
import threading
import time

from PyQt6.QtCore import QMetaType, QObject, QTimer, QProcess, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusArgument, QDBusConnection, QDBusMessage
from PyQt6.QtNetwork import QLocalSocket
from PyQt6.QtWidgets import QMenu, QMessageBox, QSystemTrayIcon

from linux_mgr.core.config import load_config
from linux_mgr.core.paths import config_root
from linux_mgr.modules.earbuds.service import earbuds_status, load_earbuds_config
from linux_mgr.modules.peripherals.service import apply_power_link
from linux_mgr.modules.power.display_sync import read_mains_online
from linux_mgr.modules.proxy.service import proxy_service_action, proxy_status, set_proxy_mode
from linux_mgr.modules.power.global_gpu import write
from linux_mgr.modules.power.rmechrevo import MODE_ID_TO_NAME

MODES = ('狂暴', '均衡', '办公', '自定义')
STARTUP = Path(os.getenv('XDG_CONFIG_HOME', Path.home()/'.config'))/'autostart/linux-manager.desktop'
MARK = 'X-LinuxManager-Managed=true'
NOTIFY_SVC = 'org.freedesktop.Notifications'
NOTIFY_PATH = '/org/freedesktop/Notifications'


def _dbus_arg(value, meta_type):
    arg = QDBusArgument()
    arg.add(value, meta_type.value)
    return arg


def startup_state(path=STARTUP):
    if not path.exists():
        return 'off'
    content = path.read_text()
    if MARK not in content.splitlines():
        return 'external'
    return 'tray' if ' gui --tray' in content else 'window'


def startup(mode, path=STARTUP):
    if mode not in ('off', 'tray', 'window') or startup_state(path) == 'external':
        raise ValueError('启动项由其他程序管理或参数无效')
    if mode == 'off':
        path.unlink(missing_ok=True)
        return
    exe = Path.home()/'.local/bin/lm'
    suffix = ' --tray' if mode == 'tray' else ''
    write(path, f'''[Desktop Entry]
Type=Application
Name=Linux管理
Icon=linux-manager
Exec="{exe}" gui{suffix}
TryExec={exe}
Terminal=false
StartupNotify=false
{MARK}
''')


def recommendation(status, ac):
    if (ac is None or status.get('mode') not in range(4) or status.get('pending_gpu_mode')
            or status.get('dgpu_power_unknown') or status.get('gpu_mode_code') not in ('hybrid', 'direct')):
        return None
    want = 'direct' if ac and status['mode'] != 2 else 'hybrid'
    return want if want != status['gpu_mode_code'] else None


def rules():
    defaults = {'plugged': -1, 'unplugged': -1, 'smart': True}
    try:
        data = json.loads((config_root()/'resident.json').read_text())
        for key, default in defaults.items():
            value = data.get(key)
            if key == 'smart':
                if type(value) is bool:
                    defaults[key] = value
            elif type(value) is int and value in range(-1, 4):
                defaults[key] = value
    except (OSError, ValueError, AttributeError):
        pass
    return defaults


class Resident(QObject):
    changed = pyqtSignal()
    historyChanged = pyqtSignal()
    _peripheralEvent = pyqtSignal(str, str)
    _earbudsNotify = pyqtSignal(str, str)
    MUX_DELAY_MS = 8000
    MUX_RETRY_MS = 4000

    def __init__(self, app, icon, bridge, show):
        super().__init__(app)
        self.bridge, self.show = bridge, show
        self._peripheralEvent.connect(self.log)
        self._earbudsNotify.connect(self._notify_earbuds)
        self.options = rules()
        self.records = []
        self.state = {}
        self.ac = self.source = None
        self.last_ac = None
        self.temporary = False
        self.pending = None
        self.suggested = None
        self.notice_id = 0
        self.notice_want = None
        self.mux_target = None
        self.mux_retries = 0
        self.mux_timer = QTimer(self)
        self.mux_timer.setSingleShot(True)
        self.mux_timer.timeout.connect(self.fire_mux)
        self.bus = QDBusConnection.sessionBus()
        if self.bus.isConnected():
            self.bus.connect(NOTIFY_SVC, NOTIFY_PATH, NOTIFY_SVC, 'ActionInvoked', self.on_notice_action)
            self.bus.connect(NOTIFY_SVC, NOTIFY_PATH, NOTIFY_SVC, 'NotificationClosed', self.on_notice_closed)
        self._bt_cfg = load_earbuds_config()
        self._bt_path = '/org/bluez/hci0/dev_' + self._bt_cfg['mac'].replace(':', '_')
        self._sysbus = QDBusConnection.systemBus()
        if self._sysbus.isConnected() and self._bt_cfg.get('notify_on_connect', True):
            self._sysbus.connect(
                'org.bluez',
                self._bt_path,
                'org.freedesktop.DBus.Properties',
                'PropertiesChanged',
                self.on_bt_properties_changed,
            )
        self._proxy_running = False
        self.menu = QMenu()
        self.menu.addAction('打开 Linux管理', lambda: show())
        self.label = self.menu.addAction('连接硬件服务中…')
        self.label.setEnabled(False)
        self.modes = self.menu.addMenu('切换性能模式')
        self.items = []
        for idx, name in enumerate(MODES):
            item = self.modes.addAction(name+'模式')
            item.setCheckable(True)
            item.triggered.connect(lambda checked, i=idx: self.select(i))
            self.items.append(item)
        self.fan = self.menu.addAction('暴风强冷', self.toggle_fan)
        self.proxy_menu = self.menu.addMenu('代理（mihomo）')
        self.proxy_toggle = self.proxy_menu.addAction('启动代理', self._toggle_proxy)
        self.proxy_mode_actions = {}
        for code, lbl in (('rule', '规则模式'), ('global', '全局模式'), ('direct', '直连模式')):
            act = self.proxy_menu.addAction(lbl, lambda checked=False, m=code: self._set_proxy_mode(m))
            act.setCheckable(True)
            self.proxy_mode_actions[code] = act
        self.proxy_menu.addSeparator()
        self.proxy_menu.addAction('打开代理控制', lambda: show('Proxy'))
        self.menu.aboutToShow.connect(self._refresh_proxy_menu)
        self.menu.addSeparator()
        for label, tab in [('显卡模式', 'Gpu'), ('硬件开关', 'Hardware'), ('性能调优', 'Tuning'), ('外设', 'Peripherals'), ('托盘与自动化', 'Resident')]:
            self.menu.addAction(label, lambda checked=False, t=tab: show(t))
        self.menu.addSeparator()
        self.restore = self.menu.addAction('还原硬件并停止服务…', self.restore_hardware)
        self.menu.addAction('退出 Linux管理（保留硬件服务）', app.quit)
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activated)
        self.sync()
        self.tray.show()
        self.socket = QLocalSocket(self)
        self.socket.readyRead.connect(self.receive)
        self.socket.disconnected.connect(self.offline)
        self.socket.errorOccurred.connect(self.offline)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(2000)
        self.tick()
        bridge.toastMessage.connect(self.log)
        app.aboutToQuit.connect(self.stop)

    def stop(self):
        self.timer.stop()
        self.mux_timer.stop()
        self.tray.hide()
        self.socket.abort()
        self.close_notice()

    def activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show()

    def select(self, mode):
        self.sync()
        if self.state and self.state.get('mode') != mode:
            self.bridge.setChassisMode(MODE_ID_TO_NAME[mode])

    def toggle_fan(self):
        if self.state:
            self.bridge.hardwareAction('SetFanBoost', {'enabled': not self.state.get('fan_boost')})

    def restore_hardware(self):
        answer = QMessageBox.warning(None, '还原并停止硬件服务？',
            '将恢复硬件默认控制并停止机身热键和自动联动。可在系统服务页重新启动硬件服务。',
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Ok:
            self.bridge.hardwareAction('ExitAndRestoreHardware', {'confirmed': True})

    def sync(self):
        mode = self.state.get('mode')
        label = MODES[mode] if mode in range(4) else ('未知' if self.state else '未连接')
        self.label.setText('当前模式 · '+label)
        self.tray.setToolTip('Linux管理 · '+label)
        self.modes.setEnabled(bool(self.state))
        for i, item in enumerate(self.items):
            item.setChecked(i == mode)
        self.fan.setEnabled(bool(self.state))
        self.restore.setEnabled(bool(self.state))
        self.fan.setText('暴风强冷 · '+('已开启' if self.state.get('fan_boost') else '已关闭'))
        self.changed.emit()

    def offline(self, *_):
        self.source = self.pending = None
        self.temporary = False
        self.state = {}
        self.sync()

    def receive(self):
        while self.socket.canReadLine():
            try:
                event = json.loads(bytes(self.socket.readLine()))
            except ValueError:
                self.socket.abort()
                return
            kind, info = event.get('type'), event.get('payload') or {}
            if self.pending and event.get('request_id') == self.pending[0]:
                if kind == 'ModeChanged' and info.get('success', True):
                    self.temporary = self.pending[1] is not None
                    self.log('info', '自动模式 · '+MODES[info['mode']])
                else:
                    self.log('error', info.get('message', '自动切换未确认'))
                self.pending = None
            if not info.get('success', True):
                continue
            if kind == 'FullStatus':
                self.state = info
            elif kind == 'ModeChanged':
                for key in ('mode', 'fan_boost'):
                    if info.get(key) is not None:
                        self.state[key] = info[key]
                if '物理' in info.get('source', ''):
                    self.log('info', '机身按键 · '+info.get('mode_name', '已切换'))
            elif kind == 'FanBoostChanged':
                self.state['fan_boost'] = info['enabled']
            elif kind == 'GpuModeResult':
                self.state.update(info)
            elif kind == 'Error' and info.get('action') == 'Hotkey':
                self.log('error', info.get('message', '热键切换失败'))
            else:
                continue
            self.sync()

    def tick(self):
        if self.socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            self.socket.connectToServer(load_config()['power']['rmechrevo_socket'])
        raw = read_mains_online()
        if self.pending and time.monotonic() - self.pending[2] > 15:
            self.pending = None
            self.log('error', '自动模式回执超时，请核对当前模式')
        if raw is None or raw != self.last_ac:
            prev_ac = self.last_ac
            self.last_ac = raw
            if raw is not None and prev_ac is not None and raw != prev_ac:
                self._sync_peripheral_power(raw)
            return
        if not self.state or self.pending:
            return
        self.ac = raw
        key = 'plugged' if raw else 'unplugged'
        target = self.options[key]
        if self.source != (key, target):
            self.source = (key, target)
            restore = self.temporary and self.options['plugged'] == self.options['unplugged'] == -1
            if restore or (target >= 0 and target != self.state.get('mode')):
                mode = None if restore else target
                rid = str(time.monotonic_ns())
                self.pending = (rid, mode, time.monotonic())
                self.socket.write((json.dumps({'request_id':rid, 'action':'SetAutomaticMode',
                                               'payload':{'mode':mode}})+'\n').encode())
                self.socket.flush()
                return
        want = recommendation(self.state, raw) if self.options['smart'] else None
        if want != self.suggested:
            self.suggested = want
            self.mux_timer.stop()
            self.close_notice()
            self.changed.emit()
            if want:
                label = '独显直连' if want == 'direct' else '混合输出'
                self.log('info', '建议切换至'+label+'，确认后重启生效')
                self.schedule_mux(want, self.MUX_DELAY_MS, retries=2)

    def schedule_mux(self, want, delay_ms, retries=2):
        self.mux_target = want
        self.mux_retries = retries
        self.mux_timer.start(delay_ms)

    def fire_mux(self):
        want = self.mux_target
        if want and want == self.suggested:
            self.notify_mux(want, self.mux_retries)

    def close_notice(self):
        nid = self.notice_id
        self.notice_id = 0
        self.notice_want = None
        if nid and self.bus.isConnected():
            msg = QDBusMessage.createMethodCall(NOTIFY_SVC, NOTIFY_PATH, NOTIFY_SVC, 'CloseNotification')
            msg.setArguments([_dbus_arg(nid, QMetaType.Type.UInt)])
            self.bus.asyncCall(msg)

    @pyqtSlot('uint', str)
    def on_notice_action(self, nid, action):
        if nid != self.notice_id:
            return
        want = self.notice_want
        self.notice_id = 0
        self.notice_want = None
        if want != self.suggested:
            return
        if action == 'open':
            self.show('Gpu')
        elif action == 'later':
            self.schedule_mux(want, 900000, retries=2)

    @pyqtSlot('uint', 'uint')
    def on_notice_closed(self, nid, _reason):
        if nid == self.notice_id:
            self.notice_id = 0
            self.notice_want = None

    def notify_mux(self, want, retries=0):
        label = '独显直连' if want == 'direct' else '混合输出'
        if not self.bus.isConnected():
            if retries > 0 and want == self.suggested:
                self.schedule_mux(want, self.MUX_RETRY_MS, retries=retries - 1)
            return
        msg = QDBusMessage.createMethodCall(NOTIFY_SVC, NOTIFY_PATH, NOTIFY_SVC, 'Notify')
        msg.setArguments([
            'Linux管理',
            _dbus_arg(self.notice_id, QMetaType.Type.UInt),
            'linux-manager',
            '建议切换至' + label,
            '按当前供电和机身模式推荐。保存工作后可在显卡模式页确认，重启后生效。',
            _dbus_arg(['open', '查看切换', 'later', '15 分钟后提醒', 'skip', '本次忽略'], QMetaType.Type.QStringList),
            {'desktop-entry': 'linux-manager'},
            15000,
        ])
        reply = self.bus.call(msg)
        if reply.type() == QDBusMessage.MessageType.ReplyMessage and reply.arguments():
            self.notice_id = int(reply.arguments()[0])
            self.notice_want = want
        elif retries > 0 and want == self.suggested:
            self.schedule_mux(want, self.MUX_RETRY_MS, retries=retries - 1)

    def _refresh_proxy_menu(self):
        try:
            st = proxy_status(include_proxies=False)
        except Exception:
            st = {'running': False, 'mode': '', 'mode_label': '不可用'}
        self._proxy_running = bool(st.get('running'))
        if self._proxy_running:
            self.proxy_menu.setTitle('代理 · ' + st.get('mode_label', '运行中'))
            self.proxy_toggle.setText('停止代理')
        else:
            self.proxy_menu.setTitle('代理 · 已停止')
            self.proxy_toggle.setText('启动代理')
        for code, act in self.proxy_mode_actions.items():
            act.setEnabled(self._proxy_running)
            act.setChecked(self._proxy_running and st.get('mode') == code)

    def _toggle_proxy(self):
        action = 'stop' if self._proxy_running else 'start'
        def worker():
            try:
                proxy_service_action(action)
                self._peripheralEvent.emit('info', '代理已停止' if action == 'stop' else '代理已启动')
            except Exception as exc:
                self._peripheralEvent.emit('error', f'代理操作失败 · {exc}')
        threading.Thread(target=worker, daemon=True).start()

    def _set_proxy_mode(self, mode):
        labels = {'rule': '规则', 'global': '全局', 'direct': '直连'}
        def worker():
            try:
                set_proxy_mode(mode)
                self._peripheralEvent.emit('info', f'代理已切换为{labels.get(mode, mode)}模式')
            except Exception as exc:
                self._peripheralEvent.emit('error', f'代理切模式失败 · {exc}')
        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str, 'QVariantMap', 'QStringList')
    def on_bt_properties_changed(self, interface, changed, _invalidated):
        if interface != 'org.bluez.Device1' or changed.get('Connected') is not True:
            return
        def worker():
            time.sleep(2.0)
            st = earbuds_status()
            if not st.get('spp_ok'):
                return
            bat = st.get('battery') or {}
            anc = st.get('anc') or {}
            body = f"左耳 {bat.get('left', '?')}% · 右耳 {bat.get('right', '?')}% · 充电盒 {bat.get('case', '?')}%"
            if anc.get('mode_label'):
                body += f" · {anc['mode_label']}"
            try:
                self._earbudsNotify.emit(st.get('name', 'HUAWEI FreeBuds 6i'), body)
            except RuntimeError:
                pass
        threading.Thread(target=worker, daemon=True).start()

    @pyqtSlot(str, str)
    def _notify_earbuds(self, title, body):
        if not self.bus.isConnected():
            return
        msg = QDBusMessage.createMethodCall(NOTIFY_SVC, NOTIFY_PATH, NOTIFY_SVC, 'Notify')
        msg.setArguments([
            'Linux管理',
            _dbus_arg(0, QMetaType.Type.UInt),
            'audio-headphones',
            title,
            body,
            _dbus_arg([], QMetaType.Type.QStringList),
            {'desktop-entry': 'linux-manager'},
            6000,
        ])
        self.bus.asyncCall(msg)

    def _sync_peripheral_power(self, ac_online):
        def worker():
            res = apply_power_link(ac_online)
            action = res.get('action')
            if action == 'applied':
                label = '插电' if ac_online else '拔电'
                msg = f"外设联动 · {label}切至 {res['target']}"
                try:
                    self._peripheralEvent.emit('info', msg)
                except RuntimeError:
                    pass
            elif action == 'error':
                try:
                    self._peripheralEvent.emit('error', f"外设联动失败 · {res.get('error', '')}")
                except RuntimeError:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def remind(self, want):
        if want == self.suggested:
            self.notify_mux(want, retries=2)

    def log(self, level, message):
        self.records = [time.strftime('%H:%M:%S')+'  '+message] + self.records[:59]
        self.historyChanged.emit()
        if level == 'error' and not self.bridge.is_foreground:
            self.tray.showMessage('Linux管理', message, QSystemTrayIcon.MessageIcon.Warning)

    @pyqtProperty('QStringList', notify=historyChanged)
    def history(self):
        return self.records

    @pyqtProperty('QVariantMap', notify=changed)
    def settings(self):
        return dict(self.options, startup=startup_state(), suggested=self.suggested or '')

    @pyqtSlot(str, str)
    def configure(self, key, value):
        try:
            if key == 'startup':
                startup(value)
            else:
                if key in ('plugged', 'unplugged') and int(value) in range(-1, 4):
                    choice = int(value)
                elif key == 'smart' and value in ('on', 'off'):
                    choice = value == 'on'
                else:
                    raise ValueError('无效的自动化配置')
                data = dict(self.options, **{key: choice})
                write(config_root()/'resident.json', json.dumps(data))
                self.options = data
                if data['plugged'] == data['unplugged'] == -1:
                    self.source = None
            self.bridge.toastMessage.emit('info', '已保存托盘与自动化设置')
        except (ValueError, OSError) as exc:
            self.bridge.toastMessage.emit('error', str(exc))
        self.changed.emit()

    @pyqtSlot()
    def promptReboot(self):
        if self.state.get('pending_gpu_mode'):
            if not QProcess.startDetached('/usr/bin/qdbus6', ['org.kde.LogoutPrompt', '/LogoutPrompt',
                    'org.kde.LogoutPrompt.promptReboot'])[0]:
                self.log('error', '无法打开重启确认，请通过 KDE 菜单重启')
