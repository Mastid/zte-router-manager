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


# ---------- 任务栏组件：托盘左侧的胶囊 + 上方弹出详情卡 ----------
POPUP_HWND = 0
PILL_H = 27
PILL_W = 136
PILL_FONT_H = 12
PILL_HOVER = False
PILL_OPEN = False
POPUP_S = 1.0
WIDGET_HWND = 0
WIDGET_INFO = {"logged": False, "error": None, "family": "", "model": "",
               "down": "", "up": "", "count": None, "wired": 0, "wireless": 0}
WIDGET_TICK = 0

WM_ACTIVATE = 0x0006
WM_MOUSELEAVE = 0x02A3
WM_KEYDOWN = 0x0100
TME_LEAVE = 0x00000002
SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOW = 5
SWP_NOZORDER = 0x0004
POPUP_CHECK = WM_USER + 9
WS_EX_TOPMOST = 0x00000008
VK_ESCAPE = 0x1B


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("hwndTrack", wintypes.HWND), ("dwHoverTime", wintypes.DWORD)]


class _TEXT_SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


try:
    u32.FindWindowExW.restype = wintypes.HWND
    u32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    u32.GetDC.restype = wintypes.HDC
    u32.GetDC.argtypes = [wintypes.HWND]
    u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    u32.IsWindowVisible.restype = wintypes.BOOL
    u32.IsWindowVisible.argtypes = [wintypes.HWND]
    u32.GetForegroundWindow.restype = wintypes.HWND
    u32.GetDpiForWindow.argtypes = [wintypes.HWND]
    u32.GetDpiForWindow.restype = ctypes.c_uint
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
    u32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    u32.BringWindowToTop.argtypes = [wintypes.HWND]
    k32.GetCurrentThreadId.restype = wintypes.DWORD
    u32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
    g32.GetTextExtentPoint32W.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int,
                                          ctypes.POINTER(_TEXT_SIZE)]
    g32.GetTextExtentPoint32W.restype = wintypes.BOOL
    g32.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    g32.GetPixel.restype = wintypes.DWORD
    g32.Polyline.argtypes = [wintypes.HDC, ctypes.c_void_p, ctypes.c_int]
    g32.Polyline.restype = wintypes.BOOL
    u32.UpdateLayeredWindow.restype = wintypes.BOOL
    u32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p,
                                        wintypes.HDC, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                        wintypes.DWORD]
    u32.ValidateRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
    g32.CreateDIBSection.restype = wintypes.HBITMAP
    g32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                     ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    g32.GdiFlush.restype = wintypes.BOOL
    g32.CreateCompatibleDC.restype = wintypes.HDC
    g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    g32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    g32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    g32.DeleteDC.argtypes = [wintypes.HDC]
    g32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    g32.BitBlt.restype = wintypes.BOOL
except Exception:
    pass
SRCCOPY = 0x00CC0020


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", wintypes.BYTE), ("BlendFlags", wintypes.BYTE),
                ("SourceConstantAlpha", wintypes.BYTE), ("AlphaFormat", wintypes.BYTE)]


ANTIALIASED_QUALITY = 4
ULW_ALPHA = 2
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1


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


def _make_font(height, weight=400, face="Microsoft YaHei", quality=CLEARTYPE_QUALITY):
    charset = GB2312_CHARSET if face == "Microsoft YaHei" else 1  # 非雅黑用 DEFAULT_CHARSET
    return g32.CreateFontW(height, 0, 0, 0, weight, 0, 0, 0,
                           charset, 0, 0, quality, 0, face)


def _draw_text(hdc, x, y, text, color, height=-14, weight=400, face="Microsoft YaHei",
              quality=CLEARTYPE_QUALITY):
    font = _make_font(height, weight, face, quality)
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
    box = max(120, abs(int(height)) * 20)
    rc = RECT(right - box, y, right, y + abs(height) + 8)
    u32.DrawTextW(hdc, text, len(text), ctypes.byref(rc),
                  DT_RIGHT | DT_SINGLELINE | DT_TOP | DT_NOPREFIX)
    g32.SelectObject(hdc, old)
    g32.DeleteObject(font)


def _text_w(text, height, weight=600, face="Microsoft YaHei"):
    """测量单行文字像素宽"""
    hdc = u32.GetDC(0)
    if not hdc:
        return len(text) * abs(int(height))
    font = _make_font(height, weight, face)
    old = g32.SelectObject(hdc, font)
    sz = _TEXT_SIZE()
    ok = 0
    try:
        ok = g32.GetTextExtentPoint32W(hdc, text, len(text), ctypes.byref(sz))
    except Exception:
        pass
    g32.SelectObject(hdc, old)
    g32.DeleteObject(font)
    u32.ReleaseDC(0, hdc)
    if not ok:
        sz.cx = len(text) * abs(int(height))
    return int(sz.cx)


def _fit_text(text, height, weight, maxw):
    """超宽时截断并补省略号"""
    if _text_w(text, height, weight) <= maxw:
        return text
    while len(text) > 1 and _text_w(text + "…", height, weight) > maxw:
        text = text[:-1]
    return text + "…"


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
    try:
        _dock_pill()
    except Exception:
        pass
    h = WIDGET_HWND
    if h:
        try:
            u32.InvalidateRect(h, None, False)
        except Exception:
            pass
    if POPUP_HWND and PILL_OPEN:
        try:
            u32.InvalidateRect(POPUP_HWND, None, False)
        except Exception:
            pass


def widget_refresh_loop():
    while True:
        _refresh_widget_info()
        time.sleep(2)


# ---- 胶囊文案与配色 ----
def _compact_rate(v):
    s = str(v or "").strip()
    if not s or s == "—":
        return "—"
    m = re.match(r"^([\d.]+)\s*(K|M|G)?(bps|B/s)?$", s, re.I)
    if not m:
        return s
    num, pre = m.group(1), (m.group(2) or "").upper()
    try:
        fv = float(num)
        if pre == "" and fv < 1:
            return "0"
        if fv >= 100:
            return str(int(round(fv))) + pre
    except Exception:
        pass
    return num + pre


def _pill_text():
    if WIDGET_INFO["logged"]:
        s = "↓%s ↑%s" % (_compact_rate(WIDGET_INFO.get("down")),
                         _compact_rate(WIDGET_INFO.get("up")))
        cnt = WIDGET_INFO.get("count")
        if cnt is not None:
            try:
                s += " · %d台" % int(cnt)
            except Exception:
                pass
        return s
    if WIDGET_INFO.get("error"):
        return "面板异常"
    return "未登录"


# Windows 11 任务栏托盘百分比（电池等）用的就是 Segoe UI Variable Small 9pt
PILL_FACE = "Segoe UI Variable Small"
PILL_WEIGHT = 700  # 粗体，与用户要求一致


def _pill_face():
    # 与系统托盘「72%」同一字体；中文由 GDI 字体链接自动补雅黑
    return PILL_FACE


def _pill_metrics(text, tb_h):
    # 与系统托盘文字同一字号（9pt = 12px）、常规字重、同一行高
    ph = max(24, min(30, int(round(tb_h * 0.56))))
    th = 12
    pad = max(7, int(ph * 0.26))
    isz = max(12, int(round(ph * 0.46)))
    gap = max(4, int(ph * 0.16))
    tw = _text_w(text, -th, PILL_WEIGHT, _pill_face())
    pw = pad + isz + gap + tw + pad
    return ph, th, pw


def _taskbar_free_right(tb, tb_rect, right_limit, tb_w, tb_h):
    """托盘左侧可能已有别的任务栏挂件（如电池条），避开它们的左边界"""
    gap = max(2, int(tb_h * 0.10))
    limit = [right_limit - gap]
    ep = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(h, l):
        try:
            if not u32.IsWindowVisible(h):
                return True
            r = RECT()
            if not u32.GetWindowRect(h, ctypes.byref(r)):
                return True
            w, hh = r.right - r.left, r.bottom - r.top
            if w <= 0 or hh <= 0 or w > tb_w * 0.4 or hh < tb_h * 0.6:
                return True
            if r.right <= right_limit + 2 and r.left >= tb_rect.left + tb_w // 2:
                if r.left - gap < limit[0]:
                    limit[0] = r.left - gap
        except Exception:
            pass
        return True

    try:
        cb = ep(_cb)
        u32.EnumChildWindows(tb, ctypes.cast(cb, ctypes.c_void_p), 0)
    except Exception:
        pass
    return max(tb_rect.left + tb_w // 2, limit[0])


def _dock_pill():
    """把胶囊贴到任务栏托盘通知区左侧，跟随任务栏高度/位置变化"""
    global PILL_W, PILL_H, PILL_FONT_H
    h = WIDGET_HWND
    if not h:
        return
    tb = u32.FindWindowW("Shell_TrayWnd", None)
    if not tb:
        return
    tr = RECT()
    u32.GetWindowRect(tb, ctypes.byref(tr))
    tb_w, tb_h = tr.right - tr.left, tr.bottom - tr.top
    text = _pill_text()
    ph, th, pw = _pill_metrics(text, tb_h if 16 <= tb_h <= 96 else 48)
    PILL_H, PILL_FONT_H, PILL_W = ph, th, pw
    if tb_w >= tb_h:  # 横向任务栏（底部/顶部）
        tray = u32.FindWindowExW(tb, 0, "TrayNotifyWnd", None)
        if tray:
            rr = RECT()
            u32.GetWindowRect(tray, ctypes.byref(rr))
            right_limit = rr.left
        else:
            right_limit = tr.right - int(tb_h * 4)
        right_limit = _taskbar_free_right(tb, tr, right_limit, tb_w, tb_h)
        x = right_limit - pw
        if x < tr.left + 4:
            x = tr.left + 4
        y = tr.top + (tb_h - ph) // 2
    else:  # 竖向任务栏：退到工作区右下角
        wa = RECT()
        u32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(wa), 0)
        x, y = wa.right - pw - 8, wa.bottom - ph - 8
    cur = RECT()
    u32.GetWindowRect(h, ctypes.byref(cur))
    size_now = (cur.right - cur.left, cur.bottom - cur.top)
    moved = pos_changed = (cur.left, cur.top) != (x, y) or size_now != (pw, ph)
    if moved:
        u32.SetWindowPos(h, HWND_TOPMOST, x, y, pw, ph, SWP_NOACTIVATE | SWP_SHOWWINDOW)
    else:
        # 始终压回最顶，防止点任务栏后任务栏跑到胶囊上面
        u32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    if pos_changed and PILL_OPEN and POPUP_HWND and u32.IsWindowVisible(POPUP_HWND):
        try:
            _place_popup()
        except Exception:
            pass


SWP_SHOWWINDOW = 0x0040


def _theme_light():
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        light = bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
        winreg.CloseKey(k)
        return light
    except Exception:
        return True


def _pill_theme():
    """返回 (玻璃染色 RGB, 墨色 RGB, 基础不透明度 0-255)"""
    if _theme_light():
        return (252, 252, 253), (28, 30, 34), 132
    return (40, 42, 46), (242, 243, 246), 140


class _Dib(object):
    """32bpp 顶朝下 DIB 画布"""

    def __init__(self, w, h):
        self.w, self.h = w, h
        bi = BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = w
        bi.bmiHeader.biHeight = -h
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = 0
        self.bi = bi
        self.bits = ctypes.c_void_p()
        self.dc0 = u32.GetDC(0)
        self.mdc = g32.CreateCompatibleDC(self.dc0)
        self.hbmp = g32.CreateDIBSection(self.dc0, ctypes.byref(self.bi), 0,
                                         ctypes.byref(self.bits), None, 0)
        self.old = g32.SelectObject(self.mdc, self.hbmp) if self.hbmp else 0

    def ok(self):
        return bool(self.mdc and self.hbmp)

    def close(self):
        try:
            if self.hbmp:
                g32.SelectObject(self.mdc, self.old)
                g32.DeleteObject(self.hbmp)
            if self.mdc:
                g32.DeleteDC(self.mdc)
            if self.dc0:
                u32.ReleaseDC(0, self.dc0)
        except Exception:
            pass


def _render_pill_bitmap(w, h, txt, logged, hover, open_):
    """画磨砂胶囊：返回预乘 BGRA 字节串（圆角外全透明）"""
    tint, ink, ga = _pill_theme()
    if open_:
        ga = min(235, ga + 55)
    elif hover:
        ga = min(230, ga + 32)

    # 1) 内容画布：白底黑字（GDI 抗锯齿灰度即覆盖率）
    dib = _Dib(w, h)
    if not dib.ok():
        return None
    mdc = dib.mdc
    white = g32.CreateSolidBrush(rgb(255, 255, 255))
    rcf = RECT(0, 0, w, h)
    u32.FillRect(mdc, ctypes.byref(rcf), white)
    g32.DeleteObject(white)

    pad = max(7, int(h * 0.26))
    isz = max(12, int(round(h * 0.46)))
    iy = (h - isz) // 2
    _draw_wifi(mdc, pad, iy, isz, rgb(0, 0, 0), ANTIALIASED_QUALITY)
    th = PILL_FONT_H
    tx = pad + isz + max(4, int(h * 0.16))
    ty = (h - th) // 2 - max(0, h // 30)
    _draw_text(mdc, tx, ty, txt, rgb(0, 0, 0), -th, PILL_WEIGHT, _pill_face(), ANTIALIASED_QUALITY)
    try:
        g32.GdiFlush()
    except Exception:
        pass
    raw = ctypes.string_at(dib.bits, w * h * 4)
    dib.close()

    # 2) 逐像素：玻璃染色 + 墨色覆盖 + 圆角遮罩 → 预乘 alpha
    R = 0.26 * h
    a0 = ga / 255.0
    tr, tg, tb = tint
    ir, ig, ib = ink
    if not logged:
        # 未登录/异常时墨色淡一些
        ir = int(ir * 0.35 + 150 * 0.65) if _theme_light() else int(ir * 0.6 + 120 * 0.4)
        ig = int(ig * 0.35 + 150 * 0.65) if _theme_light() else int(ig * 0.6 + 120 * 0.4)
        ib = int(ib * 0.35 + 152 * 0.65) if _theme_light() else int(ib * 0.6 + 124 * 0.4)
    out = bytearray(w * h * 4)
    for y in range(h):
        fy = y + 0.5
        dy = 0.0
        if fy < R:
            dy = R - fy
        elif fy > h - R:
            dy = fy - (h - R)
        row = y * w * 4
        for x in range(w):
            o = row + x * 4
            lum = (raw[o] * 0.114 + raw[o + 1] * 0.587 + raw[o + 2] * 0.299) / 255.0
            c = 1.0 - lum
            if c < 0.0:
                c = 0.0
            elif c > 1.0:
                c = 1.0
            m = 1.0
            if dy > 0.0:
                fx = x + 0.5
                dx = 0.0
                if fx < R:
                    dx = R - fx
                elif fx > w - R:
                    dx = fx - (w - R)
                if dx > 0.0:
                    mm = R - (dx * dx + dy * dy) ** 0.5 + 0.5
                    m = 0.0 if mm < 0.0 else (1.0 if mm > 1.0 else mm)
            if m <= 0.0:
                continue
            k = a0 * (1.0 - c)
            A = c + k                       # alpha 0..1
            pr = ir * c + tr * k
            pg = ig * c + tg * k
            pb = ib * c + tb * k
            out[o] = int(pb * m + 0.5)
            out[o + 1] = int(pg * m + 0.5)
            out[o + 2] = int(pr * m + 0.5)
            out[o + 3] = int(A * 255.0 * m + 0.5)
    return bytes(out)


def _begin_buf(hwnd):
    ps = PAINTSTRUCT()
    hdc = u32.BeginPaint(hwnd, ctypes.byref(ps))
    rc = RECT()
    u32.GetClientRect(hwnd, ctypes.byref(rc))
    mdc = g32.CreateCompatibleDC(hdc)
    bmp = g32.CreateCompatibleBitmap(hdc, max(1, rc.right), max(1, rc.bottom))
    old = g32.SelectObject(mdc, bmp)
    return ps, hdc, mdc, bmp, old, rc


def _draw_wifi(mdc, x, y, size, color, quality=CLEARTYPE_QUALITY):
    """线稿 Wi-Fi 图标：优先用系统图标字体（与托盘同款），没有字体再手画两道弧 + 圆点"""
    try:
        windir = os.environ.get("WINDIR", r"C://Windows")
        face = None
        if os.path.exists(os.path.join(windir, "Fonts", "SegoeIcons.ttf")):
            face = "Segoe Fluent Icons"
        elif os.path.exists(os.path.join(windir, "Fonts", "segmdl2.ttf")):
            face = "Segoe MDL2 Assets"
        if face:
            glyph = "\ue701"  # Wifi 满格
            gh = max(10, int(round(size * 1.12)))
            gw = _text_w(glyph, -gh, 400, face)
            if 0 < gw <= size * 2:
                _draw_text(mdc, x + (size - gw) // 2, y - max(1, int(round(size * 0.10))),
                           glyph, color, -gh, 400, face, quality)
                return
    except Exception:
        pass
    import math
    cx = x + size / 2.0
    cy = y + size * 0.82
    pen = g32.CreatePen(0, max(1, int(round(size * 0.115))), color)
    old = g32.SelectObject(mdc, pen)
    for rad in (size * 0.40, size * 0.78):
        pts = (POINT * 11)()
        for k in range(11):
            ang = math.radians(45 + (135 - 45) * k / 10.0)
            pts[k].x = int(round(cx + rad * math.cos(ang)))
            pts[k].y = int(round(cy - rad * math.sin(ang)))
        g32.Polyline(mdc, pts, 11)
    g32.SelectObject(mdc, old)
    g32.DeleteObject(pen)
    _dot(mdc, int(round(cx)), int(round(cy)),
         max(1, int(round(size * 0.105))), color)


def _paint_pill(hwnd):
    w, h = PILL_W, PILL_H
    if w <= 0 or h <= 0:
        return 0
    txt = _pill_text()
    logged = bool(WIDGET_INFO.get("logged"))
    buf = _render_pill_bitmap(w, h, txt, logged, PILL_HOVER, PILL_OPEN)
    if buf:
        dib = _Dib(w, h)
        if dib.ok():
            try:
                ctypes.memmove(dib.bits, buf, len(buf))
                size = _TEXT_SIZE(w, h)
                src = POINT(0, 0)
                blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
                u32.UpdateLayeredWindow(hwnd, dib.dc0, None, ctypes.byref(size),
                                        dib.mdc, ctypes.byref(src), 0,
                                        ctypes.byref(blend), ULW_ALPHA)
            finally:
                dib.close()
    try:
        u32.ValidateRect(hwnd, None)
    except Exception:
        pass
    return 0


# ---- 弹出详情卡 ----
def _popup_scale():
    try:
        tb = u32.FindWindowW("Shell_TrayWnd", None)
        dpi = u32.GetDpiForWindow(tb) if tb else 96
        s = dpi / 96.0
    except Exception:
        s = 1.0
    return max(1.0, min(2.0, s))


def _place_popup():
    h = POPUP_HWND
    if not h or not WIDGET_HWND:
        return
    s = POPUP_S
    pw, ph = int(324 * s), int(214 * s)
    pr = RECT()
    u32.GetWindowRect(WIDGET_HWND, ctypes.byref(pr))
    sw = u32.GetSystemMetrics(0)
    x = (pr.left + pr.right) // 2 - pw // 2
    if x + pw > sw - 8:
        x = sw - 8 - pw
    if x < 8:
        x = 8
    gap = max(4, int(8 * s))
    y = pr.top - ph - gap
    if y < 8:
        y = pr.bottom + gap
    u32.SetWindowPos(h, HWND_TOPMOST, x, y, pw, ph, SWP_NOACTIVATE)
    try:
        rr = int(28 * s)
        rgn = g32.CreateRoundRectRgn(0, 0, pw + 1, ph + 1, rr, rr)
        if rgn:
            u32.SetWindowRgn(h, rgn, True)
    except Exception:
        pass


def _force_foreground(h):
    """把弹窗拉到前台（跨线程附加输入队列，绕开前台锁，保证失焦能自动收起）"""
    try:
        fg = u32.GetForegroundWindow()
        cur = k32.GetCurrentThreadId()
        other = u32.GetWindowThreadProcessId(fg, None) if fg else 0
        if other and other != cur:
            u32.AttachThreadInput(cur, other, True)
            u32.SetForegroundWindow(h)
            u32.BringWindowToTop(h)
            u32.AttachThreadInput(cur, other, False)
        else:
            u32.SetForegroundWindow(h)
            u32.BringWindowToTop(h)
    except Exception:
        pass


def _show_popup():
    global POPUP_HWND, PILL_OPEN, POPUP_S
    if not WIDGET_HWND:
        return
    if not POPUP_HWND:
        register_class("ZteRouterPopup", popup_proc, cursor=IDC_HAND)
        POPUP_HWND = u32.CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_TOPMOST, "ZteRouterPopup",
                                         "中兴路由管家", WS_POPUP, 0, 0, 10, 10,
                                         0, 0, k32.GetModuleHandleW(None), None)
    if not POPUP_HWND:
        return
    PILL_OPEN = True
    POPUP_S = _popup_scale()
    _place_popup()
    u32.ShowWindow(POPUP_HWND, SW_SHOWNORMAL)
    _force_foreground(POPUP_HWND)
    u32.InvalidateRect(POPUP_HWND, None, False)
    if WIDGET_HWND:
        u32.InvalidateRect(WIDGET_HWND, None, False)


def _hide_popup():
    global PILL_OPEN
    PILL_OPEN = False
    h = POPUP_HWND
    if h:
        try:
            u32.ShowWindow(h, SW_HIDE)
        except Exception:
            pass
    if WIDGET_HWND:
        try:
            u32.InvalidateRect(WIDGET_HWND, None, False)
        except Exception:
            pass


def _paint_popup(hwnd):
    ps, hdc, mdc, bmp, old, rc = _begin_buf(hwnd)
    s = POPUP_S if POPUP_S else 1.0

    def P(v):
        return int(round(v * s))

    bg = rgb(247, 248, 250)
    line = rgb(226, 229, 235)
    ink = rgb(26, 29, 36)
    sub = rgb(108, 115, 127)
    blue = rgb(26, 108, 214)
    _round_border(mdc, 0, 0, rc.right + 1, rc.bottom + 1, P(28), bg, line)

    logged = WIDGET_INFO["logged"]
    err = WIDGET_INFO.get("error")

    # 头部：Logo + 标题 + 状态胶囊
    isz = P(22)
    ix, iy = P(18), P(15)
    _round_fill(mdc, ix, iy, ix + isz, iy + isz, int(isz * 0.55), blue)
    fh = int(isz * 0.68)
    zw = _text_w("Z", -fh, 700)
    _draw_text(mdc, ix + (isz - zw) // 2, iy + (isz - fh) // 2 - P(1), "Z",
               rgb(255, 255, 255), -fh, 700)
    _draw_text(mdc, P(48), P(16), "中兴路由管家", ink, -P(15), 700)

    if logged:
        pbg, pfg, dc, ptxt = rgb(226, 243, 232), rgb(24, 138, 74), rgb(36, 168, 92), "已连接"
    elif err:
        pbg, pfg, dc, ptxt = rgb(251, 233, 233), rgb(192, 69, 63), rgb(214, 88, 80), "面板异常"
    else:
        pbg, pfg, dc, ptxt = rgb(238, 240, 243), rgb(107, 114, 128), rgb(154, 161, 172), "未登录"
    pw = P(74)
    px1 = rc.right - P(16) - pw
    py1 = P(14)
    phh = P(24)
    _round_fill(mdc, px1, py1, px1 + pw, py1 + phh, P(24), pbg)
    _dot(mdc, px1 + P(13), py1 + phh // 2, P(3), dc)
    _draw_text(mdc, px1 + P(22), py1 + P(4), ptxt, pfg, -P(12), 600)

    # 速率两列
    down = (WIDGET_INFO.get("down") or "—") if logged else "—"
    up = (WIDGET_INFO.get("up") or "—") if logged else "—"
    colw = (rc.right - P(18) * 2) // 2
    _draw_text(mdc, P(18), P(52), "↓ 下行速率", sub, -P(12), 400)
    _draw_text(mdc, P(18), P(68), _fit_text(down, -P(21), 700, colw - P(10)), ink, -P(21), 700)
    cx2 = P(18) + colw + P(10)
    _draw_text(mdc, cx2, P(52), "↑ 上行速率", sub, -P(12), 400)
    _draw_text(mdc, cx2, P(68), _fit_text(up, -P(21), 700, colw - P(10)), ink, -P(21), 700)

    # 分隔线
    rc_line = RECT(P(18), P(110), rc.right - P(18), P(110) + max(1, P(1)))
    brush = g32.CreateSolidBrush(rgb(228, 231, 236))
    u32.FillRect(mdc, ctypes.byref(rc_line), brush)
    g32.DeleteObject(brush)

    # 在线设备
    _draw_text(mdc, P(18), P(124), "在线设备", sub, -P(12), 400)
    if logged and WIDGET_INFO.get("count") is not None:
        cnt = "%d 台" % WIDGET_INFO["count"]
        wl = int(WIDGET_INFO.get("wireless") or 0)
        wd = int(WIDGET_INFO.get("wired") or 0)
        detail = "无线 %d · 有线 %d" % (wl, wd) if (wl or wd) else ""
    else:
        cnt = "—"
        detail = "登录后显示" if not logged else ""
    _draw_text(mdc, P(86), P(119), cnt, ink, -P(17), 700)
    if detail:
        _draw_right(mdc, rc.right - P(18), P(124), detail, sub, -P(12), 400)

    # 机型
    model = WIDGET_INFO.get("model") or "自动识别机型中…"
    _draw_text(mdc, P(18), P(156), "机型", sub, -P(12), 400)
    _draw_text(mdc, P(86), P(153), _fit_text(model, -P(13), 600, rc.right - P(18) - P(86)),
               ink, -P(13), 600)

    # 底部：地址 + 打开面板提示
    _draw_text(mdc, P(18), P(187), "地址 " + str(SETTINGS.get("host", "192.168.5.1")),
               sub, -P(12), 400)
    _draw_right(mdc, rc.right - P(18), P(184), "打开控制面板 ›", blue, -P(13), 700)

    g32.BitBlt(hdc, 0, 0, rc.right, rc.bottom, mdc, 0, 0, SRCCOPY)
    g32.SelectObject(mdc, old)
    g32.DeleteObject(bmp)
    g32.DeleteDC(mdc)
    u32.EndPaint(hwnd, ctypes.byref(ps))
    return 0


def popup_proc(hwnd, msg, wp, lp):
    if msg == WM_PAINT:
        try:
            return _paint_popup(hwnd)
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
    if msg == WM_ACTIVATE:
        if (wp & 0xFFFF) == 0:
            u32.PostMessageW(hwnd, POPUP_CHECK, 0, 0)
        return 0
    if msg == POPUP_CHECK:
        fg = u32.GetForegroundWindow()
        if fg != hwnd and fg != WIDGET_HWND:
            _hide_popup()
        return 0
    if msg == WM_KEYDOWN and wp == VK_ESCAPE:
        _hide_popup()
        return 0
    if msg == WM_LBUTTONUP:
        _hide_popup()
        _ui_log("popup click -> open panel (%s)" % url_of())
        open_browser(url_of())
        return 0
    return u32.DefWindowProcW(hwnd, msg, wp, lp)


def widget_menu(hwnd):
    hm = u32.CreatePopupMenu()
    u32.AppendMenuW(hm, MF_STRING, 1, "打开控制面板")
    u32.AppendMenuW(hm, MF_STRING, 2, "立即刷新")
    u32.AppendMenuW(hm, MF_STRING, 4, "隐藏任务栏组件")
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
    elif cmd == 4:
        SETTINGS["widget"] = False
        save_settings(SETTINGS)
        hide_widget()
    elif cmd == 5:
        hw = u32.FindWindowW("ZteRouterManagerTray", None)
        if hw:
            u32.PostMessageW(hw, WM_CLOSE, 0, 0)


def widget_proc(hwnd, msg, wp, lp):
    global PILL_HOVER
    if msg == WM_PAINT:
        try:
            return _paint_pill(hwnd)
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
    if msg == WM_MOUSEMOVE:
        if not PILL_HOVER:
            PILL_HOVER = True
            try:
                tme = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), TME_LEAVE, hwnd, 0)
                u32.TrackMouseEvent(ctypes.byref(tme))
            except Exception:
                pass
            u32.InvalidateRect(hwnd, None, False)
        return 0
    if msg == WM_MOUSELEAVE:
        if PILL_HOVER:
            PILL_HOVER = False
            u32.InvalidateRect(hwnd, None, False)
        return 0
    if msg == WM_LBUTTONUP:
        if POPUP_HWND and u32.IsWindowVisible(POPUP_HWND):
            _hide_popup()
        else:
            _ui_log("widget click -> show popup")
            _show_popup()
        return 0
    if msg == WM_RBUTTONUP:
        widget_menu(hwnd)
        return 0
    return u32.DefWindowProcW(hwnd, msg, wp, lp)


def create_widget():
    """创建任务栏胶囊（立即停靠到托盘通知区左侧）"""
    global WIDGET_HWND, PILL_W, PILL_H, PILL_FONT_H
    if WIDGET_HWND:
        return
    register_class("ZteRouterWidget", widget_proc, cursor=IDC_HAND)
    tb_h = 48
    try:
        tb = u32.FindWindowW("Shell_TrayWnd", None)
        if tb:
            tr = RECT()
            u32.GetWindowRect(tb, ctypes.byref(tr))
            th = tr.bottom - tr.top
            if 16 <= th <= 96:
                tb_h = th
    except Exception:
        pass
    ph, th, pw = _pill_metrics(_pill_text(), tb_h)
    PILL_H, PILL_FONT_H, PILL_W = ph, th, pw
    ex = WS_EX_TOOLWINDOW | WS_EX_LAYERED
    h = u32.CreateWindowExW(ex, "ZteRouterWidget", "中兴路由管家任务栏组件",
                            WS_POPUP, 0, 0, PILL_W, PILL_H,
                            0, 0, k32.GetModuleHandleW(None), None)
    if not h:
        return
    WIDGET_HWND = h
    _dock_pill()
    u32.ShowWindow(h, SW_SHOW)
    _refresh_widget_info()


def hide_widget():
    global WIDGET_HWND, POPUP_HWND, PILL_OPEN
    try:
        _hide_popup()
    except Exception:
        pass
    if POPUP_HWND:
        try:
            u32.DestroyWindow(POPUP_HWND)
        except Exception:
            pass
        POPUP_HWND = 0
    PILL_OPEN = False
    if WIDGET_HWND:
        try:
            u32.DestroyWindow(WIDGET_HWND)
        except Exception:
            pass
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
