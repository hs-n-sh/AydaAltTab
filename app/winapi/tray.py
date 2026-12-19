# -*- coding: utf-8 -*-
"""Программы, свёрнутые в системный трей (Windows).

Надёжного способа спросить у Windows «какие значки сейчас в трее и чьи они» нет,
поэтому программа из трея определяется так:
* у процесса есть скрытое (невидимое) главное окно с заголовком, без владельца;
* видимых окон у процесса нет (иначе он и так есть в обычном списке);
* программа известна системе как владелец значка в трее: Windows 11 —
  HKCU\\Control Panel\\NotifyIconSettings, Windows 10 — IconStreams (TrayNotify).
  Если оба списка недоступны, проверка пропускается.

Меню значка открывается через UI Automation (comtypes): значок ищется по тексту
всплывающей подсказки, затем по нему щёлкают правой кнопкой мыши (указатель на
мгновение переходит к трею и возвращается). Если значок спрятан под стрелкой «^»,
сначала раскрывается список скрытых значков.
"""
from __future__ import annotations

import codecs
import ctypes
import logging
import ntpath
import os
import time
from ctypes import wintypes as wt

from . import _api as w
from .types import WindowInfo

log = logging.getLogger("ayda.tray")

_OWN_PID = os.getpid()

# Системные процессы со скрытыми окнами, которые не являются «программами в трее»
_SKIP_EXES = {
    "explorer.exe", "applicationframehost.exe", "systemsettings.exe", "textinputhost.exe",
    "searchhost.exe", "searchapp.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
    "lockapp.exe", "runtimebroker.exe", "ctfmon.exe", "dwm.exe", "csrss.exe", "winlogon.exe",
    "sihost.exe", "taskhostw.exe", "svchost.exe", "conhost.exe", "fontdrvhost.exe",
    "smartscreen.exe", "securityhealthsystray.exe", "widgets.exe", "phoneexperiencehost.exe",
    "gamebar.exe", "gamebarftserver.exe", "crossdeviceresume.exe", "msedgewebview2.exe",
}
# Служебные классы окон (сравнение по началу имени)
_SKIP_CLASS_PREFIXES = (
    "MSCTFIME UI", "IME", "GDI+ Window", "tooltips_class32", ".NET-BroadcastEventWindow",
    "Windows.UI.Core.CoreWindow", "ApplicationFrameWindow", "CicMarshalWndClass",
    "OleMainThreadWndClass", "Chrome_SystemMessageWindow", "Base_PowerMessageWindow",
    "SystemUserAdapter_", "UserAdapterWindowClass", "WorkerW", "Progman", "Shell_",
    "DDEMLEvent", "ThumbnailDeviceHelperWnd", "CSpNotify", "Static", "#32770",
)


def _rot13(s: str) -> str:
    return codecs.decode(s, "rot13")


def tray_exe_names() -> set[str]:
    """Имена exe (в нижнем регистре), у которых бывает значок в трее."""
    import winreg
    names: set[str] = set()
    # Windows 11
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\NotifyIconSettings") as root:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, sub) as k:
                        path, _ = winreg.QueryValueEx(k, "ExecutablePath")
                        names.add(ntpath.basename(str(path)).lower())
                except OSError:
                    continue
    except OSError:
        pass
    # Windows 10: двоичный IconStreams, путь — первые 528 байт записи в ROT13
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Classes\Local Settings\Software\Microsoft\Windows"
                            r"\CurrentVersion\TrayNotify") as k:
            data, _ = winreg.QueryValueEx(k, "IconStreams")
        rec = 1640
        for off in range(20, len(data) - rec + 1, rec):
            raw = bytes(data[off:off + 528]).decode("utf-16-le", "ignore").split("\x00", 1)[0]
            if raw:
                names.add(ntpath.basename(_rot13(raw)).lower())
    except OSError:
        pass
    return {n for n in names if n.endswith(".exe")}


def _class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    w.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _text(hwnd: int) -> str:
    n = w.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    w.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _pid(hwnd: int) -> int:
    pid = wt.DWORD(0)
    w.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def enumerate_tray_apps(visible_pids: set[int], visible_apps: set[str]) -> list[WindowInfo]:
    """Программы в трее: по одной строке на процесс (его скрытое главное окно)."""
    from .windows import process_info
    hwnds: list[int] = []

    @w.WNDENUMPROC
    def cb(hwnd, _lp):
        hwnds.append(hwnd)
        return True

    w.EnumWindows(cb, 0)
    known = tray_exe_names()
    seen_pids: set[int] = set()
    seen_apps: set[str] = set()
    result: list[WindowInfo] = []
    for z, hwnd in enumerate(hwnds):
        try:
            if w.IsWindowVisible(hwnd) or w.GetWindow(hwnd, w.GW_OWNER):
                continue
            ex = w.GetWindowLongPtrW(hwnd, w.GWL_EXSTYLE)
            if ex & w.WS_EX_TOOLWINDOW:
                continue
            title = _text(hwnd)
            if not title.strip():
                continue
            cls = _class(hwnd)
            if cls.startswith(_SKIP_CLASS_PREFIXES):
                continue
            pid = _pid(hwnd)
            if pid == _OWN_PID or pid in visible_pids or pid in seen_pids:
                continue
            path, created, denied = process_info(pid)
            if not path:
                continue
            exe = ntpath.basename(path).lower()
            if exe in _SKIP_EXES or path.lower() in visible_apps or path.lower() in seen_apps:
                continue
            if known and exe not in known:
                continue
            seen_pids.add(pid)
            seen_apps.add(path.lower())
            result.append(WindowInfo(hwnd=hwnd, title=title, class_name=cls, pid=pid, exe_path=path,
                                     create_time=created, minimized=False, zorder=10_000 + z,
                                     access_denied=denied, extra={"tray": True}))
        except OSError as e:
            log.debug("Пропуск скрытого окна %s: %s", hwnd, e)
    return result


def show_hidden_window(hwnd: int) -> bool:
    """Показать спрятанное окно программы и активировать его. True — окно стало видимым."""
    from .windows import force_foreground
    w.ShowWindow(hwnd, w.SW_SHOW)
    if w.IsIconic(hwnd):
        w.ShowWindow(hwnd, w.SW_RESTORE)
    force_foreground(hwnd, restore=True)
    return bool(w.IsWindowVisible(hwnd))


# --- значок в трее через UI Automation -----------------------------------------
_uia = None
_uia_mod = None


def _automation():
    """Объект IUIAutomation (comtypes, модуль-обёртка создаётся в памяти)."""
    global _uia, _uia_mod
    if _uia is None:
        import comtypes.client
        comtypes.client.gen_dir = None   # не писать сгенерированные модули на диск (портативность)
        _uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        _uia = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}",
                                            interface=_uia_mod.IUIAutomation)
    return _uia, _uia_mod


def _buttons_under(hwnd: int) -> list[tuple[str, str, tuple[int, int, int, int]]]:
    """Кнопки внутри окна: (имя, AutomationId, прямоугольник)."""
    if not hwnd:
        return []
    uia, mod = _automation()
    root = uia.ElementFromHandle(hwnd)
    cond = uia.CreatePropertyCondition(30003, 50000)  # ControlType = Button
    arr = root.FindAll(4, cond)                        # TreeScope_Descendants
    out = []
    for i in range(arr.Length):
        el = arr.GetElement(i)
        try:
            r = el.CurrentBoundingRectangle
            rect = (r.left, r.top, r.right, r.bottom)
            if rect[2] - rect[0] <= 0 or rect[3] - rect[1] <= 0:
                continue
            out.append((el.CurrentName or "", el.CurrentAutomationId or "", rect))
        except Exception:
            continue
    return out


def _find_window(cls: str, parent: int = 0) -> int:
    return w.FindWindowExW(parent, 0, cls, None) or 0


def _tray_roots() -> list[int]:
    taskbar = _find_window("Shell_TrayWnd")
    roots = [taskbar]
    for cls in ("NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland"):
        h = _find_window(cls)
        if h and w.IsWindowVisible(h):
            roots.append(h)
    return [r for r in roots if r]


def _matches(name: str, wanted: list[str]) -> bool:
    n = name.lower()
    return any(x and (x in n) for x in wanted)


def find_tray_icon(wanted: list[str]) -> tuple[int, int, int, int] | None:
    for root in _tray_roots():
        for name, _aid, rect in _buttons_under(root):
            if _matches(name, wanted):
                return rect
    return None


def open_overflow() -> bool:
    """Раскрыть список скрытых значков («^»). True — если кнопку удалось нажать."""
    taskbar = _find_window("Shell_TrayWnd")
    # Windows 10: кнопка-стрелка — дочернее окно класса Button в TrayNotifyWnd
    notify = _find_window("TrayNotifyWnd", taskbar)
    chevron = _find_window("Button", notify) if notify else 0
    if chevron and w.IsWindowVisible(chevron):
        rc = w.RECT()
        w.GetWindowRect(chevron, ctypes.byref(rc))
        click_at(rc.tuple(), right=False)
        return True
    # Windows 11: кнопка с AutomationId SystemTrayIcon (или «Show Hidden Icons»)
    for name, aid, rect in _buttons_under(taskbar):
        if aid == "SystemTrayIcon" or "hidden icons" in name.lower() or "скрытые значки" in name.lower():
            click_at(rect, right=False)
            return True
    return False


def click_at(rect: tuple[int, int, int, int], right: bool = True) -> None:
    """Щелчок по центру прямоугольника; указатель возвращается на место."""
    x, y = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    old = wt.POINT()
    w.GetCursorPos(ctypes.byref(old))
    w.SetCursorPos(x, y)
    down, up = (0x0008, 0x0010) if right else (0x0002, 0x0004)   # MOUSEEVENTF_RIGHT/LEFT DOWN/UP
    w.mouse_event(down, 0, 0, 0, 0)
    w.mouse_event(up, 0, 0, 0, 0)
    time.sleep(0.05)
    w.SetCursorPos(old.x, old.y)


def tray_button_names() -> list[str]:
    """Для журнала: имена всех найденных кнопок трея."""
    names = []
    for root in _tray_roots():
        names.extend(n for n, _a, _r in _buttons_under(root))
    return names
