#!/usr/bin/env python3
"""On-Screen Radial Dial Overlay & Dial Manager.

Workflow:
- STATE_SCROLL (0): Default. Turning knob scrolls (mouse wheel scroll up/down).
- STATE_SELECT (1): Click once to open Full Dial. Turning knob selects the tool.
- STATE_ADJUST (2): Click to lock in. Turning knob increases / decreases value.
- Idle timeout or click returns to STATE_SCROLL.
"""

import os
import sys
import time
import math
import ctypes
import threading
import subprocess

from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# Configure 64-bit safe Win32 user32 function signatures
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND

user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL

user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL

user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetWindowPos.restype = wintypes.BOOL

user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t

user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t

user32.OpenClipboard.argtypes = [ctypes.c_void_p]
user32.OpenClipboard.restype = ctypes.c_bool
user32.CloseClipboard.restype = ctypes.c_bool
user32.GetClipboardData.argtypes = [ctypes.c_uint]
user32.GetClipboardData.restype = ctypes.c_void_p
user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
user32.SetClipboardData.restype = ctypes.c_void_p
user32.EmptyClipboard.restype = ctypes.c_bool

kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
kernel32.GlobalUnlock.restype = ctypes.c_bool
kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = ctypes.c_void_p

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

HWND_TOPMOST = wintypes.HWND(-1)
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_FRAMECHANGED = 0x0020

# Virtual key codes
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_SPACE = 0x20
VK_PRIOR = 0x21    # Page Up
VK_NEXT = 0x22     # Page Down
VK_UP = 0x26       # Up Arrow
VK_DOWN = 0x28     # Down Arrow
VK_TAB = 0x09      # Tab
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_OEM_PLUS = 0xBB   # '+' / '=' key (Universal Zoom In)
VK_OEM_MINUS = 0xBD  # '-' / '_' key (Universal Zoom Out)
VK_0 = 0x30          # '0' key (Reset Zoom)

KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_WHEEL = 0x0800

def _key_down(vk):
    scan = user32.MapVirtualKeyW(vk, 0)
    user32.keybd_event(vk, scan, 0, 0)

def _key_up(vk):
    scan = user32.MapVirtualKeyW(vk, 0)
    user32.keybd_event(vk, scan, KEYEVENTF_KEYUP, 0)

def _key_press(vk, hold=0.03):
    _key_down(vk)
    time.sleep(hold)
    _key_up(vk)

def _key_combo(mod_vk, key_char_or_vk, hold=0.035):
    vk = ord(key_char_or_vk.upper()) if isinstance(key_char_or_vk, str) else key_char_or_vk
    if mod_vk:
        _key_down(mod_vk)
        time.sleep(0.02)
    _key_down(vk)
    time.sleep(hold)
    _key_up(vk)
    time.sleep(0.015)
    if mod_vk:
        _key_up(mod_vk)
    time.sleep(0.01)

def switch_browser_tab(direction):
    """Switch browser tab: direction > 0 for Next Tab (Ctrl+Tab), direction < 0 for Prev Tab (Ctrl+Shift+Tab)."""
    _key_down(VK_CONTROL)
    time.sleep(0.025)
    if direction < 0:
        _key_down(VK_SHIFT)
        time.sleep(0.015)
    _key_down(VK_TAB)
    time.sleep(0.035)
    _key_up(VK_TAB)
    time.sleep(0.02)
    if direction < 0:
        _key_up(VK_SHIFT)
        time.sleep(0.015)
    _key_up(VK_CONTROL)
    time.sleep(0.015)

def perform_zoom(direction, steps=1):
    """Reliable zoom: sends Ctrl + Plus / Ctrl + Minus with scan codes AND mouse wheel with Ctrl held."""
    _key_down(VK_CONTROL)
    time.sleep(0.02)
    # 1. Keyboard zoom (universal across Chrome, Edge, Firefox, VS Code, Word, Excel, Acrobat)
    vk = VK_OEM_PLUS if direction > 0 else VK_OEM_MINUS
    for _ in range(steps):
        _key_down(vk)
        time.sleep(0.025)
        _key_up(vk)
        time.sleep(0.015)
    # 2. Also send mouse wheel while Ctrl is held (for maps, canvas, CAD, image viewers)
    wheel_delta = 120 * direction * steps
    user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, wheel_delta, 0)
    time.sleep(0.03)
    _key_up(VK_CONTROL)
    time.sleep(0.015)

def send_close_tab():
    """Close active browser tab (Ctrl+W)."""
    _key_combo(VK_CONTROL, 'w')

def _mouse_wheel(delta, ctrl=False):
    if ctrl:
        _key_down(VK_CONTROL)
        time.sleep(0.02)
    user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, delta, 0)
    if ctrl:
        time.sleep(0.03)
        _key_up(VK_CONTROL)
        time.sleep(0.01)

# Real Windows Master Volume Helpers (Synchronized with Windows Mixer)
def get_windows_volume():
    """Returns (volume_int_0_100, is_muted_bool)."""
    co_init = False
    try:
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            co_init = True
        except Exception:
            try:
                comtypes.CoInitialize()
                co_init = True
            except Exception:
                pass
        import pycaw.pycaw as p
        spk = p.AudioUtilities.GetSpeakers()
        if spk and spk.EndpointVolume:
            ep = spk.EndpointVolume
            vol = int(round(ep.GetMasterVolumeLevelScalar() * 100))
            mute = bool(ep.GetMute())
            return vol, mute
    except Exception:
        pass
    finally:
        if co_init:
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass
    return None, None

def set_windows_volume(target_pct):
    """Sets Windows master volume directly to target_pct (0..100)."""
    target_pct = max(0, min(100, int(target_pct)))
    co_init = False
    try:
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            co_init = True
        except Exception:
            try:
                comtypes.CoInitialize()
                co_init = True
            except Exception:
                pass
        import pycaw.pycaw as p
        spk = p.AudioUtilities.GetSpeakers()
        if spk and spk.EndpointVolume:
            ep = spk.EndpointVolume
            ep.SetMasterVolumeLevelScalar(target_pct / 100.0, None)
            if target_pct > 0 and ep.GetMute():
                ep.SetMute(0, None)
            vol = int(round(ep.GetMasterVolumeLevelScalar() * 100))
            mute = bool(ep.GetMute())
            return vol, mute
    except Exception:
        pass
    finally:
        if co_init:
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass
    return target_pct, False

def toggle_windows_mute():
    """Toggles Windows master mute state."""
    co_init = False
    try:
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            co_init = True
        except Exception:
            try:
                comtypes.CoInitialize()
                co_init = True
            except Exception:
                pass
        import pycaw.pycaw as p
        spk = p.AudioUtilities.GetSpeakers()
        if spk and spk.EndpointVolume:
            ep = spk.EndpointVolume
            new_mute = not bool(ep.GetMute())
            ep.SetMute(int(new_mute), None)
            vol = int(round(ep.GetMasterVolumeLevelScalar() * 100))
            return vol, new_mute
    except Exception:
        pass
    finally:
        if co_init:
            try:
                import comtypes
                comtypes.CoUninitialize()
            except Exception:
                pass
    _key_press(VK_VOLUME_MUTE)
    return 50, False

def find_browser_exe():
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    import shutil
    for name in ("msedge.exe", "msedge", "chrome.exe", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None

# Dial States
STATE_SCROLL = 0  # Normal wheel scroll
STATE_SELECT = 1  # Full Dial HUD open (select tool)
STATE_ADJUST = 2  # Active tool increase / decrease

# Preset Library of Built-in Tools
BUILTIN_TOOLS = {
    "volume": {
        "id": "volume",
        "type": "tool",
        "title": "Volume Mixer",
        "icon": "🔊",
        "color": "#007aff",
        "desc": "Master volume up / down, click to mute"
    },
    "brightness": {
        "id": "brightness",
        "type": "tool",
        "title": "Brightness",
        "icon": "☀️",
        "color": "#ff9500",
        "desc": "Monitor brightness adjustment"
    },
    "social": {
        "id": "social",
        "type": "tool",
        "title": "Reels / Shorts",
        "icon": "📱",
        "color": "#af52de",
        "desc": "Jump next / previous video on Insta/YT/TikTok"
    },
    "media": {
        "id": "media",
        "type": "tool",
        "title": "Media Controls",
        "icon": "🎵",
        "color": "#ff2d55",
        "desc": "Next / Prev track, click to Play/Pause"
    },
    "clipboard": {
        "id": "clipboard",
        "type": "tool",
        "title": "Clipboard Paste",
        "icon": "📋",
        "color": "#34c759",
        "desc": "Cycle recent copied snippets, click to paste"
    },
    "undo": {
        "id": "undo",
        "type": "tool",
        "title": "Undo / Redo",
        "icon": "↩️",
        "color": "#32ade6",
        "desc": "Turn CCW for Undo, CW for Redo, click to save"
    },
    "zoom": {
        "id": "zoom",
        "type": "tool",
        "title": "Zoom & Scrub",
        "icon": "🔍",
        "color": "#5856d6",
        "desc": "Precision zoom in / out with Ctrl+Wheel"
    },
    "tabs": {
        "id": "tabs",
        "type": "tool",
        "title": "Browser Tabs",
        "icon": "📑",
        "color": "#e056fd",
        "desc": "Turn to switch tabs (Ctrl+Tab), click to close tab"
    }
}

DEFAULT_MODES = [
    BUILTIN_TOOLS["volume"],
    BUILTIN_TOOLS["brightness"],
    BUILTIN_TOOLS["social"],
    BUILTIN_TOOLS["media"],
    BUILTIN_TOOLS["clipboard"],
    BUILTIN_TOOLS["undo"]
]

# Backward compatibility reference
MODES = DEFAULT_MODES

class DialManager:
    def __init__(self, ble_send_fn=None, sse_broadcast_fn=None, modes=None, launch_fn=None, dial_position=None):
        self.ble_send = ble_send_fn
        self.sse_broadcast = sse_broadcast_fn
        self.launch_fn = launch_fn
        self.modes = self._clean_modes(modes)
        self.dial_position = dial_position or {"preset": "top_center"}
        self.state = STATE_SCROLL
        self.mode_idx = 0
        vol, mute = get_windows_volume()
        self.volume_level = vol if vol is not None else 50
        self.is_muted = mute if mute is not None else False
        self.brightness_level = 70
        self.zoom_level = 100
        self.clipboard_history = []
        self.clip_idx = 0
        self._idle_timer = None
        self._timer_lock = threading.Lock()
        self._last_rot_time = 0
        self.hud_process = None
        self._hide_timer = None

        self._start_clipboard_monitor()

    def _clean_modes(self, raw_modes):
        if not raw_modes or not isinstance(raw_modes, list) or len(raw_modes) < 4:
            return [dict(m) for m in DEFAULT_MODES]
        cleaned = []
        for m in raw_modes[:12]:
            if not isinstance(m, dict):
                continue
            mid = str(m.get("id") or ("mode_%d" % len(cleaned)))
            t = str(m.get("type") or "tool")
            title = str(m.get("title") or "Tool")[:24]
            try:
                s_val = int(m.get("slot", 0)) if m.get("slot") is not None else None
            except (ValueError, TypeError):
                s_val = None
            if s_val is None and mid.startswith("shortcut_"):
                try:
                    s_val = int(mid.split("_")[1])
                except (IndexError, ValueError):
                    pass
            if s_val is None and t == "shortcut":
                t_lower = title.lower()
                if "min" in t_lower:
                    s_val = 1
                elif "close" in t_lower:
                    s_val = 2
                elif "shut" in t_lower:
                    s_val = 3
                else:
                    s_val = 0
            a_val = str(m.get("action") or "").strip()
            if not a_val and mid.startswith("win_"):
                try:
                    a_val = mid.split("_")[1]
                except IndexError:
                    pass
            if not a_val and t == "windows":
                a_val = "close_all" if "close" in title.lower() else "minimize_all"

            raw_icon = str(m.get("icon") or "⚙️").strip()
            if raw_icon in ("data", "data:", "data;", "data,"):
                raw_icon = "⚙️" if t != "app" else "🚀"
            if raw_icon.startswith("data:") or raw_icon.startswith("http://") or raw_icon.startswith("https://") or raw_icon.startswith("/") or (len(raw_icon) > 2 and raw_icon[1] == ":"):
                cleaned_icon = raw_icon[:300000]
            else:
                cleaned_icon = raw_icon[:16]

            u_val = str(m.get("url") or (m.get("path") if t in ("website", "url") else "") or "").strip()
            if t in ("website", "url") and u_val and "://" not in u_val and not u_val.startswith(("http://", "https://")):
                u_val = "https://" + u_val

            cleaned.append({
                "id": mid,
                "type": t,
                "title": title,
                "icon": cleaned_icon or "⚙️",
                "color": str(m.get("color") or "#007aff")[:20],
                "desc": str(m.get("desc") or "")[:80],
                "path": str(m.get("path") or ""),
                "args": str(m.get("args") or ""),
                "url": u_val,
                "action": a_val or "",
                "slot": int(s_val if s_val is not None else 0)
            })
        if len(cleaned) < 4:
            return [dict(m) for m in DEFAULT_MODES]
        return cleaned

    def set_modes(self, new_modes):
        """Update dial modes (min 4, max 12) and broadcast to HUD & UI."""
        self.modes = self._clean_modes(new_modes)
        self.mode_idx = min(self.mode_idx, len(self.modes) - 1)
        cur = self.modes[self.mode_idx]
        self.broadcast({"event": "modes_updated", "modes": self.modes})
        self.sync_to_device(cur["title"], 50, cur["title"])
        return self.modes

    def set_ble_send(self, fn):
        self.ble_send = fn

    def set_sse_broadcast(self, fn):
        self.sse_broadcast = fn

    def get_state_dict(self):
        # Refresh real volume so HUD and companion are always 100% in sync with Windows
        vol, mute = get_windows_volume()
        if vol is not None:
            self.volume_level = vol
            self.is_muted = mute
        if not self.modes:
            self.modes = [dict(m) for m in DEFAULT_MODES]
        self.mode_idx = min(max(0, self.mode_idx), len(self.modes) - 1)
        cur = self.modes[self.mode_idx]
        val_str = f"{self.volume_level}%" if cur["id"] == "volume" else (
            f"{self.brightness_level}%" if cur["id"] == "brightness" else (
                f"{self.zoom_level}%" if cur["id"] == "zoom" else "Ready"
            )
        )
        return {
            "state": self.state,
            "mode": self.mode_idx,
            "modes": self.modes,
            "mode_id": cur["id"],
            "type": cur.get("type", "tool"),
            "title": cur["title"],
            "icon": cur["icon"],
            "color": cur.get("color", "#007aff"),
            "desc": cur.get("desc", ""),
            "val_str": val_str,
            "volume": self.volume_level,
            "brightness": self.brightness_level,
            "clipboard": self.clipboard_history[:10],
            "clip_idx": self.clip_idx,
            "dial_position": self.dial_position
        }

    def broadcast(self, extra=None):
        if self.sse_broadcast:
            d = self.get_state_dict()
            if extra:
                d.update(extra)
            self.sse_broadcast(d)

    def sync_to_device(self, mode_title, val_int, text_str):
        if self.ble_send:
            try:
                self.ble_send({
                    "t": "dial_sync",
                    "mode": mode_title,
                    "val": int(val_int),
                    "txt": str(text_str)
                })
            except Exception:
                pass

    def _reset_idle_timer(self, timeout=1.4):
        """Auto-hide HUD and return to scroll mode after quick inactivity timeout."""
        with self._timer_lock:
            if self._idle_timer:
                self._idle_timer.cancel()
            def back_to_scroll():
                self.state = STATE_SCROLL
                self.hide_hud()
                self.broadcast({"event": "timeout_to_scroll"})
                self.sync_to_device("Scroll", 50, "Ready")
            self._idle_timer = threading.Timer(timeout, back_to_scroll)
            self._idle_timer.daemon = True
            self._idle_timer.start()

    # ------------------ Clipboard Monitor ------------------
    def _start_clipboard_monitor(self):
        def monitor():
            last_text = ""
            CF_UNICODETEXT = 13
            while True:
                time.sleep(0.4)
                try:
                    if user32.OpenClipboard(None):
                        try:
                            h_clip = user32.GetClipboardData(CF_UNICODETEXT)
                            if h_clip:
                                p_data = kernel32.GlobalLock(h_clip)
                                if p_data:
                                    try:
                                        text = ctypes.wstring_at(p_data)
                                        if text and text.strip() and text != last_text:
                                            last_text = text
                                            s = text.strip()
                                            if s in self.clipboard_history:
                                                self.clipboard_history.remove(s)
                                            self.clipboard_history.insert(0, s)
                                            del self.clipboard_history[15:]
                                            self.broadcast({"event": "clip_update"})
                                    finally:
                                        kernel32.GlobalUnlock(h_clip)
                        finally:
                            user32.CloseClipboard()
                except Exception:
                    pass
        threading.Thread(target=monitor, daemon=True).start()

    def _paste_text(self, text):
        """Copies text to clipboard and triggers Ctrl+V."""
        try:
            CF_UNICODETEXT = 13
            GMEM_MOVEABLE = 0x0002
            buf = (text + '\0').encode('utf-16-le')
            h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(buf))
            if h_mem:
                p_mem = kernel32.GlobalLock(h_mem)
                if p_mem:
                    ctypes.memmove(p_mem, buf, len(buf))
                    kernel32.GlobalUnlock(h_mem)
                    if user32.OpenClipboard(None):
                        try:
                            user32.EmptyClipboard()
                            user32.SetClipboardData(CF_UNICODETEXT, h_mem)
                        finally:
                            user32.CloseClipboard()
                        time.sleep(0.05)
                        _key_combo(VK_CONTROL, 'v')
        except Exception as e:
            print("Paste failed:", e)

    def _set_windows_brightness(self, pct):
        try:
            cmd = f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {int(pct)})"
            subprocess.Popen(["powershell", "-NoProfile", "-Command", cmd],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
        except Exception:
            pass

    def _launch_custom_item(self, cur):
        type_ = cur.get("type")
        if type_ in ("app", "folder"):
            val = cur.get("path")
        elif type_ == "windows":
            val = cur.get("action")
            if not val and str(cur.get("id", "")).startswith("win_"):
                try:
                    val = cur.get("id").split("_")[1]
                except IndexError:
                    val = "minimize_all"
            if not val:
                val = "close_all" if "close" in str(cur.get("title", "")).lower() else "minimize_all"
        elif type_ == "shortcut":
            val = cur.get("slot")
            if val is None and str(cur.get("id", "")).startswith("shortcut_"):
                try:
                    val = int(cur.get("id").split("_")[1])
                except (IndexError, ValueError):
                    pass
            if val is None:
                t_lower = str(cur.get("title", "")).lower()
                if "min" in t_lower:
                    val = 1
                elif "close" in t_lower:
                    val = 2
                elif "shut" in t_lower:
                    val = 3
                else:
                    val = 0
            val = int(val)
        elif type_ in ("website", "url"):
            val = cur.get("url") or cur.get("path") or ""
        else:
            val = cur.get("url") or cur.get("path") or ""

        if type_ in ("website", "url"):
            val = str(val or "").strip()
            if val and "://" not in val and not val.startswith(("http://", "https://")):
                val = "https://" + val

        title = cur.get("title", type_)
        ok, msg = False, "Failed"
        if self.launch_fn:
            ok, msg = self.launch_fn(type_, val, cur.get("args", ""))
        else:
            if type_ in ("website", "url") and val:
                try:
                    if os.name == "nt":
                        try:
                            os.startfile(val)
                            ok, msg = True, "Opened in browser"
                        except Exception:
                            import webbrowser
                            ok = bool(webbrowser.open(val))
                            msg = "Opened in browser" if ok else "Failed to open browser"
                    else:
                        import webbrowser
                        ok = bool(webbrowser.open(val))
                        msg = "Opened in browser" if ok else "Failed to open browser"
                except Exception as ex:
                    ok, msg = False, str(ex)

        self.broadcast({"event": "launch", "title": title, "ok": ok, "msg": msg})
        self.sync_to_device(title[:10], 100, "Done" if ok else "Error")
        self.state = STATE_SCROLL
        threading.Timer(0.7, self.hide_hud).start()
        threading.Timer(0.7, lambda: self.broadcast({"event": "close"})).start()

    # ------------------ Dial Event Handlers ------------------
    def on_rotate(self, direction, steps=1):
        """Called when EC11 rotates (+1 = CW, -1 = CCW)."""
        # 1. DEFAULT: STATE_SCROLL -> Natural mouse wheel scroll
        if self.state == STATE_SCROLL:
            wheel_delta = -direction * 120 * steps
            _mouse_wheel(wheel_delta)
            self.broadcast({"event": "scroll", "dir": direction, "steps": steps})
            self.sync_to_device("Scroll", 50, "Down" if direction > 0 else "Up")
            return

        # 2. STATE_SELECT: Rotating selects among the modes (1 detent = 1 option, min 4 max 12)
        if self.state == STATE_SELECT:
            self.show_hud()
            self._reset_idle_timer(2.5)
            now = time.time()
            if now - self._last_rot_time < 0.08:
                return
            self._last_rot_time = now
            self.mode_idx = (self.mode_idx + direction) % len(self.modes)
            cur = self.modes[self.mode_idx]
            self.broadcast({"event": "select_mode", "mode": self.mode_idx})
            self.sync_to_device(cur["title"], 50, cur["title"])
            return

        # 3. STATE_ADJUST: Rotating increases or decreases active tool
        if self.state == STATE_ADJUST:
            self.show_hud()
            self._reset_idle_timer(3.0)
            cur = self.modes[self.mode_idx]
            mode = cur.get("id")
            type_ = cur.get("type", "tool")

            if mode == "volume":
                vol, _ = get_windows_volume()
                if vol is not None:
                    self.volume_level = vol
                step = 2 * steps
                target = min(100, max(0, self.volume_level + (direction * step)))
                actual, is_muted = set_windows_volume(target)
                self.volume_level = actual
                self.is_muted = is_muted
                txt = f"{self.volume_level}%"
                self.broadcast({"event": "adjust", "val": self.volume_level, "txt": txt, "volume": self.volume_level})
                self.sync_to_device("Volume", self.volume_level, txt)

            elif mode == "brightness":
                step = 5 * steps
                self.brightness_level = min(100, max(0, self.brightness_level + (direction * step)))
                self._set_windows_brightness(self.brightness_level)
                txt = f"{self.brightness_level}%"
                self.broadcast({"event": "adjust", "val": self.brightness_level, "txt": txt})
                self.sync_to_device("Bright", self.brightness_level, txt)

            elif mode == "social":
                if direction > 0:
                    _key_press(VK_DOWN)
                    txt = "Next Video ▼"
                else:
                    _key_press(VK_UP)
                    txt = "Prev Video ▲"
                self.broadcast({"event": "adjust", "txt": txt})
                self.sync_to_device("Reels", 50, txt)

            elif mode == "media":
                if direction > 0:
                    _key_press(VK_MEDIA_NEXT_TRACK)
                    txt = "Next Track ⏭️"
                else:
                    _key_press(VK_MEDIA_PREV_TRACK)
                    txt = "Prev Track ⏮️"
                self.broadcast({"event": "adjust", "txt": txt})
                self.sync_to_device("Media", 50, txt)

            elif mode == "tabs":
                switch_browser_tab(direction)
                txt = "Next Tab 📑" if direction > 0 else "Prev Tab 📑"
                self.broadcast({"event": "adjust", "txt": txt, "val": 50, "mode_id": "tabs"})
                self.sync_to_device("Tabs", 50, txt)
                self._reset_idle_timer(3.5)

            elif mode == "clipboard":
                if self.clipboard_history:
                    self.clip_idx = (self.clip_idx + direction) % len(self.clipboard_history)
                    item = self.clipboard_history[self.clip_idx]
                    preview = (item[:20] + "...") if len(item) > 20 else item
                    self.broadcast({"event": "adjust", "clip_idx": self.clip_idx, "txt": preview})
                    self.sync_to_device("Clip", (self.clip_idx + 1) * 100 // len(self.clipboard_history), preview)

            elif mode == "undo":
                if direction < 0:
                    _key_combo(VK_CONTROL, 'z')
                    txt = "Undo (Ctrl+Z)"
                else:
                    _key_combo(VK_CONTROL, 'y')
                    txt = "Redo (Ctrl+Y)"
                self.broadcast({"event": "adjust", "txt": txt})
                self.sync_to_device("History", 50, txt)

            elif mode == "zoom":
                step = 10 * steps
                if direction > 0:
                    self.zoom_level = min(300, self.zoom_level + step)
                else:
                    self.zoom_level = max(30, self.zoom_level - step)
                perform_zoom(direction, steps)
                txt = f"{self.zoom_level}%"
                self.broadcast({"event": "adjust", "val": self.zoom_level, "txt": txt})
                self.sync_to_device("Zoom", min(100, self.zoom_level // 3), txt)

            elif type_ in ("app", "folder", "website", "url"):
                txt = "Click: Open"
                self.broadcast({"event": "adjust", "txt": txt})
                self.sync_to_device(cur["title"][:10], 50, txt)

    def set_volume(self, pct):
        """Sets Windows master volume directly and synchronizes all clients."""
        actual, is_muted = set_windows_volume(pct)
        self.volume_level = actual
        self.is_muted = is_muted
        txt = f"{self.volume_level}%"
        self.broadcast({"event": "adjust", "val": self.volume_level, "txt": txt, "volume": self.volume_level})
        self.sync_to_device("Volume", self.volume_level, txt)

    def on_knob(self, ev):
        """Called when EC11 button is pressed ('click' or 'long')."""
        if ev == "long":
            # Long press toggles directly back to scroll
            self.state = STATE_SCROLL
            self.hide_hud()
            self.broadcast({"event": "close"})
            self.sync_to_device("Scroll", 50, "Ready")
            return

        # Short Click Workflow:
        if self.state == STATE_SCROLL:
            # Click 1: Open Full Dial HUD -> STATE_SELECT
            self.state = STATE_SELECT
            self._reset_idle_timer(2.0)
            self.show_hud()
            cur = self.modes[self.mode_idx]
            self.broadcast({"event": "open_dial", "state": self.state, "mode": self.mode_idx})
            self.sync_to_device(cur["title"], 50, "Select Tool")

        elif self.state == STATE_SELECT:
            cur = self.modes[self.mode_idx]
            type_ = cur.get("type", "tool")
            if type_ in ("app", "folder", "website", "url", "windows", "shortcut"):
                # Immediately launch or open and return to scroll!
                self._launch_custom_item(cur)
                return
            # For interactive tools, enter STATE_ADJUST
            self.state = STATE_ADJUST
            self._reset_idle_timer(2.0)
            self.show_hud()
            self.broadcast({"event": "lock_tool", "state": self.state, "mode": self.mode_idx})
            self.sync_to_device(cur["title"], 50, "Turn: Adj")

        elif self.state == STATE_ADJUST:
            # Click 3: Perform primary action, then return to scroll
            cur = self.modes[self.mode_idx]
            mode = cur.get("id")
            type_ = cur.get("type", "tool")

            if mode == "volume":
                actual_vol, is_muted = toggle_windows_mute()
                self.volume_level = actual_vol
                self.is_muted = is_muted
                txt = "MUTED" if self.is_muted else f"{self.volume_level}%"
                self.broadcast({"event": "adjust", "val": self.volume_level, "txt": txt, "volume": self.volume_level, "muted": self.is_muted})
                self.sync_to_device("Volume", 0 if self.is_muted else self.volume_level, txt)
            elif mode == "brightness":
                self.brightness_level = 50
                self._set_windows_brightness(50)
                self.sync_to_device("Bright", 50, "50%")
            elif mode == "social":
                _key_combo(0, 'l')
                self.sync_to_device("Reels", 100, "Liked!")
            elif mode == "media":
                _key_press(VK_MEDIA_PLAY_PAUSE)
                self.sync_to_device("Media", 100, "Play/Pause")
            elif mode == "tabs":
                send_close_tab()
                txt = "Closed Tab ❌"
                self.broadcast({"event": "adjust", "txt": txt, "val": 50, "mode_id": "tabs"})
                self.sync_to_device("Tabs", 100, txt)
                # Keep dial open so user can switch and close more tabs without re-opening; auto-hides after inactivity
                self._reset_idle_timer(3.5)
                return
            elif mode == "clipboard":
                if self.clipboard_history and 0 <= self.clip_idx < len(self.clipboard_history):
                    item = self.clipboard_history[self.clip_idx]
                    self._paste_text(item)
                    self.sync_to_device("Pasted", 100, "Done")
            elif mode == "undo":
                _key_combo(VK_CONTROL, 's')
                self.sync_to_device("Save", 100, "Saved")
            elif mode == "zoom":
                _key_combo(VK_CONTROL, '0')
                self.zoom_level = 100
                self.broadcast({"event": "adjust", "val": 100, "txt": "100%"})
                self.sync_to_device("Zoom", 100, "100%")
            elif type_ in ("app", "folder", "website", "url", "windows", "shortcut"):
                self._launch_custom_item(cur)
                return

            self.broadcast({"event": "action", "mode": self.mode_idx})
            # Return to normal scroll
            self.state = STATE_SCROLL
            self.hide_hud()
            self.broadcast({"event": "close"})

    # ------------------ Floating HUD Management ------------------
    def get_hud_hwnd(self):
        return user32.FindWindowW(None, "Apple Control Center - Dial HUD")

    def _start_topmost_keeper(self):
        if getattr(self, "_topmost_active", False):
            return
        self._topmost_active = True

        def _keeper():
            while getattr(self, "_topmost_active", False) and self.state != STATE_SCROLL:
                try:
                    hwnd = self.get_hud_hwnd()
                    if hwnd and user32.IsWindow(hwnd):
                        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                except Exception:
                    pass
                time.sleep(0.15)
            self._topmost_active = False

        t = threading.Thread(target=_keeper, daemon=True)
        t.start()

    def get_calculated_position(self, width=440, height=460):
        """Calculate screen (x, y) coordinates for dial HUD based on configured preset or custom coordinates."""
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        pos_cfg = self.dial_position if isinstance(self.dial_position, dict) else {"preset": "top_center"}
        preset = pos_cfg.get("preset", "top_center")
        if preset == "center":
            x = max(0, (sw - width) // 2)
            y = max(0, (sh - height) // 2)
        elif preset == "top_left":
            x = 24
            y = 24
        elif preset == "top_right":
            x = max(0, sw - width - 24)
            y = 24
        elif preset == "bottom_left":
            x = 24
            y = max(0, sh - height - 60)
        elif preset == "bottom_center":
            x = max(0, (sw - width) // 2)
            y = max(0, sh - height - 60)
        elif preset == "bottom_right":
            x = max(0, sw - width - 24)
            y = max(0, sh - height - 60)
        elif preset == "custom":
            cx = pos_cfg.get("x")
            cy = pos_cfg.get("y")
            x = max(0, min(sw - 100, int(cx))) if cx is not None else (sw - width) // 2
            y = max(0, min(sh - 100, int(cy))) if cy is not None else 16
        else:  # top_center default
            x = max(0, (sw - width) // 2)
            y = 16
        return int(x), int(y)

    def set_position(self, new_pos):
        """Set position and instantly move the HUD window if it is open."""
        self.dial_position = new_pos
        hwnd = self.get_hud_hwnd()
        if hwnd and user32.IsWindow(hwnd):
            width = 440
            height = 460
            pos_x, pos_y = self.get_calculated_position(width, height)
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                pos_x,
                pos_y,
                width,
                height,
                SWP_NOACTIVATE | SWP_FRAMECHANGED | (SWP_SHOWWINDOW if user32.IsWindowVisible(hwnd) else 0)
            )

    def show_hud(self):
        """Show and bring floating transparent HUD window to user's configured position WITHOUT stealing focus."""
        try:
            with self._timer_lock:
                if hasattr(self, "_hide_timer") and self._hide_timer:
                    self._hide_timer.cancel()
                    self._hide_timer = None

            window_title = "Apple Control Center - Dial HUD"
            hwnd = user32.FindWindowW(None, window_title)
            if not hwnd or not user32.IsWindow(hwnd):
                self.ensure_hud_window(show=True)
                for _ in range(50):
                    time.sleep(0.04)
                    hwnd = user32.FindWindowW(None, window_title)
                    if hwnd and user32.IsWindow(hwnd):
                        break
            if hwnd and user32.IsWindow(hwnd):
                ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
                required_ex = (ex | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) & ~0x00040000
                if ex != required_ex:
                    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, required_ex)

                width = 440
                height = 460
                pos_x, pos_y = self.get_calculated_position(width, height)
                SW_SHOWNA = 8
                user32.ShowWindow(hwnd, SW_SHOWNA)
                user32.SetWindowPos(
                    hwnd,
                    HWND_TOPMOST,
                    pos_x,
                    pos_y,
                    width,
                    height,
                    SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_FRAMECHANGED
                )
                self._start_topmost_keeper()
        except Exception as e:
            print("Error in show_hud:", e)

    def hide_hud(self, immediate=False):
        """Silently hide floating HUD window."""
        self._topmost_active = False
        with self._timer_lock:
            if hasattr(self, "_hide_timer") and self._hide_timer:
                self._hide_timer.cancel()
                self._hide_timer = None

            def _do_hide():
                try:
                    hwnd = self.get_hud_hwnd()
                    if hwnd and user32.IsWindow(hwnd):
                        user32.ShowWindow(hwnd, SW_HIDE)
                except Exception as e:
                    print("Error in hide_hud:", e)

            if immediate:
                _do_hide()
            else:
                self._hide_timer = threading.Timer(0.18, _do_hide)
                self._hide_timer.daemon = True
                self._hide_timer.start()

    def ensure_hud_window(self, show=False):
        """Ensure the pywebview floating transparent HUD is running."""
        try:
            window_title = "Apple Control Center - Dial HUD"
            hwnd = user32.FindWindowW(None, window_title)
            if hwnd and user32.IsWindow(hwnd):
                if show:
                    self.show_hud()
                return

            def _launch():
                try:
                    here = os.path.dirname(os.path.abspath(__file__))
                    hud_script = os.path.join(here, "hud_app.py")
                    py_exe = sys.executable
                    pyw_candidate = os.path.join(os.path.dirname(py_exe), "pythonw.exe")
                    if os.path.isfile(pyw_candidate):
                        py_exe = pyw_candidate
                    args = [py_exe, hud_script]
                    if show:
                        args.append("--show")
                    flags = (0x08000000 | 0x00000200) if os.name == "nt" else 0
                    self.hud_process = subprocess.Popen(args, creationflags=flags)
                    if not show:
                        def _post_launch_guard():
                            time.sleep(1.2)
                            if self.state == STATE_SCROLL:
                                self.hide_hud(immediate=True)
                        threading.Thread(target=_post_launch_guard, daemon=True).start()
                except Exception as e:
                    print("Failed to launch hud_app.py:", e)

            threading.Thread(target=_launch, daemon=True).start()
        except Exception as ex:
            print("ensure_hud_window error:", ex)


    def _paste_text(self, text):
        def do_it():
            try:
                CF_UNICODETEXT = 13
                text_bytes = (text + '\0').encode('utf-16le')
                GMEM_MOVEABLE = 0x0002
                h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(text_bytes))
                if not h_mem:
                    return
                p_mem = kernel32.GlobalLock(h_mem)
                if p_mem:
                    ctypes.memmove(p_mem, text_bytes, len(text_bytes))
                    kernel32.GlobalUnlock(h_mem)
                if user32.OpenClipboard(None):
                    try:
                        user32.EmptyClipboard()
                        user32.SetClipboardData(CF_UNICODETEXT, h_mem)
                    finally:
                        user32.CloseClipboard()
                time.sleep(0.04)
                _key_combo(VK_CONTROL, 'v')
            except Exception:
                pass
        threading.Thread(target=do_it, daemon=True).start()

    def _set_windows_brightness(self, level):
        def run():
            cmd = f"(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {level})"
            subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                           capture_output=True, creationflags=0x08000000)
        threading.Thread(target=run, daemon=True).start()
