#!/usr/bin/env python3
"""Standalone Floating Transparent Glass HUD using Edge WebView2 (pywebview).

Runs as a frameless, transparent, always-on-top tool window floating directly over the Windows desktop.
Never shows an icon on the Windows taskbar, and starts completely silent in the background.
"""

import sys
import time
import json
import threading
import ctypes
import urllib.request

from ctypes import wintypes

user32 = ctypes.windll.user32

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

WINDOW_TITLE = "Apple Control Center - Dial HUD"
WIDTH = 440
HEIGHT = 460

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000

HWND_TOPMOST = wintypes.HWND(-1)
SW_HIDE = 0
SW_SHOWNA = 8
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_FRAMECHANGED = 0x0020

def calculate_dial_pos(pos_cfg, width=WIDTH, height=HEIGHT, sw=None, sh=None):
    if sw is None:
        sw = user32.GetSystemMetrics(0)
    if sh is None:
        sh = user32.GetSystemMetrics(1)
    if not isinstance(pos_cfg, dict):
        pos_cfg = {"preset": "top_center"}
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

class HudApi:
    def __init__(self, start_shown=False):
        self.explicitly_shown = start_shown

    def hide_window(self):
        self.explicitly_shown = False
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd and user32.IsWindow(hwnd):
            user32.ShowWindow(hwnd, SW_HIDE)
        return True

    def show_window(self):
        self.explicitly_shown = True
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd and user32.IsWindow(hwnd):
            user32.ShowWindow(hwnd, SW_SHOWNA)
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        return True

    def move_window(self, x, y):
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd and user32.IsWindow(hwnd):
            user32.SetWindowPos(hwnd, HWND_TOPMOST, int(x), int(y), 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)
        return True

    def get_position(self):
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd and user32.IsWindow(hwnd):
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            return [int(rect.left), int(rect.top)]
        return [0, 0]

    def save_position(self, x, y):
        try:
            req = urllib.request.Request(
                "http://127.0.0.1:8750/api/dial_position",
                data=json.dumps({"preset": "custom", "x": int(x), "y": int(y)}).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=1.0):
                pass
        except Exception:
            pass
        return True

def main():
    # 1. Single-instance check
    existing_hwnd = user32.FindWindowW(None, WINDOW_TITLE)
    if existing_hwnd and user32.IsWindow(existing_hwnd):
        if "--show" in sys.argv:
            user32.ShowWindow(existing_hwnd, SW_SHOWNA)
            user32.SetWindowPos(existing_hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        sys.exit(0)

    # 2. Wait until HTTP companion server on 127.0.0.1:8750 is responding
    url = "http://127.0.0.1:8750/hud"
    for _ in range(30):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "HUDApp/1.0"})
            with urllib.request.urlopen(req, timeout=0.4) as resp:
                if resp.status == 200:
                    break
        except Exception:
            time.sleep(0.15)

    # 3. Position: load saved position or default to top-center
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)
    pos_x = max(0, (sw - WIDTH) // 2)
    pos_y = 16
    try:
        req = urllib.request.Request("http://127.0.0.1:8750/api/dial_position")
        with urllib.request.urlopen(req, timeout=0.6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            pos_cfg = data.get("position", {})
            pos_x, pos_y = calculate_dial_pos(pos_cfg, WIDTH, HEIGHT, sw, sh)
    except Exception:
        pass

    import webview

    start_shown = "--show" in sys.argv
    hud_api = HudApi(start_shown=start_shown)

    # 4. Create borderless, transparent, always-on-top window (hidden if starting in background)
    window = webview.create_window(
        title=WINDOW_TITLE,
        url=url,
        js_api=hud_api,
        width=WIDTH,
        height=HEIGHT,
        x=pos_x,
        y=pos_y,
        frameless=True,
        on_top=True,
        transparent=True,
        easy_drag=False,
        hidden=not start_shown
    )

    def init_visibility():
        # Wait for the native window HWND to be registered
        hwnd = None
        for _ in range(100):
            hwnd = user32.FindWindowW(None, WINDOW_TITLE)
            if hwnd and user32.IsWindow(hwnd):
                break
            time.sleep(0.03)

        if hwnd:
            # 1. Setup DWM frame extension for true desktop alpha compositing
            try:
                dwmapi = ctypes.windll.dwmapi
                class MARGINS(ctypes.Structure):
                    _fields_ = [('cxLeftWidth', ctypes.c_int), ('cxRightWidth', ctypes.c_int),
                                ('cyTopHeight', ctypes.c_int), ('cyBottomHeight', ctypes.c_int)]
                dwmapi.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.POINTER(MARGINS)]
                m = MARGINS(-1, -1, -1, -1)
                dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(m))
            except Exception:
                pass

            # 2. Configure .NET WinForms and WebView2 transparency on the UI thread
            try:
                import clr
                clr.AddReference('System.Windows.Forms')
                clr.AddReference('System.Drawing')
                import importlib
                System = importlib.import_module('System')
                SystemDrawing = importlib.import_module('System.Drawing')
                Color = getattr(SystemDrawing, 'Color', None)
                Action = getattr(System, 'Action', None)
                EventHandler = getattr(System, 'EventHandler', None)
                native = getattr(window, 'native', None)
                if native and Color and Action:
                    def _setup_transparency():
                        try:
                            native.BackColor = Color.Black
                            if hasattr(native, 'browser') and native.browser:
                                wv = getattr(native.browser, 'webview', None)
                                if wv:
                                    wv.DefaultBackgroundColor = Color.Transparent
                        except Exception:
                            pass
                    native.Invoke(Action(_setup_transparency))

                    # Event listener to suppress WebView2 / WinForms auto-showing only on background startup
                    if not start_shown and EventHandler:
                        def _on_shown(sender, args):
                            try:
                                native.Hide()
                                user32.ShowWindow(hwnd, SW_HIDE)
                                native.Shown -= EventHandler(_on_shown)
                            except Exception:
                                pass
                        native.Shown += EventHandler(_on_shown)
            except Exception:
                pass

            ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            # Remove WS_EX_APPWINDOW and ensure WS_EX_TOOLWINDOW so it NEVER shows in the Windows taskbar!
            new_ex = (ex | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) & ~WS_EX_APPWINDOW
            user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new_ex)
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                pos_x,
                pos_y,
                WIDTH,
                HEIGHT,
                SWP_NOACTIVATE | SWP_FRAMECHANGED | (SWP_SHOWWINDOW if start_shown else 0)
            )

            # 3. Explicitly hide if starting in background
            if not start_shown:
                user32.ShowWindow(hwnd, SW_HIDE)

    threading.Thread(target=init_visibility, daemon=True).start()

    # 5. Start GUI event loop
    webview.start(debug=False)

if __name__ == "__main__":
    main()
