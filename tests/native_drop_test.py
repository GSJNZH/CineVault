# -*- coding: utf-8 -*-
"""Temporary end-to-end test: native WebView2 file drop with real paths.

Drives the real page inside a real pywebview window:
- uses WebView2's `CallDevToolsProtocolMethodAsync("Input.dispatchDragEvent", ...)`
  to simulate Explorer dropping real files onto the page (CDP `files` list);
- verifies the page receives the REAL paths (not uploaded temp copies), that the
  default seal output folder is the shell video's own folder, and that the default
  extraction folder is the dropped film's own folder.
"""
import os
import sys
import json
import time
import shutil
import threading
import ctypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST = ROOT / "tests" / "native_drop_test"
shutil.rmtree(TEST, ignore_errors=True)
(TEST / "data").mkdir(parents=True)
(TEST / "films").mkdir(parents=True)
os.environ["CINEVAULT_DATA"] = str(TEST / "data")
sys.path[:0] = [str(ROOT / "CineVault" / "vendor"), str(ROOT / "CineVault")]

from http.server import ThreadingHTTPServer  # noqa: E402
import app  # noqa: E402
import core  # noqa: E402
import webview  # noqa: E402

srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
srv.daemon_threads = True
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{port}/"

ident = app.get_identity()
cover = ROOT / "tests" / "fixtures" / "cover.mp4"
film = TEST / "films" / "sealed.mp4"
core.seal(str(cover), [core.describe_item(str(ROOT / "tests" / "fixtures" / "payload" / "剧本.txt"))],
          str(film), False, ident, str(TEST / "work"), lambda *a: None, lambda: False)
print("prepared film:", film, flush=True)

win_holder = {}
report = {"ok": False}

import clr  # noqa: E402
from System import Func, Object  # noqa: E402


def make_cdp(win):
    ctrl = win.native.webview

    def cdp(method, params):
        holder = {}

        def start():
            holder["task"] = ctrl.CoreWebView2.CallDevToolsProtocolMethodAsync(method, json.dumps(params))

        ctrl.Invoke(Func[Object](start))
        for _ in range(200):
            task = holder.get("task")
            if task is not None and task.IsCompleted:
                if task.IsFaulted:
                    raise RuntimeError(f"{method} failed: {task.Exception}")
                return task.Result
            time.sleep(0.03)
        raise TimeoutError(method)

    return cdp


def driver():
    try:
        for _ in range(200):
            if win_holder.get("win") is not None and win_holder["win"].native is not None:
                break
            time.sleep(0.05)
        win = win_holder["win"]

        def js(expr):
            return win.evaluate_js(expr)

        def wait(expr, timeout=20, label=None):
            t0 = time.time()
            last = None
            while time.time() - t0 < timeout:
                try:
                    last = js(expr)
                    if last:
                        return last
                except Exception as e:
                    last = repr(e)
                time.sleep(0.15)
            raise TimeoutError(f"{label or expr} (last={last})")

        wait("document.readyState === 'complete' && typeof STATE !== 'undefined'", label="page ready")
        time.sleep(1.5)
        cdp = make_cdp(win)

        def drag_drop(x, y, files):
            data = {"items": [], "files": [str(p) for p in files], "dragOperationsMask": 1}
            for typ in ("dragEnter", "dragOver", "drop"):
                cdp("Input.dispatchDragEvent", {"type": typ, "x": x, "y": y, "data": data})
                time.sleep(0.08)

        # 1) drop a shell video onto #shellDrop
        js("showView('seal'); window.scrollTo(0,0); true")
        time.sleep(0.4)
        x, y = js("(()=>{const r=document.querySelector('#shellDrop').getBoundingClientRect(); return [Math.round(r.left+r.width/2), Math.round(r.top+r.height/2)];})()")
        drag_drop(x, y, [cover])
        wait(f"!!(STATE.shell && STATE.shell.path === {json.dumps(str(cover))})", label="shell real path")
        shell = js("({name: STATE.shell.name, path: STATE.shell.path, output: STATE.output, auto: STATE.autoOut})")
        report["shell"] = shell
        print("1 shell drop:", shell, flush=True)
        assert shell["path"] == str(cover), shell
        assert os.path.dirname(shell["output"]) == str(cover.parent), shell

        # 2) drop items onto #itemsDrop
        x, y = js("(()=>{const r=document.querySelector('#itemsDrop').getBoundingClientRect(); return [Math.round(r.left+r.width/2), Math.round(r.top+70)];})()")
        files = [ROOT / "tests" / "fixtures" / "payload" / "剧本.txt", ROOT / "tests" / "fixtures" / "payload" / "相册"]
        drag_drop(x, y, files)
        wait("STATE.items.length === 2", label="items added")
        items = js("STATE.items.map(x=>[x.name, x.kind, x.path])")
        report["items"] = items
        print("2 items drop:", items, flush=True)
        assert items[0][2] == str(files[0]) and items[1][2] == str(files[1]), items

        # 3) drop sealed film onto #videoDrop (extract page)
        js("showView('extract'); true")
        time.sleep(0.4)
        js("document.querySelector('#videoDrop').scrollIntoView({block:'center'}); true")
        time.sleep(0.4)
        x, y = js("(()=>{const r=document.querySelector('#videoDrop').getBoundingClientRect(); return [Math.round(r.left+r.width/2), Math.round(r.top+r.height/2)];})()")
        drag_drop(x, y, [film])
        wait("!!(STATE.analysis && STATE.analysis.archive)", label="analysis")
        an = js("({videoPath: STATE.videoPath, outDir: STATE.outDir, match: STATE.analysis.key_match, names: (STATE.analysis.items||[]).map(x=>x.name)})")
        report["extract"] = an
        print("3 extract drop:", an, flush=True)
        assert an["videoPath"] == str(film), an
        assert os.path.dirname(an["outDir"]) == str(film.parent), an

        report["ok"] = True
        print("ALL NATIVE DROP CHECKS PASSED", flush=True)
    except Exception:
        import traceback
        report["error"] = traceback.format_exc()
        print("DRIVER FAILED:\n" + report["error"], flush=True)
    finally:
        try:
            hwnd = win_holder["win"].native.Handle.ToInt64()
            ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)
        except Exception as e:
            print("close failed:", e, flush=True)


threading.Thread(target=driver, daemon=True).start()
win = webview.create_window(
    "影匣 CineVault", url, width=1380, height=900, min_size=(1040, 700),
    background_color="#0a0907", confirm_close=False,
)
win_holder["win"] = win
win.events.shown += lambda: app._install_native_drop_bridge(win)
threading.Timer(90, lambda: os._exit(2)).start()
webview.start(gui="edgechromium")
srv.shutdown()
print("exit:", "OK" if report.get("ok") else "FAIL", flush=True)
sys.exit(0 if report.get("ok") else 1)
