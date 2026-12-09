"""One native WebView2 window, tray lifecycle and token protected local IPC."""
from __future__ import annotations

import hmac
import json
import logging
import secrets
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import desktop


def send_command(record: dict, command: str, timeout=10):
    """Activation is independent of the running app's release version."""
    request = urllib.request.Request(
        f"http://127.0.0.1:{int(record['control_port'])}/{command}", data=b'',
        headers={'X-PM-Desktop-Token': record['token']}, method='POST')
    # Never send a local control token through a configured HTTP proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        return json.load(response)


class DesktopHost:
    def __init__(self, port: int, home: Path, notify, daily_enabled=True):
        import webview
        self.webview = webview
        self.home = home
        self.notify = notify
        self.loaded = threading.Event()
        self.exit_lock = threading.Lock()
        self.quitting = False
        self.tray = None
        self.control = None
        self.token = secrets.token_urlsafe(48)
        self.window = None
        self.port = port
        self.minimized = False
        self.native_close_hook = False
        self.reminder_pending = False
        self.alarm_pending = False
        self.alarm_ids = set()
        self.stopped = threading.Event()
        self.daily_enabled = daily_enabled
        self.reminder_lock = threading.RLock()

    def refresh_daily_reminders(self):
        # Serialize read + native state update, including acknowledgement races.
        with self.reminder_lock:
            self.set_reminder_pending(bool(self.reminder_required()))

    def reminder_required(self):
        from .accounts import remembered
        from .runtime_paths import account_scope
        from .daily_reminders import daily_reminders
        record,_ = remembered()
        if not record:return None  # Show the login screen at startup.
        with account_scope(record['id']):
            return daily_reminders.snapshot()['required']

    def set_reminder_pending(self, required):
        changed=self.reminder_pending!=required
        self.reminder_pending=required
        if self.loaded.is_set():
            self.update_minimize_button()
            if changed and required and not self.quitting:
                self.activate()
                self.window.evaluate_js('setTimeout(()=>window.pmCheckDailyReminders?.(),0); true')

    def update_minimize_button(self):
        native=getattr(self.window,'native',None)
        if native is None or not hasattr(native,'MinimizeBox'):return
        try:
            def apply():native.MinimizeBox=not (self.reminder_pending or getattr(self,'alarm_pending',False))
            if native.InvokeRequired:
                from System import Action
                native.Invoke(Action(apply))
            else:apply()
        except Exception:
            logging.exception('设置每日提醒窗口按钮失败')

    def watch_daily_reminders(self):
        while not self.stopped.is_set():
            if not self.quitting and not desktop.exiting:
                if self.daily_enabled:
                    try:self.refresh_daily_reminders()
                    except Exception:
                        # Failure to read an agenda must not count as acknowledgement.
                        logging.exception('每日提醒检查失败');self.set_reminder_pending(True)
                try:self.refresh_alarm_reminders()
                except Exception:
                    # Retain a known critical alarm, but never invent an unread daily agenda.
                    logging.exception('关键时间闹钟检查失败，保留上次状态等待重试')
            self.stopped.wait(10)

    def refresh_alarm_reminders(self):
        from .accounts import remembered
        from .runtime_paths import account_scope
        from .todo_alarms import todo_alarms
        import os
        record,_=remembered()
        with self.reminder_lock:
            if not record:
                self.alarm_pending=False;self.alarm_ids=set();self.update_minimize_button();return
            if getattr(self,'alarm_account','')!=record['id']:
                self.alarm_ids=set();self.alarm_account=record['id']
            with account_scope(record['id']):data=todo_alarms.poll(audible=os.name=='nt')
            self.alarm_pending=data['critical_pending']
            self.update_minimize_button()
            ids={r['id'] for r in data['items']}
            if ids and (ids!=self.alarm_ids or data['should_ring']) and self.loaded.is_set():
                self.activate()
                self.window.evaluate_js('setTimeout(()=>window.pmCheckTodoAlarms?.(),0); true')
            if self.loaded.is_set():self.alarm_ids=ids
            if data['should_ring'] and os.name=='nt':
                try:
                    import winsound
                    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                except Exception:logging.exception('闹钟系统提示音播放失败；窗口提醒保留')

    def create_window(self, hidden=False):
        try:required=self.reminder_required() if self.daily_enabled else False
        except Exception:
            logging.exception('启动每日提醒读取失败')
            required=True
        self.reminder_pending=bool(required)
        self.webview.settings['ALLOW_DOWNLOADS'] = True
        self.webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True
        self.webview.settings['ALLOW_FILE_URLS'] = False
        self.window = self.webview.create_window(
            '个人记忆助手', f'http://127.0.0.1:{self.port}/',
            width=1280, height=860, min_size=(900, 640), hidden=hidden and required is False,
            text_select=True, background_color='#faf8f4')
        self.window.events.loaded += self.loaded.set
        self.window.events.loaded += self.configure_native_close
        self.window.events.loaded += self.update_minimize_button
        self.window.events.closing += self.on_close
        self.window.events.minimized += self.on_minimized
        self.window.events.restored += self.on_restored

    def on_minimized(self):
        self.minimized = True
        if (self.reminder_pending or getattr(self,'alarm_pending',False)) and not self.quitting:
            self.activate()

    def on_restored(self):
        self.minimized = False

    def configure_native_close(self):
        # pywebview's closing callback does not carry CloseReason. Its handler
        # runs first; this final native handler must let Windows end a session.
        if not self.native_close_hook and hasattr(self.window.native, 'FormClosing'):
            self.window.native.FormClosing += self.on_native_close
            self.native_close_hook = True

    def on_native_close(self, _sender, args):
        if str(args.CloseReason) in {'WindowsShutDown', 'TaskManagerClosing'}:
            self.quitting = True
            args.Cancel = False
            if self.tray:
                self.tray.stop()

    def on_close(self):
        if self.quitting:
            return True
        if self.reminder_pending or getattr(self,'alarm_pending',False):
            self.activate()
            return False
        self.window.hide()
        return False

    def activate(self):
        if self.quitting or desktop.exiting:
            return {'ok': False, 'error': '软件正在退出'}
        if not self.loaded.wait(25):
            return {'ok': False, 'error': '界面正在加载，请稍后重试'}
        self.window.show()
        if self.minimized:
            self.window.restore()
        return {'ok': True}

    def prepare_exit(self):
        if self.reminder_pending or getattr(self,'alarm_pending',False):
            self.activate()
            return {'ok':False,'error':'请先查看每日待办提醒，并手动点击“我已查看”后再退出' if self.reminder_pending else '有最高重要级闹钟未确认，请先查看并手动确认已知晓'}
        if not self.exit_lock.acquire(blocking=False):
            return {'ok': False, 'error': '已有退出请求，请在软件窗口中处理'}
        reserved = False
        try:
            if not self.loaded.wait(25):
                return {'ok': False, 'error': '界面尚未就绪，已取消退出'}
            self.activate()
            finished = threading.Event()
            result = []
            def complete(value):
                result.append(value)
                finished.set()
            self.window.evaluate_js(
                'window.pmPrepareDesktopExit ? window.pmPrepareDesktopExit() : Promise.resolve(false)',
                callback=complete)
            if not finished.wait(240) or result != [True]:
                return {'ok': False, 'error': '退出已取消，请保存内容或等待当前任务完成后重试'}
            error = desktop.reserve_exit()
            if error:
                return {'ok': False, 'error': error}
            reserved = True
            return {'ok': True}
        except Exception:
            logging.exception('退出检查失败')
            return {'ok': False, 'error': '无法完成保存检查，已取消退出'}
        finally:
            # On success hold the lock until the process exits. Duplicate quit
            # requests cannot present a second dialog or undo the reservation.
            if not reserved:
                try:
                    self.window.evaluate_js('window.pmCancelDesktopExit?.()')
                except Exception:
                    pass
                self.exit_lock.release()

    def commit_exit(self):
        self.quitting = True
        if self.tray:
            self.tray.stop()
        self.window.destroy()

    def quit_from_tray(self):
        result = self.prepare_exit()
        if result['ok']:
            self.commit_exit()
        else:
            self.notify(result['error'])

    def start_control(self):
        host = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                if (self.headers.get('Origin') is not None or
                    not hmac.compare_digest(self.headers.get('X-PM-Desktop-Token', ''), host.token)):
                    self.send_error(403)
                    return
                if self.path not in {'/activate', '/shutdown'}:
                    self.send_error(404)
                    return
                result = host.activate() if self.path == '/activate' else host.prepare_exit()
                payload = json.dumps(result, ensure_ascii=False).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                    self.wfile.flush()
                finally:
                    # Exit only after acknowledging the installer, even if it
                    # disconnected. Never leave a successfully reserved app stuck.
                    if self.path == '/shutdown' and result['ok']:
                        threading.Thread(target=host.commit_exit, daemon=True).start()
        self.control = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.control.serve_forever, daemon=True,
                         name='personal-memory-control').start()
        return {'control_port': self.control.server_port, 'token': self.token}

    def run(self, tray):
        self.tray = tray
        desktop.controller = self
        if self.daily_enabled:
            try:
                desktop.initialize_daily_startup(self.home)
            except Exception:
                logging.exception('自动启用每日提醒开机运行失败')
                self.notify('开机自动运行未能开启，请在设置中重新开启，以便每天开机提醒。')
        threading.Thread(target=self.watch_daily_reminders,daemon=True,name='personal-memory-reminders').start()
        threading.Thread(target=tray.run, daemon=True, name='personal-memory-tray').start()
        try:
            self.webview.start(gui='edgechromium', private_mode=False,
                               storage_path=str(self.home / 'webview'))
        finally:
            self.stopped.set()
            tray.stop()
            desktop.controller = None

    def close(self):
        self.stopped.set()
        if self.control:
            self.control.shutdown()
            self.control.server_close()
