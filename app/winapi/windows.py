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
    if w.GetForegroundWindow() == hwnd:
        return True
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


# --- превью: поднятие окна без активации (этап M3) -----------------------------
_POS_FLAGS = w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE | w.SWP_NOOWNERZORDER


def zorder_snapshot() -> list[int]:
    """Все окна верхнего уровня сверху вниз (для восстановления порядка)."""
    hwnds: list[int] = []

    @w.WNDENUMPROC
    def cb(hwnd, _lp):
        hwnds.append(hwnd)
        return True

    w.EnumWindows(cb, 0)
    return hwnds


def is_topmost(hwnd: int) -> bool:
    return bool(w.GetWindowLongPtrW(hwnd, w.GWL_EXSTYLE) & w.WS_EX_TOPMOST)


def is_minimized(hwnd: int) -> bool:
    return bool(w.IsIconic(hwnd))


def is_hung(hwnd: int) -> bool:
    return bool(w.IsHungAppWindow(hwnd))


def is_fullscreen(hwnd: int) -> bool:
    """Окно без рамки на весь монитор (игры, видео, презентации)."""
    style = w.GetWindowLongPtrW(hwnd, w.GWL_STYLE)
    if style & w.WS_CAPTION == w.WS_CAPTION:
        return False
    rc = w.RECT()
    if not w.GetWindowRect(hwnd, ctypes.byref(rc)):
        return False
    mon = w.MonitorFromWindow(hwnd, w.MONITOR_DEFAULTTONEAREST)
    mi = w.MONITORINFO()
    mi.cbSize = ctypes.sizeof(mi)
    if not mon or not w.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return False
    m = mi.rcMonitor
    return rc.left <= m.left and rc.top <= m.top and rc.right >= m.right and rc.bottom >= m.bottom


def set_topmost(hwnd: int, on: bool) -> bool:
    after = w.HWND_TOPMOST if on else w.HWND_NOTOPMOST
    return bool(w.SetWindowPos(hwnd, after, 0, 0, 0, 0, _POS_FLAGS))


def place_below(hwnd: int, above: int) -> bool:
    """Поставить окно в z-порядке сразу под окном above."""
    return bool(w.SetWindowPos(hwnd, above, 0, 0, 0, 0, _POS_FLAGS))


def get_placement(hwnd: int):
    wp = w.WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(wp)
    return wp if w.GetWindowPlacement(hwnd, ctypes.byref(wp)) else None


def show_no_activate(hwnd: int) -> None:
    """Развернуть свёрнутое окно, не делая его активным."""
    w.ShowWindow(hwnd, w.SW_SHOWNOACTIVATE)


def restore_minimized(hwnd: int, placement) -> None:
    """Вернуть окно в свёрнутое состояние с исходной раскладкой, без активации."""
    if placement is not None:
        wp = w.WINDOWPLACEMENT()
        ctypes.memmove(ctypes.byref(wp), ctypes.byref(placement), ctypes.sizeof(wp))
        wp.showCmd = w.SW_SHOWMINNOACTIVE
        if w.SetWindowPlacement(hwnd, ctypes.byref(wp)):
            return
    w.ShowWindow(hwnd, w.SW_SHOWMINNOACTIVE)


def was_maximized(placement) -> bool:
    return placement is not None and bool(placement.flags & w.WPF_RESTORETOMAXIMIZED)


def maximize(hwnd: int) -> None:
    w.ShowWindow(hwnd, w.SW_SHOWMAXIMIZED)


# --- избранное: сведения о процессе и запуск (этап M4) ------------------------
class _UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wt.USHORT), ("MaximumLength", wt.USHORT), ("Buffer", wt.LPWSTR)]


def process_details(pid: int) -> dict:
    """AUMID (для приложений Магазина) и командная строка процесса. Пустые строки, если недоступно."""
    result = {"aumid": "", "cmdline": ""}
    h = w.OpenProcess(w.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return result
    try:
        n = wt.UINT(512)
        buf = ctypes.create_unicode_buffer(n.value)
        if w.GetApplicationUserModelId(h, ctypes.byref(n), buf) == 0:
            result["aumid"] = buf.value
        size = 65536
        raw = ctypes.create_string_buffer(size)
        ret = wt.ULONG(0)
        if w.NtQueryInformationProcess(h, 60, raw, size, ctypes.byref(ret)) == 0:
            us = _UNICODE_STRING.from_buffer(raw)
            if us.Buffer and us.Length:
                result["cmdline"] = ctypes.wstring_at(us.Buffer, us.Length // 2)
    except OSError as e:
        log.debug("process_details(%s): %s", pid, e)
    finally:
        w.CloseHandle(h)
    return result


def launch(exe_path: str, aumid: str = "", args: str = "") -> bool:
    """Запуск программы: приложения Магазина — через shell:AppsFolder, остальные — по пути exe."""
    import os
    # Разрешаем запущенной программе забрать фокус у нас
    w.AllowSetForegroundWindow(w.ASFW_ANY)
    if aumid:
        r = w.ShellExecuteW(None, "open", "explorer.exe", f"shell:AppsFolder\\{aumid}", None, w.SW_SHOW)
    else:
        if not exe_path:
            return False
        cwd = os.path.dirname(exe_path) or None
        r = w.ShellExecuteW(None, "open", exe_path, args or None, cwd, w.SW_SHOW)
    ok = (r or 0) > 32
    if not ok:
        log.warning("Не удалось запустить %s (%s): код %s", exe_path, aumid, r)
    return ok


# --- закрытие и завершение процессов (этап M5) --------------------------------
def list_processes() -> list[tuple[int, int, str]]:
    """Все процессы: (pid, pid родителя, имя exe)."""
    snap = w.CreateToolhelp32Snapshot(w.TH32CS_SNAPPROCESS, 0)
    if not snap or snap == w.INVALID_HANDLE_VALUE:
        return []
    result = []
    try:
        pe = w.PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(pe)
        ok = w.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            result.append((pe.th32ProcessID, pe.th32ParentProcessID, pe.szExeFile))
            ok = w.Process32NextW(snap, ctypes.byref(pe))
    finally:
        w.CloseHandle(snap)
    return result


def processes_by_path(exe_path: str) -> list[int]:
    """PID всех процессов, запущенных из того же exe (сравнение полного пути)."""
    import ntpath
    if not exe_path:
        return []
    name = ntpath.basename(exe_path).lower()
    target = exe_path.lower()
    pids = []
    for pid, _ppid, exe in list_processes():
        if exe.lower() != name:
            continue
        path, _created, _denied = process_info(pid)
        # Путь недоступен (нет прав) — считаем по имени, пользователь увидит список в подтверждении
        if not path or path.lower() == target:
            pids.append(pid)
    return pids


def kill_process(pid: int) -> str:
    """Принудительно завершить процесс. Результат: ok | denied | gone | error."""
    h = w.OpenProcess(w.PROCESS_TERMINATE, False, pid)
    if not h:
        err = ctypes.get_last_error()
        if err == w.ERROR_ACCESS_DENIED:
            return "denied"
        return "gone" if err == 87 else "error"  # 87 — неверный параметр: процесса уже нет
    try:
        if w.TerminateProcess(h, 1):
            return "ok"
        return "denied" if ctypes.get_last_error() == w.ERROR_ACCESS_DENIED else "error"
    finally:
        w.CloseHandle(h)


def is_admin() -> bool:
    try:
        return bool(w.IsUserAnAdmin())
    except OSError:
        return False


def relaunch_as_admin(exe: str, params: str, cwd: str) -> bool:
    """Запуск копии с запросом прав администратора (окно UAC). False — отказ или ошибка."""
    r = w.ShellExecuteW(None, "runas", exe, params, cwd, w.SW_SHOW)
    return (r or 0) > 32
