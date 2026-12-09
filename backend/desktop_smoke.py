"""Hidden, isolated native-window verification for release builds (no user data)."""
import json
import faulthandler
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .desktop_host import DesktopHost, send_command


def run(home: Path, result_file: Path):
    home.mkdir(parents=True, exist_ok=True)
    trace = (home / 'desktop-smoke-trace.log').open('w', encoding='utf-8')
    faulthandler.dump_traceback_later(55, repeat=True, file=trace)
    root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1])) / 'frontend'
    fixture = b'''<!doctype html><title>Desktop isolated QA</title><form id="qa-form"><input id="qa-value"></form>
<div id="toast-root"></div><script type="module">
import {initDesktop} from '/static/components/desktop.js'; initDesktop(); window.qaReady=true;
</script>'''
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass
        def do_GET(self):
            if self.path == '/':
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(fixture)))
                self.end_headers()
                self.wfile.write(fixture)
            elif self.path.startswith('/static/'):
                self.path = self.path[len('/static'):]
                super().do_GET()
            else:
                self.send_error(404)
    http = ThreadingHTTPServer(('127.0.0.1', 0), partial(Handler, directory=str(root)))
    threading.Thread(target=http.serve_forever, daemon=True).start()
    host = DesktopHost(http.server_port, home, lambda text: None, daily_enabled=False)
    host.create_window(hidden=True)
    # Activation's actual Show is covered by host tests; keep release QA hidden.
    host.activate = lambda: {'ok': True}
    record = host.start_control()
    result = {'ok': False}

    def verify():
        try:
            assert host.loaded.wait(40), 'native page did not load'
            deadline = time.monotonic() + 20
            while not host.window.evaluate_js('window.qaReady === true'):
                if time.monotonic() > deadline:
                    raise RuntimeError('desktop frontend did not initialize')
                time.sleep(.1)
            assert len(host.webview.windows) == 1
            assert not host.window.native.Visible, 'autostart showed a window'
            host.window.destroy()  # Simulate X: handler vetoes destruction.
            assert len(host.webview.windows) == 1, 'X destroyed the main window'
            assert not host.window.native.Visible
            result['hidden_start_and_close_to_tray'] = True
            for _ in range(3):
                assert send_command(record, 'activate')['ok']
            assert len(host.webview.windows) == 1
            result['single_native_window'] = True
            host.set_reminder_pending(True)
            assert not host.window.native.MinimizeBox, 'daily reminder allows minimizing'
            host.window.destroy()
            assert len(host.webview.windows)==1, 'daily reminder can be closed'
            assert not host.prepare_exit()['ok'], 'daily reminder allows tray/installer exit'
            host.set_reminder_pending(False)
            assert host.window.native.MinimizeBox, 'confirm did not restore minimize button'
            result['daily_reminder_native_close_minimize_and_exit_guard'] = True
            host.window.evaluate_js("let f=document.getElementById('qa-value'); f.focus(); f.value='unsaved'; f.dispatchEvent(new Event('input',{bubbles:true}));")

            def answer(choice):
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if host.window.evaluate_js("!!document.getElementById('desktop-exit-dialog')"):
                        host.window.evaluate_js(f"document.querySelector('[data-choice={choice}]').click()")
                        return
                    time.sleep(.05)
                raise RuntimeError('unsaved dialog missing')

            for choice in ('cancel', 'save'):
                threading.Thread(target=answer, args=(choice,), daemon=True).start()
                assert not host.prepare_exit()['ok'], 'cancelled exit was allowed'
                assert host.window.evaluate_js("document.getElementById('qa-value').value") == 'unsaved'
                assert not host.window.evaluate_js('document.documentElement.inert')
            result['cancel_and_return_to_save_keep_edits'] = True
            host.window.evaluate_js("window.pmPendingTasks=()=>['upload'];")
            assert not host.prepare_exit()['ok'], 'active frontend work was interrupted'
            host.window.evaluate_js('window.pmPendingTasks=()=>[];')
            result['active_work_blocks_exit'] = True
            threading.Thread(target=answer, args=('discard',), daemon=True).start()
            assert send_command(record, 'shutdown', timeout=30)['ok']
            result['installer_shutdown_acknowledged'] = True
            result['ok'] = True
        except Exception as exc:
            result['error'] = repr(exc)
            host.quitting = True
            host.window.destroy()
        finally:
            result_file.parent.mkdir(parents=True, exist_ok=True)
            result_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')

    class Tray:
        def run(self):
            threading.Thread(target=verify, daemon=True).start()
        def stop(self):
            pass

    try:
        host.run(Tray())
    finally:
        host.close()
        http.shutdown()
        http.server_close()
        faulthandler.cancel_dump_traceback_later()
        trace.close()
    return 0 if result['ok'] else 1
