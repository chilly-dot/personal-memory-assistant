"""Lifecycle safety checks; registry, GUI and user data are isolated."""
import json
import importlib.util
import sys
import ctypes
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from backend import accounts, desktop
from backend.desktop_host import DesktopHost, send_command


class DesktopTests(unittest.TestCase):
    def tearDown(self):
        desktop.exiting = False

    def host(self, allow=True):
        with patch.dict('sys.modules', {'webview': Mock()}):
            host = DesktopHost(12345, Path('unused-test-home'), Mock())
        host.window = Mock()
        host.loaded.set()
        def evaluate(script, callback=None):
            if callback:
                callback(allow)
        host.window.evaluate_js.side_effect = evaluate
        return host

    def test_close_hides_until_explicit_exit(self):
        host = self.host()
        self.assertFalse(host.on_close())
        host.window.hide.assert_called_once()
        host.window.destroy.assert_not_called()
        host.quitting = True
        self.assertTrue(host.on_close())

    def test_activation_reuses_window_and_preserves_maximized_state(self):
        host = self.host()
        window = host.window
        for _ in range(3):
            self.assertTrue(host.activate()['ok'])
        self.assertIs(window, host.window)
        self.assertEqual(window.show.call_count, 3)
        window.restore.assert_not_called()
        host.on_minimized()
        host.activate()
        window.restore.assert_called_once()

    def test_windows_session_end_is_not_blocked_by_close_to_tray(self):
        host = self.host()
        host.tray = Mock()
        ordinary = SimpleNamespace(CloseReason='UserClosing', Cancel=True)
        host.on_native_close(None, ordinary)
        self.assertTrue(ordinary.Cancel)
        self.assertFalse(host.quitting)
        ending = SimpleNamespace(CloseReason='WindowsShutDown', Cancel=True)
        host.on_native_close(None, ending)
        self.assertFalse(ending.Cancel)
        self.assertTrue(host.quitting)
        host.tray.stop.assert_called_once()

    def test_cancel_keeps_app_writable_and_running(self):
        host = self.host(False)
        self.assertFalse(host.prepare_exit()['ok'])
        self.assertFalse(desktop.exiting)
        host.window.destroy.assert_not_called()
        self.assertTrue(host.exit_lock.acquire(False))
        host.exit_lock.release()

    def test_active_work_blocks_exit_including_other_accounts(self):
        host = self.host()
        with accounts.busy('正在生成', 'desktop-test-other-account'):
            result = host.prepare_exit()
        self.assertFalse(result['ok'])
        self.assertIn('正在生成', result['error'])
        self.assertFalse(desktop.exiting)
        host.window.evaluate_js.assert_any_call('window.pmCancelDesktopExit?.()')

    def test_success_reserves_exit_and_rejects_new_work(self):
        host = self.host()
        self.assertTrue(host.prepare_exit()['ok'])
        with self.assertRaisesRegex(Exception, '正在退出'):
            with accounts.busy('too late', 'desktop-test'):
                pass
        self.assertFalse(host.prepare_exit()['ok'])
        host.commit_exit()
        host.window.destroy.assert_called_once()

    def test_control_requires_token_and_rejects_web_origins(self):
        host = self.host()
        record = host.start_control()
        try:
            self.assertTrue(send_command(record, 'activate')['ok'])
            for token, origin in [('invalid', None), (record['token'], 'http://example.com')]:
                request = urllib.request.Request(f"http://127.0.0.1:{record['control_port']}/shutdown", data=b'',
                    headers={'X-PM-Desktop-Token': token, **({'Origin': origin} if origin else {})})
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(request)
                self.assertEqual(error.exception.code, 403)
            host.window.destroy.assert_not_called()
        finally:
            host.close()

    def test_startup_opt_in_quotes_executable_and_can_be_removed(self):
        values = {}
        key = Mock()
        key.__enter__ = Mock(return_value=key)
        key.__exit__ = Mock(return_value=False)
        registry = SimpleNamespace(HKEY_CURRENT_USER=1, REG_SZ=1,
            CreateKey=Mock(return_value=key), OpenKey=Mock(return_value=key))
        def read(_key, name):
            if name not in values:
                raise FileNotFoundError()
            return values[name], 1
        registry.QueryValueEx = read
        registry.SetValueEx = lambda _key, name, _a, _b, command: values.update({name: command})
        registry.DeleteValue = lambda _key, name: values.pop(name)
        with patch.dict('sys.modules', {'winreg': registry}), patch.object(desktop.sys, 'platform', 'win32'), \
             patch.object(desktop.sys, 'frozen', True, create=True), \
             patch.object(desktop.sys, 'executable', r'C:\Program Files\Personal Memory\PersonalMemory.exe'), \
             patch.object(desktop, 'controller', object()):
            self.assertFalse(desktop.startup_settings()['enabled'])
            self.assertTrue(desktop.set_startup(True)['enabled'])
            self.assertEqual(values['PersonalMemory'], '"C:\\Program Files\\Personal Memory\\PersonalMemory.exe" --autostart')
            self.assertFalse(desktop.set_startup(False)['enabled'])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows kernel mutex')
    def test_real_mutex_blocks_second_instance_and_detects_install_gate(self):
        path = Path(__file__).resolve().parents[2] / 'packaging' / 'launcher.py'
        spec = importlib.util.spec_from_file_location('desktop_test_launcher', path)
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
        unique = 'Global\\PersonalMemory-QA-' + uuid4().hex
        with patch.object(launcher, 'MUTEX_NAME', unique):
            first, first_exists = launcher._mutex()
            second = None
            try:
                self.assertFalse(first_exists)
                self.assertTrue(launcher._mutex_present(unique))
                second, second_exists = launcher._mutex()
                self.assertTrue(second_exists)
            finally:
                kernel = ctypes.WinDLL('kernel32', use_last_error=True)
                kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
                kernel.ReleaseMutex.argtypes = (ctypes.c_void_p,)
                if second:
                    kernel.CloseHandle(second)
                kernel.ReleaseMutex(first)
                kernel.CloseHandle(first)
            self.assertFalse(launcher._mutex_present(unique))


if __name__ == '__main__':
    unittest.main()
