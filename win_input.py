"""
win_input.py — Small Windows helpers shared by the Hold mode and the Auto Fisher.

  * press / release mouse buttons with the classic mouse_event() input that games
    (Roblox, Minecraft) react to reliably
  * which window is in front, and which program it belongs to
  * copy part of the screen into a Pillow image (fast GDI BitBlt)
  * is a game showing its mouse cursor? Games like Minecraft hide and lock the
    cursor while you play; when a menu, chat or AFK check opens, the cursor shows.
On other systems these do nothing (the app is Windows-first; this keeps tests running).
"""

import sys

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    _user32.GetDC.restype = wintypes.HDC
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    _gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    _gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                 ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                     wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]

    class _CURSORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("hCursor", wintypes.HANDLE), ("ptScreenPos", wintypes.POINT)]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

_BUTTON_FLAGS = {          # (down, up) for mouse_event
    "left": (0x0002, 0x0004),
    "right": (0x0008, 0x0010),
    "middle": (0x0020, 0x0040),
}


# ── Mouse ────────────────────────────────────────────────────────────────────
def mouse_down(button="left"):
    if IS_WINDOWS:
        _user32.mouse_event(_BUTTON_FLAGS[button][0], 0, 0, 0, 0)


def mouse_up(button="left"):
    if IS_WINDOWS:
        _user32.mouse_event(_BUTTON_FLAGS[button][1], 0, 0, 0, 0)


def click(button="left", hold_s=0.06):
    import time
    mouse_down(button)
    time.sleep(hold_s)
    mouse_up(button)


# ── Windows ──────────────────────────────────────────────────────────────────
def foreground_window():
    return _user32.GetForegroundWindow() if IS_WINDOWS else None


def window_pid(hwnd) -> int:
    if not IS_WINDOWS or not hwnd:
        return 0
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def is_own_window(hwnd) -> bool:
    """True if hwnd belongs to Macro Maker itself."""
    import os
    return IS_WINDOWS and window_pid(hwnd) == os.getpid()


def wait_for_other_window(is_running, poll=0.1):
    """If Macro Maker itself is in front (started with its own button), wait until
    the user clicks into another window and return that one."""
    import time
    hwnd = foreground_window()
    while is_running() and IS_WINDOWS and (not hwnd or is_own_window(hwnd)):
        time.sleep(poll)
        hwnd = foreground_window()
    return hwnd


def window_exe(hwnd) -> str:
    """Lower-case file name of the program that owns hwnd, e.g. 'javaw.exe'."""
    if not IS_WINDOWS or not hwnd:
        return ""
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = _kernel32.OpenProcess(0x1000, False, pid.value)   # QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.replace("/", "\\").rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        _kernel32.CloseHandle(h)


def client_rect(hwnd):
    """(left, top, width, height) of the window's inside, in screen pixels."""
    if not IS_WINDOWS or not hwnd:
        return None
    r = wintypes.RECT()
    if not _user32.GetClientRect(hwnd, ctypes.byref(r)):
        return None
    pt = wintypes.POINT(0, 0)
    _user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, r.right - r.left, r.bottom - r.top


def cursor_hidden() -> bool:
    """True while the mouse cursor is hidden — in Minecraft that means you are in the
    game itself (not in a menu, chat, inventory or AFK-check screen)."""
    if not IS_WINDOWS:
        return True
    ci = _CURSORINFO()
    ci.cbSize = ctypes.sizeof(_CURSORINFO)
    if not _user32.GetCursorInfo(ctypes.byref(ci)):
        return True
    CURSOR_SHOWING = 0x1
    return not (ci.flags & CURSOR_SHOWING) or not ci.hCursor


# ── Screen capture ───────────────────────────────────────────────────────────
def grab(x, y, w, h):
    """Pillow RGB image of a screen rectangle (None if unavailable)."""
    if not IS_WINDOWS or w <= 0 or h <= 0:
        return None
    from PIL import Image
    sdc = _user32.GetDC(None)
    mdc = _gdi32.CreateCompatibleDC(sdc)
    bmp = _gdi32.CreateCompatibleBitmap(sdc, w, h)
    old = _gdi32.SelectObject(mdc, bmp)
    try:
        _gdi32.BitBlt(mdc, 0, 0, w, h, sdc, x, y, 0x40CC0020)   # SRCCOPY | CAPTUREBLT
        bi = _BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.biWidth, bi.biHeight = w, -h          # top-down rows
        bi.biPlanes, bi.biBitCount = 1, 32
        buf = ctypes.create_string_buffer(w * h * 4)
        _gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
    finally:
        _gdi32.SelectObject(mdc, old)
        _gdi32.DeleteObject(bmp)
        _gdi32.DeleteDC(mdc)
        _user32.ReleaseDC(None, sdc)
