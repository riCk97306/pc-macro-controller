#!/usr/bin/env python3
"""PC Controller companion for the ESP32-C3 five-button controller (BLE version).

* Communicates with the ESP32-C3 over Bluetooth Low Energy using a custom GATT service.
* Only four predefined action types exist: website, application, launch group, Windows control.
* The configuration UI is served on http://127.0.0.1:8750 only (never exposed to the network).
* Standard library + bleak (pip install bleak) + optional sounddevice for VB‑Cable.
"""

# Port definitions – must be available before any thread or BLE code runs
UI_PORT, DEV_PORT, BEACON_PORT, AUDIO_PORT = 8750, 8765, 8766, 8767

import sys
# Force COM Multi-Threaded Apartment (MTA) model on Windows so Bleak WinRT callbacks work properly
sys.coinit_flags = 0

import asyncio
import hmac, hashlib
import os, json, time, threading, subprocess, webbrowser, secrets, logging, queue
import wave, array, math, shlex, urllib.parse, datetime
HERE = os.path.dirname(os.path.abspath(__file__))

from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

from dial_overlay import DialManager, DEFAULT_MODES, BUILTIN_TOOLS, STATE_SCROLL, STATE_SELECT, STATE_ADJUST
DIAL_MGR = None

# Dedicated worker for rotary, knob, and game events so the BLE thread is never tainted by COM/STA or stalled
DIAL_WORK_QUEUE = queue.Queue(maxsize=100)

# Game Mode 4-direction virtual keys
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_RETURN = 0x0D
VK_SPACE = 0x20
VK_W = 0x57
VK_A = 0x41
VK_S = 0x53
VK_D = 0x44

GAME_DIR_KEYS = {
    "up": [VK_UP, VK_W],
    "right": [VK_RIGHT, VK_D],
    "down": [VK_DOWN, VK_S],
    "left": [VK_LEFT, VK_A],
    "ok": [VK_RETURN, VK_SPACE],
}
ACTIVE_GAME_KEYS = set()

def _game_key_down(vk):
    if os.name == "nt":
        import ctypes
        user32 = ctypes.windll.user32
        scan = user32.MapVirtualKeyW(vk, 0)
        user32.keybd_event(vk, scan, 0, 0)

def _game_key_up(vk):
    if os.name == "nt":
        import ctypes
        user32 = ctypes.windll.user32
        scan = user32.MapVirtualKeyW(vk, 0)
        user32.keybd_event(vk, scan, 0x0002, 0)

def _handle_game_event(direction, action):
    if direction == "all" and action == "up":
        for vk in list(ACTIVE_GAME_KEYS):
            _game_key_up(vk)
        ACTIVE_GAME_KEYS.clear()
        return

    keys = GAME_DIR_KEYS.get(direction)
    if not keys:
        return

    if action == "down":
        for vk in keys:
            _game_key_down(vk)
            ACTIVE_GAME_KEYS.add(vk)
    elif action == "up":
        for vk in keys:
            _game_key_up(vk)
            ACTIVE_GAME_KEYS.discard(vk)
    elif action == "press":
        for vk in keys:
            _game_key_down(vk)
        time.sleep(0.035)
        for vk in keys:
            _game_key_up(vk)

def _dial_worker():
    while True:
        try:
            item = DIAL_WORK_QUEUE.get()
            if item is None:
                break
            act, args = item
            if act == "rot":
                if DIAL_MGR:
                    DIAL_MGR.on_rotate(*args)
            elif act == "knob":
                if DIAL_MGR:
                    DIAL_MGR.on_knob(*args)
            elif act == "game":
                _handle_game_event(*args)
        except Exception as e:
            logging.exception("Error in dial worker: %s", e)

threading.Thread(target=_dial_worker, daemon=True, name="DialWorker").start()

SSE_QUEUES = []
SSE_LOCK = threading.Lock()

def broadcast_dial(data):
    msg = f"data: {json.dumps(data)}\n\n".encode("utf-8")
    with SSE_LOCK:
        dead = []
        for q in SSE_QUEUES:
            try:
                q.put_nowait(msg)
            except Exception:
                dead.append(q)
        for q in dead:
            if q in SSE_QUEUES:
                SSE_QUEUES.remove(q)

# BLE
try:
    from bleak import BleakClient, BleakScanner
except ImportError:  # bleak not installed yet – the script will still start but BLE functions will fail
    BleakClient = None
    BleakScanner = None

# UUIDs for the custom GATT service (must match firmware)
SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
CONTROL_CHAR_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a8"
AUDIO_CHAR_UUID = "f54d19d6-5776-4d0d-959c-0971b4e54823"

def hm(key, text):
    return hmac.new(key, text.encode(), hashlib.sha256).hexdigest()

# ------------------------------------------------------------------ configuration
# Windows action constants – missing in BLE build
WIN_ACTIONS = {"minimize_all", "restore_all", "close_all", "shutdown", "restart"}
CRITICAL = {"shutdown", "restart", "close_all"}

DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "PCController")
os.makedirs(DATA, exist_ok=True)
CFG_FILE = os.path.join(DATA, "config.json")
CFG_LOCK = threading.RLock()
CFG = {}

def _item(kind, value="", enabled=True, delay=2, title=""):
    return {"kind": kind, "value": value, "args": "", "enabled": enabled, "delay": delay, "title": title}

def _slot(name, label, type_, **kw):
    d = {"name": name, "label": label, "enabled": True, "type": type_, "url": "", "path": "",
         "args": "", "action": "", "confirm": False, "items": []}
    d.update(kw)
    return d

def default_dial_modes():
    return [dict(m) for m in DEFAULT_MODES]

def default_config():
    code = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Microsoft VS Code", "Code.exe")
    return {"version": 1, "ui_token": secrets.token_urlsafe(24), "devices": {}, "unicast_ips": [],
            "dial_modes": default_dial_modes(),
            "dial_position": {"preset": "top_center", "x": None, "y": 16},
            "slots": [
                _slot("Work Mode", "WORK", "group", items=[
                    _item("url", "https://chatgpt.com/", title="ChatGPT"),
                    _item("url", "https://web.whatsapp.com/", title="WhatsApp Web"),
                    _item("app", "", enabled=False, title="Antigravity (set its .exe path)"),
                    _item("app", code, enabled=os.path.isfile(code), title="Visual Studio Code")]),
                _slot("Minimize All", "MIN ALL", "windows", action="minimize_all"),
                _slot("Close All Apps", "CLOSE", "windows", action="close_all"),
                _slot("Shutdown PC", "SHUTDN", "windows", action="shutdown")]}

def load_config():
    cfg = None
    for f in (CFG_FILE, CFG_FILE + ".bak"):
        try:
            with open(f, "r", encoding="utf-8") as fh:
                cfg = json.load(fh)
            break
        except (OSError, ValueError):
            continue
    base = default_config()
    if not isinstance(cfg, dict):
        cfg = base
    for k, v in base.items():
        cfg.setdefault(k, v)
    if not isinstance(cfg["slots"], list) or len(cfg["slots"]) != 4:
        cfg["slots"] = base["slots"]
    if not isinstance(cfg.get("dial_modes"), list) or not (4 <= len(cfg["dial_modes"]) <= 12):
        cfg["dial_modes"] = default_dial_modes()
    if not isinstance(cfg.get("dial_position"), dict):
        cfg["dial_position"] = {"preset": "top_center", "x": None, "y": 16}
    else:
        for idx, m in enumerate(cfg["dial_modes"]):
            if isinstance(m, dict):
                icon_val = str(m.get("icon") or "").strip()
                if icon_val in ("data", "data:", "data;", "data,"):
                    m["icon"] = "🚀" if m.get("type") == "app" else "⚙️"
                if m.get("type") == "shortcut" and "slot" not in m:
                    s_val = None
                    mid = str(m.get("id", ""))
                    if mid.startswith("shortcut_"):
                        try:
                            s_val = int(mid.split("_")[1])
                        except (IndexError, ValueError):
                            pass
                    if s_val is None:
                        t_lower = str(m.get("title", "")).lower()
                        if "min" in t_lower:
                            s_val = 1
                        elif "close" in t_lower:
                            s_val = 2
                        elif "shut" in t_lower:
                            s_val = 3
                        else:
                            s_val = 0
                    m["slot"] = s_val
                elif m.get("type") == "windows" and "action" not in m:
                    a_val = None
                    mid = str(m.get("id", ""))
                    if mid.startswith("win_"):
                        try:
                            a_val = mid.split("_")[1]
                        except IndexError:
                            pass
                    if not a_val:
                        t_lower = str(m.get("title", "")).lower()
                        if "close" in t_lower:
                            a_val = "close_all"
                        else:
                            a_val = "minimize_all"
                    m["action"] = a_val
    return cfg

def save_config():
    """Atomic save with a .bak copy so an interrupted write never corrupts the configuration."""
    with CFG_LOCK:
        tmp = CFG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(CFG, fh, indent=2)
            fh.flush(); os.fsync(fh.fileno())
        if os.path.exists(CFG_FILE):
            try:
                os.replace(CFG_FILE, CFG_FILE + ".bak")
            except OSError:
                pass
        os.replace(tmp, CFG_FILE)

CFG = load_config()

# ------------------------------------------------------------------ validation
def check_url(u):
    u = str(u or "").strip()
    if not u or len(u) > 2000 or any(ord(c) < 32 or c == " " for c in u):
        return "Enter a valid URL without spaces"
    if "://" not in u and not u.startswith(("http://", "https://")):
        u = "https://" + u
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("http", "https") or not p.netloc:
        return "URL must start with http:// or https://"
    return None

def clean_path(p):
    p = os.path.expandvars(str(p or "").strip().strip('"'))
    if p and os.path.isdir(p):
        lower_p = p.lower()
        if "start menu" in lower_p and "programs" in lower_p:
            base = os.path.basename(p).lower()
            candidates = []
            try:
                for f in os.listdir(p):
                    ext = os.path.splitext(f)[1].lower()
                    if ext in (".exe", ".lnk"):
                        candidates.append(os.path.join(p, f))
            except OSError:
                pass
            if candidates:
                for c in candidates:
                    if os.path.splitext(os.path.basename(c))[0].lower() == base:
                        return c
                return candidates[0]
    return p

def check_path(p, kind=None):
    p = clean_path(p)
    if not p:
        return "Path is empty"
    if not os.path.isabs(p):
        return "Use the full path, e.g. C:\\Program Files\\App\\app.exe or D:\\project"
    if os.path.isdir(p):
        return None
    if not os.path.isfile(p):
        return "File or folder not found: " + p
    return None

def validate_slot(s, force=False):
    errs = []
    if not (force or s.get("enabled")):
        return errs
    t = s.get("type")
    if t == "website":
        e = check_url(s.get("url"))
        e and errs.append(e)
    elif t in ("app", "folder"):
        p = clean_path(s.get("path"))
        e = check_path(p, kind=t)
        e and errs.append(e)
    elif t == "group":
        n = 0
        for i, it in enumerate(s.get("items", []), 1):
            if not it.get("enabled") and not it.get("value"):
                continue
            n += 1
            kind = it.get("kind")
            val = it.get("value")
            if kind == "url":
                e = check_url(val)
            else:
                e = check_path(val, kind=kind)
            if e:
                errs.append("Item %d: %s" % (i, e))
        if n == 0:
            errs.append("Enable at least one item")
    elif t == "windows":
        if s.get("action") not in WIN_ACTIONS:
            errs.append("Choose a Windows action")
    else:
        errs.append("Unknown action type")
    return errs

def normalize_slot(s):
    def txt(v, n):
        return str(v or "")[:n]
    items = []
    for it in (s.get("items") or [])[:50]:
        try:
            d = max(0, min(60, float(it.get("delay", 2))))
        except (TypeError, ValueError):
            d = 2
        k = it.get("kind")
        if k not in ("url", "folder"):
            k = "app"
        val = txt(it.get("value"), 2000).strip()
        if k in ("app", "folder") and val:
            val = clean_path(val)
        enabled = bool(it.get("enabled", True)) if val else False
        items.append({"kind": k, "value": val,
                      "args": txt(it.get("args"), 500), "enabled": enabled, "delay": d,
                      "title": txt(it.get("title"), 60)})
    return {"name": txt(s.get("name"), 16) or "Shortcut", "label": txt(s.get("label"), 8) or "KEY",
            "enabled": bool(s.get("enabled")), "type": s.get("type", "website"), "url": txt(s.get("url"), 2000).strip(),
            "path": clean_path(txt(s.get("path"), 1000).strip()), "args": txt(s.get("args"), 500), "action": txt(s.get("action"), 20),
            "confirm": bool(s.get("confirm")), "items": items}

def ascii_(s, n):
    return str(s).encode("ascii", "replace").decode()[:n]

def device_cfg():
    with CFG_LOCK:
        sl = []
        for s in CFG["slots"]:
            # Closing and power actions always ask for confirmation on device.
            # Apps are asked to close normally; unsaved work is never discarded.
            always_confirm = (s["type"] == "windows" and s["action"] in CRITICAL)
            crit = always_confirm or s.get("confirm")
            sl.append({"l": ascii_(s["label"], 8), "n": ascii_(s["name"], 16), "e": int(s["enabled"]), "c": int(bool(crit))})
        return {"t": "cfg", "v": CFG["version"], "tz": tzoff(), "slots": sl}

def tzoff():
    lt = time.localtime()
    return -(time.altzone if (lt.tm_isdst > 0 and time.daylight) else time.timezone)

def push_cfg(link=None):
    """Pushes current shortcuts and labels configuration to the ESP32-C3 device."""
    if link is None:
        link = LINK.get("cur") or BLE_LINK
    if link:
        cfg = device_cfg()
        if hasattr(link, "push_cfg"):
            link.push_cfg()
        elif hasattr(link, "send_json"):
            link.send_json(cfg)
        elif hasattr(link, "send"):
            link.send(cfg)

# ------------------------------------------------------------------ Windows helpers
if os.name == "nt":
    import ctypes
    import ctypes.wintypes as wt
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dwm = ctypes.WinDLL("dwmapi")
    WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
    for fn, at in (("IsWindowVisible", [wt.HWND]), ("IsWindow", [wt.HWND]), ("IsIconic", [wt.HWND]),
                   ("GetWindow", [wt.HWND, wt.UINT]), ("GetWindowLongW", [wt.HWND, ctypes.c_int]),
                   ("GetWindowTextLengthW", [wt.HWND]), ("GetWindowTextW", [wt.HWND, wt.LPWSTR, ctypes.c_int]),
                   ("GetClassNameW", [wt.HWND, wt.LPWSTR, ctypes.c_int]),
                   ("GetWindowThreadProcessId", [wt.HWND, ctypes.POINTER(wt.DWORD)]),
                   ("PostMessageW", [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]),
                   ("ShowWindowAsync", [wt.HWND, ctypes.c_int])):
        getattr(user32, fn).argtypes = at
    kernel32.OpenProcess.restype = wt.HANDLE
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    dwm.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]

EXCL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
                "NotifyIconOverflowWindow", "XamlExplorerHostIslandWindow", "TopLevelWindowForOverflowXamlIsland"}
EXCL_EXE = {"searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "textinputhost.exe",
            "lockapp.exe", "dwm.exe", "winlogon.exe", "csrss.exe", "taskmgr.exe"}

def _exe_name(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wt.DWORD(520)
        return os.path.basename(buf.value if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else "").lower()
    finally:
        kernel32.CloseHandle(h)

def eligible_windows():
    """User-facing top-level windows only: visible, un-owned, titled, not cloaked, not shell/system, not us."""
    if os.name != "nt":
        return []
    out, me = [], os.getpid()
    @WNDENUMPROC
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):
            return True
        ex = user32.GetWindowLongW(hwnd, -20)
        if (ex & 0x80) and not (ex & 0x40000):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        cloaked = wt.DWORD(0)
        dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
        if cloaked.value:
            return True
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if cls.value in EXCL_CLASSES:
            return True
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == me or _exe_name(pid.value) in EXCL_EXE:
            return True
        title = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, title, n + 1)
        out.append((hwnd, title.value))
        return True
    user32.EnumWindows(cb, 0)
    return out

MINIMIZED = []

def act_minimize():
    if os.name != "nt":
        return "fail", "Windows only", []
    MINIMIZED.clear()
    n = 0
    for h, t in eligible_windows():
        if not user32.IsIconic(h):
            user32.ShowWindowAsync(h, 6)
            MINIMIZED.append(h); n += 1
    return "done", "Minimized %d" % n, []

def act_restore():
    if os.name != "nt":
        return "fail", "Windows only", []
    n = 0
    for h in MINIMIZED:
        if user32.IsWindow(h):
            user32.ShowWindowAsync(h, 9); n += 1
    MINIMIZED.clear()
    return "done", "Restored %d" % n, []

def close_windows(progress, timeout=20):
    """Ask every eligible window to close (WM_CLOSE). Nothing is killed; unsaved-work prompts stay for the user."""
    wins = dict(eligible_windows())
    for h in wins:
        user32.PostMessageW(h, 0x0010, 0, 0)
    left = set(wins)
    end = time.time() + timeout
    while left and time.time() < end:
        time.sleep(1)
        left = {h for h, _ in eligible_windows()} & set(wins)
        if left:
            progress("%d open" % len(left))
    return len(wins), [wins[h] for h in left]

def act_close(progress):
    if os.name != "nt":
        return "fail", "Windows only", []
    total, left = close_windows(progress)
    if left:
        return "part", "%d still open" % len(left), left[:10]
    return "done", "Closed %d" % total, []

def act_power(kind, progress):
    if os.name != "nt":
        return "fail", "Windows only", [], 0

    flag = "/s" if kind == "shutdown" else "/r"
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "shutdown.exe")
    if not os.path.isfile(exe):
        exe = "shutdown"

    # Use /f /t 0 for immediate reliable kernel-level power down
    cmd = [exe, flag, "/f", "/t", "0"]
    logging.info("Executing immediate power command: %s", cmd)
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, creationflags=0x08000000)
        if res.returncode != 0:
            logging.error("shutdown failed: code=%d err=%s", res.returncode, res.stderr)
            os.system(f'shutdown {flag} /f /t 0')
    except Exception as e:
        logging.exception("Exception running power command: %s", e)
        os.system(f'shutdown {flag} /f /t 0')

    msg = "Shutting down..." if kind == "shutdown" else "Restarting..."
    return "done", msg, [], 0

# ------------------------------------------------------------------ launching
def launch(kind, value, args=""):
    if kind == "windows":
        action = str(value)
        if action == "minimize_all":
            if MINIMIZED:
                st, m, d = act_restore()
            else:
                st, m, d = act_minimize()
            return (st == "done"), m
        elif action == "restore_all":
            st, m, d = act_restore()
            return (st == "done"), m
        elif action == "close_all":
            st, m, d = act_close(lambda t: None)
            return (st == "done"), m
        elif action in ("shutdown", "restart"):
            st, m, d, cx = act_power(action, lambda t: None)
            return (st == "done"), m
        return False, "Unsupported action"
    if kind == "shortcut":
        try:
            s_idx = int(value)
            with CFG_LOCK:
                s = json.loads(json.dumps(CFG["slots"][s_idx])) if 0 <= s_idx < 4 else None
            if s and s.get("enabled"):
                st, m, det, cx = execute(s, True, lambda t: None)
                add_history("dial", s, st, m, det)
                return (st in ("done", "part")), m
            return False, "Slot disabled"
        except Exception as ex:
            return False, str(ex)[:30]
    if kind in ("url", "website"):
        value = str(value or "").strip()
        if value and "://" not in value and not value.startswith(("http://", "https://")):
            value = "https://" + value
        e = check_url(value)
        if e:
            return False, e
        opened = False
        try:
            if os.name == "nt":
                os.startfile(value)
                opened = True
        except Exception:
            pass
        if not opened:
            try:
                opened = bool(webbrowser.open(value))
            except Exception:
                opened = False
        return (True, "Opened in browser") if opened else (False, "No default browser found")
    e = check_path(value, kind)
    if e:
        return False, e
    path = clean_path(value)
    try:
        if os.path.isdir(path):
            os.startfile(path)  # type: ignore[attr-defined]
            return True, "Folder opened"
        elif path.lower().endswith((".lnk", ".bat", ".cmd")):
            os.startfile(path)  # type: ignore[attr-defined]
            return True, "Launched"
        else:
            ext = os.path.splitext(path)[1].lower()
            if ext == ".exe":
                subprocess.Popen([path] + shlex.split(args or "", posix=False), cwd=os.path.dirname(path), close_fds=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=(0x00000008 | 0x00000200) if os.name == "nt" else 0)
                return True, "Launched"
            else:
                os.startfile(path)  # type: ignore[attr-defined]
                return True, "Opened"
    except Exception as ex:  # noqa: BLE001
        return False, str(ex)[:80]

EXEC = threading.Lock()
SHUTDOWN_PENDING = {"on": False}
HISTORY = []
_last_exec_time = 0

def execute(s, confirm, progress):
    """Returns (state, message, details, cancel_seconds). state: done | part | fail."""
    global _last_exec_time
    now = time.time()
    # Allow a new execution if last one finished > 0.3s ago
    if now - _last_exec_time < 0.3:
        return "done", "Running", [], 0
    t = s.get("type")
    if not EXEC.acquire(blocking=False):
        return "done", "Running", [], 0
    try:
        _last_exec_time = now
        if t == "website":
            ok, m = launch("url", s.get("url"))
            return ("done" if ok else "fail"), m[:20], [{"item": s.get("url"), "ok": ok, "msg": m}], 0
        if t in ("app", "folder"):
            ok, m = launch(t, s.get("path"), s.get("args"))
            return ("done" if ok else "fail"), m[:20], [{"item": s.get("path"), "ok": ok, "msg": m}], 0
        if t == "group":
            items = [i for i in s.get("items", []) if i.get("enabled")]
            res = []
            for n, it in enumerate(items):
                progress("%d/%d" % (n + 1, len(items)))
                ok, m = launch(it["kind"], it["value"], it.get("args"))
                res.append({"item": it.get("title") or it["value"], "ok": ok, "msg": m})
                if n < len(items) - 1:
                    end = time.time() + float(it.get("delay", 1))
                    while time.time() < end:
                        time.sleep(min(0.2, max(0, end - time.time())))
                        progress("%d/%d" % (n + 1, len(items)))
            good = sum(r["ok"] for r in res)
            st = "done" if good == len(res) and res else ("part" if good else "fail")
            return st, "%d/%d launched" % (good, len(res)), res, 0
        if t == "windows":
            a = s.get("action")
            if a == "minimize_all":
                if MINIMIZED:
                    st, m, d = act_restore(); return st, m, d, 0
                st, m, d = act_minimize(); return st, m, d, 0
            if a == "restore_all":
                st, m, d = act_restore(); return st, m, d, 0
            if a == "close_all":
                st, m, d = act_close(progress); return st, m, d, 0
            if a in ("shutdown", "restart"):
                st, m, d, cx = act_power(a, progress)
                SHUTDOWN_PENDING["on"] = False
                return st, m, d, 0
        return "fail", "Unsupported", [], 0
    except Exception as ex:  # noqa: BLE001
        logging.exception("execute failed")
        return "fail", str(ex)[:20], [], 0
    finally:
        EXEC.release()

def add_history(src, s, st, msg, details):
    HISTORY.append({"time": datetime.datetime.now().strftime("%H:%M:%S"), "src": src, "name": s.get("name", "?"),
                    "state": st, "msg": msg, "details": details})
    del HISTORY[:-40]
    logging.info("%s %s -> %s %s", src, s.get("name"), st, msg)

# ------------------------------------------------------------------ device link (BLE version)
DEV = {"connected": False, "id": "", "ip": "", "fw": "", "rssi": None, "seen": 0, "cfg_ack": 0,
       "dial_mode": "Volume", "dial_val": 50, "battery": None, "v_bat": None}
LINK = {"cur": None}          # will hold the BLE client object when connected
PAIR = {"code": None, "exp": 0, "status": ""}

# UUIDs for the custom GATT service (must match firmware)
SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
CONTROL_CHAR_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a8"
AUDIO_CHAR_UUID = "f54d19d6-5776-4d0d-959c-0971b4e54823"

def hm(key, text):
    import hmac, hashlib
    return hmac.new(key, text.encode(), hashlib.sha256).hexdigest()

class BLELink:
    """Handles an auto-reconnecting BLE connection to the ESP32‑C3."""
    def __init__(self):
        self.client: BleakClient | None = None
        self.nonce = ""          # server nonce for auth
        self.key = b""           # session key derived from pairing code + nonce
        self.last_seq = 0
        self.alive = False
        self.authenticated = False
        self.device_id = ""
        self.last_rx_time = 0.0
        self._ping_task = None
        self._loop = None
        self._stopped = False
        self._disconnect_event: asyncio.Event | None = None

    def push_cfg(self):
        """Send current configuration to connected BLE device."""
        self.send_json(device_cfg())

    def close(self):
        """Disconnect active connection (e.g. unpair) while keeping auto-reconnect loop running."""
        self._trigger_disconnect()

    def _trigger_disconnect(self):
        """Signal that connection is lost or terminated."""
        self.alive = False
        self.authenticated = False
        LINK["cur"] = None
        with CFG_LOCK:
            DEV["connected"] = False
            DEV["rssi"] = None
            DEV["battery"] = None
            DEV["v_bat"] = None
        # Cleanly release any held game direction keys
        for vk in list(ACTIVE_GAME_KEYS):
            _game_key_up(vk)
        ACTIVE_GAME_KEYS.clear()
        if self._disconnect_event:
            if self._loop and self._loop.is_running():
                self._loop.call_soon_threadsafe(self._disconnect_event.set)
            else:
                self._disconnect_event.set()

    async def _cleanup_connection(self):
        """Cleanly tear down client connection, notifications and ping task."""
        self.alive = False
        self.authenticated = False
        LINK["cur"] = None
        with CFG_LOCK:
            DEV["connected"] = False
            DEV["rssi"] = None
            DEV["battery"] = None
            DEV["v_bat"] = None
        if self._ping_task:
            self._ping_task.cancel()
            self._ping_task = None
        if self.client:
            old_client = self.client
            self.client = None
            try:
                # Must call disconnect() even if is_connected is False to release WinRT GattSession and service handles!
                await asyncio.wait_for(old_client.disconnect(), timeout=2.5)
            except Exception:
                pass

    def stop(self):
        """Stop BLE auto-reconnect loop on application shutdown."""
        self._stopped = True
        self._trigger_disconnect()
        if self._ping_task:
            self._ping_task.cancel()
            self._ping_task = None
        if self.client:
            try:
                if self._loop and self._loop.is_running():
                    asyncio.run_coroutine_threadsafe(self._cleanup_connection(), self._loop)
            except Exception:
                pass

    async def run_loop(self):
        """Main auto-reconnect loop running continuously in dedicated BLE thread."""
        print("BLELink auto-reconnect loop started.")
        self._disconnect_event = asyncio.Event()
        last_scan_log = 0.0

        while not self._stopped:
            try:
                if BleakScanner is None or BleakClient is None:
                    logging.error("bleak not installed - BLE features unavailable")
                    await asyncio.sleep(5.0)
                    continue

                # Ensure Windows COM apartment is MTA so WinRT callbacks fire
                try:
                    from bleak.backends.winrt.util import uninitialize_sta
                    uninitialize_sta()
                except Exception:
                    pass

                # Clean up any stale client before scanning
                await self._cleanup_connection()
                self._disconnect_event.clear()

                now = time.time()
                if now - last_scan_log > 8.0:
                    print("Scanning for PC_Controller_C3 (waiting for ESP32 to power on)...")
                    last_scan_log = now

                # Search for PC_Controller_C3 advertisement
                device = None
                try:
                    device = await BleakScanner.find_device_by_filter(
                        lambda d, ad: ("PC_Controller_C3" in (d.name or "")) or ("PC_Controller_C3" in (ad.local_name or "")),
                        timeout=4.0
                    )
                except Exception as ex:
                    print(f"BLE scanner search error: {ex}")
                    try:
                        from bleak.backends.winrt.util import uninitialize_sta
                        uninitialize_sta()
                    except Exception:
                        pass
                    await asyncio.sleep(2.0)
                    continue

                if device is None:
                    # ESP32 is powered off or rebooting; wait briefly and retry scanning
                    await asyncio.sleep(1.5)
                    continue

                print(f"Discovered ESP32: {device.name or 'PC_Controller_C3'} [{device.address}]. Connecting...")
                success = await self._connect_device(device)
                if not success:
                    print("Connection attempt failed. Retrying in 2s...")
                    await self._cleanup_connection()
                    await asyncio.sleep(2.0)
                    continue

                print("ESP32 connected successfully! Link active.")
                # Wait until disconnection event is triggered (e.g. power lost or connection dropped)
                await self._disconnect_event.wait()
                print("ESP32 disconnected (power lost or link severed). Re-entering scan loop...")
                await self._cleanup_connection()
                await asyncio.sleep(1.5)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logging.exception("Exception in BLE run_loop: %s", e)
                await self._cleanup_connection()
                await asyncio.sleep(2.0)

    async def start(self):
        """Backward-compatibility alias."""
        return await self.run_loop()

    async def _connect_device(self, device):
        """Establishes connection, starts notifications, sends hello & auth."""
        def _on_ble_disconnect(client):
            print(f"BLE device disconnected callback from {getattr(client, 'address', 'device')}")
            self._trigger_disconnect()

        try:
            self.client = BleakClient(device, disconnected_callback=_on_ble_disconnect)
            # Use wait_for so connect can NEVER hang indefinitely in Windows Bluetooth stack
            await asyncio.wait_for(self.client.connect(), timeout=8.0)
            if not self.client.is_connected:
                print("BleakClient reports not connected after connect()")
                return False

            self.alive = True
            LINK["cur"] = self
            self.last_rx_time = time.time()
            print("BLE connected! Starting notifications...")

            await asyncio.wait_for(self.client.start_notify(CONTROL_CHAR_UUID, self._control_notify), timeout=5.0)
            print("Control notifications active. Starting periodic ping & sending hello...")

            if self._ping_task:
                self._ping_task.cancel()
            self._ping_task = asyncio.create_task(self._periodic_ping())

            # Send initial hello
            await self._send_json({"t": "hello", "id": "pc_companion", "fw": "1.1.0", "pair": 0})
            print("Hello sent successfully!")

            # Check if we have a paired device secret
            with CFG_LOCK:
                devices = dict(CFG.get("devices", {}))
            if devices:
                for did, sec_hex in devices.items():
                    self.device_id = did
                    self.key = bytes.fromhex(sec_hex)
                    break
                self.nonce = secrets.token_hex(16)
                print("Sending auth challenge 'ch'...")
                await self._send_json({"t": "ch", "n": self.nonce})

            return True
        except Exception as e:
            print(f"Connection setup failed: {e}")
            return False

    async def _send_json(self, obj: dict):
        if not self.client or not self.client.is_connected:
            return
        data = (json.dumps(obj, separators=(",", ":")) + "\n").encode()
        try:
            max_chunk = 128
            if hasattr(self.client, "mtu_size") and self.client.mtu_size:
                max_chunk = max(20, self.client.mtu_size - 3)
            if len(data) <= max_chunk:
                await self.client.write_gatt_char(CONTROL_CHAR_UUID, data, response=False)
            else:
                for i in range(0, len(data), max_chunk):
                    chunk = data[i:i + max_chunk]
                    await self.client.write_gatt_char(CONTROL_CHAR_UUID, chunk, response=False)
                    await asyncio.sleep(0.02)
        except Exception as ex:
            print("ERROR writing to BLE:", ex)
            if not self.client or not self.client.is_connected:
                self._trigger_disconnect()
            raise

    def send_json(self, obj: dict):
        # Thread-safe wrapper
        if self.client and self.client.is_connected and self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._send_json(obj), self._loop)

    async def _control_notify(self, sender, data: bytearray):
        self.last_rx_time = time.time()
        with CFG_LOCK:
            DEV["seen"] = time.time()
        try:
            msg = json.loads(data.decode())
            await self.handle_msg(msg)
        except Exception as e:
            logging.warning("Failed to parse control notify: %s", e)

    async def _audio_notify(self, sender, data: bytearray):
        pass

    async def handle_msg(self, msg: dict):
        t = msg.get("t")
        print("BLE RX msg type:", t, msg)
        if t == "hello":
            self.device_id = str(msg.get("id", ""))[:32]
            with CFG_LOCK:
                DEV["id"] = self.device_id
                DEV["connected"] = True
                DEV["seen"] = time.time()
            is_pairing = msg.get("pair", 0)
            if is_pairing and PAIR["code"]:
                await self._do_pair(PAIR["code"])
            else:
                with CFG_LOCK:
                    sec = CFG["devices"].get(self.device_id)
                    if not sec and len(CFG["devices"]) == 1:
                        sec = next(iter(CFG["devices"].values()))
                if sec:
                    self.key = bytes.fromhex(sec)
                    self.nonce = secrets.token_hex(16)
                    print("Sending auth challenge 'ch'...")
                    await self._send_json({"t": "ch", "n": self.nonce})
        elif t == "paired":
            PAIR["status"] = "Paired!"
            logging.info("Device paired successfully")
            print("Device paired successfully! Saving secret & starting auth...")
            did = self.device_id or DEV.get("id") or "esp32c3"
            if hasattr(self, "_temp_S"):
                with CFG_LOCK:
                    CFG["devices"] = {did: self._temp_S.hex()}
                    save_config()
                self.key = self._temp_S
                self.device_id = did
                self.nonce = secrets.token_hex(16)
                await self._send_json({"t": "ch", "n": self.nonce})
        elif t == "auth":
            session_n = self.nonce
            client_cn = str(msg.get("cn", ""))
            expected_h = hm(self.key, "dev" + session_n)
            if not hmac.compare_digest(expected_h, str(msg.get("h", ""))):
                logging.warning("device auth failed")
                print("Device auth failed signature mismatch")
                await self._send_json({"t": "err", "m": "Auth failed"})
                return
            pc_h = hm(self.key, "pc" + client_cn + session_n)
            await self._send_json({
                "t": "ok",
                "h": pc_h,
                "time": int(time.time()),
                "tz": tzoff()
            })
            print("Device authenticated successfully! Fully connected.")
            self.authenticated = True
            await self._send_json({"t": "set_enc_div", "div": 4})
            await self._send_json(device_cfg())
            if DIAL_MGR:
                try:
                    cur_mode = DIAL_MGR.modes[DIAL_MGR.mode_idx]["title"] if DIAL_MGR.modes else "Volume"
                    val = DIAL_MGR.volume_level if cur_mode == "Volume" else 50
                    txt = f"{val}%" if cur_mode in ("Volume", "Brightness") else cur_mode
                    await self._send_json({"t": "dial_sync", "mode": cur_mode, "val": val, "txt": txt})
                except Exception:
                    pass
            with CFG_LOCK:
                DEV["connected"] = True
                DEV["seen"] = time.time()
        elif t == "st":
            with CFG_LOCK:
                DEV["rssi"] = msg.get("rssi")
                DEV["dial_mode"] = msg.get("dial_mode", "Volume")
                DEV["dial_val"] = msg.get("dial_val", 50)
                if "battery" in msg:
                    DEV["battery"] = msg.get("battery")
                if "v_bat" in msg:
                    DEV["v_bat"] = msg.get("v_bat")
                DEV["seen"] = time.time()
        elif t == "rot":
            d = int(msg.get("d", 0))
            steps = int(msg.get("steps", 1))
            try:
                DIAL_WORK_QUEUE.put_nowait(("rot", (d, steps)))
            except Exception:
                pass
        elif t == "knob":
            ev = str(msg.get("ev", "click"))
            try:
                DIAL_WORK_QUEUE.put_nowait(("knob", (ev,)))
            except Exception:
                pass
        elif t == "game":
            d = str(msg.get("d", "")).lower()
            act = str(msg.get("a", "press")).lower()
            try:
                DIAL_WORK_QUEUE.put_nowait(("game", (d, act)))
            except Exception:
                pass
        elif t == "cfgack":
            with CFG_LOCK:
                DEV["cfg_ack"] = msg.get("v", 0)
        elif t == "cmd":
            try:
                seq, slot, cf = int(msg["seq"]), int(msg["slot"]), int(bool(msg.get("cf")))
            except (KeyError, ValueError, TypeError):
                return
            if not hmac.compare_digest(hm(self.key, f"{self.nonce}:{seq}:{slot}:{cf}"), str(msg.get("h", ""))):
                logging.warning("bad command signature")
                return
            if seq <= self.last_seq:
                return
            self.last_seq = seq
            # Execute command in a thread to avoid blocking BLE loop
            threading.Thread(target=self._run_cmd, args=(seq, slot, bool(cf)), daemon=True).start()
        elif t == "cancel":
            try:
                seq = int(msg["seq"])
            except (KeyError, ValueError, TypeError):
                return
            if hmac.compare_digest(hm(self.key, f"{self.nonce}:{seq}:cancel"), str(msg.get("h", ""))) and SHUTDOWN_PENDING["on"] and os.name == "nt":
                subprocess.run(["shutdown", "/a"], check=False, creationflags=0x08000000)
                SHUTDOWN_PENDING["on"] = False
                add_history("button", {"name": "Shutdown PC"}, "fail", "Cancelled by user", [])
        elif t == "pair":
            await self._handle_pair(msg)
        elif t == "err":
            logging.info("Device error: %s", msg.get("m"))

    async def _handle_pair(self, msg: dict):
        if PAIR.get("code"):
            await self._do_pair(PAIR["code"])

    def _run_cmd(self, seq: int, slot: int, confirmed: bool):
        with CFG_LOCK:
            s = json.loads(json.dumps(CFG["slots"][slot])) if 0 <= slot < 4 else None
        if not s or not s.get("enabled"):
            # send fail ack
            fut = asyncio.run_coroutine_threadsafe(self._send_ack(seq, "fail", "Disabled"), self._loop)
            return
        # send run ack
        fut = asyncio.run_coroutine_threadsafe(self._send_ack(seq, "run", "Started"), self._loop)
        # Execute
        st, msg, det, cx = execute(s, confirmed, lambda t: asyncio.run_coroutine_threadsafe(self._send_ack(seq, "run", t), self._loop))
        add_history("button", s, st, msg, det)
        # send final ack
        asyncio.run_coroutine_threadsafe(self._send_ack(seq, st, msg, **( {"cx": cx} if cx else {})), self._loop)

    async def _send_ack(self, seq: int, status: str, message: str, **extra):
        payload = {"t": "ack", "seq": seq, "s": status, "m": message[:20]}
        payload.update(extra)
        await self._send_json(payload)

    async def _periodic_ping(self):
        """Send a minimal ping every 5s to keep ESP32 fresh, and monitor connection health."""
        while self.client and self.client.is_connected and self.alive:
            try:
                # Check heartbeat: ESP32 sends "st" every 1s when authenticated
                if self.authenticated and (time.time() - self.last_rx_time > 8.0):
                    print(f"Heartbeat timeout: No message from ESP32 for {time.time() - self.last_rx_time:.1f}s.")
                    self._trigger_disconnect()
                    break

                await self._send_json({"t": "ping", "id": "pc_companion"})
            except Exception as e:
                print(f"Ping failed: {e}")
                self._trigger_disconnect()
                break
            await asyncio.sleep(5)

    # ------------------------------------------------------------------ pairing flow called from UI
    def start_pairing_process(self, code):
        """Called when user submits the pairing code."""
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._do_pair(code), self._loop)
        else:
            threading.Thread(target=lambda: asyncio.run(self._do_pair(code)), daemon=True).start()

    async def _do_pair(self, code):
        """Sends the pairing challenge to the ESP32."""
        logging.info("Starting pairing handshake with code %s", code)
        n, S = secrets.token_hex(8), secrets.token_bytes(32)
        self._temp_S = S  # Save temp secret so we can store it when 'paired' arrives
        K = hashlib.sha256((code + n).encode()).digest()

        # Send challenge
        await self._send_json({
            "t": "pair",
            "n": n,
            "e": bytes(a ^ b for a, b in zip(S, K)).hex(),
            "m": hmac.new(K, S + n.encode(), hashlib.sha256).hexdigest()
        })
        PAIR["status"] = "Handshake sent to device..."

    def set_pair_code(self, code: str):
        PAIR.update(code=code.strip(), exp=time.time() + 180, status="Waiting for the device to connect...")

    def cancel_pairing(self):
        PAIR.update(code=None, exp=0, status="")
        if self.alive:
            self._trigger_disconnect()


# Global BLE link object (single connection at a time)
BLE_LINK = BLELink()

def ble_thread_main():
    print("BLE thread main running...")
    """Runs the BLE event loop in a dedicated thread with auto-reconnect."""
    global BLE_LINK
    try:
        from bleak.backends.winrt.util import uninitialize_sta
        uninitialize_sta()
    except Exception:
        pass
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    BLE_LINK._loop = loop  # store for thread‑safe calls
    try:
        loop.run_until_complete(BLE_LINK.run_loop())
    except Exception as e:
        logging.exception("BLE thread error: %s", e)
    finally:
        BLE_LINK.stop()
        loop.close()

def start_ble_thread():
    print("Starting BLE thread...")
    t = threading.Thread(target=ble_thread_main, daemon=True)
    t.start()
    return t

def api_state():
    with CFG_LOCK:
        cfg = {"slots": CFG["slots"], "version": CFG["version"], "dial_modes": CFG.get("dial_modes", []), "dial_position": CFG.get("dial_position", {"preset": "top_center", "x": None, "y": 16})}
        paired = list(CFG["devices"])
    left = max(0, int(PAIR["exp"] - time.time())) if PAIR["code"] else 0
    busy = False
    try:
        busy = not EXEC.acquire(blocking=False)
        if not busy:
            EXEC.release()
    except Exception:
        pass
    modes_list = DIAL_MGR.modes if DIAL_MGR else CFG.get("dial_modes", [])
    dial_info = {
        "active_mode": DIAL_MGR.mode_idx if DIAL_MGR else 0,
        "modes": modes_list,
        "volume": DIAL_MGR.volume_level if DIAL_MGR else 50,
        "brightness": DIAL_MGR.brightness_level if DIAL_MGR else 70,
        "clipboard_count": len(DIAL_MGR.clipboard_history) if DIAL_MGR else 0,
        "dial_position": DIAL_MGR.dial_position if DIAL_MGR else CFG.get("dial_position", {"preset": "top_center", "x": None, "y": 16})
    }
    return {"config": cfg, "device": dict(DEV), "dial": dial_info, "history": HISTORY[-15:], "busy": busy,
            "paired": paired, "pair": {"active": bool(PAIR["code"]) and left > 0, "left": left, "status": PAIR["status"]}}

def extract_app_icon(path):
    if not path or not os.path.exists(path) or os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        import io, base64
        from PIL import Image

        gdi32 = ctypes.windll.gdi32
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32

        class SHFILEINFOW(ctypes.Structure):
            _fields_ = [
                ('hIcon', wintypes.HICON),
                ('iIcon', ctypes.c_int),
                ('dwAttributes', wintypes.DWORD),
                ('szDisplayName', wintypes.WCHAR * 260),
                ('szTypeName', wintypes.WCHAR * 80)
            ]

        class ICONINFO(ctypes.Structure):
            _fields_ = [
                ('fIcon', wintypes.BOOL),
                ('xHotspot', wintypes.DWORD),
                ('yHotspot', wintypes.DWORD),
                ('hbmMask', wintypes.HBITMAP),
                ('hbmColor', wintypes.HBITMAP),
            ]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ('biSize', wintypes.DWORD),
                ('biWidth', ctypes.c_long),
                ('biHeight', ctypes.c_long),
                ('biPlanes', wintypes.WORD),
                ('biBitCount', wintypes.WORD),
                ('biCompression', wintypes.DWORD),
                ('biSizeImage', wintypes.DWORD),
                ('biXPelsPerMeter', ctypes.c_long),
                ('biYPelsPerMeter', ctypes.c_long),
                ('biClrUsed', wintypes.DWORD),
                ('biClrImportant', wintypes.DWORD),
            ]

        user32.GetDC.argtypes = [wintypes.HWND]
        user32.GetDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user32.ReleaseDC.restype = ctypes.c_int
        gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]

        sfi = SHFILEINFOW()
        res = shell32.SHGetFileInfoW(path, 0, ctypes.byref(sfi), ctypes.sizeof(sfi), 0x000000100 | 0x000000000)
        if not res or not sfi.hIcon:
            return ""
        hIcon = sfi.hIcon
        try:
            icon_info = ICONINFO()
            if not user32.GetIconInfo(hIcon, ctypes.byref(icon_info)):
                return ""
            hdc = user32.GetDC(None)
            bih = BITMAPINFOHEADER()
            bih.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bih.biWidth = 32
            bih.biHeight = -32
            bih.biPlanes = 1
            bih.biBitCount = 32
            bih.biCompression = 0
            buf = ctypes.create_string_buffer(32 * 32 * 4)
            gdi32.GetDIBits(hdc, icon_info.hbmColor, 0, 32, ctypes.byref(buf), ctypes.byref(bih), 0)
            user32.ReleaseDC(None, hdc)
            gdi32.DeleteObject(icon_info.hbmColor)
            gdi32.DeleteObject(icon_info.hbmMask)
            img = Image.frombytes('RGBA', (32, 32), buf.raw, 'raw', 'BGRA')
            extrema = img.getextrema()
            if extrema[3][1] == 0:
                img = img.convert('RGB')
            bio = io.BytesIO()
            img.save(bio, format='PNG')
            return 'data:image/png;base64,' + base64.b64encode(bio.getvalue()).decode('ascii')
        finally:
            user32.DestroyIcon(hIcon)
    except Exception:
        return ""

def post_api(path, b):
    if path == "config":
        slots = [normalize_slot(s) for s in b.get("slots", [])]
        if len(slots) != 4:
            return 400, {"errors": ["Exactly four shortcuts are required"]}
        errs = []
        for i, s in enumerate(slots):
            errs += ["%s: %s" % (s["name"], e) for e in validate_slot(s)]
        if errs:
            return 400, {"errors": errs}
        with CFG_LOCK:
            CFG["slots"] = slots
            CFG["version"] += 1
            save_config()
        L = LINK["cur"]
        if L:
            push_cfg(L)
        return 200, {"ok": True, "version": CFG["version"], "pushed": bool(L)}
    if path == "dial_config":
        raw_modes = b.get("modes", [])
        if not isinstance(raw_modes, list) or not (4 <= len(raw_modes) <= 12):
            return 400, {"errors": ["Dial must have between 4 and 12 options"]}
        cleaned = []
        for i, m in enumerate(raw_modes):
            t = m.get("type", "tool")
            title = str(m.get("title", "")).strip()[:24]
            if not title:
                return 400, {"errors": [f"Option #{i+1} must have a title"]}
            raw_icon = str(m.get("icon", "⚙️")).strip() or "⚙️"
            if raw_icon in ("data", "data:", "data;", "data,"):
                raw_icon = "⚙️" if t != "app" else "🚀"
            if raw_icon.startswith("data:") or raw_icon.startswith("http://") or raw_icon.startswith("https://") or raw_icon.startswith("/") or (len(raw_icon) > 2 and raw_icon[1] == ":"):
                icon = raw_icon[:300000]
            else:
                icon = raw_icon[:16]
            color = str(m.get("color", "#007aff")).strip()[:20] or "#007aff"
            desc = str(m.get("desc", "")).strip()[:80]
            path_val = clean_path(m.get("path", "")) if t in ("app", "folder") else ""
            if t == "app" and path_val and (icon in ("🚀", "⚙️", "data") or not icon):
                try:
                    extracted = extract_app_icon(path_val)
                    if extracted:
                        icon = extracted
                except Exception:
                    pass
            url_val = str(m.get("url", "")).strip()[:2000] if t in ("website", "url") else ""
            if t in ("website", "url"):
                if url_val and "://" not in url_val and not url_val.startswith(("http://", "https://")):
                    url_val = "https://" + url_val
                e = check_url(url_val)
                if e:
                    return 400, {"errors": [f"Option '{title}': {e}"]}
            elif t in ("app", "folder"):
                e = check_path(path_val, kind=t)
                if e:
                    return 400, {"errors": [f"Option '{title}': {e}"]}
            action_val = str(m.get("action", "")).strip()[:50]
            try:
                slot_val = int(m.get("slot", 0)) if m.get("slot") is not None else None
            except (ValueError, TypeError):
                slot_val = None
            mid = str(m.get("id") or ("dial_%d" % i))
            if slot_val is None and mid.startswith("shortcut_"):
                try:
                    slot_val = int(mid.split("_")[1])
                except (IndexError, ValueError):
                    pass
            if slot_val is None and t == "shortcut":
                t_lower = title.lower()
                if "min" in t_lower:
                    slot_val = 1
                elif "close" in t_lower:
                    slot_val = 2
                elif "shut" in t_lower:
                    slot_val = 3
                else:
                    slot_val = 0
            if not action_val and mid.startswith("win_"):
                try:
                    action_val = mid.split("_")[1]
                except IndexError:
                    pass
            if not action_val and t == "windows":
                action_val = "close_all" if "close" in title.lower() else "minimize_all"

            cleaned.append({
                "id": mid,
                "type": t,
                "title": title,
                "icon": icon,
                "color": color,
                "desc": desc,
                "path": path_val,
                "args": str(m.get("args", "")).strip()[:500],
                "url": url_val,
                "action": action_val or "",
                "slot": int(slot_val if slot_val is not None else 0)
            })
        with CFG_LOCK:
            CFG["dial_modes"] = cleaned
            save_config()
        if DIAL_MGR:
            DIAL_MGR.set_modes(cleaned)
        return 200, {"ok": True, "modes": cleaned}
    if path == "test":
        s = normalize_slot(b.get("slot", {}))
        errs = validate_slot(s, force=True)
        if errs:
            return 400, {"errors": errs}
        s["enabled"] = True
        if EXEC.locked():
            return 409, {"errors": ["Another action is still running"]}
        def job():
            st, m, d, _ = execute(s, bool(b.get("confirm")), lambda t: None)
            add_history("ui-test", s, st, m, d)
        threading.Thread(target=job, daemon=True).start()
        return 200, {"started": True}
    if path == "pair":
        code = str(b.get("code", "")).strip()
        if not (code.isdigit() and len(code) == 6):
            return 400, {"errors": ["Enter the 6-digit code shown on the device"]}
        PAIR.update(code=code, exp=time.time() + 180, status="Waiting for the device to connect...")

        # Trigger handshake if BLE is already connected
        if BLE_LINK and BLE_LINK.client and BLE_LINK.client.is_connected and BLE_LINK._loop and BLE_LINK._loop.is_running():
            asyncio.run_coroutine_threadsafe(BLE_LINK._do_pair(code), BLE_LINK._loop)

        return 200, {"ok": True}
    if path == "unpair":
        with CFG_LOCK:
            CFG["devices"] = {}
            save_config()
        if LINK["cur"]:
            LINK["cur"].close()
        return 200, {"ok": True}
    if path == "dial":
        act = b.get("act", "")
        if act == "rot":
            d = int(b.get("d", 1))
            if DIAL_MGR:
                DIAL_MGR.on_rotate(d)
            return 200, {"ok": True}
        if act == "knob":
            ev = b.get("ev", "click")
            if DIAL_MGR:
                DIAL_MGR.on_knob(ev)
            return 200, {"ok": True}
        if act == "mode":
            idx = int(b.get("idx", 0))
            if DIAL_MGR and 0 <= idx < len(DIAL_MGR.modes):
                DIAL_MGR.mode_idx = idx
                DIAL_MGR.state = STATE_ADJUST
                DIAL_MGR.show_hud()
                DIAL_MGR._reset_idle_timer(4.0)
                cur = DIAL_MGR.modes[idx]
                DIAL_MGR.broadcast({"event": "select_mode", "mode": idx, "state": STATE_ADJUST})
                DIAL_MGR.sync_to_device(cur["title"], 50, cur["title"])
            return 200, {"ok": True}
        if act == "set_vol":
            val = int(b.get("val", 50))
            if DIAL_MGR:
                DIAL_MGR.set_volume(val)
            return 200, {"ok": True, "val": val}
        if act == "enc_div":
            div = int(b.get("div", 2))
            if DIAL_MGR and DIAL_MGR.ble_send:
                DIAL_MGR.ble_send({"t": "set_enc_div", "div": div})
            return 200, {"ok": True, "div": div}
        if act == "test":
            idx = int(b.get("idx", 0))
            if DIAL_MGR and 0 <= idx < len(DIAL_MGR.modes):
                cur = DIAL_MGR.modes[idx]
                DIAL_MGR._launch_custom_item(cur)
                return 200, {"ok": True}
            return 400, {"errors": ["Invalid dial mode index"]}
    if path == "dial_position":
        pos = b if isinstance(b, dict) else {}
        preset = pos.get("preset", "top_center")
        cx = pos.get("x")
        cy = pos.get("y")
        clean_pos = {
            "preset": preset,
            "x": int(cx) if cx is not None else None,
            "y": int(cy) if cy is not None else None
        }
        with CFG_LOCK:
            CFG["dial_position"] = clean_pos
            save_config()
        if DIAL_MGR:
            DIAL_MGR.set_position(clean_pos)
            DIAL_MGR.broadcast({"event": "position_update", "dial_position": clean_pos})
        return 200, {"ok": True, "dial_position": clean_pos}
    if path == "dial_keepalive":
        if DIAL_MGR and DIAL_MGR.state != STATE_SCROLL:
            DIAL_MGR._reset_idle_timer(4.0)
        return 200, {"ok": True}
    if path == "open_hud":
        if DIAL_MGR:
            DIAL_MGR.state = STATE_SELECT
            DIAL_MGR.ensure_hud_window(show=True)
            DIAL_MGR.show_hud()
            DIAL_MGR._reset_idle_timer(8.0)
            DIAL_MGR.broadcast({"event": "open", "state": STATE_SELECT})
        return 200, {"ok": True}
    if path == "browse":
        mode = b.get("mode") or b.get("kind")
        try:
            import tkinter
            from tkinter import filedialog
            r = tkinter.Tk(); r.withdraw(); r.attributes("-topmost", True)
            if mode == "folder":
                p = filedialog.askdirectory(title="Select folder")
            elif mode == "image":
                p = filedialog.askopenfilename(
                    title="Select Icon Image",
                    filetypes=[("Image Files", "*.png *.jpg *.jpeg *.ico *.svg *.webp *.bmp *.gif"), ("All Files (*.*)", "*.*")]
                )
            else:
                p = filedialog.askopenfilename(
                    title="Select application or file",
                    filetypes=[("Applications & Files", "*.exe *.lnk *.*"), ("Executables (*.exe)", "*.exe"), ("Shortcuts (*.lnk)", "*.lnk"), ("All Files (*.*)", "*.*")]
                )
            r.destroy()
            norm = os.path.normpath(p) if p else ""
            auto_icon = extract_app_icon(norm) if norm else ""
            return 200, {"path": norm, "icon": auto_icon}
        except Exception as ex:  # noqa: BLE001
            return 500, {"errors": ["File dialog unavailable: %s" % ex]}
    if path == "extract_icon":
        app_path = clean_path(b.get("path", ""))
        extracted = extract_app_icon(app_path)
        return 200, {"ok": bool(extracted), "icon": extracted}
    return 404, {"errors": ["Unknown endpoint"]}

# ------------------------------------------------------------------ HTTP request handlers (unchanged)
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _guard(self):
        host = self.headers.get("Host", "").rsplit(":", 1)[0].strip("[]")
        return host in ("127.0.0.1", "localhost")
    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if not self._guard():
            return self._send(403, {"errors": ["forbidden"]})
        clean_path = self.path.split("?")[0]
        if clean_path in ("/", "/index.html"):
            with open(os.path.join(HERE, "ui.html"), "r", encoding="utf-8") as fh:
                html = fh.read().replace("__TOKEN__", CFG["ui_token"])
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if clean_path == "/api/icon":
            path_param = urllib.parse.unquote(self.path.split("?path=", 1)[1]) if "?path=" in self.path else ""
            if os.path.isfile(path_param):
                ext = os.path.splitext(path_param)[1].lower()
                mime = "image/png" if ext == ".png" else "image/jpeg" if ext in (".jpg", ".jpeg") else "image/x-icon" if ext == ".ico" else "image/svg+xml" if ext == ".svg" else "image/webp" if ext == ".webp" else "application/octet-stream"
                try:
                    with open(path_param, "rb") as f:
                        return self._send(200, f.read(), mime)
                except Exception:
                    pass
            return self._send(404, b"Not found", "text/plain")
        if clean_path == "/api/dial_position":
            return self._send(200, {
                "position": CFG.get("dial_position", {"preset": "top_center", "x": None, "y": 16}),
                "screen": {
                    "width": user32.GetSystemMetrics(0),
                    "height": user32.GetSystemMetrics(1)
                }
            })
        if clean_path in ("/hud", "/hud.html"):
            hud_path = os.path.join(HERE, "hud.html")
            if os.path.exists(hud_path):
                with open(hud_path, "r", encoding="utf-8") as fh:
                    html = fh.read().replace("__TOKEN__", CFG["ui_token"])
                return self._send(200, html.encode(), "text/html; charset=utf-8")
        if self.path.startswith("/api/dial_events"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            import queue
            q = queue.Queue(maxsize=40)
            with SSE_LOCK:
                SSE_QUEUES.append(q)
            try:
                if DIAL_MGR:
                    init_data = DIAL_MGR.get_state_dict()
                    self.wfile.write(f"data: {json.dumps(init_data)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                while True:
                    msg = q.get()
                    self.wfile.write(msg)
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                with SSE_LOCK:
                    if q in SSE_QUEUES:
                        SSE_QUEUES.remove(q)
            return
        if self.path == "/api/state" and hmac.compare_digest(self.headers.get("X-Token", ""), CFG["ui_token"]):
            return self._send(200, api_state())
        self._send(404, {"errors": ["not found"]})
    def do_POST(self):
        is_dial_endpoint = self.path in ("/api/dial_position", "/api/dial_keepalive", "/api/open_hud", "/api/dial")
        token_ok = hmac.compare_digest(self.headers.get("X-Token", ""), CFG["ui_token"])
        is_localhost = self.client_address[0] in ("127.0.0.1", "::1", "localhost")
        if not self._guard() or (not token_ok and not (is_dial_endpoint and is_localhost)):
            return self._send(403, {"errors": ["forbidden - reload the page"]})
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n > 5000000:
                return self._send(413, {"errors": ["too large"]})
            body = json.loads(self.rfile.read(n) or b"{}")
            code, res = post_api(self.path[len("/api/"):], body if isinstance(body, dict) else {})
        except Exception as ex:  # noqa: BLE001
            logging.exception("api error")
            code, res = 500, {"errors": [str(ex)]}
        self._send(code, res)

def main():
    print("Controller main starting...")
    global CFG
    HERE = os.path.dirname(os.path.abspath(__file__))
    DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "PCController")
    os.makedirs(DATA, exist_ok=True)
    global CFG_FILE
    CFG_FILE = os.path.join(DATA, "config.json")
    CFG = load_config()
    save_config()
    # Start Dial Manager (EC11 HUD & Actions with SSE)
    global DIAL_MGR
    DIAL_MGR = DialManager(
        ble_send_fn=lambda obj: BLE_LINK.send_json(obj) if BLE_LINK else None,
        sse_broadcast_fn=broadcast_dial,
        modes=CFG.get("dial_modes"),
        launch_fn=launch,
        dial_position=CFG.get("dial_position")
    )
    # Start BLE thread
    start_ble_thread()
    # Start HTTP server for UI
    url = "http://127.0.0.1:%d/" % UI_PORT
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", UI_PORT), H)
        print(f"HTTP Server listening on http://127.0.0.1:{UI_PORT}")
    except OSError as err:
        print(f"HTTPServer bind error: {err}")
        if "--open" in sys.argv:
            webbrowser.open(url)
        return
    logging.info("controller started")
    # Preload the transparent floating HUD in the background now that HTTP server is listening
    if DIAL_MGR:
        threading.Timer(0.8, lambda: DIAL_MGR.ensure_hud_window(show=False)).start()
    if "--open" in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()