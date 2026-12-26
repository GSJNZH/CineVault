# -*- coding: utf-8 -*-
"""影匣 CineVault · 本地服务入口（标准库 HTTP + 静态前端 + 任务进度）。

启动：  py -3 app.py        （或直接双击 启动.bat）
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

# 源码运行：BASE = 本文件所在目录；PyInstaller 单文件打包后：BASE = 解包出的 _MEIPASS 目录
APP_VERSION = "0.8.0"  # 与 Cargo.toml 保持一致（build.ps1 会校验）；用于判断运行中的旧实例是否同版本

BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.path.insert(0, str(BASE / "vendor"))
sys.path.insert(0, str(BASE))

import core  # noqa: E402
from core import Cancelled, StegoError  # noqa: E402

# 数据目录可用环境变量 CINEVAULT_DATA 覆盖（自动化测试用独立目录，避免碰到真实密钥）
DATA = Path(os.environ.get("CINEVAULT_DATA") or (BASE / "data")).resolve()
WEB = BASE / "web"
ASSETS = BASE / "assets"
DEFAULT_SHELL = ASSETS / "default_shell.mp4"  # 随程序打包的可选默认外壳胶片（仓库不附带视频）
USER_ASSETS = DATA.parent / "assets"  # 用户目录下的可选素材目录（Rust 版：%LOCALAPPDATA%\CineVault\assets）


def default_shell_path():
    """优先用打包内的默认胶片，其次用用户数据目录 assets/default_shell.mp4。"""
    for cand in (DEFAULT_SHELL, USER_ASSETS / "default_shell.mp4"):
        try:
            if cand.is_file():
                return cand
        except OSError:
            pass
    return None
UPLOADS = DATA / "uploads"
TMP = DATA / "tmp"
LOGS = DATA / "logs"
IDENTITY_FILE = DATA / "identity.json"
RECENT_FILE = DATA / "recent.json"
INSTANCE_FILE = DATA / "instance.json"

# ------------------------------------------------------------------ 身份与记录

STATE_LOCK = threading.RLock()
_IDENT = None
_DIALOG_LOCK = threading.Lock()


def log_error(text: str):
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "error.log", "a", encoding="utf-8") as f:
            f.write(f"[{core.now_iso()}] {text}\n")
    except Exception:
        pass


def atomic_write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def get_identity() -> dict:
    global _IDENT
    with STATE_LOCK:
        if _IDENT:
            return _IDENT
        if IDENTITY_FILE.exists():
            try:
                ident = json.loads(IDENTITY_FILE.read_text(encoding="utf-8"))
                if ident.get("v") == 1 and ident.get("seed") and ident.get("fp") and ident.get("ed_pub") and ident.get("x_pub"):
                    _IDENT = ident
                    return _IDENT
            except Exception:
                log_error("identity load failed\n" + traceback.format_exc())
        ident = core.make_identity()
        atomic_write(IDENTITY_FILE, json.dumps(ident, ensure_ascii=False, indent=2))
        _IDENT = ident
        return _IDENT


def set_identity(seed: bytes) -> dict:
    global _IDENT
    with STATE_LOCK:
        ident = core.make_identity(seed)
        atomic_write(IDENTITY_FILE, json.dumps(ident, ensure_ascii=False, indent=2))
        _IDENT = ident
        return ident


def public_identity(ident: dict) -> dict:
    return {"fp": ident["fp"], "created": ident["created"], "ed_pub": ident["ed_pub"], "x_pub": ident["x_pub"]}


def load_recent() -> list:
    try:
        if RECENT_FILE.exists():
            data = json.loads(RECENT_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [x for x in data if isinstance(x, dict)]
    except Exception:
        pass
    return []


def add_recent(entry: dict):
    with STATE_LOCK:
        items = [x for x in load_recent() if x.get("video_path") != entry.get("video_path")]
        items.insert(0, entry)
        atomic_write(RECENT_FILE, json.dumps(items[:8], ensure_ascii=False, indent=2))


# ------------------------------------------------------------------ 路径工具

def is_under(path: str | Path, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def default_user_dir() -> Path:
    for cand in (Path.home() / "Downloads", Path.home() / "Desktop", Path.home()):
        try:
            if cand.is_dir():
                return cand
        except OSError:
            pass
    return BASE


def hash_name(directory: Path, ext: str = "", nbytes: int = 16) -> Path:
    """生成一段哈希样式的随机文件名（默认 32 位十六进制 + 原扩展名），不暴露原文件名或用途。"""
    for _ in range(32):
        cand = directory / (secrets.token_hex(nbytes) + ext)
        if not cand.exists():
            return cand
    return directory / (secrets.token_hex(nbytes) + ext)


def suggest_output(shell_path: str) -> str:
    p = Path(shell_path)
    if is_under(p, UPLOADS) or is_under(p, ASSETS) or is_under(p, USER_ASSETS):
        # 上传的临时外壳、内置/用户素材目录都不把成品写回程序目录
        d = default_user_dir()
    else:
        d = p.parent
    return str(hash_name(d, p.suffix, 16))


def suggest_output_for_item(item_path: str, shell_path: str = "", fmt: str = "mp4") -> str:
    """默认输出位置：优先放在「封存条目第一个条目」所在目录（文件或文件夹所在的上一层）。

    还没有条目时回退到外壳视频同目录；外壳来自上传/内置素材时回退到 下载/桌面。
    fmt="dl" 输出独立的 .dll 加密容器；否则输出 MP4 胶片，文件名沿用 32 位哈希 + 外壳扩展名（默认 .mp4）。
    """
    fmt = str(fmt or "mp4").lower()
    if fmt == "dl":
        ext = ".dll"
    else:
        try:
            ext = Path(shell_path).suffix if shell_path else ""
        except Exception:
            ext = ""
        ext = ext or ".mp4"
    if item_path:
        ip = Path(item_path)
        if not (is_under(ip, UPLOADS) or is_under(ip, ASSETS) or is_under(ip, USER_ASSETS)):
            return str(hash_name(ip.parent, ext, 16))
    if shell_path:
        sp = Path(shell_path)
        if is_under(sp, UPLOADS) or is_under(sp, ASSETS) or is_under(sp, USER_ASSETS):
            d = default_user_dir()
        else:
            d = sp.parent
    else:
        d = default_user_dir()
    return str(hash_name(d, ext, 16))


def suggest_out_dir(video_path: str) -> str:
    p = Path(video_path)
    if is_under(p, UPLOADS) or is_under(p, ASSETS) or is_under(p, USER_ASSETS):
        d = default_user_dir()
    else:
        d = p.parent
    return str(hash_name(d, "", 8))


# ------------------------------------------------------------------ 资源管理器右键「用影匣提取」

# 挂在 .mp4 与 .dll 上（HKCU，无需管理员权限）。Windows 11 会把它收进「显示更多选项」。
MENU_EXTS = (".mp4", ".dll")
LEGACY_MENU_EXTS = (".dl",)  # v0.7.0 旧测试后缀，清理注册表残留（不做旧文件兼容）
_MENU_ENV_OVERRIDE = os.environ.get("CINEVAULT_MENU_KEY", "").strip()
MENU_KEY = _MENU_ENV_OVERRIDE or r"Software\Classes\SystemFileAssociations\.mp4\shell\CineVaultExtract"
MENU_LABEL = "用影匣提取隐藏文件"
SETTINGS_FILE = DATA / "settings.json"
# 打开方式（Open with）注册：CineVault.Film ProgID + Applications + .mp4/.dll 的 OpenWithProgids/OpenWithList
OPENWITH_EXTS = (".mp4", ".dll")
LEGACY_OPENWITH_EXTS = (".dl",)  # 清理 v0.7.0 时期误登记到 .dl 的打开方式项
PROGID = "CineVault.Film"
OPENWITH_APP = "cinevault.exe"
OPENWITH_NAME = "影匣 CineVault"
OPENWITH_TYPE = "影匣 CineVault"
CAPS_KEY = r"Software\CineVault\Capabilities"
# 自动化测试可用 CINEVAULT_REG_PREFIX 把所有打开方式注册表路径隔离到测试前缀下（真实运行留空）
REG_PREFIX = os.environ.get("CINEVAULT_REG_PREFIX", "").strip("\\")


def _reg_path(path: str) -> str:
    return f"{REG_PREFIX}\\{path}" if REG_PREFIX else path


def load_settings() -> dict:
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(data: dict):
    try:
        atomic_write(SETTINGS_FILE, json.dumps(data, ensure_ascii=False, indent=2))
    except Exception:
        log_error("save settings failed\n" + traceback.format_exc())


def _winreg_mod():
    if os.name != "nt":
        return None
    try:
        import winreg  # type: ignore
        return winreg
    except Exception:
        return None


def _clean_exe_path(p: str) -> str:
    p = str(p or "").strip().strip('"')
    if p.startswith("\\\\?\\"):
        p = p[4:]
    return p


def menu_launcher() -> str:
    """右键菜单调用的启动器：Rust 启动器（CINEVAULT_LAUNCHER），否则冻结后的后端 exe。"""
    p = _clean_exe_path(os.environ.get("CINEVAULT_LAUNCHER", ""))
    if p:
        return p
    if getattr(sys, "frozen", False):
        return _clean_exe_path(sys.executable)
    return ""


def _menu_target() -> tuple[str, str]:
    """返回 (右键命令模板, 命令里用于图标的 exe 路径)。"""
    launcher = menu_launcher()
    if launcher:
        return f'"{launcher}" --extract "%1"', launcher
    # 源码运行（开发/测试）：用 pythonw 调 app.py，避免弹控制台
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    exe = str(pyw if pyw.is_file() else py)
    return f'"{exe}" "{Path(__file__).resolve()}" --extract "%1"', exe


def _menu_keys() -> list[str]:
    if _MENU_ENV_OVERRIDE:
        return [_MENU_ENV_OVERRIDE]
    return [rf"Software\Classes\SystemFileAssociations\{ext}\shell\CineVaultExtract" for ext in MENU_EXTS]


def _legacy_menu_keys() -> list[str]:
    if _MENU_ENV_OVERRIDE:
        return []
    return [rf"Software\Classes\SystemFileAssociations\{ext}\shell\CineVaultExtract" for ext in LEGACY_MENU_EXTS]


def _menu_command_for(key: str) -> str:
    winreg = _winreg_mod()
    if not winreg:
        return ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key + r"\command") as k:
            v, _ = winreg.QueryValueEx(k, "")
            return str(v)
    except OSError:
        return ""


def _notify_shell_assoc_changed():
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED
    except Exception:
        pass


def context_menu_status() -> dict:
    supported = bool(_winreg_mod())
    command, exe = _menu_target() if supported else ("", "")
    commands = [_menu_command_for(k) for k in _menu_keys()] if supported else []
    cur = commands[0] if commands else ""
    enabled = bool(commands) and all(bool(c) for c in commands)
    return {
        "supported": supported,
        "enabled": enabled,
        "label": MENU_LABEL,
        "current_command": cur,
        "command": command,
        "launcher": exe,
        "up_to_date": enabled and all(c == command for c in commands),
    }


def register_context_menu() -> dict:
    winreg = _winreg_mod()
    if not winreg:
        raise StegoError("unsupported", "右键菜单目前只支持 Windows 资源管理器")
    command, exe = _menu_target()
    try:
        for key in _menu_keys():
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_WRITE) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, MENU_LABEL)
                winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, f'"{exe}",0')
                winreg.SetValueEx(k, "MultiSelectModel", 0, winreg.REG_SZ, "Single")
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key + r"\command", 0, winreg.KEY_WRITE) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, command)
        for key in _legacy_menu_keys():
            for sub in (key + r"\command", key):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
                except OSError:
                    pass
    except OSError as e:
        raise StegoError("menu_failed", f"写入右键菜单失败：{e}")
    st = load_settings()
    st["context_menu"] = True
    save_settings(st)
    _notify_shell_assoc_changed()
    return context_menu_status()


def unregister_context_menu() -> dict:
    winreg = _winreg_mod()
    if not winreg:
        raise StegoError("unsupported", "右键菜单目前只支持 Windows 资源管理器")
    for key in _menu_keys() + _legacy_menu_keys():
        for sub in (key + r"\command", key):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except FileNotFoundError:
                pass
            except OSError as e:
                raise StegoError("menu_failed", f"移除右键菜单失败：{e}")
    st = load_settings()
    st["context_menu"] = False
    save_settings(st)
    _notify_shell_assoc_changed()
    return context_menu_status()


# ------------------------------------------------------------------ MP4「打开方式」注册


def _reg_has_value(path: str, name: str = "") -> bool:
    winreg = _winreg_mod()
    if not winreg:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _reg_path(path)) as k:
            winreg.QueryValueEx(k, name)
            return True
    except OSError:
        return False


def _reg_get_value(path: str, name: str = "") -> str:
    winreg = _winreg_mod()
    if not winreg:
        return ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _reg_path(path)) as k:
            v, _ = winreg.QueryValueEx(k, name)
            return str(v)
    except OSError:
        return ""


def _reg_key_exists(path: str) -> bool:
    winreg = _winreg_mod()
    if not winreg:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _reg_path(path)):
            return True
    except OSError:
        return False


def _reg_set_value(path: str, name: str, value, typ=None):
    winreg = _winreg_mod()
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _reg_path(path), 0, winreg.KEY_WRITE) as k:
        winreg.SetValueEx(k, name, 0, typ if typ is not None else winreg.REG_SZ, value)


def _reg_delete_tree(path: str):
    winreg = _winreg_mod()
    if not winreg:
        return
    full = _reg_path(path)

    def rec(p: str):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, p, 0, winreg.KEY_ALL_ACCESS) as k:
                while True:
                    try:
                        sub = winreg.EnumKey(k, 0)
                    except OSError:
                        break
                    rec(p + "\\" + sub)
        except FileNotFoundError:
            return
        except OSError:
            return
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, p)
        except OSError:
            pass

    rec(full)


def _reg_delete_value(path: str, name: str):
    winreg = _winreg_mod()
    if not winreg:
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _reg_path(path), 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except FileNotFoundError:
        pass


def open_with_status() -> dict:
    supported = bool(_winreg_mod())
    command, exe = _menu_target() if supported else ("", "")
    if not supported:
        return {"supported": False, "enabled": False, "up_to_date": False, "command": "", "launcher": "", "name": OPENWITH_NAME}
    prog_cmd = _reg_get_value(rf"Software\Classes\{PROGID}\shell\open\command")
    app_cmd = _reg_get_value(rf"Software\Classes\Applications\{OPENWITH_APP}\shell\open\command")
    links = [
        _reg_has_value(rf"Software\Classes\{ext}\OpenWithProgids", PROGID)
        and _reg_has_value(rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{ext}\OpenWithProgids", PROGID)
        and _reg_key_exists(rf"Software\Classes\{ext}\OpenWithList\{OPENWITH_APP}")
        for ext in OPENWITH_EXTS
    ]
    enabled = bool(prog_cmd or app_cmd) and bool(links[0])
    caps_ok = all(_reg_get_value(rf"{CAPS_KEY}\FileAssociations", ext) == PROGID for ext in OPENWITH_EXTS)
    up_to_date = (
        prog_cmd == command and app_cmd == command and all(links) and caps_ok
        and _reg_get_value(r"Software\RegisteredApplications", "CineVault") == CAPS_KEY
    )
    return {
        "supported": True,
        "enabled": enabled,
        "up_to_date": up_to_date,
        "command": command,
        "launcher": exe,
        "name": OPENWITH_NAME,
    }


def register_open_with() -> dict:
    winreg = _winreg_mod()
    if not winreg:
        raise StegoError("unsupported", "「打开方式」注册目前只支持 Windows")
    command, exe = _menu_target()
    icon = f'"{exe}",0'
    prog = rf"Software\Classes\{PROGID}"
    app = rf"Software\Classes\Applications\{OPENWITH_APP}"
    try:
        _reg_set_value(prog, "", OPENWITH_TYPE)
        _reg_set_value(prog, "FriendlyTypeName", OPENWITH_TYPE)
        _reg_set_value(prog + r"\DefaultIcon", "", icon)
        _reg_set_value(prog + r"\shell\open", "", "提取并还原")
        _reg_set_value(prog + r"\shell\open\command", "", command)

        _reg_set_value(app, "FriendlyAppName", OPENWITH_NAME)
        _reg_set_value(app, "DefaultIcon", icon)
        _reg_set_value(app + r"\shell\open", "", "提取并还原")
        _reg_set_value(app + r"\shell\open\command", "", command)

        _reg_set_value(CAPS_KEY, "ApplicationName", OPENWITH_NAME)
        _reg_set_value(CAPS_KEY, "ApplicationDescription", "把文件加密藏进 MP4 胶片或 .dll 加密容器；在「打开方式」里选中时直接提取还原到文件所在文件夹")
        _reg_set_value(CAPS_KEY, "ApplicationIcon", icon)
        _reg_set_value(r"Software\RegisteredApplications", "CineVault", CAPS_KEY)
        for ext in OPENWITH_EXTS:
            _reg_set_value(app + r"\SupportedTypes", ext, "")
            # 仅追加到该扩展名的“打开方式”候选，不修改默认打开程序
            _reg_set_value(rf"Software\Classes\{ext}\OpenWithProgids", PROGID, b"", winreg.REG_NONE)
            _reg_set_value(rf"Software\Classes\{ext}\OpenWithList\{OPENWITH_APP}", "", "")
            _reg_set_value(rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{ext}\OpenWithProgids", PROGID, b"", winreg.REG_NONE)
            _reg_set_value(CAPS_KEY + r"\FileAssociations", ext, PROGID)
        if not REG_PREFIX:
            for ext in LEGACY_OPENWITH_EXTS:
                _reg_delete_value(rf"Software\Classes\{ext}\OpenWithProgids", PROGID)
                _reg_delete_value(rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{ext}\OpenWithProgids", PROGID)
                _reg_delete_tree(rf"Software\Classes\{ext}\OpenWithList\{OPENWITH_APP}")
                _reg_delete_value(CAPS_KEY + r"\FileAssociations", ext)
    except OSError as e:
        raise StegoError("openwith_failed", f"注册「打开方式」失败：{e}")
    st = load_settings()
    st["open_with"] = True
    save_settings(st)
    _notify_shell_assoc_changed()
    return open_with_status()


def unregister_open_with() -> dict:
    winreg = _winreg_mod()
    if not winreg:
        raise StegoError("unsupported", "「打开方式」注册目前只支持 Windows")
    try:
        for ext in OPENWITH_EXTS + LEGACY_OPENWITH_EXTS:
            _reg_delete_value(rf"Software\Classes\{ext}\OpenWithProgids", PROGID)
            _reg_delete_value(rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{ext}\OpenWithProgids", PROGID)
            _reg_delete_tree(rf"Software\Classes\{ext}\OpenWithList\{OPENWITH_APP}")
            if ext in LEGACY_OPENWITH_EXTS:
                _reg_delete_value(rf"{CAPS_KEY}\FileAssociations", ext)
        _reg_delete_value(r"Software\RegisteredApplications", "CineVault")
        _reg_delete_tree(rf"Software\Classes\{PROGID}")
        _reg_delete_tree(rf"Software\Classes\Applications\{OPENWITH_APP}")
        _reg_delete_tree(CAPS_KEY)
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _reg_path(r"Software\CineVault"))
        except OSError:
            pass
    except OSError as e:
        raise StegoError("openwith_failed", f"移除「打开方式」失败：{e}")
    st = load_settings()
    st["open_with"] = False
    save_settings(st)
    _notify_shell_assoc_changed()
    return open_with_status()


def auto_sync_context_menu():
    """启动时自动登记右键菜单与 MP4「打开方式」（指向当前启动器）；用户手动关闭过则不再自动开启。"""
    try:
        if not _winreg_mod() or not menu_launcher():
            return  # 非 Windows 或源码运行：不自动改注册表
        st = load_settings()
        if st.get("context_menu") is not False:
            if not context_menu_status().get("up_to_date"):
                register_context_menu()
        if st.get("open_with") is not False:
            if not open_with_status().get("up_to_date"):
                register_open_with()
    except Exception:
        log_error("explorer integration auto-sync failed\n" + traceback.format_exc())


def _show_message(text: str, error: bool = True):
    if os.name == "nt":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
            user32.MessageBoxW.restype = ctypes.c_int
            flags = (0x10 if error else 0x40) | 0x40000 | 0x10000  # ICON | TOPMOST | SETFOREGROUND
            user32.MessageBoxW(None, text, "影匣 CineVault", flags)
            return
        except Exception:
            pass
    try:
        sys.stderr.write(text + "\n")
        sys.stderr.flush()
    except Exception:
        pass


def _log_cli_extract(line: str):
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "extract.log", "a", encoding="utf-8") as f:
            f.write(f"[{core.now_iso()}] {line}\n")
    except Exception:
        pass


def cli_extract(video_path: str) -> int:
    """右键「用影匣提取隐藏文件」：静默还原到视频所在文件夹，只有失败/部分失败才弹窗。"""
    raw = _clean_exe_path(video_path)
    _log_cli_extract(f"START {raw}")
    if not raw:
        _show_message("影匣 · 右键提取\n\n没有收到要提取的视频路径。")
        return 2
    p = Path(raw)
    if not p.is_file():
        _show_message(f"影匣 · 右键提取\n\n找不到文件：\n{p}")
        _log_cli_extract(f"FAIL missing {p}")
        return 2
    for d in (DATA, LOGS, TMP):
        d.mkdir(parents=True, exist_ok=True)
    out_dir = p.parent
    work = TMP / ("ctx_" + uuid.uuid4().hex[:10])
    try:
        ident = get_identity()
        res = core.reveal(str(p), str(out_dir), {}, ident, str(work), lambda *a: None, lambda: False)
    except StegoError as e:
        _log_cli_extract(f"FAIL {p.name} {e.code}: {e.message}")
        extra = ""
        if e.code == "need_key":
            extra = "\n\n请先打开影匣，在「密钥」页导入封装这张胶片时使用的签名密钥。"
        _show_message(f"影匣 · 提取失败\n\n{e.message}{extra}")
        return 1
    except Exception as e:
        log_error("cli extract failed\n" + traceback.format_exc())
        _log_cli_extract(f"FAIL {p.name} {type(e).__name__}: {e}")
        _show_message(f"影匣 · 提取失败\n\n{type(e).__name__}: {e}")
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)

    items = res.get("items") or []
    ok = [r for r in items if r.get("ok")]
    bad = [r for r in items if not r.get("ok")]
    if ok and not bad:
        names = "、".join(r.get("name") or "条目" for r in ok)
        _log_cli_extract(f"OK {p.name} -> {out_dir} ({len(ok)}): {names}")
        return 0
    if ok and bad:
        detail = "\n".join(f"· {r.get('name') or '条目'}：{r.get('error') or '还原失败'}" for r in bad)
        _log_cli_extract(f"PARTIAL {p.name} ok={len(ok)} bad={len(bad)}")
        _show_message(f"影匣 · 部分条目未能还原\n\n已还原到：{out_dir}\n成功 {len(ok)} 项，失败 {len(bad)} 项：\n{detail}")
        return 3
    detail = "\n".join(f"· {r.get('name') or '条目'}：{r.get('error') or '还原失败'}" for r in bad) or "没有可还原的条目"
    _log_cli_extract(f"FAIL {p.name} none ok")
    _show_message(f"影匣 · 提取失败\n\n{detail}")
    return 1


def cleanup_uploaded(paths):
    tokens = set()
    for p in paths or []:
        try:
            rel = Path(p).resolve().relative_to(UPLOADS.resolve())
            tokens.add(rel.parts[0])
        except Exception:
            continue
    for t in tokens:
        if re.fullmatch(r"[A-Za-z0-9_-]{6,40}", t):
            shutil.rmtree(UPLOADS / t, ignore_errors=True)


def _safe_upload_name(name: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or "")).strip().strip(".")
    if not s:
        s = "item"
    if s.upper() in ("CON", "PRN", "AUX", "NUL") or re.fullmatch(r"(?i)(COM|LPT)\d", s):
        s = "_" + s
    return s


# ------------------------------------------------------------------ 系统对话框（tkinter，可用时）

def run_dialog(kind: str, opts: dict) -> dict:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception:
        return {"ok": True, "paths": [], "unsupported": True, "error": "当前 Python 环境没有 tkinter，无法打开系统对话框"}

    def _initdir():
        d = opts.get("initialdir")
        try:
            if d and Path(d).is_dir():
                return str(d)
        except Exception:
            pass
        return None

    def _types():
        ft = opts.get("filetypes")
        out = []
        if isinstance(ft, list):
            for pair in ft:
                try:
                    out.append((str(pair[0]), str(pair[1])))
                except Exception:
                    continue
        return out or [("所有文件", "*.*")]

    with _DIALOG_LOCK:
        root = None
        try:
            root = tk.Tk()
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            root.update()
            title = str(opts.get("title") or "影匣")
            if kind == "file":
                res = filedialog.askopenfilenames(parent=root, title=title, initialdir=_initdir(), filetypes=_types())
                paths = [str(Path(p)) for p in (res or [])]
            elif kind == "folder":
                res = filedialog.askdirectory(parent=root, title=title, initialdir=_initdir(), mustexist=True)
                paths = [str(Path(res))] if res else []
            elif kind == "save":
                res = filedialog.asksaveasfilename(
                    parent=root, title=title, initialdir=_initdir(),
                    initialfile=str(opts.get("initialfile") or ""),
                    defaultextension=str(opts.get("defaultextension") or ""),
                    filetypes=_types(), confirmoverwrite=False,
                )
                paths = [str(Path(res))] if res else []
            else:
                return {"ok": True, "paths": [], "unsupported": True, "error": "未知对话框类型"}
            return {"ok": True, "paths": paths}
        except Exception as e:
            log_error("dialog failed\n" + traceback.format_exc())
            return {"ok": True, "paths": [], "unsupported": True, "error": f"系统对话框不可用：{type(e).__name__}"}
        finally:
            try:
                if root is not None:
                    root.destroy()
            except Exception:
                pass


# ------------------------------------------------------------------ 任务队列（串行执行，前端轮询）

TASKS: dict = {}
TASK_ORDER: list = []
TASK_LOCK = threading.Lock()
WORK_LOCK = threading.Lock()


def new_task(kind: str, steps: int, runner, on_success=None) -> dict:
    tid = uuid.uuid4().hex[:12]
    task = {
        "id": tid, "kind": kind, "status": "running", "n": steps,
        "step": 0, "frac": 0.0, "overall": 0.0, "text": "准备中…",
        "result": None, "error": None, "code": None, "cancel": False,
        "started": time.time(),
    }
    with TASK_LOCK:
        TASKS[tid] = task
        TASK_ORDER.append(tid)
        while len(TASK_ORDER) > 24:
            old = TASK_ORDER.pop(0)
            TASKS.pop(old, None)

    def progress(step, frac, text):
        f = max(0.0, min(1.0, float(frac)))
        task["step"] = int(step)
        task["frac"] = f
        task["overall"] = max(0.0, min(1.0, (int(step) + f) / max(1, steps)))
        task["text"] = str(text)

    def run():
        with WORK_LOCK:
            if task["cancel"]:
                task["status"] = "canceled"
                task["error"] = "已取消"
                return
            try:
                res = runner(progress, lambda: bool(task["cancel"]))
                if on_success:
                    try:
                        on_success(res)
                    except Exception:
                        log_error("on_success failed\n" + traceback.format_exc())
                task["result"] = res
                task["step"] = steps
                task["frac"] = 1.0
                task["overall"] = 1.0
                task["status"] = "done"
                task["text"] = "完成"
            except Cancelled:
                task["status"] = "canceled"
                task["error"] = "已取消"
            except StegoError as e:
                task["status"] = "error"
                task["error"] = e.message
                task["code"] = e.code
            except Exception as e:
                log_error("task crashed\n" + traceback.format_exc())
                task["status"] = "error"
                task["error"] = f"内部错误：{type(e).__name__}: {e}"

    threading.Thread(target=run, daemon=True, name=f"cv-task-{tid}").start()
    return task


# ------------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "CineVault/1.0"

    def log_message(self, fmt, *args):
        pass

    # ---- 基础输出
    def _send(self, status: int, body: bytes = b"", ctype: str = "application/json; charset=utf-8"):
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if body and self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj, status: int = 200):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _err(self, message: str, code: str = "error", status: int = 200):
        self._json({"ok": False, "error": message, "code": code}, status)

    def _local_request_ok(self) -> bool:
        """防 DNS rebinding / 跨站读取：Host 必须是本机，带 Origin 时也必须是本机页面。"""
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):
            hostname = host.split("]", 1)[0] + "]"
        else:
            hostname = host.split(":", 1)[0]
        if hostname not in ("127.0.0.1", "localhost", "[::1]"):
            return False
        origin = self.headers.get("Origin")
        if origin:
            try:
                if urlparse(origin).hostname not in ("127.0.0.1", "localhost", "::1"):
                    return False
            except Exception:
                return False
        return True

    # ---- GET
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self._local_request_ok():
                return self._err("仅允许从本机访问", "forbidden_host", 403)
            u = urlparse(self.path)
            path, q = u.path, parse_qs(u.query)
            if path == "/api/ping":
                return self._json({"ok": True, "app": "CineVault", "version": 1, "app_version": APP_VERSION})
            if path.startswith("/api/") and self.headers.get("X-CineVault") != "1":
                return self._err("缺少本地请求校验头", "forbidden", 403)
            if path == "/api/state":
                ident = get_identity()
                ds = default_shell_path()
                return self._json({"ok": True, "identity": public_identity(ident), "recent": load_recent(), "data_dir": str(DATA), "default_shell": str(ds) if ds else "", "context_menu": context_menu_status(), "open_with": open_with_status()})
            if path == "/api/native_drop":
                return self._json({"ok": True, "items": _pop_native_drop()})
            if path == "/api/task":
                tid = (q.get("id") or [""])[0]
                t = TASKS.get(tid)
                if not t:
                    return self._err("任务不存在或已过期", "task_missing")
                return self._json({"ok": True, "task": t})
            if path.startswith("/api/"):
                return self._err("未知接口", "not_found", 404)
            return self._static(path)
        except StegoError as e:
            return self._err(e.message, e.code)
        except Exception as e:
            log_error("GET " + self.path + "\n" + traceback.format_exc())
            return self._err(f"服务异常：{e}", "server_error", 500)

    def _static(self, path: str):
        rel = unquote(path).lstrip("/") or "index.html"
        target = (WEB / rel).resolve()
        try:
            target.relative_to(WEB.resolve())
        except ValueError:
            return self._send(404, b"not found", "text/plain; charset=utf-8")
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            return self._send(404, b"not found", "text/plain; charset=utf-8")
        ctype = {
            ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
            ".png": "image/png", ".jpg": "image/jpeg", ".ico": "image/x-icon",
            ".woff2": "font/woff2", ".json": "application/json; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
        }.get(target.suffix.lower(), "application/octet-stream")
        self._send(200, target.read_bytes(), ctype)

    # ---- POST
    def do_POST(self):
        try:
            if not self._local_request_ok():
                return self._err("仅允许从本机访问", "forbidden_host", 403)
            u = urlparse(self.path)
            path, q = u.path, parse_qs(u.query)
            if self.headers.get("X-CineVault") != "1":
                return self._err("缺少本地请求校验头", "forbidden", 403)
            if path == "/api/upload":
                return self._upload(q)
            body = self._read_json()
            if body is None:
                return
            fn = {
                "/api/dialog": self._api_dialog,
                "/api/inspect_shell": self._api_inspect_shell,
                "/api/inspect_items": self._api_inspect_items,
                "/api/suggest_output": self._api_suggest_output,
                "/api/analyze": self._api_analyze,
                "/api/seal": self._api_seal,
                "/api/reveal": self._api_reveal,
                "/api/task/cancel": self._api_task_cancel,
                "/api/open": self._api_open,
                "/api/identity/reveal": self._api_identity_reveal,
                "/api/identity/import": self._api_identity_import,
                "/api/identity/regenerate": self._api_identity_regenerate,
                "/api/identity/export": self._api_identity_export,
                "/api/context_menu": self._api_context_menu,
                "/api/open_with": self._api_open_with,
                "/api/upload/finish": self._api_upload_finish,
            }.get(path)
            if not fn:
                return self._err("未知接口", "not_found", 404)
            return fn(body)
        except StegoError as e:
            return self._err(e.message, e.code)
        except Exception as e:
            log_error("POST " + self.path + "\n" + traceback.format_exc())
            return self._err(f"服务异常：{type(e).__name__}: {e}", "server_error", 500)

    def _read_json(self):
        try:
            ln = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            ln = 0
        if ln <= 0 or ln > 8 * 1024 * 1024:
            self._err("请求体为空或过大", "bad_request", 400)
            return None
        raw = self.rfile.read(ln)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self._err("请求格式不是有效的 JSON", "bad_request", 400)
            return None
        if not isinstance(data, dict):
            self._err("请求格式不正确", "bad_request", 400)
            return None
        return data

    # ---- 接口实现
    def _api_dialog(self, body):
        kind = body.get("kind")
        if kind not in ("file", "folder", "save"):
            return self._err("对话框类型无效", "bad_request", 400)
        return self._json(run_dialog(kind, body))

    def _api_inspect_shell(self, body):
        path = str(body.get("path") or "").strip().strip('"')
        if not path:
            raise StegoError("no_shell", "没有提供外壳视频路径")
        info = core.inspect_shell(path)
        info["suggested_output"] = suggest_output(path)
        return self._json({"ok": True, "shell": info})

    def _api_inspect_items(self, body):
        paths = body.get("paths") or []
        if not isinstance(paths, list):
            raise StegoError("bad_request", "路径列表格式不正确")
        items = []
        seen = set()
        for p in paths:
            p = str(p or "").strip().strip('"')
            if not p:
                continue
            k = os.path.normcase(os.path.abspath(p))
            if k in seen:
                continue
            seen.add(k)
            items.append(core.describe_item(p))
        return self._json({"ok": True, "items": items})

    def _api_suggest_output(self, body):
        item = str(body.get("item") or "").strip().strip('"')
        shell = str(body.get("shell") or "").strip().strip('"')
        fmt = str(body.get("format") or "mp4").strip().lower()
        if fmt not in ("mp4", "dl"):
            raise StegoError("bad_format", "输出格式无效：仅支持 mp4 或 dl")
        return self._json({"ok": True, "output": suggest_output_for_item(item, shell, fmt)})

    def _api_analyze(self, body):
        path = str(body.get("path") or "").strip().strip('"')
        if not path:
            raise StegoError("no_video", "没有提供文件路径")
        ident = get_identity()
        res = core.analyze(path, ident)
        res["suggested_out_dir"] = suggest_out_dir(path)
        return self._json({"ok": True, "analysis": res})

    def _api_seal(self, body):
        shell = str(body.get("shell") or "").strip().strip('"')
        output = str(body.get("output") or "").strip().strip('"')
        compress = bool(body.get("compress"))
        fmt = str(body.get("format") or "mp4").strip().lower()
        if fmt not in ("mp4", "dl"):
            raise StegoError("bad_format", "输出格式无效：仅支持 mp4（胶片）或 dl（加密容器）")
        paths = []
        seen = set()
        for p in (body.get("items") or []):
            p = str(p or "").strip().strip('"')
            if not p:
                continue
            k = os.path.normcase(os.path.abspath(p))
            if k in seen:
                continue
            seen.add(k)
            paths.append(p)
        if fmt == "mp4":
            if not shell:
                raise StegoError("no_shell", "请先选择一段外壳视频")
        if not paths:
            raise StegoError("no_items", "请至少添加一个要封存的文件或文件夹")
        if not output:
            raise StegoError("no_output", "请填写输出文件的位置")
        if fmt == "mp4":
            shell_info = core.inspect_shell(shell)
            if shell_info["has_trailer"]:
                raise StegoError("shell_is_stego", "这段视频本身已经是影匣胶片，请换一段干净的外壳")
        else:
            shell = ""  # .dll 加密容器不需要外壳；即使页面还留着外壳也不使用
        # 分卷：默认单卷上限 3.8 GB；split_gb=0 关闭分卷（单文件不拆）
        if "split_gb" in body and body.get("split_gb") is not None and str(body.get("split_gb")).strip() != "":
            try:
                split_gb = float(body.get("split_gb"))
            except (TypeError, ValueError):
                raise StegoError("bad_request", "分卷上限格式不正确，应为数字（GB）")
            if split_gb != split_gb:
                split_gb = 0.0
            split_gb = min(split_gb, 1024.0)
            split_limit = int(split_gb * (1024 ** 3)) if split_gb > 0 else None
        else:
            split_limit = core.DEFAULT_SPLIT_BYTES
        items = [core.describe_item(p) for p in paths]
        ident = get_identity()
        work = TMP / ("seal_" + uuid.uuid4().hex[:10])

        def runner(progress, cancelled):
            try:
                if fmt == "dl":
                    return core.seal_container(items, output, compress, ident, str(work), progress, cancelled,
                                               split_limit=split_limit)
                return core.seal(shell, items, output, compress, ident, str(work), progress, cancelled,
                                 split_limit=split_limit)
            finally:
                shutil.rmtree(work, ignore_errors=True)

        def on_success(res):
            add_recent({
                "archive": res["archive"],
                "created": res["created"],
                "video_path": res["output"],
                "video_name": Path(res["output"]).name,
                "video_size": res["output_size"],
                "item_count": len(res["items"]),
                "part_count": res.get("part_count") or 1,
                "format": res.get("format") or fmt,
                "signer_fp": res["signer_fp"],
            })
            cleanup_uploaded(([shell] if shell else []) + paths)

        task = new_task("seal", 4, runner, on_success)
        return self._json({"ok": True, "task": task})

    def _api_reveal(self, body):
        video = str(body.get("path") or "").strip().strip('"')
        out_dir = str(body.get("output_dir") or "").strip().strip('"')
        manual_in = body.get("manual") or {}
        manual = {}
        if isinstance(manual_in, dict):
            for k, v in manual_in.items():
                if str(v or "").strip():
                    manual[str(k)] = str(v)
        if not video:
            raise StegoError("no_video", "请先拖入或选择影匣胶片或 .dll 加密容器")
        if not out_dir:
            raise StegoError("no_dir", "请填写还原到的文件夹")
        try:
            Path(out_dir).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise StegoError("bad_dir", f"无法创建输出文件夹：{e}")
        ident = get_identity()
        work = TMP / ("reveal_" + uuid.uuid4().hex[:10])

        def runner(progress, cancelled):
            try:
                return core.reveal(video, out_dir, manual, ident, str(work), progress, cancelled)
            finally:
                shutil.rmtree(work, ignore_errors=True)

        task = new_task("reveal", 3, runner)
        return self._json({"ok": True, "task": task})

    def _api_task_cancel(self, body):
        t = TASKS.get(str(body.get("id") or ""))
        if t and t["status"] == "running":
            t["cancel"] = True
        return self._json({"ok": True})

    def _api_open(self, body):
        raw = str(body.get("path") or "").strip().strip('"')
        if not raw:
            raise StegoError("open_missing", "没有可打开的路径")
        p = Path(raw)
        if not p.exists():
            raise StegoError("open_missing", "路径不存在，可能已被移动或删除")
        try:
            if body.get("select") and p.is_file():
                if os.name == "nt":
                    # 必须用整条命令行并给路径加引号：explorer 的 /select, 对含空格路径
                    # 若按参数列表传入会被整体再加一层引号，导致资源管理器退回“文档”目录。
                    subprocess.Popen(f'explorer.exe /select,"{str(p)}"')
                else:
                    subprocess.Popen(["xdg-open", str(p.parent)])
            else:
                target = p if p.is_dir() else p.parent
                if hasattr(os, "startfile"):
                    os.startfile(str(target))  # noqa: S606
                else:
                    subprocess.Popen(["xdg-open", str(target)])
        except Exception as e:
            raise StegoError("open_failed", f"无法打开：{e}")
        return self._json({"ok": True})

    def _api_context_menu(self, body):
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise StegoError("bad_request", "enabled 必须是布尔值")
        st = register_context_menu() if enabled else unregister_context_menu()
        return self._json({"ok": True, "context_menu": st})

    def _api_open_with(self, body):
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise StegoError("bad_request", "enabled 必须是布尔值")
        st = register_open_with() if enabled else unregister_open_with()
        return self._json({"ok": True, "open_with": st})

    def _api_identity_reveal(self, body):
        ident = get_identity()
        return self._json({"ok": True, "key": core.seed_to_key(core.b64d(ident["seed"])), "fp": ident["fp"], "created": ident["created"]})

    def _api_identity_import(self, body):
        raw = str(body.get("key") or "").strip()
        if raw.startswith("{"):
            try:
                raw = str(json.loads(raw).get("key") or "")
            except Exception:
                raw = ""
        seed = core.key_to_seed(raw)
        cur = get_identity()
        if core.b64d(cur["seed"]) == seed:
            return self._json({"ok": True, "identity": public_identity(cur), "unchanged": True})
        ident = set_identity(seed)
        return self._json({"ok": True, "identity": public_identity(ident), "unchanged": False})

    def _api_identity_regenerate(self, body):
        if body.get("confirm") is not True:
            raise StegoError("need_confirm", "重新生成签名密钥需要确认")
        ident = set_identity(os.urandom(32))
        return self._json({"ok": True, "identity": public_identity(ident)})

    def _api_identity_export(self, body):
        ident = get_identity()
        key_str = core.seed_to_key(core.b64d(ident["seed"]))
        res = run_dialog("save", {
            "title": "导出签名密钥",
            "initialdir": str(default_user_dir()),
            "initialfile": f"CineVault-签名密钥-{ident['fp']}.sgkey",
            "defaultextension": ".sgkey",
            "filetypes": [["影匣密钥文件", "*.sgkey"], ["所有文件", "*.*"]],
        })
        if res.get("unsupported"):
            return self._json(res)
        paths = res.get("paths") or []
        if not paths:
            return self._json({"ok": True, "canceled": True})
        target = Path(paths[0])
        payload = {
            "app": "CineVault", "type": "signing-key", "v": 1,
            "key": key_str, "fingerprint": ident["fp"], "created": ident["created"],
            "exported": core.now_iso(),
        }
        atomic_write(target, json.dumps(payload, ensure_ascii=False, indent=2))
        return self._json({"ok": True, "path": str(target)})

    # ---- 上传（拖拽进浏览器时把文件流式送到本地临时目录）
    def _upload(self, q):
        token = (q.get("token") or [""])[0]
        kind = (q.get("kind") or ["file"])[0]
        name = (q.get("name") or [""])[0]
        rel = (q.get("rel") or [""])[0]
        if not re.fullmatch(r"[A-Za-z0-9_-]{6,40}", token or ""):
            return self._err("上传令牌无效", "bad_upload", 400)
        safe = _safe_upload_name(name)
        base = UPLOADS / token
        if kind == "folder":
            parts = [p for p in re.split(r"[\\/]+", rel) if p not in ("", ".", "..")]
            parts = [_safe_upload_name(p) for p in parts]
            target = base.joinpath(safe, *parts) if parts else None
        else:
            target = base / safe
        if target is None or not is_under(target, UPLOADS):
            return self._err("上传路径非法", "bad_upload", 400)
        try:
            ln = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            ln = 0
        if ln < 0:
            return self._err("上传长度无效", "bad_upload", 400)
        target.parent.mkdir(parents=True, exist_ok=True)
        total = 0
        try:
            with open(target, "wb") as fout:
                remaining = ln
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    fout.write(chunk)
                    remaining -= len(chunk)
                    total += len(chunk)
        except OSError as e:
            return self._err(f"写入临时文件失败：{e}", "upload_failed")
        return self._json({"ok": True, "bytes": total})

    def _api_upload_finish(self, body):
        token = str(body.get("token") or "")
        kind = str(body.get("kind") or "file")
        name = _safe_upload_name(body.get("name") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{6,40}", token):
            raise StegoError("bad_upload", "上传令牌无效")
        if kind == "folder":
            path = UPLOADS / token / name
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise StegoError("upload_failed", f"创建上传目录失败：{e}")
        else:
            path = UPLOADS / token / name
            if not path.is_file():
                raise StegoError("upload_missing", "上传未完成：找不到临时文件")
        item = core.describe_item(str(path))
        return self._json({"ok": True, "item": item})


# ------------------------------------------------------------------ 启动与单实例

def find_running():
    """探测正在运行的实例；返回 {port, pid, app_version} 或 None。"""
    try:
        if not INSTANCE_FILE.exists():
            return None
        info = json.loads(INSTANCE_FILE.read_text(encoding="utf-8"))
        port = int(info.get("port") or 0)
        if not port:
            return None
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ping", headers={"X-CineVault": "1"})
        with urllib.request.urlopen(req, timeout=0.6) as r:
            data = json.loads(r.read().decode("utf-8"))
            if data.get("app") == "CineVault":
                return {
                    "port": port,
                    "pid": int(info.get("pid") or 0),
                    "app_version": str(data.get("app_version") or info.get("app_version") or ""),
                }
    except Exception:
        return None
    return None


def _pid_alive(pid: int) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        try:
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(h)
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        except Exception:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _kill_pid(pid: int):
    if not pid:
        return
    if os.name == "nt":
        try:
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x0001, False, int(pid))  # PROCESS_TERMINATE
            if h:
                ctypes.windll.kernel32.TerminateProcess(h, 1)
                ctypes.windll.kernel32.CloseHandle(h)
            return
        except Exception:
            pass
    try:
        os.kill(int(pid), 15)
    except Exception:
        pass


def _visible_windows_of_pid(pid: int):
    """返回该进程的可见顶层窗口句柄列表（仅 Windows；失败返回 []）。"""
    if os.name != "nt" or not pid:
        return []
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        found = []
        EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, lp):
            wp = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wp))
            if wp.value == int(pid) and user32.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True

        user32.EnumWindows(EnumProc(cb), 0)
        return found
    except Exception:
        return []


def _focus_window_of_pid(pid: int) -> bool:
    """同版本再次启动时把已有窗口唤到前台，避免打开第二个窗口。"""
    wins = _visible_windows_of_pid(pid)
    if not wins:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32

        def title_len(h):
            try:
                return int(user32.GetWindowTextLengthW(h))
            except Exception:
                return 0

        main = max(wins, key=title_len)
        user32.ShowWindow(main, 9)  # SW_RESTORE
        user32.SetForegroundWindow(main)
        return True
    except Exception:
        return False


def _close_stale_instance(info: dict):
    """关闭仍在运行的旧版本实例：先向它的窗口发 WM_CLOSE 优雅退出，超时再强制结束。"""
    pid = int(info.get("pid") or 0)
    if not pid or pid == os.getpid():
        return
    wins = _visible_windows_of_pid(pid)
    if wins:
        try:
            import ctypes
            for h in wins:
                ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
        except Exception:
            pass
        for _ in range(40):
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
    if _pid_alive(pid):
        _kill_pid(pid)
        for _ in range(20):
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
    try:
        cur = json.loads(INSTANCE_FILE.read_text(encoding="utf-8"))
        if int(cur.get("pid") or 0) == pid:
            INSTANCE_FILE.unlink()
    except Exception:
        pass


def open_ui(url: str):
    cands = []
    for name in ("msedge", "chrome"):
        w = shutil.which(name)
        if w:
            cands.append(w)
    cands += [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in cands:
        try:
            if c and Path(c).exists():
                subprocess.Popen([c, f"--app={url}", "--window-size=1380,920"])
                return
        except Exception:
            continue
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _native_available() -> bool:
    try:
        import webview  # noqa: F401
        return True
    except Exception:
        return False


_NATIVE_DROP_REFS = []  # 持有 .NET 事件委托引用，防止被回收
_NATIVE_DROPS = []      # 原生拖入的真实路径队列：页面轮询 /api/native_drop 取走
_NATIVE_DROP_LOCK = threading.Lock()


def _push_native_drop(items: list[dict]) -> None:
    with _NATIVE_DROP_LOCK:
        _NATIVE_DROPS.append(items)


def _pop_native_drop() -> list[dict]:
    with _NATIVE_DROP_LOCK:
        if not _NATIVE_DROPS:
            return []
        # 一次只交付最早的一批；页面每次 drop 对应一次请求
        return _NATIVE_DROPS.pop(0)


def _extract_native_drop_items(objs) -> list[dict]:
    """从 WebView2 附加对象里取出拖入文件的真实磁盘路径与是否目录。"""
    items = []
    for o in list(objs or []):
        if "CoreWebView2File" not in str(type(o)):
            continue
        p = str(getattr(o, "Path", "") or "")
        if p:
            items.append({"p": p, "d": os.path.isdir(p)})
    return items


def _install_native_drop_bridge(win) -> None:
    """原生窗口：拿到拖入文件的真实磁盘路径并交给页面（队列式，不依赖 evaluate_js）。

    浏览器安全模型只给 File 对象、不给原路径（走上传只能拿到副本，默认目录也只能猜）。
    WebView2 的 `postMessageWithAdditionalObjects` 会把附加的 File 对象以
    `CoreWebView2File`（含 `.Path` 完整路径）交给宿主——页面 drop 时发送
    `'FilesDropped'`（pywebview 未注册 DOM 监听时会忽略它），这里把真实路径与是否目录
    放进队列，页面随后轮询 `/api/native_drop` 取走并路由到投放区：外壳/胶片/条目直接
    用原文件，输出与还原目录默认落在原文件同目录，也省掉整份复制。
    仅原生窗口（WebView2）生效；普通浏览器仍走拖拽上传兜底。
    """
    try:
        wv = win.native.webview

        def on_message(sender, args):
            try:
                if args.get_WebMessageAsJson() != '"FilesDropped"':
                    return
                items = _extract_native_drop_items(args.get_AdditionalObjects())
                if items:
                    _push_native_drop(items)
            except Exception:
                log_error("native drop bridge failed\n" + traceback.format_exc())

        wv.WebMessageReceived += on_message
        _NATIVE_DROP_REFS.append(on_message)
    except Exception:
        log_error("native drop bridge unavailable\n" + traceback.format_exc())


def open_native_window(url: str) -> bool:
    """用原生桌面窗口（WebView2）打开界面；窗口关闭后返回 True。失败返回 False 走浏览器回退。"""
    try:
        import webview
    except Exception:
        return False
    try:
        win = webview.create_window(
            "影匣 CineVault", url,
            width=1380, height=900, min_size=(1040, 700),
            background_color="#0a0907", confirm_close=False,
        )
        win.events.shown += lambda: _install_native_drop_bridge(win)
        webview.start(gui="edgechromium")
        return True
    except Exception:
        log_error("native window failed\n" + traceback.format_exc())
        return False


def _clear_instance():
    try:
        info = json.loads(INSTANCE_FILE.read_text(encoding="utf-8"))
        if int(info.get("pid") or 0) == os.getpid():
            INSTANCE_FILE.unlink()
    except Exception:
        pass


def main():
    # 右键菜单静默提取：`cinevault.exe --extract "<video>"`，不启动服务/窗口，还原到视频所在文件夹
    argv = sys.argv[1:]
    if "--extract" in argv:
        i = argv.index("--extract")
        sys.exit(cli_extract(argv[i + 1] if i + 1 < len(argv) else ""))
    for d in (DATA, LOGS):
        d.mkdir(parents=True, exist_ok=True)
    auto_sync_context_menu()
    running = find_running()
    want_native = ("--no-browser" not in sys.argv) and ("--browser" not in sys.argv) and _native_available()
    if running and "--new" not in sys.argv:
        if running.get("app_version") == APP_VERSION:
            # 同版本已在运行：唤出已有窗口（避免双窗口），没有可用窗口时才新开一个窗口指向它
            url = f"http://127.0.0.1:{running['port']}/"
            print(f"影匣已在运行：{url}")
            if "--no-browser" not in sys.argv:
                if _focus_window_of_pid(running.get("pid") or 0):
                    return
                if want_native and open_native_window(url):
                    return
                open_ui(url)
            return
        # 旧版本的实例还在运行：先关掉旧窗口/服务，再用新版启动，避免旧界面继续生效
        _close_stale_instance(running)
    # 清理上一次会话的临时上传与工作目录（仅限 data 下的临时目录）
    shutil.rmtree(UPLOADS, ignore_errors=True)
    shutil.rmtree(TMP, ignore_errors=True)
    UPLOADS.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    get_identity()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    port = srv.server_address[1]
    url = f"http://127.0.0.1:{port}/"
    try:
        atomic_write(INSTANCE_FILE, json.dumps({"port": port, "pid": os.getpid(), "app_version": APP_VERSION, "started": core.now_iso()}))
    except Exception:
        pass
    print("=" * 52)
    print("  影匣 CineVault · 本地离线运行")
    print(f"  界面地址  {url}")
    print(f"  数据目录  {DATA}")
    print("  关闭软件窗口即可退出")
    print("=" * 52, flush=True)

    # 优先原生桌面窗口（WebView2，无地址栏/标签页）；不可用时回退系统浏览器
    if want_native:
        def _serve():
            try:
                srv.serve_forever(poll_interval=0.2)
            except Exception:
                pass

        threading.Thread(target=_serve, daemon=True, name="cv-http").start()
        if open_native_window(url):
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
            _clear_instance()
            return
        # 原生窗口起不来：回退浏览器，服务线程继续运行
        threading.Timer(0.3, lambda: open_ui(url)).start()
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
            _clear_instance()
        return

    if "--no-browser" not in sys.argv:
        threading.Timer(0.35, lambda: open_ui(url)).start()
    try:
        srv.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        _clear_instance()


if __name__ == "__main__":
    main()
