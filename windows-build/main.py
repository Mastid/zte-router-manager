# -*- coding: utf-8 -*-
"""中兴路由管家 Windows 桌面版入口（v2.16.0）

纯 Win32 ctypes 实现，无第三方 GUI 依赖：
- 无控制台窗口，系统托盘常驻（左键打开面板，右键菜单）
- 启动后自动打开默认浏览器访问本地面板
- 单实例互斥，重复启动只唤起已有面板
- 只读资源（panel.html/web）与可写数据（%APPDATA%\\ZteRouterManager）分离
- 托盘菜单可修改路由器地址/端口、复制访问地址、打开数据目录、退出
"""
import ctypes
from ctypes import wintypes
import json
import os
import re
import subprocess
import sys
import threading
import time

APP_NAME = "中兴路由管家"
APP_VER = "1.0.0"
MUTEX_NAME = "Local\\ZteRouterManager_PC_1_0_0"

# ---------- 目录规划 ----------
APPDATA = os.environ.get("APPDATA") or os.path.expanduser("~")
DATA_DIR = os.path.join(APPDATA, "ZteRouterManager")
os.makedirs(os.path.join(DATA_DIR, "logs"), exist_ok=True)

if getattr(sys, "frozen", False):
    RES_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    RES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "zte-router-lab")
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

DEFAULT_SETTINGS = {
    "host": "192.168.5.1",
    "port": 8900,
    "bind": "127.0.0.1",
    "open_browser": True,
    "widget": True,
    "widget_topmost": True,
    "widget_x": -1,
    "widget_y": -1,
}


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    have_widget = False
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            have_widget = "widget" in raw
            s.update(raw)
    except Exception:
        pass
    # 安装器通过 HKCU\Software\ZteRouterManager\Widget 写入「挂载桌面组件」任务选择
    if not have_widget:
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\ZteRouterManager")
            s["widget"] = bool(winreg.QueryValueEx(k, "Widget")[0])
            winreg.CloseKey(k)
        except Exception:
            s["widget"] = True
    try:
        s["port"] = int(s.get("port", 8900))
    except Exception:
        s["port"] = 8900
    return s


def save_settings(s):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def single_instance():
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k32.GetLastError.restype = wintypes.DWORD
    h = k32.CreateMutexW(None, False, MUTEX_NAME)
    return bool(h and k32.GetLastError() != 183)


def _lan_ip():
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("223.5.5.5", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return ""


def url_of(settings=None):
    s = settings or SETTINGS
    host = "127.0.0.1" if s.get("bind", "127.0.0.1") in ("127.0.0.1", "localhost") else (_lan_ip() or "127.0.0.1")
    return "http://%s:%d/" % (host, s["port"])


def _ui_log(msg):
    try:
        with open(os.path.join(DATA_DIR, "logs", "widget.log"), "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


_CHROMIUM_KEYS = ("chrome", "msedge", "turbo", "brave", "chromium", "qqbrowser",
                  "360chrome", "360se", "vivaldi", "opera")


def _default_browser_exe():
    """从注册表读 http 协议的默认浏览器 exe 路径（读不到返回空串）"""
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice")
        prog = winreg.QueryValueEx(k, "ProgId")[0]
        k2 = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog + r"\shell\open\command")
        cmd = winreg.QueryValueEx(k2, "")[0]
        m = re.match(r'\s*"([^"]+\.exe)"', cmd, re.I) or re.match(r"\s*(\S+\.exe)", cmd, re.I)
        if m and os.path.exists(m.group(1)):
            return m.group(1)
    except Exception:
        pass
    return ""


def _browser_candidates():
    out = []
    d = _default_browser_exe()
    if d:
        out.append(d)
    envs = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
            os.environ.get("LOCALAPPDATA")]
    rel = [
        r"Microsoft\Edge\Application\msedge.exe",
        r"Google\Chrome\Application\chrome.exe",
        r"Microsoft\Edge Beta\Application\msedge.exe",
    ]
    for e in envs:
        if not e:
            continue
        for r in rel:
            p = os.path.join(e, r)
            if p not in out and os.path.exists(p):
                out.append(p)
    return out


def _open_app_window(url):
    """用 Chromium 系浏览器的 --app 模式 + 独立用户目录打开「控制面板」独立窗口。

    独立 user-data-dir 让新窗口不依赖/不打扰用户正在用的浏览器会话，
    避免默认浏览器（如被托管的定制浏览器）只新建空白标签页不导航的问题。
    """
    prof = os.path.join(DATA_DIR, "browser")
    for exe in _browser_candidates():
        try:
            if not os.path.exists(exe):
                continue
            base = os.path.basename(exe).lower()
            if not any(k in base for k in _CHROMIUM_KEYS):
                continue
            args = [exe, "--user-data-dir=" + prof, "--app=" + url,
                    "--window-size=1180,840", "--no-first-run",
                    "--no-default-browser-check", "--disable-translate"]
            subprocess.Popen(args, creationflags=0x00000008 | 0x00000200, close_fds=True)
            _ui_log("open_app_window ok: %s" % exe)
            return True
        except Exception as e:
            _ui_log("open_app_window fail %s: %r" % (exe, e))
    return False


def open_browser(url):
    """打开面板：优先独立应用窗口，失败再退回默认浏览器（startfile → ShellExecuteW → cmd start）。"""
    if _open_app_window(url):
        return
    try:
        os.startfile(url)
        _ui_log("open_browser startfile ok: %s" % url)
        return
    except Exception as e:
        _ui_log("open_browser startfile fail: %r" % (e,))
    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "open", url, None, None, 1)
        _ui_log("open_browser ShellExecuteW rc=%s" % rc)
        if rc > 32:
            return
    except Exception as e:
        _ui_log("open_browser ShellExecuteW fail: %r" % (e,))
    try:
        subprocess.Popen('start "" "%s"' % url, shell=True,
                         creationflags=0x08000000)
        _ui_log("open_browser cmd start ok: %s" % url)
    except Exception as e:
        _ui_log("open_browser cmd start fail: %r" % (e,))


def restart_app():
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    if getattr(sys, "frozen", False):
        subprocess.Popen([sys.executable], creationflags=flags)
    else:
        subprocess.Popen([sys.executable, os.path.abspath(__file__)], creationflags=flags)
    os._exit(0)


# ---------- 注入运行参数后再导入面板 ----------
SETTINGS = load_settings()

os.environ["ZTE_DATA_DIR"] = DATA_DIR
os.environ["ZTE_RES_DIR"] = RES_DIR
os.environ["ZTE_HOST"] = str(SETTINGS.get("host", "192.168.5.1"))
os.environ["ZTE_PORT"] = str(SETTINGS["port"])
os.environ["ZTE_BIND"] = str(SETTINGS.get("bind", "127.0.0.1"))
CF_EXE = os.path.join(APP_DIR, "bin", "cloudflared.exe")
if os.path.exists(CF_EXE):
    os.environ["ZTE_CF_BIN"] = CF_EXE
os.environ.pop("ZTE_SID", None)
os.environ.pop("ZTE_TOKEN", None)

sys.path.insert(0, RES_DIR)
import panel  # noqa: E402


def start_server():
    """返回 (server, error)；端口被占用时 error 非空"""
    try:
        srv = panel.ThreadingHTTPServer((panel.BIND, panel.PORT), panel.H)
    except OSError as e:
        return None, str(e)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, None


# ---------- 纯 Win32 托盘与对话框 ----------
k32 = ctypes.windll.kernel32
u32 = ctypes.windll.user32
sh32 = ctypes.windll.shell32

WM_USER = 0x0400
WM_TRAY = WM_USER + 1
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_COMMAND = 0x0111
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_NULL = 0x0000
GWLP_WNDPROC = -4
GWLP_USERDATA = -21

WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_VISIBLE = 0x10000000
WS_CHILD = 0x40000000
WS_BORDER = 0x00800000
WS_TABSTOP = 0x00010000
WS_EX_DLGMODALFRAME = 0x00000001
ES_AUTOHSCROLL = 0x0080
SS_LEFT = 0x0000
BS_DEFPUSHBUTTON = 0x0001
BS_PUSHBUTTON = 0x0000

MF_STRING = 0x0000
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
NIM_ADD = 0x00000000
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
MB_ICONINFORMATION = 0x00000040
MB_ICONERROR = 0x00000010
MB_OK = 0x00000000
MB_SYSTEMMODAL = 0x00001000

# 桌面组件相关常量
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x00000002
WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONUP = 0x0205
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
MF_CHECKED = 0x0008
MF_UNCHECKED = 0x0000
SPI_GETWORKAREA = 0x0030
TRANSPARENT = 1
GB2312_CHARSET = 134
CLEARTYPE_QUALITY = 5


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("fErase", wintypes.BOOL),
                ("rcPaint", RECT), ("fRestore", wintypes.BOOL),
                ("fIncUpdate", wintypes.BOOL), ("rgbReserved", wintypes.BYTE * 32)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD), ("pt", POINT)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", wintypes.BYTE * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)

# 统一声明签名（64 位必做）
k32.GetModuleHandleW.restype = wintypes.HMODULE
k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
u32.RegisterClassW.restype = wintypes.ATOM
u32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
u32.CreateWindowExW.restype = wintypes.HWND
u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
u32.DefWindowProcW.restype = LRESULT
u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.GetMessageW.restype = ctypes.c_int
u32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
u32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
u32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
u32.PostQuitMessage.argtypes = [ctypes.c_int]
u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.DestroyWindow.argtypes = [wintypes.HWND]
u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
u32.FindWindowW.restype = wintypes.HWND
u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
u32.SetForegroundWindow.argtypes = [wintypes.HWND]
u32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
u32.CreatePopupMenu.restype = wintypes.HMENU
u32.CreatePopupMenu.argtypes = []
u32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR]
u32.TrackPopupMenuEx.restype = wintypes.UINT
u32.TrackPopupMenuEx.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int,
                                 ctypes.c_int, wintypes.HWND, wintypes.LPVOID]
u32.DestroyMenu.argtypes = [wintypes.HMENU]
u32.LoadImageW.restype = wintypes.HANDLE
u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                           ctypes.c_int, ctypes.c_int, wintypes.UINT]
u32.DestroyIcon.argtypes = [wintypes.HICON]
u32.SendMessageW.restype = LRESULT
u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.GetWindowTextLengthW.restype = ctypes.c_int
u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
u32.GetWindowTextW.restype = ctypes.c_int
u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.MessageBoxW.restype = ctypes.c_int
u32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
u32.SetWindowLongPtrW.restype = wintypes.LPARAM
u32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LPARAM]
sh32.Shell_NotifyIconW.restype = wintypes.BOOL
sh32.Shell_NotifyIconW.argtypes = [wintypes.UINT, ctypes.POINTER(NOTIFYICONDATAW)]

g32 = ctypes.windll.gdi32
u32.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
u32.BeginPaint.restype = wintypes.HDC
u32.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
u32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
u32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int,
                           ctypes.c_int, ctypes.c_int, wintypes.BOOL]
u32.SetCapture.argtypes = [wintypes.HWND]
u32.ReleaseCapture.argtypes = []
u32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT), wintypes.BOOL]
u32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF,
                                           wintypes.BYTE, wintypes.DWORD]
u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, wintypes.UINT]
u32.GetSystemMetrics.argtypes = [ctypes.c_int]
u32.GetSystemMetrics.restype = ctypes.c_int
u32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, wintypes.LPVOID, wintypes.UINT]
u32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH]
g32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
g32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
g32.TextOutW.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int,
                         wintypes.LPCWSTR, ctypes.c_int]
g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
g32.SelectObject.restype = wintypes.HGDIOBJ
g32.CreateSolidBrush.argtypes = [wintypes.COLORREF]
g32.CreateSolidBrush.restype = wintypes.HBRUSH
g32.CreateFontW.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                            ctypes.c_int, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                            wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                            wintypes.DWORD, wintypes.LPCWSTR]
g32.CreateFontW.restype = wintypes.HFONT
g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]

# 桌面组件美化用的 GDI / 渐变扩展
m32 = ctypes.windll.msimg32


class TRIVERTEX(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG),
                ("Red", wintypes.WORD), ("Green", wintypes.WORD),
                ("Blue", wintypes.WORD), ("Alpha", wintypes.WORD)]


class GRADIENT_RECT(ctypes.Structure):
    _fields_ = [("UpperLeft", wintypes.DWORD), ("LowerRight", wintypes.DWORD)]


m32.GradientFill.argtypes = [wintypes.HDC, ctypes.POINTER(TRIVERTEX), wintypes.ULONG,
                             ctypes.POINTER(GRADIENT_RECT), wintypes.ULONG, wintypes.ULONG]
m32.GradientFill.restype = wintypes.BOOL
g32.RoundRect.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                          ctypes.c_int, ctypes.c_int, ctypes.c_int]
g32.RoundRect.restype = wintypes.BOOL
g32.Ellipse.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
g32.Ellipse.restype = wintypes.BOOL
g32.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
g32.CreateRoundRectRgn.restype = wintypes.HRGN
g32.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.COLORREF]
g32.CreatePen.restype = wintypes.HPEN
g32.GetStockObject.argtypes = [ctypes.c_int]
g32.GetStockObject.restype = wintypes.HGDIOBJ
u32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
u32.SetWindowRgn.restype = ctypes.c_int
u32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int,
                          ctypes.POINTER(RECT), wintypes.UINT]
u32.DrawTextW.restype = ctypes.c_int
DT_RIGHT = 0x00000002
DT_VCENTER = 0x00000004
DT_SINGLELINE = 0x00000020
DT_TOP = 0x00000000
DT_NOPREFIX = 0x00000800
NULL_PEN = 8


KEEP_CB = []


IDC_ARROW = 32512
IDC_HAND = 32649
WM_SETCURSOR = 0x0020

try:
    u32.LoadCursorW.restype = wintypes.HANDLE
    u32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    u32.SetCursor.restype = wintypes.HANDLE
    u32.SetCursor.argtypes = [wintypes.HANDLE]
except Exception:
    pass


def register_class(name, proc, cursor=IDC_ARROW):
    cb = WNDPROC(proc)
    KEEP_CB.append((name, cb))  # 保活回调，避免被 GC 后窗口过程悬空
    cls = WNDCLASSW()
    cls.style = 0
    cls.lpfnWndProc = ctypes.cast(cb, ctypes.c_void_p)
    cls.hInstance = k32.GetModuleHandleW(None)
    cls.hbrBackground = 0
    # 不设 hCursor 时系统会沿用上一个窗口的光标（常常是「后台忙」转圈），必须显式指定
    try:
        cls.hCursor = u32.LoadCursorW(None, ctypes.c_void_p(cursor))
    except Exception:
        cls.hCursor = 0
    cls.lpszClassName = name
    return u32.RegisterClassW(ctypes.byref(cls))


# ---------- 可挂载的桌面组件（状态卡片） ----------
WIDGET_W, WIDGET_H = 300, 200
WIDGET_HWND = 0
WIDGET_TOPMOST = True
WIDGET_DRAG = None
WIDGET_INFO = {"logged": False, "error": None, "family": "", "model": "",
               "down": "", "up": "", "count": None, "wired": 0, "wireless": 0}
WIDGET_TICK = 0


def _fmt_rate(v):
    """把路由器返回的速率串（如 154.7Kbps / 0bps / 12.3MB/s）格式化成易读文本"""
    s = str(v or "").strip()
    if not s:
        return "—"
    m = re.match(r"^([\d.]+)\s*([KMG]?)(bps|B/s|b/s)?$", s, re.I)
    if not m:
        return s
    try:
        num = float(m.group(1))
    except Exception:
        return s
    pre = (m.group(2) or "").upper()
    unit_raw = m.group(3) or "bps"
    if unit_raw.lower() == "bps":
        mult = {"": 1.0, "K": 1e3, "M": 1e6, "G": 1e9}.get(pre, 1.0)
        bps = num * mult
        if bps >= 1e6:
            return "%.1f Mbps" % (bps / 1e6)
        if bps >= 1e3:
            return "%.1f Kbps" % (bps / 1e3)
        return "%d bps" % int(round(bps))
    # 字节速率（B/s 区分大小写）
    units = {"": "B/s", "K": "KB/s", "M": "MB/s", "G": "GB/s"}
    if pre == "" and num >= 1024:
        num, pre = num / 1024.0, "K"
    return "%.1f %s" % (num, units.get(pre, "B/s"))


def rgb(r, g, b):
    return (b << 16) | (g << 8) | r


def _make_font(height, weight=400):
    return g32.CreateFontW(height, 0, 0, 0, weight, 0, 0, 0,
                           GB2312_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0, "Microsoft YaHei")


def _draw_text(hdc, x, y, text, color, height=-14, weight=400):
    font = _make_font(height, weight)
    if not font:
        return
    old = g32.SelectObject(hdc, font)
    g32.SetBkMode(hdc, TRANSPARENT)
    g32.SetTextColor(hdc, color)
    g32.TextOutW(hdc, x, y, text, len(text))
    g32.SelectObject(hdc, old)
    g32.DeleteObject(font)


def _draw_right(hdc, right, y, text, color, height=-12, weight=400):
    """右对齐绘制单行文字（right 为右边界像素）"""
    font = _make_font(height, weight)
    if not font:
        return
    old = g32.SelectObject(hdc, font)
    g32.SetBkMode(hdc, TRANSPARENT)
    g32.SetTextColor(hdc, color)
    rc = RECT(right - 260, y, right, y + abs(height) + 8)
    u32.DrawTextW(hdc, text, len(text), ctypes.byref(rc),
                  DT_RIGHT | DT_SINGLELINE | DT_TOP | DT_NOPREFIX)
    g32.SelectObject(hdc, old)
    g32.DeleteObject(font)


def _round_fill(hdc, x1, y1, x2, y2, radius, color):
    brush = g32.CreateSolidBrush(color)
    pen = g32.GetStockObject(NULL_PEN)
    old_b = g32.SelectObject(hdc, brush)
    old_p = g32.SelectObject(hdc, pen)
    g32.RoundRect(hdc, x1, y1, x2, y2, radius, radius)
    g32.SelectObject(hdc, old_b)
    g32.SelectObject(hdc, old_p)
    g32.DeleteObject(brush)


def _round_border(hdc, x1, y1, x2, y2, radius, fill, line):
    brush = g32.CreateSolidBrush(fill)
    pen = g32.CreatePen(0, 1, line)
    old_b = g32.SelectObject(hdc, brush)
    old_p = g32.SelectObject(hdc, pen)
    g32.RoundRect(hdc, x1, y1, x2, y2, radius, radius)
    g32.SelectObject(hdc, old_b)
    g32.SelectObject(hdc, old_p)
    g32.DeleteObject(brush)
    g32.DeleteObject(pen)


def _gradient_v(hdc, x1, y1, x2, y2, c_top, c_bot):
    """竖直渐变（上→下），失败时退回纯色填充"""
    try:
        v = (TRIVERTEX * 2)()
        v[0].x, v[0].y = x1, y1
        v[0].Red = ((c_top & 0xFF) << 8) | (c_top & 0xFF)
        v[0].Green = (((c_top >> 8) & 0xFF) << 8) | ((c_top >> 8) & 0xFF)
        v[0].Blue = (((c_top >> 16) & 0xFF) << 8) | ((c_top >> 16) & 0xFF)
        v[0].Alpha = 0
        v[1].x, v[1].y = x2, y2
        v[1].Red = ((c_bot & 0xFF) << 8) | (c_bot & 0xFF)
        v[1].Green = (((c_bot >> 8) & 0xFF) << 8) | ((c_bot >> 8) & 0xFF)
        v[1].Blue = (((c_bot >> 16) & 0xFF) << 8) | ((c_bot >> 16) & 0xFF)
        v[1].Alpha = 0
        gr = GRADIENT_RECT(0, 1)
        ok = m32.GradientFill(hdc, v, 2, ctypes.byref(gr), 1, 1)
        if ok:
            return
    except Exception:
        pass
    brush = g32.CreateSolidBrush(c_top)
    rc = RECT(x1, y1, x2, y2)
    u32.FillRect(hdc, ctypes.byref(rc), brush)
    g32.DeleteObject(brush)


def _dot(hdc, cx, cy, r, color):
    brush = g32.CreateSolidBrush(color)
    pen = g32.GetStockObject(NULL_PEN)
    old_b = g32.SelectObject(hdc, brush)
    old_p = g32.SelectObject(hdc, pen)
    g32.Ellipse(hdc, cx - r, cy - r, cx + r, cy + r)
    g32.SelectObject(hdc, old_b)
    g32.SelectObject(hdc, old_p)
    g32.DeleteObject(brush)


def _short(v):
    v &= 0xFFFF
    return v - 65536 if v >= 32768 else v


def _refresh_widget_info():
    import urllib.request
    global WIDGET_TICK
    base = "http://127.0.0.1:%d" % SETTINGS["port"]
    try:
        with urllib.request.urlopen(base + "/api/state", timeout=2) as r:
            st = json.loads(r.read().decode("utf-8", "replace"))
        WIDGET_INFO["logged"] = bool(st.get("logged"))
        WIDGET_INFO["error"] = st.get("error")
        WIDGET_INFO["family"] = st.get("family") or ""
        WIDGET_INFO["model"] = st.get("modelLabel") or ""
        if WIDGET_TICK % 15 == 0 or not WIDGET_INFO["model"]:
            try:
                with urllib.request.urlopen(base + "/api/model", timeout=2) as r:
                    md = json.loads(r.read().decode("utf-8", "replace"))
                if md.get("label"):
                    WIDGET_INFO["model"] = md["label"]
            except Exception:
                pass
        if WIDGET_INFO["logged"]:
            with urllib.request.urlopen(base + "/api/net", timeout=2) as r:
                nt = json.loads(r.read().decode("utf-8", "replace"))
            if nt.get("ok", True):
                WIDGET_INFO["down"] = _fmt_rate(nt.get("down"))
                WIDGET_INFO["up"] = _fmt_rate(nt.get("up"))
                cnt = nt.get("count")
                if cnt is not None:
                    try:
                        WIDGET_INFO["count"] = int(cnt)
                    except Exception:
                        WIDGET_INFO["count"] = None
                try:
                    WIDGET_INFO["wired"] = int(nt.get("wired") or 0)
                    WIDGET_INFO["wireless"] = int(nt.get("wireless") or 0)
                except Exception:
                    pass
    except Exception as e:
        WIDGET_INFO["error"] = str(e)
    WIDGET_TICK += 1
    h = WIDGET_HWND
    if h:
        try:
            u32.InvalidateRect(h, None, True)
        except Exception:
            pass


def widget_refresh_loop():
    while True:
        _refresh_widget_info()
        time.sleep(2)


def widget_menu(hwnd):
    hm = u32.CreatePopupMenu()
    u32.AppendMenuW(hm, MF_STRING, 1, "打开控制面板")
    u32.AppendMenuW(hm, MF_STRING, 2, "立即刷新")
    u32.AppendMenuW(hm, MF_STRING | (MF_CHECKED if WIDGET_TOPMOST else MF_UNCHECKED), 3, "始终置顶")
    u32.AppendMenuW(hm, MF_STRING, 4, "隐藏桌面组件")
    u32.AppendMenuW(hm, 0x00000800, 0, None)
    u32.AppendMenuW(hm, MF_STRING, 5, "退出程序")
    u32.SetForegroundWindow(hwnd)
    pt = POINT()
    u32.GetCursorPos(ctypes.byref(pt))
    cmd = u32.TrackPopupMenuEx(hm, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, hwnd, None)
    u32.DestroyMenu(hm)
    if cmd == 1:
        open_browser(url_of())
    elif cmd == 2:
        _refresh_widget_info()
    elif cmd == 3:
        set_widget_topmost(not WIDGET_TOPMOST)
    elif cmd == 4:
        SETTINGS["widget"] = False
        save_settings(SETTINGS)
        hide_widget()
    elif cmd == 5:
        hw = u32.FindWindowW("ZteRouterManagerTray", None)
        if hw:
            u32.PostMessageW(hw, WM_CLOSE, 0, 0)


def set_widget_topmost(on):
    global WIDGET_TOPMOST
    WIDGET_TOPMOST = bool(on)
    SETTINGS["widget_topmost"] = WIDGET_TOPMOST
    save_settings(SETTINGS)
    h = WIDGET_HWND
    if h:
        u32.SetWindowPos(h, HWND_TOPMOST if WIDGET_TOPMOST else HWND_NOTOPMOST,
                         0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def _paint_widget(hwnd):
    ps = PAINTSTRUCT()
    hdc = u32.BeginPaint(hwnd, ctypes.byref(ps))
    rc = RECT()
    u32.GetClientRect(hwnd, ctypes.byref(rc))
    # 整窗竖直渐变底色（深蓝夜色）
    _gradient_v(hdc, 0, 0, rc.right, rc.bottom, rgb(30, 46, 74), rgb(13, 21, 34))

    logged = WIDGET_INFO["logged"]
    err = WIDGET_INFO["error"]

    # ---- 顶部：Logo + 标题/版本 + 状态胶囊 ----
    _round_fill(hdc, 14, 12, 38, 36, 8, rgb(26, 108, 214))
    _draw_text(hdc, 21, 15, "Z", rgb(255, 255, 255), -15, 700)
    _draw_text(hdc, 46, 11, "中兴路由管家", rgb(240, 246, 255), -15, 700)
    _draw_text(hdc, 47, 31, "v1.0.0", rgb(112, 146, 192), -11)

    if logged:
        pill_bg, pill_fg, pill_txt, dot_c = (rgb(21, 70, 53), rgb(118, 235, 172),
                                            "已连接", rgb(70, 225, 140))
    elif err:
        pill_bg, pill_fg, pill_txt, dot_c = (rgb(78, 42, 42), rgb(255, 160, 160),
                                             "面板异常", rgb(245, 110, 110))
    else:
        pill_bg, pill_fg, pill_txt, dot_c = (rgb(74, 57, 24), rgb(255, 206, 120),
                                             "未登录", rgb(250, 180, 70))
    pw = 66 if len(pill_txt) <= 3 else 76
    _round_fill(hdc, rc.right - 14 - pw, 12, rc.right - 14, 34, 11, pill_bg)
    _dot(hdc, rc.right - 14 - pw + 15, 23, 3, dot_c)
    _draw_text(hdc, rc.right - 14 - pw + 23, 16, pill_txt, pill_fg, -11, 600)

    # ---- 网速双卡片 ----
    ty1, ty2 = 46, 112
    tw = 131
    _round_fill(hdc, 14, ty1, 14 + tw, ty2, 10, rgb(31, 48, 74))
    _round_fill(hdc, 14 + tw + 10, ty1, rc.right - 14, ty2, 10, rgb(31, 48, 74))
    down_v = (WIDGET_INFO.get("down") or "—") if logged else "—"
    up_v = (WIDGET_INFO.get("up") or "—") if logged else "—"
    _draw_text(hdc, 26, ty1 + 9, "↓ 下行速率", rgb(96, 216, 178), -11, 600)
    _draw_text(hdc, 26, ty1 + 31, down_v, rgb(242, 248, 255), -16, 700)
    _draw_text(hdc, 26 + tw + 10, ty1 + 9, "↑ 上行速率", rgb(250, 190, 98), -11, 600)
    _draw_text(hdc, 26 + tw + 10, ty1 + 31, up_v, rgb(242, 248, 255), -16, 700)

    # ---- 在线设备卡片 ----
    dy1, dy2 = 122, 164
    _round_fill(hdc, 14, dy1, rc.right - 14, dy2, 10, rgb(27, 42, 66))
    _draw_text(hdc, 26, dy1 + 12, "在线设备", rgb(146, 168, 198), -11)
    if logged and WIDGET_INFO.get("count") is not None:
        cnt_txt = "%d 台" % WIDGET_INFO["count"]
        wl = int(WIDGET_INFO.get("wireless") or 0)
        wd = int(WIDGET_INFO.get("wired") or 0)
        detail = "无线 %d · 有线 %d" % (wl, wd) if (wl or wd) else ""
    elif logged:
        cnt_txt, detail = "—", ""
    else:
        cnt_txt, detail = "—", "登录后显示"
    _draw_text(hdc, 96, dy1 + 8, cnt_txt, rgb(242, 248, 255), -16, 700)
    if detail:
        _draw_right(hdc, rc.right - 26, dy1 + 14, detail, rgb(140, 165, 198), -11)

    # ---- 底部：机型 + 路由器地址 ----
    model = WIDGET_INFO.get("model") or "自动识别机型中..."
    if len(model) > 16:
        model = model[:15] + "…"
    _draw_text(hdc, 14, 174, "机型 " + model, rgb(140, 162, 192), -11)
    _draw_right(hdc, rc.right - 14, 174, str(SETTINGS.get("host", "192.168.5.1")),
                rgb(112, 142, 184), -11)
    u32.EndPaint(hwnd, ctypes.byref(ps))
    return 0


def widget_proc(hwnd, msg, wp, lp):
    global WIDGET_DRAG
    if msg == WM_PAINT:
        try:
            return _paint_widget(hwnd)
        except Exception:
            import traceback
            try:
                with open(os.path.join(DATA_DIR, "logs", "widget.log"), "a", encoding="utf-8") as _f:
                    _f.write(traceback.format_exc())
            except Exception:
                pass
            return 0
    if msg == WM_ERASEBKGND:
        return 1
    if msg == WM_SETCURSOR:
        ch = u32.LoadCursorW(None, ctypes.c_void_p(IDC_HAND))
        if ch:
            u32.SetCursor(ch)
        return 1
    if msg == WM_LBUTTONDOWN:
        r = RECT()
        u32.GetWindowRect(hwnd, ctypes.byref(r))
        WIDGET_DRAG = [_short(lp), _short(lp >> 16), r.left, r.top, False]
        u32.SetCapture(hwnd)
        return 0
    if msg == WM_MOUSEMOVE and WIDGET_DRAG:
        x, y = _short(lp), _short(lp >> 16)
        dx, dy = x - WIDGET_DRAG[0], y - WIDGET_DRAG[1]
        if abs(dx) + abs(dy) > 6:
            WIDGET_DRAG[4] = True
            u32.MoveWindow(hwnd, WIDGET_DRAG[2] + dx, WIDGET_DRAG[3] + dy,
                           WIDGET_W, WIDGET_H, True)
        return 0
    if msg == WM_LBUTTONUP and WIDGET_DRAG:
        moved = WIDGET_DRAG[4]
        WIDGET_DRAG = None
        u32.ReleaseCapture()
        if moved:
            r = RECT()
            u32.GetWindowRect(hwnd, ctypes.byref(r))
            SETTINGS["widget_x"], SETTINGS["widget_y"] = r.left, r.top
            save_settings(SETTINGS)
        else:
            _ui_log("widget click -> open panel (%s)" % url_of())
            open_browser(url_of())
        return 0
    if msg == WM_RBUTTONUP:
        widget_menu(hwnd)
        return 0
    return u32.DefWindowProcW(hwnd, msg, wp, lp)


def create_widget():
    global WIDGET_HWND, WIDGET_TOPMOST
    if WIDGET_HWND:
        return
    register_class("ZteRouterWidget", widget_proc, cursor=IDC_HAND)
    wa = RECT()
    u32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(wa), 0)
    x = int(SETTINGS.get("widget_x", -1))
    y = int(SETTINGS.get("widget_y", -1))
    if x < 0 or y < 0:
        x = wa.right - WIDGET_W - 18
        y = wa.bottom - WIDGET_H - 18
    WIDGET_TOPMOST = bool(SETTINGS.get("widget_topmost", True))
    ex = WS_EX_TOOLWINDOW | WS_EX_LAYERED
    h = u32.CreateWindowExW(ex, "ZteRouterWidget", "中兴路由管家桌面组件",
                            WS_POPUP | WS_VISIBLE, x, y, WIDGET_W, WIDGET_H,
                            0, 0, k32.GetModuleHandleW(None), None)
    if not h:
        return
    WIDGET_HWND = h
    try:
        rgn = g32.CreateRoundRectRgn(0, 0, WIDGET_W + 1, WIDGET_H + 1, 18, 18)
        if rgn:
            u32.SetWindowRgn(h, rgn, True)
    except Exception:
        pass
    u32.SetLayeredWindowAttributes(h, 0, 246, LWA_ALPHA)
    u32.SetWindowPos(h, HWND_TOPMOST if WIDGET_TOPMOST else HWND_NOTOPMOST,
                     0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    _refresh_widget_info()


def hide_widget():
    global WIDGET_HWND
    if WIDGET_HWND:
        u32.DestroyWindow(WIDGET_HWND)
        WIDGET_HWND = 0


def toggle_widget():
    if WIDGET_HWND:
        hide_widget()
        SETTINGS["widget"] = False
    else:
        create_widget()
        SETTINGS["widget"] = True
    save_settings(SETTINGS)


DLG_RESULT = []


def input_dialog(title, prompt, default):
    """纯 Win32 输入对话框，返回输入字符串或 None"""
    DLG_RESULT.clear()
    edit_hwnd = [0]

    def dlg_proc(hwnd, msg, wp, lp):
        if msg == WM_COMMAND:
            cid = wp & 0xFFFF
            if cid == 1003:  # 确定
                n = u32.GetWindowTextLengthW(edit_hwnd[0])
                buf = ctypes.create_unicode_buffer(n + 1)
                u32.GetWindowTextW(edit_hwnd[0], buf, n + 1)
                DLG_RESULT.append(buf.value.strip())
                u32.DestroyWindow(hwnd)
                return 0
            if cid == 1004:  # 取消
                u32.DestroyWindow(hwnd)
                return 0
        if msg == WM_CLOSE:
            u32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            u32.PostQuitMessage(0)
            return 0
        return u32.DefWindowProcW(hwnd, msg, wp, lp)

    if not register_class("ZteRouterInputDlg", dlg_proc):
        return None
    h = u32.CreateWindowExW(WS_EX_DLGMODALFRAME, "ZteRouterInputDlg", title,
                            WS_POPUP | WS_CAPTION | WS_SYSMENU | WS_VISIBLE,
                            200, 160, 420, 155, 0, 0, k32.GetModuleHandleW(None), None)
    if not h:
        return None
    cls_static = "Static"
    cls_edit = "Edit"
    cls_button = "Button"
    u32.CreateWindowExW(0, cls_static, prompt, WS_CHILD | WS_VISIBLE | SS_LEFT,
                        18, 16, 380, 28, h, 1001, 0, None)
    edit_hwnd[0] = u32.CreateWindowExW(0, cls_edit, default,
                                       WS_CHILD | WS_VISIBLE | WS_BORDER | WS_TABSTOP | ES_AUTOHSCROLL,
                                       18, 50, 380, 26, h, 1002, 0, None)
    u32.CreateWindowExW(0, cls_button, "确定", WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_DEFPUSHBUTTON,
                        210, 92, 88, 28, h, 1003, 0, None)
    u32.CreateWindowExW(0, cls_button, "取消", WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_PUSHBUTTON,
                        310, 92, 88, 28, h, 1004, 0, None)
    u32.ShowWindow(h, 1)
    u32.SetForegroundWindow(h)
    m = MSG()
    while u32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
        u32.TranslateMessage(ctypes.byref(m))
        u32.DispatchMessageW(ctypes.byref(m))
    return DLG_RESULT[0] if DLG_RESULT else None


def edit_router_dialog(hwnd):
    cur = "%s:%d" % (SETTINGS.get("host", "192.168.5.1"), SETTINGS["port"])
    v = input_dialog("设置路由器地址", "输入路由器后台 IP 和端口（例如 192.168.1.1:8900）：", cur)
    if not v:
        return
    if ":" in v:
        host, port_s = v.rsplit(":", 1)
        try:
            port = int(port_s)
        except Exception:
            u32.MessageBoxW(hwnd, "端口格式不对，请输入数字。", APP_NAME, MB_OK | MB_ICONERROR)
            return
    else:
        host, port = v, SETTINGS["port"]
    if not host:
        return
    SETTINGS["host"] = host
    SETTINGS["port"] = port
    save_settings(SETTINGS)
    u32.MessageBoxW(hwnd, "已保存路由器地址，程序将立即重启生效。", APP_NAME,
                    MB_OK | MB_ICONINFORMATION | MB_SYSTEMMODAL)
    restart_app()


def copy_to_clipboard(text):
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = wintypes.LPVOID
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.EmptyClipboard.argtypes = []
    u32.SetClipboardData.restype = wintypes.HANDLE
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    u32.CloseClipboard.argtypes = []
    data = text.encode("utf-16-le") + b"\x00\x00"
    hg = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not hg:
        return
    ptr = k32.GlobalLock(hg)
    if ptr:
        ctypes.memmove(ptr, data, len(data))
        k32.GlobalUnlock(hg)
        if u32.OpenClipboard(0):
            u32.EmptyClipboard()
            u32.SetClipboardData(CF_UNICODETEXT, hg)
            u32.CloseClipboard()
            return
    k32.GlobalFree(hg)


def tray_main(srv):
    WM_TASKBARCREATED = u32.RegisterWindowMessageW("TaskbarCreated")
    nid = NOTIFYICONDATAW()
    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    nid.uID = 1
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
    nid.uCallbackMessage = WM_TRAY
    nid.szTip = "%s v%s" % (APP_NAME, APP_VER)

    icon_path = os.path.join(RES_DIR, "app.ico")
    hicon = 0
    if os.path.exists(icon_path):
        hicon = u32.LoadImageW(0, icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE)
    if not hicon and getattr(sys, "frozen", False):
        sh32.ExtractIconExW.argtypes = [wintypes.LPCWSTR, ctypes.c_int,
                                        ctypes.POINTER(wintypes.HICON),
                                        ctypes.POINTER(wintypes.HICON), wintypes.UINT]
        big = wintypes.HICON()
        sh32.ExtractIconExW(sys.executable, 0, ctypes.byref(big), None, 1)
        hicon = big.value
    nid.hIcon = hicon

    def do_quit(hwnd):
        hide_widget()
        sh32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        if hicon:
            u32.DestroyIcon(hicon)
        try:
            srv.shutdown()
            srv.server_close()
        except Exception:
            pass
        u32.DestroyWindow(hwnd)

    def show_menu(hwnd):
        hm = u32.CreatePopupMenu()
        u32.AppendMenuW(hm, MF_STRING, 1, "打开控制面板")
        u32.AppendMenuW(hm, MF_STRING, 2, "设置路由器地址...")
        u32.AppendMenuW(hm, MF_STRING, 3, "复制访问地址")
        u32.AppendMenuW(hm, MF_STRING, 4, "打开数据目录")
        u32.AppendMenuW(hm, MF_STRING | (MF_CHECKED if WIDGET_HWND else MF_UNCHECKED),
                        6, "桌面组件（挂载/隐藏）")
        u32.AppendMenuW(hm, 0x00000800, 0, None)  # MENUITEMSEPARATOR
        u32.AppendMenuW(hm, MF_STRING, 5, "退出")
        u32.SetForegroundWindow(hwnd)
        u32.PostMessageW(hwnd, WM_NULL, 0, 0)
        pt = POINT()
        u32.GetCursorPos(ctypes.byref(pt))
        cmd = u32.TrackPopupMenuEx(hm, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, hwnd, None)
        u32.DestroyMenu(hm)
        if cmd == 1:
            open_browser(url_of())
        elif cmd == 2:
            edit_router_dialog(hwnd)
        elif cmd == 3:
            url = url_of()
            copy_to_clipboard(url)
            u32.MessageBoxW(hwnd, "访问地址已复制：\n" + url, APP_NAME,
                            MB_OK | MB_ICONINFORMATION | MB_SYSTEMMODAL)
        elif cmd == 4:
            os.startfile(DATA_DIR)
        elif cmd == 5:
            do_quit(hwnd)
        elif cmd == 6:
            toggle_widget()

    def wndproc(hwnd, msg, wp, lp):
        if msg == WM_TRAY:
            low = lp & 0xFFFF
            if low == WM_RBUTTONUP:
                show_menu(hwnd)
            elif low in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                open_browser(url_of())
            return 0
        if msg == WM_TASKBARCREATED:
            sh32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
            return 0
        if msg in (WM_CLOSE, WM_DESTROY):
            if msg == WM_CLOSE:
                do_quit(hwnd)
            else:
                u32.PostQuitMessage(0)
            return 0
        return u32.DefWindowProcW(hwnd, msg, wp, lp)

    cb = WNDPROC(wndproc)
    if not register_class("ZteRouterManagerTray", wndproc):
        raise RuntimeError("注册托盘窗口类失败")
    hwnd = u32.CreateWindowExW(0, "ZteRouterManagerTray", APP_NAME,
                               WS_POPUP, 0, 0, 0, 0, 0, 0,
                               k32.GetModuleHandleW(None), None)
    if not hwnd:
        raise RuntimeError("创建托盘窗口失败")
    nid.hWnd = hwnd
    sh32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

    # 桌面组件：默认按设置挂载，并启动状态刷新线程
    threading.Thread(target=widget_refresh_loop, daemon=True).start()
    if SETTINGS.get("widget", True):
        create_widget()

    m = MSG()
    while u32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
        u32.TranslateMessage(ctypes.byref(m))
        u32.DispatchMessageW(ctypes.byref(m))
    hide_widget()
    sh32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
    if hicon:
        u32.DestroyIcon(hicon)
    try:
        srv.shutdown()
        srv.server_close()
    except Exception:
        pass


def run():
    if not single_instance():
        if SETTINGS.get("open_browser", True):
            open_browser(url_of())
        return

    srv, err = start_server()
    if err:
        open_browser(url_of())
        return

    if SETTINGS.get("open_browser", True):
        threading.Timer(0.6, lambda: open_browser(url_of())).start()
    tray_main(srv)


if __name__ == "__main__":
    run()
