# -*- coding: utf-8 -*-
"""Перечисление окон верхнего уровня (как в Alt+Tab) и действия над ними. Только Windows."""
from __future__ import annotations

import ctypes
import logging
import sys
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
    elevated_cache: dict[int, bool] = {}
    mons = monitors()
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
            if pid not in elevated_cache:
                elevated_cache[pid] = denied or is_elevated(pid)
            extra["elevated"] = elevated_cache[pid]
            extra["hung"] = bool(w.IsHungAppWindow(hwnd))
            extra["monitor"] = monitor_index(hwnd, mons)
            extra["monitors"] = len(mons)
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


# --- отметки в строке, действия контекстного меню (этап M7) -------------------
def is_elevated(pid: int) -> bool:
    """Процесс запущен от администратора (или недоступен нам по правам)."""
    h = w.OpenProcess(w.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ctypes.get_last_error() == w.ERROR_ACCESS_DENIED
    try:
        tok = w.HANDLE()
        if not w.OpenProcessToken(h, w.TOKEN_QUERY, ctypes.byref(tok)):
            return ctypes.get_last_error() == w.ERROR_ACCESS_DENIED
        try:
            val = wt.DWORD(0)
            size = wt.DWORD(0)
            if w.GetTokenInformation(tok, w.TOKEN_ELEVATION_CLASS, ctypes.byref(val),
                                     ctypes.sizeof(val), ctypes.byref(size)):
                return bool(val.value)
            return False
        finally:
            w.CloseHandle(tok)
    finally:
        w.CloseHandle(h)


def monitors() -> list[tuple[int, tuple[int, int, int, int]]]:
    """Мониторы по порядку Windows: (HMONITOR, рабочая область)."""
    result = []

    @w.MONITORENUMPROC
    def cb(hmon, _hdc, _rc, _lp):
        mi = w.MONITORINFO()
        mi.cbSize = ctypes.sizeof(mi)
        if w.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            result.append((hmon, mi.rcWork.tuple()))
        return True

    w.EnumDisplayMonitors(None, None, cb, 0)
    return result


def monitor_index(hwnd: int, mons=None) -> int:
    """Номер монитора окна (1, 2, …), 0 — неизвестно."""
    mons = mons if mons is not None else monitors()
    hmon = w.MonitorFromWindow(hwnd, w.MONITOR_DEFAULTTONEAREST)
    for i, (h, _rc) in enumerate(mons):
        if h == hmon:
            return i + 1
    return 0


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rc = w.RECT()
    w.GetWindowRect(hwnd, ctypes.byref(rc))
    return rc.tuple()


def minimize(hwnd: int) -> None:
    w.ShowWindow(hwnd, w.SW_MINIMIZE)


def toggle_maximize(hwnd: int) -> None:
    w.ShowWindow(hwnd, w.SW_RESTORE if w.IsZoomed(hwnd) or w.IsIconic(hwnd) else w.SW_MAXIMIZE)


def _move(hwnd: int, x: int, y: int, cx: int, cy: int) -> None:
    w.SetWindowPos(hwnd, None, x, y, cx, cy, w.SWP_NOACTIVATE | 0x0004)  # SWP_NOZORDER


def center_window(hwnd: int) -> None:
    """По центру рабочей области своего монитора."""
    if w.IsZoomed(hwnd) or w.IsIconic(hwnd):
        w.ShowWindow(hwnd, w.SW_RESTORE)
    l, t, r, b = window_rect(hwnd)
    mon = monitor_index(hwnd)
    mons = monitors()
    if not mon:
        return
    wl, wtop, wr, wb = mons[mon - 1][1]
    cx, cy = r - l, b - t
    _move(hwnd, wl + (wr - wl - cx) // 2, wtop + (wb - wtop - cy) // 2, cx, cy)


def move_to_next_monitor(hwnd: int) -> bool:
    """Перенести окно на следующий монитор, сохранив положение относительно рабочей области."""
    mons = monitors()
    if len(mons) < 2:
        return False
    cur = monitor_index(hwnd, mons) or 1
    src = mons[cur - 1][1]
    dst = mons[cur % len(mons)][1]
    maximized = bool(w.IsZoomed(hwnd))
    if maximized or w.IsIconic(hwnd):
        w.ShowWindow(hwnd, w.SW_RESTORE)
    l, t, r, b = window_rect(hwnd)
    cx, cy = min(r - l, dst[2] - dst[0]), min(b - t, dst[3] - dst[1])
    x = dst[0] + (l - src[0])
    y = dst[1] + (t - src[1])
    x = max(dst[0], min(x, dst[2] - cx))
    y = max(dst[1], min(y, dst[3] - cy))
    _move(hwnd, x, y, cx, cy)
    if maximized:
        w.ShowWindow(hwnd, w.SW_MAXIMIZE)
    return True


def open_folder_of(path: str) -> bool:
    """Открыть папку в Проводнике с выделенным файлом."""
    r = w.ShellExecuteW(None, "open", "explorer.exe", f'/select,"{path}"', None, w.SW_SHOW)
    return (r or 0) > 32


def file_properties(path: str) -> bool:
    """Окно «Свойства» файла."""
    info = w.SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = w.SEE_MASK_INVOKEIDLIST
    info.lpVerb = "properties"
    info.lpFile = path
    info.nShow = w.SW_SHOW
    return bool(w.ShellExecuteExW(ctypes.byref(info)))


def capture_window(hwnd: int):
    """Снимок окна (PrintWindow) -> QImage или None. Окно не должно быть свёрнуто."""
    from PySide6.QtGui import QImage
    if w.IsIconic(hwnd):
        return None
    rc = w.RECT()
    w.GetWindowRect(hwnd, ctypes.byref(rc))
    # Видимые границы без невидимой тени (Windows 10/11)
    frame = w.RECT()
    if w.DwmGetWindowAttribute(hwnd, w.DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(frame),
                               ctypes.sizeof(frame)) != 0:
        frame = rc
    width, height = rc.right - rc.left, rc.bottom - rc.top
    if width <= 0 or height <= 0:
        return None
    screen_dc = w.GetDC(None)
    mem_dc = w.CreateCompatibleDC(screen_dc)
    bmp = w.CreateCompatibleBitmap(screen_dc, width, height)
    old = w.SelectObject(mem_dc, bmp)
    try:
        if not w.PrintWindow(hwnd, mem_dc, w.PW_RENDERFULLCONTENT):
            return None
        w.SelectObject(mem_dc, old)
        old = None
        bmi = w.BITMAPINFO()
        h = bmi.bmiHeader
        h.biSize = ctypes.sizeof(w.BITMAPINFOHEADER)
        h.biWidth, h.biHeight, h.biPlanes, h.biBitCount = width, -height, 1, 32
        buf = (ctypes.c_ubyte * (width * height * 4))()
        if not w.GetDIBits(screen_dc, bmp, 0, height, buf, ctypes.byref(bmi), w.DIB_RGB_COLORS):
            return None
        data = bytearray(buf)
        data[3::4] = b"\xff" * (width * height)  # PrintWindow не заполняет альфа-канал
        img = QImage(bytes(data), width, height, width * 4, QImage.Format.Format_ARGB32).copy()
        # Обрезаем тень окна
        cx, cy = frame.left - rc.left, frame.top - rc.top
        cw, ch = frame.right - frame.left, frame.bottom - frame.top
        if 0 <= cx < width and 0 <= cy < height and cw > 0 and ch > 0:
            img = img.copy(cx, cy, min(cw, width - cx), min(ch, height - cy))
        return img
    finally:
        if old is not None:
            w.SelectObject(mem_dc, old)
        w.DeleteObject(bmp)
        w.DeleteDC(mem_dc)
        w.ReleaseDC(None, screen_dc)


# --- M8: сквозные клики и фон окна --------------------------------------------
def set_click_through(hwnd: int, on: bool) -> None:
    """Окно пропускает мышь насквозь (режим Ctrl+F12). Нужен WS_EX_LAYERED — его ставит прозрачность."""
    ex = w.GetWindowLongPtrW(hwnd, w.GWL_EXSTYLE)
    new = (ex | w.WS_EX_TRANSPARENT | w.WS_EX_LAYERED) if on else (ex & ~w.WS_EX_TRANSPARENT)
    if new != ex:
        w.SetWindowLongPtrW(hwnd, w.GWL_EXSTYLE, new)


def windows_build() -> int:
    try:
        return sys.getwindowsversion().build
    except AttributeError:
        return 0


def _accent(hwnd: int, state: int, abgr: int) -> bool:
    if w.SetWindowCompositionAttribute is None:
        return False
    policy = w.ACCENT_POLICY(state, 2 if state else 0, abgr, 0)
    data = w.WINDOWCOMPOSITIONATTRIBDATA(w.WCA_ACCENT_POLICY, ctypes.cast(ctypes.byref(policy), ctypes.c_void_p),
                                         ctypes.sizeof(policy))
    return bool(w.SetWindowCompositionAttribute(hwnd, ctypes.byref(data)))


def set_backdrop(hwnd: int, kind: str, tint_argb: int, dark: bool) -> str:
    """Фон окна: none | blur | acrylic | mica. Возвращает фактически включённый вид.

    Mica есть только в Windows 11 22H2+, на старых системах вместо неё — Acrylic.
    tint_argb — цвет подложки (AARRGGBB) для размытия и Acrylic.
    """
    build = windows_build()
    dark_val = ctypes.c_int(1 if dark else 0)
    w.DwmSetWindowAttribute(hwnd, w.DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
    if build >= 22621:
        sbt = ctypes.c_int(w.DWMSBT_MAINWINDOW if kind == "mica" else w.DWMSBT_NONE)
        w.DwmSetWindowAttribute(hwnd, w.DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(sbt), ctypes.sizeof(sbt))
    a, r, g, b = (tint_argb >> 24) & 0xFF, (tint_argb >> 16) & 0xFF, (tint_argb >> 8) & 0xFF, tint_argb & 0xFF
    abgr = (a << 24) | (b << 16) | (g << 8) | r
    if kind == "mica":
        if build >= 22621:
            _accent(hwnd, w.ACCENT_DISABLED, 0)
            m = w.MARGINS(-1, -1, -1, -1)
            w.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(m))
            return "mica"
        kind = "acrylic"
    m = w.MARGINS(0, 0, 0, 0)
    w.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(m))
    if kind == "acrylic" and _accent(hwnd, w.ACCENT_ENABLE_ACRYLICBLURBEHIND, abgr):
        return "acrylic"
    if kind in ("acrylic", "blur") and _accent(hwnd, w.ACCENT_ENABLE_BLURBEHIND, abgr):
        return "blur"
    _accent(hwnd, w.ACCENT_DISABLED, 0)
    return "none"


# --- M9: расположение окна для профилей ---------------------------------------
def get_layout(hwnd: int) -> dict | None:
    """Положение окна: обычный прямоугольник (как в GetWindowPlacement) и состояние."""
    wp = get_placement(hwnd)
    if wp is None:
        return None
    rc = wp.rcNormalPosition
    if wp.showCmd in (w.SW_SHOWMINIMIZED, w.SW_SHOWMINNOACTIVE, 6):  # 6 — SW_MINIMIZE
        state = "min"
    elif wp.showCmd == w.SW_SHOWMAXIMIZED:
        state = "max"
    else:
        state = "normal"
    return {"rect": [rc.left, rc.top, rc.right, rc.bottom], "state": state,
            "restore_max": bool(wp.flags & w.WPF_RESTORETOMAXIMIZED)}


def set_layout(hwnd: int, layout: dict) -> bool:
    """Применить положение из профиля (без активации окна, если оно свёрнуто)."""
    try:
        left, top, right, bottom = (int(v) for v in layout["rect"])
    except (KeyError, TypeError, ValueError):
        return False
    wp = w.WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(wp)
    wp.rcNormalPosition = w.RECT(left, top, right, bottom)
    state = layout.get("state", "normal")
    if state == "max":
        wp.showCmd = w.SW_SHOWMAXIMIZED
    elif state == "min":
        wp.showCmd = w.SW_SHOWMINNOACTIVE
        if layout.get("restore_max"):
            wp.flags = w.WPF_RESTORETOMAXIMIZED
    else:
        wp.showCmd = w.SW_SHOWNOACTIVATE
    return bool(w.SetWindowPlacement(hwnd, ctypes.byref(wp)))


# --- миниатюры окон DWM (режим «меню сбоку») ----------------------------------
def thumb_register(dest_hwnd: int, src_hwnd: int):
    h = w.HTHUMBNAIL()
    if w.DwmRegisterThumbnail(dest_hwnd, src_hwnd, ctypes.byref(h)) != 0 or not h.value:
        return None
    return h


def thumb_unregister(h) -> None:
    if h:
        w.DwmUnregisterThumbnail(h)


def thumb_source_size(h) -> tuple[int, int]:
    size = wt.SIZE()
    if w.DwmQueryThumbnailSourceSize(h, ctypes.byref(size)) != 0:
        return 0, 0
    return size.cx, size.cy


def thumb_update(h, rect: tuple[int, int, int, int]) -> bool:
    """Показать миниатюру в прямоугольнике клиентской области окна-приёмника (физические пиксели)."""
    p = w.DWM_THUMBNAIL_PROPERTIES()
    p.dwFlags = w.DWM_TNP_RECTDESTINATION | w.DWM_TNP_VISIBLE | w.DWM_TNP_OPACITY
    p.rcDestination = w.RECT(*rect)
    p.opacity = 255
    p.fVisible = True
    return w.DwmUpdateThumbnailProperties(h, ctypes.byref(p)) == 0
