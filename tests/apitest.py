# -*- coding: utf-8 -*-
"""HTTP 接口集成测试：起本地服务 → 上传 → 封装 → 解析 → 还原 → 异常路径。"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "CineVault" / "app.py"
FIX = ROOT / "tests" / "fixtures"
OUT = ROOT / "tests" / "out_api"
DATA = ROOT / "tests" / "data_api"  # 独立测试数据目录，通过 CINEVAULT_DATA 指定，不碰 CineVault/data

PASS = 0
FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {extra}")


def req(base, path, body=None, headers=None, raw=False):
    url = base + path
    h = {"X-CineVault": "1"}
    if headers is not None:
        h = headers
    data = None
    if body is not None:
        if raw:
            data = body
            h.setdefault("Content-Type", "application/octet-stream")
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            h["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=h, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            txt = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(txt)
            except Exception:
                return resp.status, txt
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8")
        try:
            return e.code, json.loads(txt)
        except Exception:
            return e.code, txt


def wait_task(base, tid, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st, r = req(base, f"/api/task?id={tid}")
        if not (isinstance(r, dict) and r.get("ok")):
            return r
        t = r["task"]
        if t["status"] != "running":
            return t
        time.sleep(0.10)
    raise TimeoutError("task timeout")


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    shutil.rmtree(DATA, ignore_errors=True)  # 从全新数据目录开始

    env = dict(os.environ, PYTHONIOENCODING="utf-8", CINEVAULT_DATA=str(DATA), CINEVAULT_MENU_KEY=r"Software\CineVaultTest\ApiCtxMenu\CineVaultExtract", CINEVAULT_REG_PREFIX=r"Software\CineVaultTest\OpenWithBase")
    env.pop("CINEVAULT_LAUNCHER", None)
    proc = subprocess.Popen([sys.executable, str(APP), "--no-browser", "--new"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", env=env)
    base = None
    t0 = time.time()
    try:
        while time.time() - t0 < 20:
            line = proc.stdout.readline()
            if not line:
                break
            if "界面地址" in line:
                base = line.strip().split()[-1].rstrip("/")
                break
        if not base:
            print("server did not start"); sys.exit(1)
        print("  base:", base)

        print("1) 基础接口与安全头")
        st, r = req(base, "/api/ping")
        check("ping", st == 200 and r.get("app") == "CineVault" and isinstance(r.get("app_version"), str) and r.get("app_version"), str(r))
        st, html = req(base, "/")
        check("首页静态文件", st == 200 and isinstance(html, str) and "影匣" in html and "app.js" in html)
        st, js = req(base, "/app.js")
        check("app.js 静态文件", st == 200 and isinstance(js, str) and "analyzePath" in js)
        st, r = req(base, "/api/state")
        check("state 返回身份与最近记录，且不泄露种子", r["ok"] and "seed" not in r["identity"] and r["identity"]["fp"] and isinstance(r["recent"], list))
        cm = r.get("context_menu") or {}
        check("state 返回右键提取菜单状态", isinstance(cm, dict) and "enabled" in cm and "supported" in cm and "label" in cm, str(cm))
        if os.name == "nt":
            check("右键菜单初始未开启且支持", cm.get("supported") is True and cm.get("enabled") is False and cm.get("label") == "用影匣提取隐藏文件", str(cm))
            st, r = req(base, "/api/context_menu", {"enabled": "yes"})
            check("context_menu 非布尔参数被拒绝", r.get("ok") is False and r.get("code") == "bad_request", str(r))
            st, r = req(base, "/api/context_menu", {"enabled": True})
            cm2 = r.get("context_menu") or {}
            check("开启右键菜单后写入 HKCU 命令", r.get("ok") and cm2.get("enabled") is True and cm2.get("up_to_date") is True and cm2.get("command", "").endswith('--extract "%1"'), str(r)[:300])
            st, r = req(base, "/api/state")
            check("状态刷新为已开启", (r.get("context_menu") or {}).get("enabled") is True)
            st, r = req(base, "/api/context_menu", {"enabled": False})
            cm3 = r.get("context_menu") or {}
            check("关闭右键菜单后移除注册表项", r.get("ok") and cm3.get("enabled") is False, str(r)[:300])
            try:
                import winreg
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\CineVaultTest\ApiCtxMenu")
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\CineVaultTest")
            except OSError:
                pass
        ow = (req(base, "/api/state")[1].get("open_with") or {})
        check("state 返回 MP4 打开方式状态", isinstance(ow, dict) and "enabled" in ow and "supported" in ow and ow.get("name") == "影匣 CineVault", str(ow))
        if os.name == "nt":
            check("打开方式初始未加入", ow.get("supported") is True and ow.get("enabled") is False, str(ow))
            st, r = req(base, "/api/open_with", {"enabled": 1})
            check("open_with 非布尔参数被拒绝", r.get("ok") is False and r.get("code") == "bad_request", str(r))
            st, r = req(base, "/api/open_with", {"enabled": True})
            ow2 = r.get("open_with") or {}
            check("加入 MP4 打开方式成功",
                  r.get("ok") and ow2.get("enabled") is True and ow2.get("up_to_date") is True and
                  ow2.get("command", "").endswith('--extract "%1"'),
                  str(r)[:300])
            import winreg as _wr
            _pre = r"Software\CineVaultTest\OpenWithBase"
            with _wr.OpenKey(_wr.HKEY_CURRENT_USER, _pre + r"\Software\Classes\CineVault.Film\shell\open\command") as k:
                _c1 = _wr.QueryValueEx(k, "")[0]
            with _wr.OpenKey(_wr.HKEY_CURRENT_USER, _pre + r"\Software\Classes\Applications\cinevault.exe\shell\open\command") as k:
                _c2 = _wr.QueryValueEx(k, "")[0]
            with _wr.OpenKey(_wr.HKEY_CURRENT_USER, _pre + r"\Software\Classes\.mp4\OpenWithProgids") as k:
                _wr.QueryValueEx(k, "CineVault.Film")
            with _wr.OpenKey(_wr.HKEY_CURRENT_USER, _pre + r"\Software\CineVault\Capabilities\FileAssociations") as k:
                _fa = _wr.QueryValueEx(k, ".mp4")[0]
                _fa_dl = _wr.QueryValueEx(k, ".dll")[0]
            with _wr.OpenKey(_wr.HKEY_CURRENT_USER, _pre + r"\Software\RegisteredApplications") as k:
                _ra = _wr.QueryValueEx(k, "CineVault")[0]
            with _wr.OpenKey(_wr.HKEY_CURRENT_USER, _pre + r"\Software\Classes\.dll\OpenWithProgids") as k:
                _wr.QueryValueEx(k, "CineVault.Film")
            with _wr.OpenKey(_wr.HKEY_CURRENT_USER, _pre + r"\Software\Classes\.dll\OpenWithList\cinevault.exe"):
                pass
            check("打开方式注册表项（ProgID / Applications / .mp4+.dll OpenWithProgids / Capabilities）",
                  _c1 == _c2 and _c1.endswith('--extract "%1"') and _fa == "CineVault.Film" and _fa_dl == "CineVault.Film" and _ra.endswith("Capabilities"),
                  f"{_c1} | {_fa} | {_fa_dl} | {_ra}")
            st, r = req(base, "/api/state")
            _ows = r.get("open_with") or {}
            check("打开方式状态刷新为已加入且指向当前程序", _ows.get("enabled") is True and _ows.get("up_to_date") is True, str(_ows))
            st, r = req(base, "/api/open_with", {"enabled": False})
            ow3 = r.get("open_with") or {}
            check("移除打开方式后不再启用", r.get("ok") and ow3.get("enabled") is False, str(r)[:200])

            def _del_tree(path):
                try:
                    with _wr.OpenKey(_wr.HKEY_CURRENT_USER, path, 0, _wr.KEY_ALL_ACCESS) as k:
                        while True:
                            try:
                                sub = _wr.EnumKey(k, 0)
                            except OSError:
                                break
                            _del_tree(path + "\\" + sub)
                    _wr.DeleteKey(_wr.HKEY_CURRENT_USER, path)
                except OSError:
                    pass

            _del_tree(_pre)
        fp1 = req(base, "/api/state")[1]["identity"]["fp"]
        st, r = req(base, "/api/seal", {"shell": ""}, headers={"Content-Type": "application/json"})
        check("缺少本地校验头的 POST 被拒绝 403", st == 403 and r["ok"] is False)
        st, r = req(base, "/api/state", headers={})
        check("GET /api/state 缺校验头被拒绝", st == 403 and r.get("code") == "forbidden", f"{st} {str(r)[:120]}")
        st, r = req(base, "/api/state", headers={"X-CineVault": "1", "Host": "evil.example"})
        check("伪造 Host 被拒绝（防 DNS rebinding）", st == 403 and r.get("code") == "forbidden_host", f"{st} {str(r)[:120]}")
        st, r = req(base, "/api/identity/reveal")
        check("取密钥改 POST 后 GET 不再暴露", st in (403, 404) and r.get("ok") is False and "key" not in (r if isinstance(r, dict) else {}), f"{st} {str(r)[:120]}")
        st, r = req(base, "/api/native_drop")
        check("原生拖入队列初始为空", st == 200 and r.get("ok") is True and r.get("items") == [], str(r)[:120])
        st, r = req(base, "/api/native_drop", headers={})
        check("原生拖入队列需校验头", st == 403 and r.get("ok") is False, f"{st} {str(r)[:120]}")
        # 原生拖入桥（不依赖真实 WebView2 / .NET）：用假宿主对象验证路径提取、入队与出队
        os.environ["CINEVAULT_DATA"] = str(DATA)
        sys.path[:0] = [str(ROOT / "CineVault" / "vendor"), str(ROOT / "CineVault")]
        import app as app_mod

        class _CoreWebView2File:
            def __init__(self, p):
                self.Path = p

        class _Other:
            Path = str(FIX / "cover.mp4")

        class _Args:
            def __init__(self, msg, objs):
                self._msg, self._objs = msg, objs

            def get_WebMessageAsJson(self):
                return self._msg

            def get_AdditionalObjects(self):
                return self._objs

        class _Evt:
            def __init__(self):
                self.handlers = []

            def __iadd__(self, cb):
                self.handlers.append(cb)
                return self

        class _Wv:
            def __init__(self):
                self.WebMessageReceived = _Evt()

        class _Win:
            pass

        fake = _Win()
        fake.native = type("N", (), {})()
        fake.native.webview = _Wv()
        app_mod._install_native_drop_bridge(fake)
        h = fake.native.webview.WebMessageReceived.handlers[0]
        h(None, _Args('"other"', [_CoreWebView2File(str(FIX / "cover.mp4"))]))
        check("非 FilesDropped 消息不入队", app_mod._pop_native_drop() == [])
        h(None, _Args('"FilesDropped"', [_Other(), _CoreWebView2File(str(FIX / "payload" / "剧本.txt")), _CoreWebView2File(str(FIX / "payload" / "相册"))]))
        got = app_mod._pop_native_drop()
        check("原生拖入桥提取真实路径与类型并入队", got == [{"p": str(FIX / "payload" / "剧本.txt"), "d": False}, {"p": str(FIX / "payload" / "相册"), "d": True}], str(got))
        check("出队后队列清空", app_mod._pop_native_drop() == [])
        st, r = req(base, "/api/seal", {"shell": "", "items": [], "output": ""})
        check("空参数封装返回业务错误", r["ok"] is False and "外壳" in r["error"], str(r))
        st, r = req(base, "/api/analyze", {"path": str(FIX / "cover.mp4")})
        check("普通视频解析返回 not_stego", r["ok"] is False and r.get("code") == "not_stego", str(r))
        st, r = req(base, "/api/identity/import", {"key": "SGK1-BAD"})
        check("非法密钥被拒绝且身份未变", r["ok"] is False and req(base, "/api/state")[1]["identity"]["fp"] == fp1)

        print("2) 外壳探测")
        st, r = req(base, "/api/inspect_shell", {"path": str(FIX / "cover.mp4")})
        sug_name = Path(r["shell"]["suggested_output"]).name
        sug_ok = len(sug_name) == 36 and sug_name.endswith(".mp4") and all(ch in "0123456789abcdef" for ch in sug_name[:-4]) and "cover" not in sug_name and "隐写" not in sug_name
        check("inspect_shell 成功且建议输出名为 32 位哈希样式", r["ok"] and r["shell"]["container"] == "MP4" and r["shell"]["has_trailer"] is False and sug_ok, str(r))
        # 默认输出胶片位置：第一个封存条目所在目录（无条目时回退外壳同目录），沿用外壳扩展名
        txt_fix = FIX / "payload" / "剧本.txt"
        folder_fix = FIX / "payload" / "相册"
        st, r = req(base, "/api/suggest_output", {"item": str(txt_fix), "shell": str(FIX / "cover.mp4")})
        o1 = Path(r.get("output") or "")
        check("默认胶片位置=第一个文件所在目录+32位哈希", r["ok"] and o1.parent == txt_fix.parent and len(o1.stem) == 32 and all(c in "0123456789abcdef" for c in o1.stem) and o1.suffix == ".mp4", str(r))
        st, r = req(base, "/api/suggest_output", {"item": str(folder_fix), "shell": str(FIX / "cover.mp4")})
        o2 = Path(r.get("output") or "")
        check("第一个条目是文件夹时放在它所在的目录", r["ok"] and o2.parent == folder_fix.parent and len(o2.stem) == 32 and o2.suffix == ".mp4", str(r))
        st, r = req(base, "/api/suggest_output", {"item": "", "shell": str(FIX / "cover.mp4")})
        o3 = Path(r.get("output") or "")
        check("无条目时回退到外壳视频所在目录", r["ok"] and o3.parent == FIX and len(o3.stem) == 32, str(r))
        st, r = req(base, "/api/suggest_output", {"item": str(txt_fix), "shell": str(FIX / "外壳.mkv")})
        o4 = Path(r.get("output") or "")
        check("输出胶片沿用外壳扩展名", r["ok"] and o4.parent == txt_fix.parent and o4.suffix == ".mkv", str(r))

        st, r = req(base, "/api/suggest_output", {"item": str(txt_fix), "shell": str(FIX / "cover.mp4"), "format": "dl"})
        od = Path(r.get("output") or "")
        check("format=dl 时默认输出为同目录 32 位哈希 + .dll",
              r["ok"] and od.parent == txt_fix.parent and len(od.stem) == 32 and
              all(c in "0123456789abcdef" for c in od.stem) and od.suffix == ".dll", str(r))
        st, r = req(base, "/api/suggest_output", {"item": str(txt_fix), "format": "weird"})
        check("非法输出格式被拒绝", r["ok"] is False and r.get("code") == "bad_format", str(r)[:200])

        print("3) 拖拽上传（文件 + 文件夹）→ finish")
        raw = "拖拽上传的说明文本\n" * 40
        raw_b = raw.encode("utf-8")
        tok = "tokentest0001"
        st, r = req(base, f"/api/upload?token={tok}&kind=folder&name={urllib.parse.quote('拖入的文件夹')}&rel={urllib.parse.quote('说明.txt')}", raw_b, raw=True)
        check("上传文件夹内文件", r.get("ok") and r.get("bytes") == len(raw_b), str(r))
        st, r = req(base, f"/api/upload?token={tok}&kind=folder&name={urllib.parse.quote('拖入的文件夹')}&rel={urllib.parse.quote('子层/深层.bin')}", b"\x00\x01\x02" * 100, raw=True)
        check("上传嵌套文件", r.get("ok"), str(r))
        st, r = req(base, "/api/upload/finish", {"token": tok, "kind": "folder", "name": "拖入的文件夹"})
        check("finish 返回文件夹条目描述", r["ok"] and r["item"]["kind"] == "folder" and r["item"]["count"] == 2 and r["item"]["size"] == len(raw_b) + 300, str(r))
        up_item = r["item"]
        st, r = req(base, "/api/upload?token=evil%2F..%2F..&kind=file&name=x", b"a", raw=True)
        check("非法上传令牌被拒绝", r.get("ok") is False)
        st, r = req(base, f"/api/upload?token={tok}&kind=file&name={urllib.parse.quote('..')}", b"a", raw=True)
        check("上传名消毒（.. 不越界）", r.get("ok") and (DATA / "uploads" / tok / "item").is_file(), str(r))

        print("4) 封装任务")
        items = [str(FIX / "payload" / "剧本.txt"), str(FIX / "payload" / "相册"), up_item["path"]]
        out_video = str(OUT / "接口测试_胶片.mp4")
        st, r = req(base, "/api/seal", {"shell": str(FIX / "cover.mp4"), "items": items, "output": out_video, "compress": False})
        check("seal 返回任务", r["ok"] and r["task"]["kind"] == "seal", str(r))
        t = wait_task(base, r["task"]["id"])
        check("封装任务完成", t["status"] == "done", str(t)[:500])
        res = t["result"]
        check("结果包含 3 张票根", len(res["items"]) == 3 and res["items"][0]["name"] == "剧本.txt")
        check("输出文件存在", Path(out_video).is_file() and Path(out_video).stat().st_size == res["output_size"])
        check("上传的临时文件在封装后被清理", not (DATA / "uploads" / tok).exists())
        check("工作临时目录已清理", not any((DATA / "tmp").iterdir()))
        st, r = req(base, "/api/state")
        check("最近封装已记录", r["recent"] and r["recent"][0]["video_path"] == out_video and "password" not in json.dumps(r["recent"], ensure_ascii=False))
        saved = {x["name"]: x["password"] for x in res["items"]}

        print("5) 解析与还原")
        st, r = req(base, "/api/analyze", {"path": out_video})
        an = r.get("analysis") or {}
        check("解析成功且密钥匹配", r["ok"] and an["key_match"] and len(an["items"]) == 3 and all(x["unlocked"] for x in an["items"]), str(r)[:350])
        check("解析返回每条的独立密码", [x["password"] for x in an["items"]] == [saved["剧本.txt"], saved["相册"], saved["拖入的文件夹"]])
        out_dir = str(OUT / "还原")
        st, r = req(base, "/api/reveal", {"path": out_video, "output_dir": out_dir, "manual": {}})
        check("reveal 返回任务", r["ok"], str(r))
        t = wait_task(base, r["task"]["id"])
        check("还原任务完成且 3/3 成功", t["status"] == "done" and t["result"]["ok_count"] == 3 and t["result"]["fail_count"] == 0, str(t)[:600])
        check("还原文件内容正确", (Path(out_dir) / "剧本.txt").read_text(encoding="utf-8") == (FIX / "payload" / "剧本.txt").read_text(encoding="utf-8"))
        check("还原上传的文件夹内容正确", (Path(out_dir) / "拖入的文件夹" / "说明.txt").read_text(encoding="utf-8") == raw)
        check("嵌套文件还原", (Path(out_dir) / "拖入的文件夹" / "子层" / "深层.bin").read_bytes() == b"\x00\x01\x02" * 100)

        print("5b) 右键「直接提取」命令行（静默还原到胶片所在目录）")
        ctx_dir = OUT / "右键目录"
        ctx_dir.mkdir(parents=True, exist_ok=True)
        ctx_film = ctx_dir / "右键胶片.mp4"
        shutil.copyfile(out_video, ctx_film)
        cli_env = dict(os.environ, PYTHONIOENCODING="utf-8", CINEVAULT_DATA=str(DATA))
        cli_env.pop("CINEVAULT_MENU_KEY", None)
        cli_env.pop("CINEVAULT_LAUNCHER", None)
        cp = subprocess.run([sys.executable, str(APP), "--extract", str(ctx_film)], capture_output=True, text=True, encoding="utf-8", env=cli_env, timeout=120)
        check("--extract 成功退出且不打开界面", cp.returncode == 0, f"rc={cp.returncode} out={cp.stdout[:200]} err={cp.stderr[:200]}")
        check("条目直接还原到 MP4 同目录（无额外子目录）", (ctx_dir / "剧本.txt").is_file() and (ctx_dir / "相册").is_dir() and (ctx_dir / "拖入的文件夹" / "说明.txt").is_file(), str(sorted(p.name for p in ctx_dir.iterdir())))
        check("右键提取内容正确", (ctx_dir / "剧本.txt").read_text(encoding="utf-8") == (FIX / "payload" / "剧本.txt").read_text(encoding="utf-8"))
        check("右键提取不产生子文件夹壳", not any(p.is_dir() and len(p.name) == 16 and all(c in "0123456789abcdef" for c in p.name) for p in ctx_dir.iterdir()))
        cp2 = subprocess.run([sys.executable, str(APP), "--extract", str(ctx_film)], capture_output=True, text=True, encoding="utf-8", env=cli_env, timeout=120)
        check("同一目录再次右键提取自动改名不覆盖", cp2.returncode == 0 and (ctx_dir / "剧本 (1).txt").is_file(), f"rc={cp2.returncode}")
        log_txt = (DATA / "logs" / "extract.log")
        check("右键提取写入日志", log_txt.is_file() and "OK 右键胶片.mp4" in log_txt.read_text(encoding="utf-8"))

        print("5c) 分卷封装 / 跨目录找齐 / 合并还原")
        split_dir = OUT / "分卷"
        split_dir.mkdir(parents=True, exist_ok=True)
        split_base = str(split_dir / "接口分卷.mp4")
        st, r = req(base, "/api/seal", {"shell": str(FIX / "cover.mp4"), "items": [items[0], items[1]], "output": split_base, "compress": False, "split_gb": 0.00045})
        check("分卷 seal 返回任务", r["ok"], str(r)[:200])
        t = wait_task(base, r["task"]["id"])
        res_s = t.get("result") or {}
        check("分卷封装任务完成", t["status"] == "done", str(t)[:300])
        parts_s = res_s.get("parts") or []
        names_s = [Path(x["path"]).name for x in parts_s]
        check("输出为 -01/-02….mp4 且没有原始单文件",
              res_s.get("split") is True and res_s.get("part_count", 0) >= 2 and
              names_s == [f"接口分卷-{i:02d}.mp4" for i in range(1, len(parts_s) + 1)] and not Path(split_base).exists(),
              str(names_s))
        lim = int(0.00045 * 1024 ** 3)
        check("每卷不超过分卷上限", all(x["size"] <= lim for x in parts_s), str([x["size"] for x in parts_s]))
        st, r = req(base, "/api/state")
        check("最近封装记录第一卷路径", (r.get("recent") or [{}])[0].get("video_path") == parts_s[0]["path"], str(r.get("recent", [])[:1])[:200])
        ws = OUT / "分卷root" / "431960"
        wdirs = [ws / n for n in ("9001", "9002", "9003")]
        for d in wdirs:
            d.mkdir(parents=True, exist_ok=True)
        moved_s = []
        for i, p in enumerate(parts_s):
            src = Path(p["path"])
            dst = wdirs[i % 3] / src.name
            src.rename(dst)
            moved_s.append(str(dst))
        mid = moved_s[1]
        st, r = req(base, "/api/analyze", {"path": mid})
        an = r.get("analysis") or {}
        vol = an.get("volume") or {}
        check("analyze 从任一中间卷跨物品目录找齐分卷",
              r["ok"] and vol.get("complete") is True and vol.get("found") == len(parts_s) and vol.get("count") == len(parts_s),
              str(vol)[:260])
        check("analyze 分卷条目名称与独立密码正确",
              [x.get("name") for x in an.get("items", [])] == [x["name"] for x in res_s["items"]] and
              [x.get("password") for x in an.get("items", [])] == [x["password"] for x in res_s["items"]],
              str(an.get("items"))[:240])
        out_s = str(OUT / "还原分卷")
        st, r = req(base, "/api/reveal", {"path": mid, "output_dir": out_s, "manual": {}})
        t = wait_task(base, r["task"]["id"])
        check("reveal 合并分卷还原成功",
              t["status"] == "done" and t["result"]["ok_count"] == 2 and
              (Path(out_s) / "剧本.txt").is_file() and (Path(out_s) / "相册").is_dir(),
              str(t)[:300])
        last = Path(moved_s[-1])
        hide = last.with_name("missing.tmp")
        last.rename(hide)
        st, r = req(base, "/api/analyze", {"path": mid})
        an_m = r.get("analysis") or {}
        check("缺卷时 analyze 返回不完整与缺失文件名",
              (an_m.get("volume") or {}).get("complete") is False and an_m["volume"]["missing"] == [last.name],
              str(an_m.get("volume"))[:240])
        st, r = req(base, "/api/reveal", {"path": mid, "output_dir": str(OUT / "还原分卷缺"), "manual": {}})
        t = wait_task(base, r["task"]["id"])
        check("缺卷时 reveal 报错并提示缺哪卷",
              t["status"] == "error" and t.get("code") == "missing_vol" and last.name in (t.get("error") or ""),
              str(t)[:300])
        hide.rename(last)
        st, r = req(base, "/api/seal", {"shell": str(FIX / "cover.mp4"), "items": [items[0]], "output": str(split_dir / "bad.mp4"), "compress": False, "split_gb": "not-a-number"})
        check("非法 split_gb 被拒绝", r["ok"] is False and r.get("code") == "bad_request", str(r)[:200])
        st, r = req(base, "/api/seal", {"shell": str(FIX / "cover.mp4"), "items": [items[0]], "output": str(split_dir / "tiny.mp4"), "compress": False, "split_gb": 0.0001})
        t = wait_task(base, r["task"]["id"])
        check("分卷上限小于外壳时明确报错", t["status"] == "error" and t.get("code") == "split_impossible", str(t)[:300])

        print("5d) 影匣加密容器 .dll（无外壳 / 分卷 / 跨目录 / 还原）")
        dl_dir = OUT / "容器"
        dl_dir.mkdir(parents=True, exist_ok=True)
        dl_base = str(dl_dir / "接口容器.dll")
        st, r = req(base, "/api/seal", {"format": "dl", "items": [items[0], items[1]], "output": dl_base, "compress": False, "split_gb": 0.0002})
        check("dl seal 无需外壳即可返回任务", r["ok"], str(r)[:200])
        t = wait_task(base, r["task"]["id"])
        res_dl = t.get("result") or {}
        check("dl 封装任务完成", t["status"] == "done", str(t)[:300])
        parts_dl = res_dl.get("parts") or []
        names_dl = [Path(x["path"]).name for x in parts_dl]
        check("dl 超限自动分卷为 -01.dll/-02.dll 且无原始单文件",
              res_dl.get("format") == "dl" and res_dl.get("container") == "dl" and res_dl.get("split") is True and
              res_dl.get("part_count", 0) >= 2 and
              names_dl == [f"接口容器-{i:02d}.dll" for i in range(1, len(parts_dl) + 1)] and not Path(dl_base).exists(),
              str(names_dl))
        dl_lim = int(0.0002 * 1024 ** 3)
        check("dl 每卷不超过分卷上限且带 CINEVDL1 文件头",
              all(x["size"] <= dl_lim for x in parts_dl) and
              all(Path(x["path"]).read_bytes()[:8] == b"CINEVDL1" for x in parts_dl),
              str([x["size"] for x in parts_dl]))
        dl_ws = OUT / "容器root" / "431960"
        dl_dirs = [dl_ws / n for n in ("8001", "8002", "8003")]
        for d in dl_dirs:
            d.mkdir(parents=True, exist_ok=True)
        moved_dl = []
        for i, x in enumerate(parts_dl):
            src = Path(x["path"])
            dst = dl_dirs[i % 3] / src.name
            src.rename(dst)
            moved_dl.append(str(dst))
        drag_dl = moved_dl[-1]
        st, r = req(base, "/api/analyze", {"path": drag_dl})
        an_dl = r.get("analysis") or {}
        check("dl analyze 识别 dl 容器并跨目录找齐分卷",
              r["ok"] and an_dl.get("container") == "dl" and (an_dl.get("volume") or {}).get("complete") is True and
              an_dl["volume"]["found"] == len(parts_dl), str(an_dl)[:300])
        check("dl analyze 条目与密码正确",
              [x.get("name") for x in an_dl.get("items", [])] == [x["name"] for x in res_dl["items"]] and
              [x.get("password") for x in an_dl.get("items", [])] == [x["password"] for x in res_dl["items"]])
        out_dl = str(OUT / "还原容器")
        st, r = req(base, "/api/reveal", {"path": drag_dl, "output_dir": out_dl, "manual": {}})
        t = wait_task(base, r["task"]["id"])
        check("dl reveal 合并分卷还原成功",
              t["status"] == "done" and t["result"]["ok_count"] == 2 and
              (Path(out_dl) / "剧本.txt").is_file() and (Path(out_dl) / "相册").is_dir(), str(t)[:300])
        st, r = req(base, "/api/seal", {"format": "weird", "items": [items[0]], "output": str(dl_dir / "bad.dll")})
        check("非法输出格式 seal 被拒绝", r["ok"] is False and r.get("code") == "bad_format", str(r)[:200])

        print("6) 密钥导入 / 重新生成 / 导出（无对话框环境）")
        orig_key = req(base, "/api/identity/reveal", {})[1]["key"]
        check("reveal 返回 SGK1 密钥", orig_key.startswith("SGK1-"))
        st, r = req(base, "/api/identity/regenerate", {"confirm": False})
        check("未确认不重新生成", r["ok"] is False)
        st, r = req(base, "/api/identity/regenerate", {"confirm": True})
        new_fp = r["identity"]["fp"]
        check("重新生成得到新身份", r["ok"] and new_fp != fp1)
        st, r = req(base, "/api/analyze", {"path": out_video})
        an2 = r["analysis"]
        check("新身份看不到加密清单（不泄露条目数量/大小/时间）", r["ok"] and an2["key_match"] is False and an2["meta_locked"] is True and an2["archive"] is None and an2["created"] is None and an2["payload_size"] is None and an2["items"] == [], str(an2)[:300])
        st, r = req(base, "/api/reveal", {"path": out_video, "output_dir": str(OUT / "还原_无钥"), "manual": {}})
        t = wait_task(base, r["task"]["id"])
        check("无对应签名密钥时 v3 拒绝还原并说明原因", t["status"] == "error" and "签名密钥" in (t.get("error") or ""), str(t)[:400])
        st, r = req(base, "/api/reveal", {"path": out_video, "output_dir": str(OUT / "还原_手动"), "manual": {"01": saved["剧本.txt"].lower(), "02": "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF"}})
        t = wait_task(base, r["task"]["id"])
        check("v3 清单已加密，手动密码也无法绕过", t["status"] == "error" and "签名密钥" in (t.get("error") or "") and not any((OUT / "还原_手动").iterdir()), str(t)[:400])
        st, r = req(base, "/api/identity/import", {"key": orig_key})
        check("导入原密钥恢复身份", r["ok"] and r["identity"]["fp"] == fp1 and r.get("unchanged") is False)
        st, r = req(base, "/api/analyze", {"path": out_video})
        check("恢复身份后重新解锁", r["ok"] and r["analysis"]["key_match"] and r["analysis"]["items"][0]["password"] == saved["剧本.txt"])
        st, r = req(base, "/api/identity/import", {"key": orig_key})
        check("重复导入同一密钥标记 unchanged", r["ok"] and r.get("unchanged") is True)
        try:
            import tkinter  # noqa: F401
            has_tk = True
        except Exception:
            has_tk = False
        if has_tk:
            print("  SKIP  本解释器带 tkinter，/api/identity/export 会弹出系统保存框，自动化跳过")
        else:
            st, r = req(base, "/api/identity/export", {})
            check("无 tkinter 时导出返回 unsupported 而非崩溃", isinstance(r, dict) and r.get("unsupported") is True, str(r)[:200])

        print("7) 错误路径")
        st, r = req(base, "/api/analyze", {"path": str(OUT / "不存在.mp4")})
        check("不存在的视频", r["ok"] is False and r["code"] == "video_missing", str(r))
        st, r = req(base, "/api/reveal", {"path": out_video, "output_dir": ""})
        check("缺少输出目录", r["ok"] is False and r["code"] == "no_dir", str(r))
        st, r = req(base, "/api/open", {"path": str(OUT / "不存在")})
        check("打开不存在路径返回错误", r["ok"] is False)
        st, r = req(base, "/api/task?id=nope")
        check("未知任务", r["ok"] is False and r["code"] == "task_missing")
        st, r = req(base, "/api/dialog", {"kind": "weird"})
        check("未知对话框类型被拒", r["ok"] is False)

        print(f"\n结果：{PASS} 通过，{FAIL} 失败")
        if FAIL:
            sys.exit(1)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    main()
