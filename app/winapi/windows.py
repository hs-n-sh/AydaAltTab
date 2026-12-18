# -*- coding: utf-8 -*-
"""Перечисление окон верхнего уровня (как в Alt+Tab) и действия над ними. Только Windows."""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes as wt

from . import _api as w
from .types import WindowInfo

log = logging.getLogger("ayda.windows")

# Служебные классы окон, которые никогда не показываем
_SKIP_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",  # дочерние окна UWP, их показывает ApplicationFrameHost
    "ForegroundStaging", "MultitaskingViewFrame", "XamlExplorerHostIslandWindow",
}
_UWP_HOST = "applicationframehost.exe"
_OWN_PID = w.GetCurrentProcessId()


def _text(hwnd: int) -> str:
    n = w.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    w.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    w.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _pid(hwnd: int) -> int:
    pid = wt.DWORD()
    w.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _is_cloaked(hwnd: int) -> bool:
    val = ctypes.c_int(0)
    hr = w.DwmGetWindowAttribute(hwnd, w.DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
    return hr == 0 and val.value != 0


def process_info(pid: int) -> tuple[str, int, bool]:
    """(полный путь exe, время создания процесса, доступ запрещён)."""
    h = w.OpenProcess(w.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return "", 0, ctypes.get_last_error() == w.ERROR_ACCESS_DENIED
    try:
        path = ""
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if w.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            path = buf.value
        c, e, k, u = w.FILETIME(), w.FILETIME(), w.FILETIME(), w.FILETIME()
        created = 0
        if w.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
            created = c.value
        return path, created, False
    finally:
        w.CloseHandle(h)


def _uwp_real_pid(hwnd: int, host_pid: int) -> int:
    """Для окна ApplicationFrameHost ищет дочернее CoreWindow настоящего приложения."""
    found = []

    @w.WNDENUMPROC
    def cb(child, _lp):
        if _class(child) == "Windows.UI.Core.CoreWindow":
            p = _pid(child)
            if p and p != host_pid:
                found.append(p)
                return False
        return True

    w.EnumChildWindows(hwnd, cb, 0)
    return found[0] if found else 0


def _is_alt_tab_window(hwnd: int, show_untitled: bool) -> bool:
    if not w.IsWindowVisible(hwnd):
        return False
    ex = w.GetWindowLongPtrW(hwnd, w.GWL_EXSTYLE)
    app_window = bool(ex & w.WS_EX_APPWINDOW)
    if not app_window:
        if ex & (w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE):
            return False
        if w.GetWindow(hwnd, w.GW_OWNER):
            return False
    if not show_untitled and w.GetWindowTextLengthW(hwnd) <= 0:
        return False
    if _is_cloaked(hwnd):
        return False
    return True


def enumerate_windows(show_minimized: bool = True, show_untitled: bool = False) -> list[WindowInfo]:
    hwnds: list[int] = []

    @w.WNDENUMPROC
    def cb(hwnd, _lp):
        hwnds.append(hwnd)
        return True

    w.EnumWindows(cb, 0)

    proc_cache: dict[int, tuple[str, int, bool]] = {}
    result: list[WindowInfo] = []
    for z, hwnd in enumerate(hwnds):
        try:
            if not _is_alt_tab_window(hwnd, show_untitled):
                continue
            cls = _class(hwnd)
            if cls in _SKIP_CLASSES:
                continue
            pid = _pid(hwnd)
            if pid == _OWN_PID:
                continue
            minimized = bool(w.IsIconic(hwnd))
            if minimized and not show_minimized:
                continue
            if pid not in proc_cache:
                proc_cache[pid] = process_info(pid)
            path, created, denied = proc_cache[pid]
            extra = {}
            if path.lower().endswith(_UWP_HOST):
                real = _uwp_real_pid(hwnd, pid)
                if real:
                    if real not in proc_cache:
                        proc_cache[real] = process_info(real)
                    extra["host_pid"] = pid
                    pid = real
                    path, created, denied = proc_cache[real]
            result.append(WindowInfo(hwnd=hwnd, title=_text(hwnd), class_name=cls, pid=pid,
                                     exe_path=path, create_time=created, minimized=minimized,
                                     zorder=z, access_denied=denied, extra=extra))
        except OSError as e:  # окно могло исчезнуть во время перечисления
            log.debug("Пропуск окна %s: %s", hwnd, e)
    return result


# --- действия ----------------------------------------------------------------
def foreground_window() -> int:
    return w.GetForegroundWindow() or 0


def is_window(hwnd: int) -> bool:
    return bool(hwnd) and bool(w.IsWindow(hwnd))


def _tap_alt() -> None:
    # Нажатие Alt снимает блокировку SetForegroundWindow (стандартный приём)
    w.keybd_event(w.VK_MENU, 0, w.KEYEVENTF_EXTENDEDKEY, 0)
    w.keybd_event(w.VK_MENU, 0, w.KEYEVENTF_EXTENDEDKEY | w.KEYEVENTF_KEYUP, 0)


def force_foreground(hwnd: int, restore: bool = True) -> bool:
    """Сделать окно активным, обходя ограничения Windows на смену фокуса."""
    if not is_window(hwnd):
        return False
    if restore and w.IsIconic(hwnd):
        w.ShowWindow(hwnd, w.SW_RESTORE)
    if w.SetForegroundWindow(hwnd) and w.GetForegroundWindow() == hwnd:
        return True
    _tap_alt()
    if w.SetForegroundWindow(hwnd) and w.GetForegroundWindow() == hwnd:
        return True
    fg = w.GetForegroundWindow()
    fg_tid = w.GetWindowThreadProcessId(fg, None) if fg else 0
    cur_tid = w.GetCurrentThreadId()
    attached = bool(fg_tid and fg_tid != cur_tid and w.AttachThreadInput(cur_tid, fg_tid, True))
    try:
        w.BringWindowToTop(hwnd)
        w.SetForegroundWindow(hwnd)
    finally:
        if attached:
            w.AttachThreadInput(cur_tid, fg_tid, False)
    ok = w.GetForegroundWindow() == hwnd
    if not ok:
        log.warning("Не удалось активировать окно %s", hwnd)
    return ok


def close_window(hwnd: int) -> bool:
    """Вежливое закрытие (как крестик окна): приложение может спросить о сохранении."""
    return bool(w.PostMessageW(hwnd, w.WM_CLOSE, 0, 0))


def set_round_corners(hwnd: int) -> None:
    """Скруглённые углы окна на Windows 11 (на Windows 10 вызов просто ничего не делает)."""
    pref = ctypes.c_int(w.DWMWCP_ROUND)
    w.DwmSetWindowAttribute(hwnd, w.DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref),
                            ctypes.sizeof(pref))
