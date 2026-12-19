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


def _clean(text: str) -> str:
    return "".join(ch for ch in text if ch.isprintable()).strip()


def registry_icons() -> list[tuple[str, str]]:
    """Значки, известные Windows: (полный путь exe в нижнем регистре, текст подсказки).

    Windows 11 хранит для каждого значка ExecutablePath и InitialTooltip
    (HKCU\\Control Panel\\NotifyIconSettings). Windows 10 — двоичный IconStreams:
    записи по 1640 байт после 20-байтного заголовка, путь — первые 528 байт (ROT13),
    последняя подсказка — 512 байт со смещения 536 (тоже ROT13).
    """
    import winreg
    out: list[tuple[str, str]] = []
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
                        try:
                            tip, _ = winreg.QueryValueEx(k, "InitialTooltip")
                        except OSError:
                            tip = ""
                        out.append((str(path).lower(), _clean(str(tip))))
                except OSError:
                    continue
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Classes\Local Settings\Software\Microsoft\Windows"
                            r"\CurrentVersion\TrayNotify") as k:
            data, _ = winreg.QueryValueEx(k, "IconStreams")
        rec = 1640
        for off in range(20, len(data) - rec + 1, rec):
            raw = bytes(data[off:off + 528]).decode("utf-16-le", "ignore").split("\x00", 1)[0]
            if not raw:
                continue
            tip = bytes(data[off + 536:off + 1048]).decode("utf-16-le", "ignore").split("\x00", 1)[0]
            out.append((_rot13(raw).lower(), _clean(_rot13(tip))))
    except OSError:
        pass
    return out


def tray_exe_names() -> set[str]:
    """Имена exe (в нижнем регистре), у которых бывает значок в трее."""
    names = {ntpath.basename(path) for path, _tip in registry_icons()}
    return {n for n in names if n.endswith(".exe")}


def tray_tooltips(exe_path: str) -> list[str]:
    """Подсказки значков этой программы из реестра: сначала по полному пути, потом по имени exe."""
    path = (exe_path or "").lower()
    base = ntpath.basename(path)
    icons = registry_icons()
    exact = [tip for p, tip in icons if tip and p == path]
    by_name = [tip for p, tip in icons if tip and ntpath.basename(p) == base and tip not in exact]
    return exact + by_name


def program_names(exe_path: str) -> list[str]:
    """Описание и название продукта из ресурсов exe (часто совпадают с подсказкой значка)."""
    out: list[str] = []
    try:
        ver = ctypes.WinDLL("version")
        size = ver.GetFileVersionInfoSizeW(exe_path, None)
        if not size:
            return out
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(exe_path, 0, size, buf):
            return out
        ptr, ln = ctypes.c_void_p(), wt.UINT()
        langs = []
        if ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
            arr = ctypes.cast(ptr, ctypes.POINTER(wt.WORD * (ln.value // 2))).contents
            langs = [f"{arr[i]:04x}{arr[i + 1]:04x}" for i in range(0, len(arr) - 1, 2)]
        for lang in langs + ["040904b0", "041904b0", "040904e4"]:
            for field in ("FileDescription", "ProductName"):
                if ver.VerQueryValueW(buf, f"\\StringFileInfo\\{lang}\\{field}",
                                      ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                    v = _clean(ctypes.wstring_at(ptr, ln.value))
                    if v and v not in out:
                        out.append(v)
            if out:
                break
    except Exception:
        log.debug("Нет сведений о версии %s", exe_path, exc_info=True)
    return out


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


def _buttons_under(hwnd: int, keep_empty: bool = False) -> list[tuple[str, str, tuple[int, int, int, int]]]:
    """Кнопки внутри окна: (имя = текст подсказки, AutomationId, прямоугольник)."""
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
            if not keep_empty and (rect[2] - rect[0] <= 0 or rect[3] - rect[1] <= 0):
                continue
            name = _clean(el.CurrentName or "")
            try:
                help_text = _clean(el.CurrentHelpText or "")
            except Exception:
                help_text = ""
            if help_text and help_text not in name:
                name = f"{name}\n{help_text}" if name else help_text
            out.append((name, el.CurrentAutomationId or "", rect))
        except Exception:
            continue
    return out


def _find_window(cls: str, parent: int = 0) -> int:
    return w.FindWindowExW(parent, 0, cls, None) or 0


_OVERFLOW_CLASSES = ("NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland")
# Кнопки самого трея (не значки программ)
_SYSTEM_BUTTON_IDS = {"SystemTrayIcon", "StartButton", "SearchButton", "TaskViewButton",
                      "WidgetsButton", "CopilotButton"}


def _tray_roots(include_hidden: bool = False) -> list[int]:
    roots = [_find_window("Shell_TrayWnd")]
    for cls in _OVERFLOW_CLASSES:
        h = _find_window(cls)
        if h and (include_hidden or w.IsWindowVisible(h)):
            roots.append(h)
    return [r for r in roots if r]


def _norm(text: str) -> str:
    return " ".join("".join(ch if ch.isalnum() else " " for ch in text.lower()).split())


def _score(name: str, tip: str, names: list[str]) -> int:
    """Насколько текст кнопки похож на значок программы: 0 — не похож."""
    n_full = _norm(name)
    n_first = _norm(name.split("\n", 1)[0])
    if not n_full:
        return 0
    if tip:
        t_first = _norm(tip.split("\n", 1)[0])
        if t_first and (n_first == t_first or _norm(tip) == n_full):
            return 100
        if t_first and (n_full.startswith(t_first) or (len(n_first) >= 4 and t_first.startswith(n_first))):
            return 90
        if t_first and t_first in n_full:
            return 80
    best = 0
    for cand in names:
        c = _norm(cand)
        if len(c) < 3:
            continue
        if n_first == c:
            best = max(best, 70)
        elif n_full.startswith(c):
            best = max(best, 60)
        elif c in n_full.split() or f" {c} " in f" {n_full} ":
            best = max(best, 50)
        elif c.replace(" ", "") in n_full.replace(" ", ""):
            best = max(best, 40)
    return best


def tray_buttons(include_hidden: bool = False) -> list[tuple[str, tuple[int, int, int, int], bool]]:
    """Значки трея: (текст подсказки, прямоугольник, виден ли сейчас)."""
    out = []
    taskbar = _find_window("Shell_TrayWnd")
    for root in _tray_roots(include_hidden):
        visible = root == taskbar or bool(w.IsWindowVisible(root))
        for name, aid, rect in _buttons_under(root, keep_empty=include_hidden):
            if not name or aid in _SYSTEM_BUTTON_IDS:
                continue
            ok = visible and rect[2] - rect[0] > 0 and rect[3] - rect[1] > 0
            out.append((name, rect, ok))
    return out


def find_tray_icon(tip: str, names: list[str]) -> tuple[int, int, int, int] | None:
    """Видимый сейчас значок: сначала по сохранённой подсказке, затем по именам программы."""
    best, best_rect = 0, None
    for name, rect, visible in tray_buttons():
        if not visible:
            continue
        sc = _score(name, tip, names)
        if sc > best:
            best, best_rect = sc, rect
    if best_rect is not None:
        log.info("Значок в трее найден (совпадение %s)", best)
    return best_rect


def tray_icon_choices() -> list[str]:
    """Тексты подсказок всех значков (для выбора вручную): кнопки трея и записи реестра."""
    seen: list[str] = []
    try:
        for name, _rect, _vis in tray_buttons(include_hidden=True):
            first = name.split("\n", 1)[0]
            if first and first not in seen:
                seen.append(first)
    except Exception:
        log.exception("Значки трея через UI Automation")
    for _path, tip in registry_icons():
        first = tip.split("\n", 1)[0]
        if first and first not in seen:
            seen.append(first)
    return seen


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
        low = name.lower()
        if aid == "SystemTrayIcon" or "hidden icons" in low or "скрыт" in low:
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
    time.sleep(0.15)   # даём Проводнику обработать щелчок, затем возвращаем указатель
    w.SetCursorPos(old.x, old.y)


def tray_button_names() -> list[str]:
    """Для журнала: тексты всех найденных кнопок трея."""
    return [f"{n!r}{'' if v else ' (скрыт)'}" for n, _r, v in tray_buttons(include_hidden=True)]