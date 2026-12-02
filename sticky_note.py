# -*- coding: utf-8 -*-
"""
桌面勾选清单便签 —— Windows 桌面便签（纯标准库，零第三方依赖）
=============================================================
特性：
  * 仅用 Python 标准库 ctypes 调用 Win32 API，无需 pip 安装任何包
  * 无边框圆角窗口 + 系统级置顶；收起后变成小方块，可拖动
  * 多条便签：新建 / 重命名 / 删除 / 列表切换（单实例，防并发写坏数据）
  * 右侧勾选清单：勾选自动加删除线并移至下方，已完成仅保留最近 N 条
  * 清单项拖拽排序、滚动、长文本省略；删除可 Ctrl+Z 撤销
  * 每次覆盖前自动备份到 notes/.backup（每便签保留最近 5 份）

运行：
  python  sticky_note.py          # 正常启动
  pythonw sticky_note.py          # 无控制台窗口启动（推荐）

开机自启（双击「设置开机自启.bat」更方便）：
  python sticky_note.py --install-autostart     # 启用（写入当前用户的 Run 键）
  python sticky_note.py --uninstall-autostart   # 关闭
  python sticky_note.py --autostart-status      # 查询状态

配置（无需改源码）：
  1) 复制 config.example.json 为 config.json 后编辑
  2) 或用环境变量覆盖，例如 STICKYNOTE_DATA_DIR=D:\\my-notes
  3) 优先级：环境变量 > config.json > 内置默认值

数据存储：默认脚本同目录下的 notes/（可用配置修改；state.txt 存界面状态）
"""

import os
import re
import sys
import json
import time
import shutil
import hashlib
import ctypes
import winreg
from ctypes import wintypes

__version__ = "1.2.0"

# ----------------------------------------------------------------------------
# 0. 配置：内置默认值 < config.json < 环境变量
# ----------------------------------------------------------------------------
# 说明：零第三方依赖，仅用标准库 json。克隆后无需改源码，复制
# config.example.json 为 config.json 即可自定义；也可用环境变量覆盖。
if getattr(sys, "frozen", False):
    # PyInstaller 打包后 __file__ 位于临时解压目录，数据必须放到 exe 同级
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DEFAULT_CONFIG = {
    "app": {
        "window_title": "便签",
        "window_class": "StickyNoteWndClass",
        "note_name_prefix": "便签",
        "data_dir": "notes",
        "state_filename": "state.txt",
        "note_extension": ".txt",
        "default_x": 180,
        "default_y": 120,
        "font_family": "Microsoft YaHei UI",
        "font_size": 14,
        "always_on_top": True,
        "autosave_ms": 30000,
        "screen_keep_px": 40,
        "autostart_name": "StickyNote",
        "autostart_launch_delay_ms": 0
    },
    "layout": {
        "window_width": 372,
        "window_height": 452,
        "square_size": 56,
        "title_height": 34,
        "list_width": 112,
        "tool_height": 38,
        "radius_expand": 18,
        "radius_collapse": 14,
        "item_height": 24,
        "checkbox_width": 24,
        "done_keep": 10,
        "drag_threshold": 4
    },
    "colors": {
        "title": [44, 46, 52], "tool": [238, 238, 240],
        "paper": [255, 249, 214], "list": [255, 253, 240],
        "text_dark": [38, 38, 42], "text_light": [235, 235, 240],
        "accent": [255, 140, 60], "status_ok": [90, 120, 90],
        "done_text": [158, 158, 158], "done_bg": [246, 246, 240],
        "check_box": [120, 124, 130], "check_mark": [76, 154, 100],
        "input_bg": [255, 252, 235], "delete_x": [190, 110, 110],
        "drag_bg": [214, 236, 250], "drag_line": [70, 130, 200]
    },
    "texts": {
        "app_name": "便签",
        "status_saved": "✓ 自动保存    {done}/{total} 完成",
        "delete_confirm": "确定删除便签「{name}」吗？\n此操作不可恢复。",
        "delete_title": "便签 · 删除",
        "invalid_name": "名称不能包含 \\ / : * ? \" < > | 这些字符。",
        "duplicate_name": "已存在同名便签，请使用其他名称。",
        "btn_new": "新建", "btn_rename": "重命名", "btn_delete": "删除",
        "expand_icon": "▼", "collapse_icon": "▲",
        "pin_on": "★", "pin_off": "☆",
        "btn_close": "✕", "delete_row_mark": "✕"
    }
}

# 环境变量覆盖表：环境变量名 -> (配置分区, 键名)
ENV_OVERRIDES = {
    "STICKYNOTE_DATA_DIR": ("app", "data_dir"),
    "STICKYNOTE_FONT": ("app", "font_family"),
    "STICKYNOTE_WINDOW_TITLE": ("app", "window_title"),
    "STICKYNOTE_NOTE_PREFIX": ("app", "note_name_prefix"),
    "STICKYNOTE_AUTOSAVE_MS": ("app", "autosave_ms"),
    "STICKYNOTE_ALWAYS_ON_TOP": ("app", "always_on_top"),
    "STICKYNOTE_DONE_KEEP": ("layout", "done_keep"),
    "STICKYNOTE_AUTOSTART_NAME": ("app", "autostart_name"),
}


def _deep_merge(base, override):
    for k, v in override.items():
        if k.startswith("_"):       # 示例配置里的说明字段，不参与合并
            continue
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v


def _parse_bool(value):
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def load_config():
    """加载配置：默认值 -> config.json -> 环境变量（后者优先）"""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))     # 深拷贝，不污染默认值
    path = os.environ.get("STICKYNOTE_CONFIG") or os.path.join(BASE_DIR, "config.json")
    if path and os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                _deep_merge(cfg, json.load(f))
        except (OSError, ValueError):
            pass    # 配置损坏时静默回退默认值，保证程序仍能启动
    for env, (section, key) in ENV_OVERRIDES.items():
        if env in os.environ:
            raw = os.environ[env]
            old = cfg[section][key]
            if isinstance(old, bool):
                cfg[section][key] = _parse_bool(raw)
            elif isinstance(old, int):
                try:
                    cfg[section][key] = int(raw)
                except ValueError:
                    pass
            else:
                cfg[section][key] = raw
    _sanitize_config(cfg)
    return cfg


def _sanitize_config(cfg):
    """钳制关键数值，避免非法配置导致除零/越界等异常"""
    app, lay = cfg["app"], cfg["layout"]
    for key, low, high in (("font_size", 6, 72), ("autosave_ms", 1000, 86400000),
                           ("screen_keep_px", 0, 500)):
        try:
            app[key] = max(low, min(high, int(app[key])))
        except (ValueError, TypeError):
            app[key] = DEFAULT_CONFIG["app"][key]
    for key, low, high in (("item_height", 12, 200), ("checkbox_width", 16, 200),
                           ("done_keep", 1, 10000), ("drag_threshold", 1, 100),
                           ("title_height", 20, 200), ("tool_height", 20, 200)):
        try:
            lay[key] = max(low, min(high, int(lay[key])))
        except (ValueError, TypeError):
            lay[key] = DEFAULT_CONFIG["layout"][key]
    for key in ("window_width", "window_height", "square_size", "list_width"):
        try:
            lay[key] = max(40, int(lay[key]))
        except (ValueError, TypeError):
            lay[key] = DEFAULT_CONFIG["layout"][key]


CFG = load_config()
APP = CFG["app"]
LAYOUT = CFG["layout"]
COLORS = CFG["colors"]
TEXTS = CFG["texts"]

# 数据目录：相对路径按脚本目录解析，支持 ~ 展开与绝对路径
DATA_DIR = os.path.expanduser(APP["data_dir"])
if not os.path.isabs(DATA_DIR):
    DATA_DIR = os.path.join(BASE_DIR, DATA_DIR)

# ----------------------------------------------------------------------------
# 0b. Windows 高 DPI 感知（避免高分屏下文字发虚）
# ----------------------------------------------------------------------------
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)   # PER_MONITOR_AWARE
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# ----------------------------------------------------------------------------
# 1. ctypes 基础设施
# ----------------------------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HWND = wintypes.HWND
HDC = wintypes.HDC
HMENU = wintypes.HMENU
LPARAM = wintypes.LPARAM
WPARAM = wintypes.WPARAM
# LRESULT 必须无符号：WM_CTLCOLOR* 要返回 HBRUSH（高位置位的大数），
# 若用有符号类型会被转成负数，Windows 视作无效句柄导致背景不渲染
LRESULT = ctypes.c_size_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, wintypes.UINT, WPARAM, LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", HDC),
        ("fErase", wintypes.BOOL),
        ("rcPaint", wintypes.RECT),
        ("fRestore", wintypes.BOOL),
        ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


class DRAWITEMSTRUCT(ctypes.Structure):
    _fields_ = [
        ("CtlType", wintypes.UINT),
        ("CtlID", wintypes.UINT),
        ("itemID", wintypes.UINT),
        ("itemAction", wintypes.UINT),
        ("itemState", wintypes.UINT),
        ("hwndItem", HWND),
        ("hDC", HDC),
        ("rcItem", wintypes.RECT),
        ("itemData", ctypes.c_size_t),
    ]


class ACCEL(ctypes.Structure):
    _fields_ = [("fVirt", ctypes.c_byte), ("key", wintypes.WORD),
                ("cmd", wintypes.WORD)]


class MEASUREITEMSTRUCT(ctypes.Structure):
    _fields_ = [
        ("CtlType", wintypes.UINT),
        ("CtlID", wintypes.UINT),
        ("itemID", wintypes.UINT),
        ("itemWidth", wintypes.UINT),
        ("itemHeight", wintypes.UINT),
        ("itemData", ctypes.c_size_t),
    ]


# 批量声明函数签名，避免 ctypes 默认 int 截断指针
def _sig(func, argtypes, restype):
    func.argtypes = argtypes
    func.restype = restype
    return func


_sig(user32.RegisterClassExW, [ctypes.POINTER(WNDCLASSEXW)], wintypes.ATOM)
_sig(user32.CreateWindowExW,
     [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
      ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
      HWND, HMENU, wintypes.HINSTANCE, wintypes.LPVOID], HWND)
_sig(user32.DefWindowProcW, [HWND, wintypes.UINT, WPARAM, LPARAM], LRESULT)
_sig(user32.ShowWindow, [HWND, ctypes.c_int], wintypes.BOOL)
_sig(user32.MoveWindow, [HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, wintypes.BOOL], wintypes.BOOL)
_sig(user32.SetWindowPos,
     [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT],
     wintypes.BOOL)
_sig(user32.GetWindowRect, [HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL)
_sig(user32.SetWindowRgn, [HWND, wintypes.HRGN, wintypes.BOOL], ctypes.c_int)
_sig(user32.SendMessageW, [HWND, wintypes.UINT, WPARAM, LPARAM], LRESULT)
_sig(user32.PostMessageW, [HWND, wintypes.UINT, WPARAM, LPARAM], wintypes.BOOL)
_sig(user32.SetWindowTextW, [HWND, wintypes.LPCWSTR], wintypes.BOOL)
_sig(user32.GetWindowTextW, [HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int)
_sig(user32.GetWindowTextLengthW, [HWND], ctypes.c_int)
_sig(user32.GetDlgItem, [HWND, ctypes.c_int], HWND)
_sig(user32.SetFocus, [HWND], HWND)
_sig(user32.GetFocus, [], HWND)
_sig(user32.SetCapture, [HWND], HWND)
_sig(user32.GetCapture, [], HWND)
_sig(user32.ReleaseCapture, [], wintypes.BOOL)
_sig(user32.BringWindowToTop, [HWND], wintypes.BOOL)
_sig(user32.SetForegroundWindow, [HWND], wintypes.BOOL)
_sig(user32.GetCursorPos, [ctypes.POINTER(wintypes.POINT)], wintypes.BOOL)
_sig(user32.GetSystemMetrics, [ctypes.c_int], ctypes.c_int)
_sig(user32.MessageBoxW, [HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT], ctypes.c_int)
_sig(user32.SetTimer, [HWND, ctypes.c_uint, wintypes.UINT, wintypes.LPVOID], ctypes.c_uint)
_sig(user32.KillTimer, [HWND, ctypes.c_uint], wintypes.BOOL)
_sig(user32.GetMessageW, [ctypes.POINTER(wintypes.MSG), HWND, wintypes.UINT, wintypes.UINT], wintypes.BOOL)
_sig(user32.TranslateMessage, [ctypes.POINTER(wintypes.MSG)], wintypes.BOOL)
_sig(user32.DispatchMessageW, [ctypes.POINTER(wintypes.MSG)], LRESULT)
_sig(user32.PostQuitMessage, [ctypes.c_int], None)
_sig(user32.DestroyWindow, [HWND], wintypes.BOOL)
_sig(user32.LoadCursorW, [wintypes.HINSTANCE, ctypes.c_void_p], wintypes.HANDLE)
_sig(user32.BeginPaint, [HWND, ctypes.POINTER(PAINTSTRUCT)], HDC)
_sig(user32.EndPaint, [HWND, ctypes.POINTER(PAINTSTRUCT)], wintypes.BOOL)

_sig(gdi32.CreateRoundRectRgn,
     [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int],
     wintypes.HRGN)
_sig(gdi32.CreateSolidBrush, [wintypes.COLORREF], wintypes.HBRUSH)
_sig(gdi32.CreateFontW,
     [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
      wintypes.BYTE, wintypes.BYTE, wintypes.BYTE, wintypes.BYTE,
      wintypes.BYTE, wintypes.BYTE, wintypes.BYTE, wintypes.BYTE, wintypes.LPCWSTR],
     wintypes.HFONT)
_sig(gdi32.DeleteObject, [wintypes.HGDIOBJ], wintypes.BOOL)
_sig(gdi32.SelectObject, [HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ)
_sig(user32.FillRect, [HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH], ctypes.c_int)
_sig(gdi32.RoundRect,
     [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int],
     wintypes.BOOL)
_sig(gdi32.Ellipse, [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int], wintypes.BOOL)
_sig(gdi32.SetTextColor, [HDC, wintypes.COLORREF], wintypes.COLORREF)
_sig(gdi32.SetBkColor, [HDC, wintypes.COLORREF], wintypes.COLORREF)
_sig(gdi32.SetBkMode, [HDC, ctypes.c_int], ctypes.c_int)
_sig(gdi32.TextOutW, [HDC, ctypes.c_int, ctypes.c_int, wintypes.LPCWSTR, ctypes.c_int], wintypes.BOOL)
_sig(gdi32.GetTextExtentPoint32W, [HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.SIZE)], wintypes.BOOL)
_sig(gdi32.Rectangle, [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int], wintypes.BOOL)
_sig(gdi32.CreatePen, [ctypes.c_int, ctypes.c_int, wintypes.COLORREF], wintypes.HPEN)
_sig(gdi32.GetStockObject, [ctypes.c_int], wintypes.HGDIOBJ)
PS_SOLID = 0
_sig(gdi32.MoveToEx, [HDC, ctypes.c_int, ctypes.c_int, ctypes.POINTER(wintypes.POINT)], wintypes.BOOL)
_sig(gdi32.LineTo, [HDC, ctypes.c_int, ctypes.c_int], wintypes.BOOL)
_sig(kernel32.GetModuleHandleW, [wintypes.LPCWSTR], wintypes.HMODULE)
_sig(kernel32.CreateMutexW, [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE)
_sig(kernel32.CloseHandle, [wintypes.HANDLE], wintypes.BOOL)
_sig(user32.CreateAcceleratorTableW, [ctypes.c_void_p, ctypes.c_int], wintypes.HANDLE)
_sig(user32.TranslateAcceleratorW, [HWND, wintypes.HANDLE, ctypes.POINTER(wintypes.MSG)], ctypes.c_int)

# 重命名输入框所需的子类化 API
_sig(user32.SetWindowLongPtrW, [HWND, ctypes.c_int, WNDPROC], WNDPROC)
_sig(user32.CallWindowProcW, [WNDPROC, HWND, wintypes.UINT, WPARAM, LPARAM], LRESULT)


# ----------------------------------------------------------------------------
# 2. Win32 常量
# ----------------------------------------------------------------------------
WS_POPUP, WS_VISIBLE, WS_CHILD, WS_CLIPCHILDREN = 0x80000000, 0x10000000, 0x40000000, 0x02000000
WS_VSCROLL, WS_TABSTOP = 0x00200000, 0x00010000
ES_AUTOHSCROLL = 0x0080
BS_FLAT = 0x8000
SS_LEFT = 0

HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER = 0x0001, 0x0002, 0x0004
SW_HIDE, SW_SHOW = 0, 5

WM_CREATE, WM_DESTROY, WM_SIZE, WM_PAINT, WM_CLOSE = 0x0001, 0x0002, 0x0005, 0x000F, 0x0010
WM_COMMAND, WM_TIMER, WM_LBUTTONDOWN = 0x0111, 0x0113, 0x0201
WM_MOUSEMOVE, WM_LBUTTONUP = 0x0200, 0x0202
WM_SETFONT, WM_KEYDOWN, WM_KILLFOCUS = 0x0030, 0x0100, 0x0008
WM_UNDO = 0x00C7
WM_CHAR = 0x0102
WM_ACTIVATE = 0x0006
WA_ACTIVE, WA_CLICKACTIVE = 1, 2
WM_CTLCOLOREDIT, WM_CTLCOLORLISTBOX, WM_CTLCOLORSTATIC = 0x0133, 0x0134, 0x0138
WM_ERASEBKGND, WM_GETMINMAXINFO = 0x0014, 0x0024
EN_CHANGE, EN_KILLFOCUS = 0x0300, 0x0301
LBN_SELCHANGE = 1
BN_CLICKED = 0

LB_ADDSTRING, LB_RESETCONTENT = 0x0180, 0x0184
LB_GETCURSEL, LB_SETCURSEL = 0x0188, 0x0186
LB_GETTOPINDEX, LB_SETTOPINDEX = 0x018E, 0x0197
LBS_NOTIFY, LBS_OWNERDRAWFIXED, LBS_HASSTRINGS = 0x0001, 0x0010, 0x0040
WM_DRAWITEM, WM_MEASUREITEM = 0x002B, 0x002C
ITEM_H = LAYOUT["item_height"]
CHECKBOX_W = LAYOUT["checkbox_width"]
DONE_KEEP = LAYOUT["done_keep"]

VK_RETURN, VK_ESCAPE = 0x0D, 0x1B
VK_Z, VK_N, VK_DELETE = 0x5A, 0x4E, 0x2E
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
DRAG_THRESHOLD = LAYOUT["drag_threshold"]   # 超过该位移才算拖动
MB_YESNO, MB_ICONWARNING, MB_OK = 0x0004, 0x0030, 0x0000
IDYES = 6
GWLP_WNDPROC = -4
TRANSPARENT, OPAQUE = 1, 2
DEFAULT_CHARSET, DEFAULT_QUALITY = 1, 1

CLASS_NAME = APP["window_class"]

# ----------------------------------------------------------------------------
# 3. 主题配色（COLORREF = 0x00BBGGRR，RGB 三元组来自配置）
# ----------------------------------------------------------------------------
def rgb(r, g, b):
    return (b << 16) | (g << 8) | r


def color(name):
    return rgb(*COLORS[name])


CLR_TITLE = color("title")
CLR_TOOL = color("tool")
CLR_PAPER = color("paper")
CLR_LIST = color("list")
CLR_TEXT_DARK = color("text_dark")
CLR_TEXT_LIGHT = color("text_light")
CLR_ACCENT = color("accent")
CLR_STATUS_OK = color("status_ok")
CLR_DONE_TEXT = color("done_text")
CLR_DONE_BG = color("done_bg")
CLR_CHECK_BOX = color("check_box")
CLR_CHECK_MARK = color("check_mark")
CLR_INPUT_BG = color("input_bg")
CLR_DELETE_X = color("delete_x")
CLR_DRAG_BG = color("drag_bg")
CLR_DRAG_LINE = color("drag_line")

# 尺寸（均来自配置）
WIN_W = LAYOUT["window_width"]
WIN_H_EXPAND = LAYOUT["window_height"]
SQUARE_SIZE = LAYOUT["square_size"]
TITLE_H = LAYOUT["title_height"]
LIST_W = LAYOUT["list_width"]
TOOL_H = LAYOUT["tool_height"]
RADIUS_EXPAND = LAYOUT["radius_expand"]
RADIUS_COLLAPSE = LAYOUT["radius_collapse"]
AUTOSAVE_MS = APP["autosave_ms"]
SCREEN_KEEP = APP["screen_keep_px"]

# 控件 ID
IDC_BTN_TOGGLE, IDC_BTN_PIN, IDC_BTN_CLOSE = 1001, 1002, 1003
IDC_LIST, IDC_CHECKLIST, IDC_INPUT = 2001, 2003, 2004
IDC_BTN_NEW, IDC_BTN_RENAME, IDC_BTN_DELETE = 3001, 3002, 3003
IDC_TITLE, IDC_STATUS = 4001, 4002
IDC_RENAME_EDIT = 5001

# ----------------------------------------------------------------------------
# 4. 数据层：纯文本 .txt 持久化
# ----------------------------------------------------------------------------
NOTES_DIR = DATA_DIR
NOTE_EXT = APP["note_extension"]
STATE_FILE = os.path.join(NOTES_DIR, APP["state_filename"])
NOTE_PREFIX = APP["note_name_prefix"]
STATE_FILENAME_LOW = APP["state_filename"].lower()


def ensure_dir():
    os.makedirs(NOTES_DIR, exist_ok=True)


def note_path(name):
    return os.path.join(NOTES_DIR, name)


def strip_ext(name):
    """去掉便签文件扩展名，得到显示名称"""
    return name[:-len(NOTE_EXT)] if name and name.lower().endswith(NOTE_EXT.lower()) else name


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def list_notes():
    ensure_dir()
    names = [f for f in os.listdir(NOTES_DIR)
             if f.lower().endswith(NOTE_EXT.lower()) and f.lower() != STATE_FILENAME_LOW]
    return sorted(names, key=natural_key)


def read_note(name):
    try:
        with open(note_path(name), "r", encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ""


BACKUP_DIR = os.path.join(NOTES_DIR, ".backup")
BACKUP_KEEP = 5


def backup_note(name):
    """覆盖前把旧版本复制到 notes/.backup，每个便签仅保留最近 BACKUP_KEEP 份"""
    src = note_path(name)
    if not os.path.isfile(src):
        return
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        base = strip_ext(name)
        dst = os.path.join(BACKUP_DIR, "%s.%s.bak"
                           % (base, time.strftime("%Y%m%d-%H%M%S")))
        shutil.copy2(src, dst)
        prefix = base + "."
        olds = sorted(f for f in os.listdir(BACKUP_DIR)
                      if f.startswith(prefix) and f.endswith(".bak"))
        for f in olds[:-BACKUP_KEEP]:
            os.remove(os.path.join(BACKUP_DIR, f))
    except OSError:
        pass                      # 备份失败不影响正常保存


def write_note(name, content):
    ensure_dir()
    backup_note(name)
    tmp = note_path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    os.replace(tmp, note_path(name))


# ---- 勾选清单数据格式：每行 "[ ] 文本" / "[x] 文本" ----
# 完成时间戳单独存于 notes/done_ts.json（按 "便签名\t文本" 索引），
# 保持便签正文纯文本可读，不受元数据污染。
TS_FILE = os.path.join(NOTES_DIR, "done_ts.json")


def load_ts_map():
    try:
        with open(TS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_ts_map(m):
    try:
        tmp = TS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False)
        os.replace(tmp, TS_FILE)
    except OSError:
        pass


def ts_key(note_name, text):
    return "%s\t%s" % (note_name, text)


def parse_items(text, ts_map=None, note_name=""):
    """解析便签文本为条目列表。兼容老数据：无前缀的行视为未完成项。"""
    items = []
    ts_map = ts_map or {}
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.startswith("[x] "):
            t = line[4:]
            items.append({"text": t, "done": True,
                          "done_ts": ts_map.get(ts_key(note_name, t), 0)})
        elif line.startswith("[ ] "):
            items.append({"text": line[4:], "done": False})
        else:
            items.append({"text": line, "done": False})
    return items


def serialize_items(items):
    """序列化：严格按 items 当前顺序保存（支持拖拽自定义排序）。

    分组由 toggle_item 负责：勾选时移到末尾、取消时回到未完成区末尾。
    老数据（无前缀）解析后为未完成，首次保存会补上 [ ] 前缀。
    """
    return "\n".join(("[x] " if it["done"] else "[ ] ") + it["text"]
                     for it in items) + ("\n" if items else "")


def normalize_items(items):
    """已完成区只保留最近 DONE_KEEP 条：按 done_ts（真实完成时间）判断，
    无时间戳的老数据用列表位置兜底（越靠后视为越新）。"""
    done_positions = [i for i, it in enumerate(items) if it["done"]]
    if len(done_positions) <= DONE_KEEP:
        return items
    # 按 (时间戳, 原位置) 排序，取最新的 N 个位置；ts=0 的老数据靠位置兜底
    ranked = sorted(done_positions,
                    key=lambda i: (items[i].get("done_ts", 0), i))
    keep_positions = set(ranked[-DONE_KEEP:])
    return [it for i, it in enumerate(items)
            if i not in done_positions or i in keep_positions]


def load_state():
    st = {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            for line in f:
                if "=" in line:
                    k, v = line.rstrip("\r\n").split("=", 1)
                    st[k.strip()] = v.strip()
    except (OSError, UnicodeDecodeError):
        pass
    return st


def save_state(last, topmost, expanded, x, y):
    ensure_dir()
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        f.write("last=%s\n" % last)
        f.write("topmost=%d\n" % (1 if topmost else 0))
        f.write("expanded=%d\n" % (1 if expanded else 0))
        f.write("x=%d\n" % x)
        f.write("y=%d\n" % y)


# ----------------------------------------------------------------------------
# 5. 小工具
# ----------------------------------------------------------------------------
def brush(h):
    """返回 HBRUSH 值（完整 64 位句柄，不做截断）。"""
    return int(h)


def get_text(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def send(hwnd, msg, wp=0, lp=0):
    # WPARAM/LPARAM 是无符号类型，负数参数（如 EM_SETSEL 的 -1）需转成
    # 同位宽的 unsigned 值，否则 -1 会变成巨大正整数导致消息失效
    def u(v, t):
        return t(v & ((1 << (8 * ctypes.sizeof(t))) - 1)) if v < 0 else t(v)
    return user32.SendMessageW(hwnd, msg, u(wp, WPARAM), u(lp, LPARAM))


def set_font(hwnd, hfont):
    send(hwnd, WM_SETFONT, hfont, 1)


def make_ctrl(parent, cls, text, style, x, y, w, h, cid, hinst):
    return user32.CreateWindowExW(0, cls, text, style, x, y, w, h,
                                  parent, HMENU(cid), hinst, None)


def rect(l, t, r, b):
    rc = wintypes.RECT()
    rc.left, rc.top, rc.right, rc.bottom = l, t, r, b
    return rc


# ----------------------------------------------------------------------------
# 6. 全局状态
# ----------------------------------------------------------------------------
G = {
    "hwnd": None, "hinst": None,
    "hfont": None,
    "hbr_title": None, "hbr_tool": None,
    "hbr_paper": None, "hbr_list": None,
    "h_toggle": None, "h_pin": None, "h_close": None,
    "h_list": None,
    "h_checklist": None, "h_input": None,
    "h_new": None, "h_rename": None, "h_delete": None,
    "h_title": None, "h_status": None,
    "items": [],                          # 当前便签的勾选项 [{"text","done"}]
    "input_text": "",                     # 输入框内容暂存（EN_CHANGE 实时更新）
    "clicked_note_idx": -1,               # 用户在便签列表中实际点击的项索引
    "clicked_item_idx": -1,               # 用户在勾选清单中实际点击的行索引
    # 清单项拖拽排序：{src, cur, start_y, dragging} 或 None
    "item_drag": None,
    "undo_items": {},                     # 清单行撤销栈：{便签名: [action]}（每栈最多 20）
    "undo_note": None,                    # 整条便签删除的撤销动作（一次）
    "notes": [], "current": None,
    "dirty": False, "topmost": True, "expanded": True,
    "renaming": False, "h_rename_edit": None, "old_proc": None,
    "width": WIN_W, "height": WIN_H_EXPAND,
    # 拖动状态
    "dragging": False, "drag_start_x": 0, "drag_start_y": 0,
    "drag_win_x": 0, "drag_win_y": 0, "drag_moved": False,
    "drag_from_square": False, "toggle_old_proc": None,
}


# ----------------------------------------------------------------------------
# 7. 业务逻辑
# ----------------------------------------------------------------------------
def update_status():
    done = sum(1 for it in G["items"] if it["done"])
    txt = TEXTS["status_saved"].format(done=done, total=len(G["items"]))
    user32.SetWindowTextW(G["h_status"], txt)


def save_current():
    """自动保存：只在内容变化时写盘，避免无谓 IO"""
    if not G["current"] or not G["dirty"]:
        return
    G["items"] = normalize_items(G["items"])
    write_note(G["current"], serialize_items(G["items"]))
    # 同步完成时间戳到 sidecar（清理已不存在条目的记录）
    m = load_ts_map()
    valid = set()
    for it in G["items"]:
        ts = it.get("done_ts", 0)
        if it["done"] and ts:
            k = ts_key(G["current"], it["text"])
            m[k] = ts
            valid.add(k)
    for k in [k for k in m if k.startswith(G["current"] + "\t") and k not in valid]:
        del m[k]
    save_ts_map(m)
    G["dirty"] = False
    update_status()


def refresh_checklist():
    """重建自绘清单列表（显示文本不含勾选前缀，状态由 G['items'] 决定）"""
    h = G["h_checklist"]
    if not h:
        return
    G["items"] = normalize_items(G["items"])
    if not (0 <= G.get("clicked_item_idx", -1) < len(G["items"])):
        G["clicked_item_idx"] = -1
    # LB_RESETCONTENT 会把滚动位置打回顶部，先记后恢复
    top = send(h, LB_GETTOPINDEX, 0, 0)
    if top < 0:
        top = 0
    send(h, LB_RESETCONTENT)
    for it in G["items"]:
        buf = ctypes.create_unicode_buffer(it["text"])
        send(h, LB_ADDSTRING, 0, ctypes.addressof(buf))
    if top > 0 and top < len(G["items"]):
        send(h, LB_SETTOPINDEX, top, 0)
    update_status()


def _pending_insert_pos():
    """未完成区的插入位置：第一个已完成项之前，无已完成项则末尾"""
    for i, it in enumerate(G["items"]):
        if it["done"]:
            return i
    return len(G["items"])


def _commit_items():
    """清单变更后统一处理：标脏 → 重绘 → 即刻保存"""
    G["dirty"] = True
    refresh_checklist()
    save_current()


def toggle_item(index):
    """切换某条目的勾选状态：勾选→移到下方，取消→移回未完成区"""
    if index < 0 or index >= len(G["items"]):
        return
    item = G["items"][index]
    item["done"] = not item["done"]
    if item["done"]:
        item["done_ts"] = time.time()       # 记录真实完成时刻
    else:
        item.pop("done_ts", None)
    G["items"].pop(index)
    if item["done"]:
        G["items"].append(item)             # 勾选：移到最下方（最新完成）
    else:
        G["items"].insert(_pending_insert_pos(), item)   # 取消：回到未完成区
    _commit_items()


def push_undo(action, note=None):
    """记录清单行撤销动作，按便签隔离，避免跨便签误撤销"""
    key = G["current"] if note is None else note
    key = key or ""
    stack = G["undo_items"].setdefault(key, [])
    stack.append(action)
    if len(stack) > 20:
        stack.pop(0)


def push_undo_note(action):
    """记录整条便签删除的撤销动作（仅保留最近一次）"""
    G["undo_note"] = action


def undo_last():
    """撤销最近一次删除：优先当前便签的清单行，其次整条便签删除"""
    stack = G["undo_items"].get(G["current"] or "")
    if stack:
        stack.pop()()
        return True
    if G["undo_note"]:
        action, G["undo_note"] = G["undo_note"], None
        action()
        return True
    return False


def delete_item(index):
    """删除清单中指定索引的事项行，其余行保持原样（顺序不变）"""
    if index < 0 or index >= len(G["items"]):
        return
    removed = dict(G["items"][index])
    def restore(it=removed, pos=index):
        if 0 <= pos <= len(G["items"]):
            G["items"].insert(pos, it)
            _commit_items()
    push_undo(restore)
    G["items"].pop(index)
    G["clicked_item_idx"] = -1
    _commit_items()


def add_item(text=None):
    """添加一条未完成事项。优先用传入文本，否则取输入框内容。

    输入框内容在 EN_CHANGE 时实时暂存到 G['input_text']，回车时以暂存值为准，
    避免跨消息读取控件文本为空导致添加失败。
    """
    if text is None:
        text = G.get("input_text") or get_text(G["h_input"])
    text = text.strip()
    if not text:
        return
    G["items"].insert(_pending_insert_pos(), {"text": text, "done": False})
    G["input_text"] = ""
    user32.SetWindowTextW(G["h_input"], "")
    _commit_items()


def refresh_list(select=None):
    h = G["h_list"]
    send(h, LB_RESETCONTENT)
    G["notes"] = list_notes()
    for name in G["notes"]:
        buf = ctypes.create_unicode_buffer(strip_ext(name))   # 列表只显示名称，不带扩展名
        send(h, LB_ADDSTRING, 0, ctypes.addressof(buf))
    if select and select in G["notes"]:
        send(h, LB_SETCURSEL, G["notes"].index(select), 0)


def select_note(index):
    if index < 0 or index >= len(G["notes"]):
        return
    if G["dirty"]:
        save_current()
    G["current"] = G["notes"][index]
    G["clicked_note_idx"] = index   # 保持"当前目标项"与选中项一致
    G["items"] = parse_items(read_note(G["current"]), load_ts_map(), G["current"])
    refresh_checklist()
    user32.SetWindowTextW(G["h_title"], strip_ext(G["current"]))
    G["dirty"] = False
    send(G["h_list"], LB_SETCURSEL, index, 0)
    update_status()


def new_note():
    if G["dirty"] and G["current"]:
        save_current()
    i = 1
    existing = set(G["notes"])
    while ("%s %d%s" % (NOTE_PREFIX, i, NOTE_EXT)) in existing:
        i += 1
    name = "%s %d%s" % (NOTE_PREFIX, i, NOTE_EXT)
    write_note(name, "")
    refresh_list(name)
    select_note(G["notes"].index(name))
    user32.SetFocus(G["h_input"])


def delete_note():
    """删除用户实际点击的便签项（而非固定第一项）。

    优先取 note_list_proc 记录的点击索引；若用户未点过列表则回退到
    LB_GETCURSEL；两者都无效才用 G['current']。删除后选中相邻项，保持
    列表/当前便签/磁盘数据同步。
    """
    idx = G.get("clicked_note_idx", -1)
    if not (0 <= idx < len(G["notes"])):
        idx = send(G["h_list"], LB_GETCURSEL)
    if not (0 <= idx < len(G["notes"])):
        idx = G["notes"].index(G["current"]) if G["current"] in G["notes"] else -1
    if idx < 0:
        return
    target = G["notes"][idx]
    label = strip_ext(target)
    ret = user32.MessageBoxW(
        G["hwnd"],
        TEXTS["delete_confirm"].format(name=label),
        TEXTS["delete_title"], MB_YESNO | MB_ICONWARNING)
    if ret != IDYES:
        return
    # 若待删项就是当前正在编辑的便签，先清 dirty 避免误保存回已删文件
    if target == G["current"]:
        G["dirty"] = False
    saved_content = read_note(target)          # 备份内容供撤销恢复
    ts_snapshot = {k: v for k, v in load_ts_map().items()
                   if k.startswith(target + "\t")}
    def restore_note(name=target, content=saved_content, tss=ts_snapshot):
        if name in G["notes"]:                # 同名便签已存在则不覆盖
            return
        write_note(name, content)
        if tss:
            m = load_ts_map()
            m.update(tss)
            save_ts_map(m)
        refresh_list(name)
        if name in G["notes"]:
            select_note(G["notes"].index(name))
    push_undo_note(restore_note)
    try:
        os.remove(note_path(target))
    except OSError:
        pass
    # 清理该便签的完成时间戳记录
    m = load_ts_map()
    prefix = target + "\t"
    if any(k.startswith(prefix) for k in m):
        save_ts_map({k: v for k, v in m.items() if not k.startswith(prefix)})
    # 刷新列表后选中原位置的相邻项（下一项，没有则上一项）
    G["current"] = None
    G["dirty"] = False
    G["clicked_note_idx"] = -1
    refresh_list()
    if G["notes"]:
        new_idx = min(idx, len(G["notes"]) - 1)
        select_note(new_idx)
        G["clicked_note_idx"] = new_idx
    else:
        new_note()


def commit_rename():
    """提交重命名（回车 / 失焦）"""
    G["renaming"] = False
    h = G["h_rename_edit"]
    if not h:
        return
    new_name = get_text(h).strip()
    # 先恢复原过程并销毁编辑框，避免重入
    if G["old_proc"]:
        user32.SetWindowLongPtrW(h, GWLP_WNDPROC, G["old_proc"])
    G["h_rename_edit"] = None
    G["old_proc"] = None
    user32.DestroyWindow(h)

    old = G["current"]
    user32.ShowWindow(G["h_title"], SW_SHOW)
    if new_name and old and new_name != strip_ext(old):
        bad = set('\\/:*?"<>|')
        if any(c in bad for c in new_name):
            user32.MessageBoxW(G["hwnd"], "名称不能包含 \\ / : * ? \" < > | 这些字符。",
                               TEXTS["app_name"], MB_OK | MB_ICONWARNING)
        else:
            target = new_name + ".txt"
            if target in G["notes"]:
                user32.MessageBoxW(G["hwnd"], "已存在同名便签，请使用其他名称。",
                                   TEXTS["app_name"], MB_OK | MB_ICONWARNING)
            else:
                if G["dirty"]:
                    save_current()
                try:
                    os.replace(note_path(old), note_path(target))
                    G["current"] = target
                except OSError:
                    pass
    refresh_list(G["current"])
    if G["current"]:
        idx = G["notes"].index(G["current"]) if G["current"] in G["notes"] else 0
        select_note(idx)


def cancel_rename():
    G["renaming"] = False
    h = G["h_rename_edit"]
    if h:
        if G["old_proc"]:
            user32.SetWindowLongPtrW(h, GWLP_WNDPROC, G["old_proc"])
        user32.DestroyWindow(h)
    G["h_rename_edit"] = None
    G["old_proc"] = None
    user32.ShowWindow(G["h_title"], SW_SHOW)


def _enter_add():
    """回车添加：极短时间内去重（WM_KEYDOWN/WM_CHAR 可能都到达）"""
    now = time.monotonic()
    if now - G.get("last_enter_ts", 0) < 0.15:
        return
    G["last_enter_ts"] = now
    add_item()


@WNDPROC
def input_proc(hwnd_input, msg, wp, lp):
    """输入框：回车添加新事项；空输入时 Ctrl+Z 撤销删除"""
    if msg == WM_KEYDOWN and wp == VK_RETURN:
        _enter_add()
        return 0
    # 兜底：部分情况下 WM_KEYDOWN 被系统吞掉，但会派发 WM_CHAR(0x0D)
    if msg == WM_CHAR and wp == VK_RETURN:
        _enter_add()
        return 0
    if G.get("input_old_proc"):
        return user32.CallWindowProcW(G["input_old_proc"], hwnd_input, msg, wp, lp)
    return 0


def _item_index_at(hwnd_lb, y):
    """由鼠标 y 坐标计算清单行索引（含滚动偏移）；越界返回 -1。
    用 LB_GETTOPINDEX 读取当前滚动位置，y 相对于控件客户区。
    """
    top = send(hwnd_lb, LB_GETTOPINDEX, 0, 0)
    if top < 0:                      # 极端情况下消息失败，退回无偏移
        top = 0
    idx = top + y // ITEM_H
    return idx if 0 <= idx < len(G["items"]) else -1


@WNDPROC
def checklist_proc(hwnd_lb, msg, wp, lp):
    """自绘清单交互：
       - 左侧勾选框 → 切换完成状态
       - 右侧 ✕     → 删除该行
       - 文本区拖动 → 实时排序（相邻项让位），松开后保存
       - Ctrl+Z     → 撤销最近一次删除
    """
    if msg == WM_KEYDOWN and wp == VK_DELETE:
        ci = G.get("clicked_item_idx", -1)
        if 0 <= ci < len(G["items"]):
            delete_item(ci)
            return 0
    if msg == WM_LBUTTONDOWN:
        x = lp & 0xFFFF
        y = (lp >> 16) & 0xFFFF
        idx = _item_index_at(hwnd_lb, y)
        if idx >= 0:
            G["clicked_item_idx"] = idx
            rc = wintypes.RECT()
            user32.GetWindowRect(hwnd_lb, ctypes.byref(rc))
            width = rc.right - rc.left
            if x <= CHECKBOX_W:
                toggle_item(idx)
                return 0
            if x >= width - 22:
                delete_item(idx)
                return 0
            # 文本区：按下即准备拖拽，捕获鼠标使后续 MOUSEMOVE/UP 都发到本控件
            G["item_drag"] = {"src": idx, "cur": idx,
                              "start_y": y, "dragging": False}
            user32.SetCapture(hwnd_lb)
            return 0

    if msg == WM_MOUSEMOVE and G.get("item_drag"):
        d = G["item_drag"]
        y = (lp >> 16) & 0xFFFF
        if not d["dragging"] and abs(y - d["start_y"]) >= DRAG_THRESHOLD:
            d["dragging"] = True
        if d["dragging"]:
            rc = wintypes.RECT()
            user32.GetWindowRect(hwnd_lb, ctypes.byref(rc))
            h_px = rc.bottom - rc.top
            top = send(hwnd_lb, LB_GETTOPINDEX, 0, 0)
            if top < 0:
                top = 0
            # 拖到上/下边缘一个行高内 → 自动滚动一行
            edge = ITEM_H
            if y < edge and top > 0:
                top -= 1
                send(hwnd_lb, LB_SETTOPINDEX, top, 0)
            elif y > h_px - edge:
                max_top = max(0, len(G["items"]) - h_px // ITEM_H)
                if top < max_top:
                    top += 1
                    send(hwnd_lb, LB_SETTOPINDEX, top, 0)
            target = top + y // ITEM_H
            # 保留首尾边界；列表底部之外的拖到末尾，顶部之外拖到开头
            if target < 0:
                target = 0
            if target >= len(G["items"]):
                target = len(G["items"]) - 1
            if target != d["cur"]:
                moved = G["items"].pop(d["cur"])
                G["items"].insert(target, moved)
                d["cur"] = target
                G["clicked_item_idx"] = target
                refresh_checklist()          # 相邻项实时让位重绘（内部保留滚动位置）
        return 0

    if msg == WM_LBUTTONUP and G.get("item_drag"):
        d = G["item_drag"]
        if user32.GetCapture() == hwnd_lb:
            user32.ReleaseCapture()
        if d["dragging"]:
            G["dirty"] = True
            save_current()                   # 拖拽结束持久化新顺序
        G["item_drag"] = None
        refresh_checklist()                  # 清除高亮
        return 0

    if G.get("checklist_old_proc"):
        return user32.CallWindowProcW(G["checklist_old_proc"], hwnd_lb, msg, wp, lp)
    return 0


def _char_width(hdc, ch):
    """单字符宽度（按字符缓存，避免拖动重绘时反复调用 GDI）"""
    cache = G.setdefault("char_w", {})
    w = cache.get(ch)
    if w is None:
        cb = ctypes.create_unicode_buffer(ch)
        cs = wintypes.SIZE()
        gdi32.GetTextExtentPoint32W(hdc, cb, 1, ctypes.byref(cs))
        w = cs.cx
        cache[ch] = w
    return w


def _fit_text(hdc, text, max_w):
    """量宽截断文本并加省略号，避免溢出到 ✕ 区域"""
    sz = wintypes.SIZE()
    buf = ctypes.create_unicode_buffer(text)
    if gdi32.GetTextExtentPoint32W(hdc, buf, len(text), ctypes.byref(sz)) and sz.cx <= max_w:
        return text, sz
    ellipsis = "…"
    limit = max_w - _char_width(hdc, ellipsis)
    if limit <= 0:
        return "", sz
    used = 0
    cut = 0
    for ch in text:
        w = _char_width(hdc, ch)
        if used + w > limit:
            break
        used += w
        cut += 1
    result = text[:cut] + ellipsis
    rb = ctypes.create_unicode_buffer(result)
    gdi32.GetTextExtentPoint32W(hdc, rb, len(result), ctypes.byref(sz))
    return result, sz


def draw_checklist_item(dis_ptr):
    """自绘一行：勾选框 + 文本；已完成项显示删除线与灰色"""
    dis = ctypes.cast(dis_ptr, ctypes.POINTER(DRAWITEMSTRUCT)).contents
    idx = dis.itemID
    if idx >= len(G["items"]):
        return
    item = G["items"][idx]
    hdc = dis.hDC
    rc = dis.rcItem
    done = item["done"]

    # 背景：拖拽中的项高亮，其余按完成状态着色
    drag = G.get("item_drag")
    is_dragging = bool(drag and drag["dragging"] and idx == drag["cur"])
    gdi32.SetBkMode(hdc, OPAQUE)
    user32.FillRect(hdc, ctypes.byref(rc),
                    G["hbr_drag"] if is_dragging else (G["hbr_done"] if done else G["hbr_paper"]))
    if is_dragging:
        # 高亮项上下边界画指示线，强调"将插入到这里"
        old_pen = gdi32.SelectObject(hdc, G["hpen_drag"])
        gdi32.MoveToEx(hdc, rc.left, rc.top, None)
        gdi32.LineTo(hdc, rc.right, rc.top)
        gdi32.MoveToEx(hdc, rc.left, rc.bottom - 1, None)
        gdi32.LineTo(hdc, rc.right, rc.bottom - 1)
        gdi32.SelectObject(hdc, old_pen)

    # 勾选框：GDI 原生绘制方框 + 对勾（不依赖字体字符，任何环境都可见）
    gdi32.SetBkMode(hdc, TRANSPARENT)
    bx = rc.left + 4
    by = rc.top + (ITEM_H - 14) // 2
    # 方框：用当前画笔描边，画刷选空心
    null_brush = gdi32.GetStockObject(5)   # NULL_BRUSH
    old_brush = gdi32.SelectObject(hdc, null_brush)
    old_pen = gdi32.SelectObject(hdc, G["hpen_box"])
    gdi32.Rectangle(hdc, bx, by, bx + 14, by + 14)
    if done:
        # 对勾：两段线
        gdi32.SelectObject(hdc, G["hpen_mark"])
        gdi32.MoveToEx(hdc, bx + 3, by + 7, None)
        gdi32.LineTo(hdc, bx + 6, by + 11)
        gdi32.LineTo(hdc, bx + 12, by + 3)
    gdi32.SelectObject(hdc, old_pen)
    gdi32.SelectObject(hdc, old_brush)

    # 文本：已完成用灰色 + 删除线（用strike字体或画线）
    gdi32.SetBkMode(hdc, TRANSPARENT)
    gdi32.SetTextColor(hdc, CLR_DONE_TEXT if done else CLR_TEXT_DARK)
    gdi32.SelectObject(hdc, G["hfont"])
    tx = rc.left + CHECKBOX_W
    ty = rc.top + 3
    max_w = max(10, (rc.right - 22) - tx)   # 右侧 ✕ 区留白
    text, sz = _fit_text(hdc, item["text"], max_w)
    gdi32.TextOutW(hdc, tx, ty, text, len(text))
    if done:
        # 画删除线（按截断后宽度）
        old = gdi32.SelectObject(hdc, G.get("hpen_done")) if G.get("hpen_done") else None
        gdi32.MoveToEx(hdc, tx, ty + sz.cy // 2, None)
        gdi32.LineTo(hdc, tx + sz.cx, ty + sz.cy // 2)
        if old:
            gdi32.SelectObject(hdc, old)

    # 右侧 ✕ 删除标记（点击该区域删除本行）
    dx = rc.right - 16
    dy = rc.top + (ITEM_H - 12) // 2
    gdi32.SetTextColor(hdc, CLR_DELETE_X)
    gdi32.TextOutW(hdc, dx, dy - 1, TEXTS["delete_row_mark"], 1)


@WNDPROC
def note_list_proc(hwnd_lb, msg, wp, lp):
    """便签列表：用鼠标坐标精确定位用户点击的项，记录并切换。"""
    if msg == WM_LBUTTONDOWN:
        # 坐标在 lParam 而非 wParam
        y = (lp >> 16) & 0xFFFF
        idx = y // 16   # 便签列表默认行高约 16px
        if 0 <= idx < len(G["notes"]):
            # 记录用户实际点击的目标项，供删除按钮精确对应
            G["clicked_note_idx"] = idx
            chosen = G["notes"][idx]
            if chosen != G["current"]:
                select_note(idx)
    if G.get("note_list_old_proc"):
        return user32.CallWindowProcW(G["note_list_old_proc"], hwnd_lb, msg, wp, lp)
    return 0


@WNDPROC
def rename_proc(hwnd_edit, msg, wp, lp):
    if msg == WM_KEYDOWN:
        if wp == VK_RETURN:
            commit_rename()
            return 0
        elif wp == VK_ESCAPE:
            cancel_rename()
            return 0
    if msg == WM_KILLFOCUS and not G["renaming"]:
        return 0
    if msg == WM_KILLFOCUS:
        commit_rename()
        return 0
    if G["old_proc"]:
        return user32.CallWindowProcW(G["old_proc"], hwnd_edit, msg, wp, lp)
    return 0


@WNDPROC
def toggle_proc(hwnd_btn, msg, wp, lp):
    """收起态小方块：按下时启动拖动（捕获到父窗口）。
    后续 MOUSEMOVE/LBUTTONUP 因 SetCapture 都发往父窗口统一处理。
    展开态则完全交给原按钮过程，保留 ▼ 的点击收起功能。
    """
    if not G["expanded"] and msg == WM_LBUTTONDOWN:
        begin_drag(from_square=True)
        return 0
    if G["toggle_old_proc"]:
        return user32.CallWindowProcW(G["toggle_old_proc"], hwnd_btn, msg, wp, lp)
    return 0


def begin_rename():
    if not G["current"] or G["renaming"]:
        return
    user32.ShowWindow(G["h_title"], SW_HIDE)
    h = make_ctrl(G["hwnd"], "Edit", strip_ext(G["current"]),
                  WS_CHILD | WS_VISIBLE | ES_AUTOHSCROLL,
                  40, 12, 160, 22, IDC_RENAME_EDIT, G["hinst"])
    set_font(h, G["hfont"])
    G["h_rename_edit"] = h
    G["renaming"] = True
    G["old_proc"] = user32.SetWindowLongPtrW(h, GWLP_WNDPROC, rename_proc)
    user32.SetFocus(h)
    send(h, 0x00B1, -1, 0)   # EM_SETSEL：全选，方便直接输入


def apply_region(w, h, expanded):
    radius = RADIUS_EXPAND if expanded else RADIUS_COLLAPSE
    hrgn = gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius, radius)
    if hrgn:
        user32.SetWindowRgn(G["hwnd"], hrgn, True)
        # 区域所有权移交给系统，不要再 DeleteObject


def relayout():
    """根据展开/收起状态重新摆放控件"""
    # 直接从窗口读取真实尺寸：WM_SIZE 的 wParam 偶尔为 0，
    # 用 G["width"] 会导致编辑框宽度算成负数、控件被压成 0 宽看不见字
    real = wintypes.RECT()
    if user32.GetWindowRect(G["hwnd"], ctypes.byref(real)):
        w, h = real.right - real.left, real.bottom - real.top
        G["width"], G["height"] = w, h
    else:
        w, h = G["width"], G["height"]
    expanded = G["expanded"]

    body_ctrls = (G["h_list"], G["h_checklist"], G["h_input"],
                  G["h_new"], G["h_rename"], G["h_delete"],
                  G["h_status"], G["h_pin"], G["h_close"], G["h_title"])
    if not expanded:
        # ---- 小方块态：只留一个铺满方块的按钮，点击即还原 ----
        for ctrl in body_ctrls:
            if ctrl:
                user32.ShowWindow(ctrl, SW_HIDE)
        user32.ShowWindow(G["h_toggle"], SW_SHOW)
        user32.MoveWindow(G["h_toggle"], 0, 0, SQUARE_SIZE, SQUARE_SIZE, True)
        user32.SetWindowTextW(G["h_toggle"], TEXTS["collapse_icon"])
        apply_region(w, h, False)
        return

    # ---- 展开态 ----
    for ctrl in body_ctrls + (G["h_toggle"],):
        if ctrl:
            user32.ShowWindow(ctrl, SW_SHOW)

    # 标题栏按钮垂直居中于 TITLE_H，标题从左侧按钮后延伸到右侧按钮前
    by = (TITLE_H - 24) // 2
    user32.MoveWindow(G["h_toggle"], 10, by, 26, 24, True)
    user32.MoveWindow(G["h_pin"], w - 66, by, 24, 24, True)
    user32.MoveWindow(G["h_close"], w - 34, by, 24, 24, True)
    user32.MoveWindow(G["h_title"], 42, by + 2, w - 42 - 72, 20, True)

    body_top = TITLE_H + 6
    body_h = h - body_top - TOOL_H - 4
    right_x = 8 + LIST_W + 8
    right_w = w - LIST_W - 24
    user32.MoveWindow(G["h_list"], 8, body_top, LIST_W, body_h, True)
    # 右侧：顶部输入框（回车添加）+ 下方自绘清单
    input_h = 26
    user32.MoveWindow(G["h_input"], right_x, body_top,
                      right_w, input_h, True)
    user32.MoveWindow(G["h_checklist"], right_x, body_top + input_h + 4,
                      right_w, body_h - input_h - 4, True)
    ty = h - TOOL_H + 6
    user32.MoveWindow(G["h_new"], 8, ty, 52, 25, True)
    user32.MoveWindow(G["h_rename"], 64, ty, 52, 25, True)
    user32.MoveWindow(G["h_delete"], 120, ty, 52, 25, True)
    # 保存按钮已移除，状态栏前移到删除按钮右侧
    user32.MoveWindow(G["h_status"], 180, ty + 4, w - 188, 20, True)

    user32.SetWindowTextW(G["h_toggle"], TEXTS["expand_icon"])
    user32.SetWindowTextW(G["h_pin"], TEXTS["pin_on"] if G["topmost"] else TEXTS["pin_off"])
    apply_region(w, h, True)


def set_expanded(val):
    G["expanded"] = val
    if val:
        tw, th = WIN_W, WIN_H_EXPAND
    else:
        tw, th = SQUARE_SIZE, SQUARE_SIZE
    rc = wintypes.RECT()
    user32.GetWindowRect(G["hwnd"], ctypes.byref(rc))
    user32.SetWindowPos(G["hwnd"], 0, rc.left, rc.top, tw, th, SWP_NOZORDER)
    G["width"], G["height"] = tw, th
    relayout()
    # 展开后把焦点交还输入框，保证马上能打字添加事项
    if val and not G["renaming"]:
        user32.SetFocus(G["h_input"])


def set_topmost(val):
    G["topmost"] = val
    user32.SetWindowPos(G["hwnd"], HWND_TOPMOST if val else HWND_NOTOPMOST,
                        0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
    user32.SetWindowTextW(G["h_pin"], TEXTS["pin_on"] if val else TEXTS["pin_off"])


# ----------------------------------------------------------------------------
# 7b. 统一拖动（展开态标题栏 + 收起态小方块共用）
# ----------------------------------------------------------------------------
def cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def begin_drag(from_square=False):
    """开始拖动：记录鼠标起点与窗口原点，捕获鼠标到父窗口。

    from_square=True 表示拖动由收起态小方块发起，松开未移动时应还原展开。
    """
    if G["dragging"]:
        return
    sx, sy = cursor_pos()
    rc = wintypes.RECT()
    user32.GetWindowRect(G["hwnd"], ctypes.byref(rc))
    G["drag_start_x"], G["drag_start_y"] = sx, sy
    G["drag_win_x"], G["drag_win_y"] = rc.left, rc.top
    G["drag_moved"] = False
    G["drag_from_square"] = from_square
    G["dragging"] = True
    user32.SetCapture(G["hwnd"])


def clamp_window_pos(x, y, w, h):
    """边界限制：窗口四边至少保留 KEEP 像素在虚拟屏幕内（多屏也适用）"""
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    keep = SCREEN_KEEP
    min_x = vx - w + keep
    max_x = vx + vw - keep
    min_y = vy - h + keep
    max_y = vy + vh - keep
    if min_x > max_x:
        min_x = max_x = vx
    if min_y > max_y:
        min_y = max_y = vy
    return max(min_x, min(x, max_x)), max(min_y, min(y, max_y))


def do_drag():
    """拖动中：按位移更新窗口位置，并做边界钳制"""
    if not G["dragging"]:
        return
    sx, sy = cursor_pos()
    dx = sx - G["drag_start_x"]
    dy = sy - G["drag_start_y"]
    if abs(dx) >= DRAG_THRESHOLD or abs(dy) >= DRAG_THRESHOLD:
        G["drag_moved"] = True
    if not G["drag_moved"]:
        return
    w, h = G["width"], G["height"]
    nx, ny = clamp_window_pos(G["drag_win_x"] + dx, G["drag_win_y"] + dy, w, h)
    user32.SetWindowPos(G["hwnd"], 0, nx, ny, 0, 0,
                        SWP_NOSIZE | SWP_NOZORDER)


def end_drag(clicked_fn=None):
    """松开鼠标：释放捕获，保存最终位置；未移动则执行点击回调"""
    if not G["dragging"]:
        return
    G["dragging"] = False
    if user32.GetCapture() == G["hwnd"]:
        user32.ReleaseCapture()
    if G["drag_moved"]:
        # 保存松开后的最终位置
        rc = wintypes.RECT()
        if user32.GetWindowRect(G["hwnd"], ctypes.byref(rc)):
            save_state(G["current"] or "", G["topmost"], G["expanded"],
                       rc.left, rc.top)
    elif clicked_fn:
        # 位移不足阈值 → 视为点击
        clicked_fn()


def save_exit():
    try:
        save_current()
        rc = wintypes.RECT()
        x, y = 0, 0
        if user32.GetWindowRect(G["hwnd"], ctypes.byref(rc)):
            x, y = rc.left, rc.top
        save_state(G["current"] or "", G["topmost"], G["expanded"], x, y)
    except Exception:
        pass


# ----------------------------------------------------------------------------
# 8. 窗口过程
# ----------------------------------------------------------------------------
@WNDPROC
def wnd_proc(hwnd, msg, wp, lp):
    if msg == WM_CREATE:
        hinst = G["hinst"]

        # 画刷与字体
        G["hbr_title"] = gdi32.CreateSolidBrush(CLR_TITLE)
        G["hbr_tool"] = gdi32.CreateSolidBrush(CLR_TOOL)
        G["hbr_paper"] = gdi32.CreateSolidBrush(CLR_PAPER)
        G["hbr_list"] = gdi32.CreateSolidBrush(CLR_LIST)
        G["hbr_done"] = gdi32.CreateSolidBrush(CLR_DONE_BG)
        G["hbr_input"] = gdi32.CreateSolidBrush(CLR_INPUT_BG)
        G["hpen_done"] = gdi32.CreatePen(PS_SOLID, 1, CLR_DONE_TEXT)
        G["hpen_box"] = gdi32.CreatePen(PS_SOLID, 1, CLR_CHECK_BOX)
        G["hpen_mark"] = gdi32.CreatePen(PS_SOLID, 2, CLR_CHECK_MARK)
        G["hbr_drag"] = gdi32.CreateSolidBrush(CLR_DRAG_BG)
        G["hpen_drag"] = gdi32.CreatePen(PS_SOLID, 2, CLR_DRAG_LINE)
        G["hfont"] = gdi32.CreateFontW(
            -APP["font_size"], 0, 0, 0, 400, 0, 0, 0,
            DEFAULT_CHARSET, 0, 0, DEFAULT_QUALITY, 0, APP["font_family"])

        # 标题栏控件
        G["h_toggle"] = make_ctrl(hwnd, "Button", TEXTS["expand_icon"], WS_CHILD | WS_VISIBLE | BS_FLAT,
                                  10, 10, 26, 24, IDC_BTN_TOGGLE, hinst)
        G["h_pin"] = make_ctrl(hwnd, "Button", TEXTS["pin_on"], WS_CHILD | WS_VISIBLE | BS_FLAT,
                               WIN_W - 66, 10, 24, 24, IDC_BTN_PIN, hinst)
        G["h_close"] = make_ctrl(hwnd, "Button", TEXTS["btn_close"], WS_CHILD | WS_VISIBLE | BS_FLAT,
                                 WIN_W - 34, 10, 24, 24, IDC_BTN_CLOSE, hinst)
        G["h_title"] = make_ctrl(hwnd, "Static", TEXTS["app_name"], WS_CHILD | WS_VISIBLE | SS_LEFT,
                                 42, 12, 150, 20, IDC_TITLE, hinst)

        # 主体
        G["h_list"] = make_ctrl(hwnd, "ListBox", "",
                                WS_CHILD | WS_VISIBLE | WS_VSCROLL | WS_TABSTOP |
                                LBS_NOTIFY,   # 关键：无此样式 LBN_SELCHANGE 不会发给父窗口
                                8, 50, LIST_W, 300, IDC_LIST, hinst)
        # 右侧：新增事项输入框（回车添加）
        G["h_input"] = make_ctrl(hwnd, "Edit", "",
                                 WS_CHILD | WS_VISIBLE | WS_TABSTOP | ES_AUTOHSCROLL,
                                 128, 50, 236, 26, IDC_INPUT, hinst)
        # 自绘勾选清单
        G["h_checklist"] = make_ctrl(hwnd, "ListBox", "",
                                     WS_CHILD | WS_VISIBLE | WS_VSCROLL | WS_TABSTOP |
                                     LBS_NOTIFY | LBS_OWNERDRAWFIXED | LBS_HASSTRINGS,
                                     128, 80, 236, 270, IDC_CHECKLIST, hinst)
        G["h_new"] = make_ctrl(hwnd, "Button", TEXTS["btn_new"], WS_CHILD | WS_VISIBLE | BS_FLAT,
                               8, 414, 52, 25, IDC_BTN_NEW, hinst)
        G["h_rename"] = make_ctrl(hwnd, "Button", TEXTS["btn_rename"], WS_CHILD | WS_VISIBLE | BS_FLAT,
                                  64, 414, 52, 25, IDC_BTN_RENAME, hinst)
        G["h_delete"] = make_ctrl(hwnd, "Button", TEXTS["btn_delete"], WS_CHILD | WS_VISIBLE | BS_FLAT,
                                  120, 414, 52, 25, IDC_BTN_DELETE, hinst)
        G["h_status"] = make_ctrl(hwnd, "Static", "", WS_CHILD | WS_VISIBLE | SS_LEFT,
                                  180, 418, 130, 20, IDC_STATUS, hinst)

        for c in (G["h_toggle"], G["h_pin"], G["h_close"], G["h_title"],
                  G["h_list"], G["h_input"], G["h_checklist"],
                  G["h_new"], G["h_rename"], G["h_delete"], G["h_status"]):
            set_font(c, G["hfont"])

        # 子类化收起按钮，让小方块支持拖动（展开态仍正常响应点击）
        G["toggle_old_proc"] = user32.SetWindowLongPtrW(
            G["h_toggle"], GWLP_WNDPROC, toggle_proc)
        # 子类化输入框：回车即添加新事项
        G["input_old_proc"] = user32.SetWindowLongPtrW(
            G["h_input"], GWLP_WNDPROC, input_proc)
        # 子类化清单：点击勾选框区域切换完成状态
        G["checklist_old_proc"] = user32.SetWindowLongPtrW(
            G["h_checklist"], GWLP_WNDPROC, checklist_proc)
        # 子类化便签列表：点击后主动切换（双保险）
        G["note_list_old_proc"] = user32.SetWindowLongPtrW(
            G["h_list"], GWLP_WNDPROC, note_list_proc)

        # 恢复上次状态
        st = load_state()
        G["topmost"] = st.get("topmost", "1") != "0"
        G["expanded"] = st.get("expanded", "1") != "0"
        if G["expanded"]:
            G["width"], G["height"] = WIN_W, WIN_H_EXPAND
        else:
            G["width"] = G["height"] = SQUARE_SIZE
        sx, sy = st.get("x"), st.get("y")
        if sx is not None and sy is not None:
            try:
                user32.SetWindowPos(hwnd, 0, int(sx), int(sy),
                                    G["width"], G["height"], SWP_NOZORDER)
            except ValueError:
                pass

        refresh_list(st.get("last"))
        if G["notes"]:
            idx = G["notes"].index(st.get("last")) if st.get("last") in G["notes"] else 0
            select_note(idx)
        else:
            new_note()

        # 置顶由 main() 在窗口创建完成后统一设置（此处设置会被创建流程覆盖）
        relayout()
        # 首次启动即可编辑：WM_CREATE 期间窗口尚未显示，此时 SetFocus 会失效。
        # 用 0ms 延迟定时器把「激活窗口 + 聚焦编辑框」推迟到消息循环开始后执行。
        user32.SetTimer(hwnd, 200, 0, None)
        user32.SetTimer(hwnd, 100, AUTOSAVE_MS, None)
        return 0

    if msg == WM_PAINT:
        ps = PAINTSTRUCT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        w, h = G["width"], G["height"]

        if not G["expanded"]:
            # 小方块态：纯色圆角底
            user32.FillRect(hdc, ctypes.byref(rect(0, 0, w, h)), G["hbr_title"])
        else:
            # 工具栏底色
            user32.FillRect(hdc, ctypes.byref(rect(0, TITLE_H, w, h)), G["hbr_tool"])
            # 标题栏底色
            user32.FillRect(hdc, ctypes.byref(rect(0, 0, w, TITLE_H)), G["hbr_title"])

        user32.EndPaint(hwnd, ctypes.byref(ps))
        return 0

    if msg == WM_ERASEBKGND:
        return 1

    # 注意：WM_CTLCOLOR* 的 wParam 才是 HDC，lParam 是控件 HWND（之前写反了）
    if msg in (WM_CTLCOLOREDIT, WM_CTLCOLORLISTBOX, WM_CTLCOLORSTATIC):
        hdc_ctl = wp        # HDC
        hwnd_ctl = lp       # 控件句柄
        if msg == WM_CTLCOLOREDIT:
            # 输入框（添加新事项）
            gdi32.SetBkColor(hdc_ctl, CLR_INPUT_BG)
            gdi32.SetTextColor(hdc_ctl, CLR_TEXT_DARK)
            gdi32.SetBkMode(hdc_ctl, OPAQUE)
            return brush(G["hbr_input"])
        if msg == WM_CTLCOLORLISTBOX:
            gdi32.SetTextColor(hdc_ctl, CLR_TEXT_DARK)
            gdi32.SetBkColor(hdc_ctl, CLR_LIST)
            gdi32.SetBkMode(hdc_ctl, OPAQUE)
            return brush(G["hbr_list"])
        # WM_CTLCOLORSTATIC
        if hwnd_ctl == int(G["h_status"]):
            gdi32.SetTextColor(hdc_ctl, CLR_ACCENT if G["dirty"] else CLR_STATUS_OK)
            gdi32.SetBkColor(hdc_ctl, CLR_TOOL)
            return brush(G["hbr_tool"])
        gdi32.SetTextColor(hdc_ctl, CLR_TEXT_LIGHT)
        gdi32.SetBkColor(hdc_ctl, CLR_TITLE)
        return brush(G["hbr_title"])

    if msg == WM_ACTIVATE:
        # 每次窗口被激活都确保焦点落在输入框，保证打字立即可用
        if (wp & 0xFFFF) in (WA_ACTIVE, WA_CLICKACTIVE):
            if G["expanded"] and not G["renaming"]:
                user32.SetFocus(G["h_input"])
        return 0

    if msg == WM_MEASUREITEM:
        mi = ctypes.cast(lp, ctypes.POINTER(MEASUREITEMSTRUCT)).contents
        if mi.CtlID == IDC_CHECKLIST:
            mi.itemHeight = ITEM_H
        return 0

    if msg == WM_DRAWITEM:
        dis = ctypes.cast(lp, ctypes.POINTER(DRAWITEMSTRUCT)).contents
        if dis.CtlID == IDC_CHECKLIST:
            draw_checklist_item(lp)
        return 0

    if msg == WM_SIZE:
        # 不依赖 wParam/lParam（可能异常为 0），relayout 内部会读取真实尺寸
        relayout()
        return 0

    if msg == WM_LBUTTONDOWN:
        # 展开态：标题栏空白处 → 自定义拖动（与收起态方块共用逻辑）
        # 坐标在 lParam（此前误用 wParam，导致标题栏拖动也失效）
        y = (lp >> 16) & 0xFFFF
        if G["expanded"] and 0 <= y < TITLE_H:
            begin_drag()
        return 0

    if msg == WM_MOUSEMOVE:
        do_drag()
        return 0

    if msg == WM_LBUTTONUP:
        if G["dragging"]:
            # 收起态方块：位移不足视为点击→还原；展开态标题栏无点击动作
            if G["drag_from_square"]:
                end_drag(clicked_fn=lambda: set_expanded(True))
            else:
                end_drag()
        return 0

    if msg == WM_COMMAND:
        cid = wp & 0xFFFF
        notify = (wp >> 16) & 0xFFFF
        # 加速键（TranslateAccelerator 以 notify=1 派发 WM_COMMAND）
        if cid == CMD_ACCEL_NEW:
            new_note()
            return 0
        if cid == CMD_ACCEL_UNDO:
            # 输入框有内容时优先做文本撤销，不抢占用户输入习惯
            focus = user32.GetFocus()
            if focus == G["h_input"] and get_text(focus):
                send(focus, WM_UNDO, 0, 0)
            else:
                undo_last()
            return 0
        if cid == IDC_BTN_TOGGLE and notify == BN_CLICKED:
            set_expanded(not G["expanded"])
        elif cid == IDC_BTN_PIN and notify == BN_CLICKED:
            set_topmost(not G["topmost"])
        elif cid == IDC_BTN_CLOSE and notify == BN_CLICKED:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        elif cid == IDC_BTN_NEW and notify == BN_CLICKED:
            new_note()
        elif cid == IDC_BTN_RENAME and notify == BN_CLICKED:
            begin_rename()
        elif cid == IDC_BTN_DELETE and notify == BN_CLICKED:
            # 若用户在清单里点过某行，删该行事项；否则删整个便签
            ci = G.get("clicked_item_idx", -1)
            if 0 <= ci < len(G["items"]):
                delete_item(ci)
            else:
                delete_note()
        elif cid == IDC_LIST and notify == LBN_SELCHANGE:
            idx = send(G["h_list"], LB_GETCURSEL)
            if idx != -1 and idx < len(G["notes"]):
                select_note(idx)
        elif cid == IDC_INPUT and notify == EN_CHANGE:
            # 实时暂存输入框文字，供回车添加时取用
            G["input_text"] = get_text(G["h_input"])
        elif cid == IDC_INPUT and notify == EN_KILLFOCUS:
            # 失焦兜底保存
            save_current()
        return 0

    if msg == WM_TIMER:
        if wp == 200:
            # 首次启动聚焦（窗口已显示）：激活窗口并把焦点交给输入框
            user32.KillTimer(hwnd, 200)
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            if G["expanded"] and not G["renaming"]:
                user32.SetFocus(G["h_input"])
            update_status()
        elif wp == 100:
            save_current()
        elif wp == 999:
            save_exit()
            user32.DestroyWindow(hwnd)
        return 0

    if msg == WM_GETMINMAXINFO:
        return 0

    if msg == WM_CLOSE:
        save_exit()
        user32.DestroyWindow(hwnd)
        return 0

    if msg == WM_DESTROY:
        user32.PostQuitMessage(0)
        return 0

    return user32.DefWindowProcW(hwnd, msg, wp, lp)


# ----------------------------------------------------------------------------
# 9. 开机自启（HKCU\...\Run，无需管理员权限；pythonw 静默启动）
# ----------------------------------------------------------------------------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _find_pythonw():
    """优先用当前解释器的 pythonw.exe，保证无控制台窗口"""
    cur = sys.executable or ""
    if os.path.basename(cur).lower() == "pythonw.exe":
        return cur
    if os.path.basename(cur).lower() == "python.exe":
        sibling = os.path.join(os.path.dirname(cur), "pythonw.exe")
        if os.path.isfile(sibling):
            return sibling
    return cur or "pythonw.exe"


def autostart_command():
    """生成 Run 键命令：pythonw 静默启动脚本（路径加引号防空格）"""
    script = os.path.abspath(__file__)
    exe = _find_pythonw()
    return '"%s" "%s"' % (exe, script)


def install_autostart():
    """注册开机自启，返回写入的命令"""
    cmd = autostart_command()
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY,
                            0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, APP["autostart_name"], 0, winreg.REG_SZ, cmd)
    return cmd


def uninstall_autostart():
    """移除开机自启，返回是否确实移除了"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY,
                            0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, APP["autostart_name"])
        return True
    except FileNotFoundError:
        return False


def is_autostart():
    """查询当前自启命令；未注册返回 None"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, APP["autostart_name"])
        return value
    except FileNotFoundError:
        return None


def handle_autostart_args():
    """处理自启相关命令行参数，返回 True 表示已处理、无需启动 GUI"""
    args = sys.argv[1:]
    if "--install-autostart" in args:
        cmd = install_autostart()
        print("[OK] 开机自启已启用\n  项名: %s\n  命令: %s"
              % (APP["autostart_name"], cmd))
        return True
    if "--uninstall-autostart" in args:
        ok = uninstall_autostart()
        print("[OK] 开机自启已关闭" if ok else "[i] 开机自启原本未开启")
        return True
    if "--autostart-status" in args:
        cmd = is_autostart()
        if cmd:
            print("[ON] 开机自启已启用\n  命令: %s" % cmd)
        else:
            print("[OFF] 开机自启未启用")
        return True
    return False


# ----------------------------------------------------------------------------
# 10. 单实例互斥 + 全局快捷键表
# ----------------------------------------------------------------------------
ERROR_ALREADY_EXISTS = 183
CMD_ACCEL_NEW, CMD_ACCEL_UNDO = 9001, 9002


def acquire_single_instance():
    """命名互斥：同一便签目录只允许一个实例，避免并发写坏数据。

    返回互斥句柄；已有实例时激活其窗口并返回 None。
    """
    tag = hashlib.md5(BASE_DIR.encode("utf-8")).hexdigest()[:10]
    name = "Local\\StickyNote_%s" % tag
    h = kernel32.CreateMutexW(None, False, name)
    if not h:                       # 创建失败不阻塞使用
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        hwnd = user32.FindWindowW(CLASS_NAME, None)
        if hwnd:                    # 把已有窗口拉到前台，提示用户
            user32.ShowWindow(hwnd, 9)          # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
        kernel32.CloseHandle(h)
        return None
    return h


def build_accelerators():
    """Ctrl+N 新建、Ctrl+Z 撤销（FVIRTKEY|FCONTROL）"""
    FVIRTKEY, FCONTROL = 0x01, 0x08
    arr = (ACCEL * 2)(
        ACCEL(FVIRTKEY | FCONTROL, VK_N, CMD_ACCEL_NEW),
        ACCEL(FVIRTKEY | FCONTROL, VK_Z, CMD_ACCEL_UNDO))
    return user32.CreateAcceleratorTableW(ctypes.byref(arr), 2)


# ----------------------------------------------------------------------------
# 11. 入口
# ----------------------------------------------------------------------------
def main():
    if handle_autostart_args():
        return 0
    if acquire_single_instance() is None:   # 已有实例：已激活其窗口，直接退出
        return 0
    ensure_dir()
    hinst = kernel32.GetModuleHandleW(None)
    G["hinst"] = hinst

    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.style = 0
    wc.lpfnWndProc = wnd_proc
    wc.cbClsExtra = 0
    wc.cbWndExtra = 0
    wc.hInstance = hinst
    wc.hIcon = None
    wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))  # IDC_ARROW
    wc.hbrBackground = None
    wc.lpszMenuName = None
    wc.lpszClassName = CLASS_NAME
    wc.hIconSm = None

    if not user32.RegisterClassExW(ctypes.byref(wc)):
        err = ctypes.get_last_error()
        if err != 1410:   # ERROR_CLASS_ALREADY_EXISTS
            raise ctypes.WinError(err)

    st = load_state()   # 置顶状态由 WM_CREATE 恢复；此处仅用于初始位置/尺寸
    try:
        ix = int(st.get("x", APP["default_x"]))
        iy = int(st.get("y", APP["default_y"]))
    except (ValueError, TypeError):
        ix, iy = APP["default_x"], APP["default_y"]
    if st.get("expanded", "1") != "0":
        iw, ih = WIN_W, WIN_H_EXPAND
    else:
        iw = ih = SQUARE_SIZE

    hwnd = user32.CreateWindowExW(
        0, CLASS_NAME, APP["window_title"],
        WS_POPUP | WS_VISIBLE,
        ix, iy, iw, ih,
        None, None, hinst, None)
    if not hwnd:
        raise ctypes.WinError(ctypes.get_last_error())
    G["hwnd"] = hwnd
    # 窗口完全创建后再设置顶（WM_CREATE 期间设置会被创建流程覆盖）
    set_topmost(G["topmost"])
    # 主动激活窗口：WS_POPUP 从 pythonw 启动时常不自动成为活动窗口，
    # 不激活则用户打字无焦点、编辑框收不到键盘输入
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)

    G["h_accel"] = build_accelerators()
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        # 先过加速键表（Ctrl+N/Ctrl+Z），未匹配再走常规分发
        if not user32.TranslateAcceleratorW(hwnd, G["h_accel"], ctypes.byref(msg)):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
