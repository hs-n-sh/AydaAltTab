# -*- coding: utf-8 -*-
"""Демонстрационный backend для разработки не на Windows (окна-заглушки)."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter

from .types import WindowInfo

_SAMPLE = [
    ("Документ1 — Word", r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE"),
    ("Входящие — Outlook", r"C:\Program Files\Microsoft Office\root\Office16\OUTLOOK.EXE"),
    ("GitHub — Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ("YouTube — Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ("main.py — AydaAltTab — Visual Studio Code", r"C:\Users\u\AppData\Local\Programs\Microsoft VS Code\Code.exe"),
    ("Загрузки", r"C:\Windows\explorer.exe"),
    ("Безымянный — Блокнот", r"C:\Windows\System32\notepad.exe"),
    ("Telegram", r"C:\Users\u\AppData\Roaming\Telegram Desktop\Telegram.exe"),
    ("Калькулятор", r"C:\Program Files\WindowsApps\Microsoft.WindowsCalculator\CalculatorApp.exe"),
    ("Администратор: Командная строка", r"C:\Windows\System32\cmd.exe"),
]
_windows: list[WindowInfo] = []
_fg = 0


def _init(count: int) -> None:
    global _fg
    _windows.clear()
    for i in range(count):
        title, path = _SAMPLE[i % len(_SAMPLE)]
        if i >= len(_SAMPLE):
            title = f"{title} ({i // len(_SAMPLE) + 1})"
        _windows.append(WindowInfo(hwnd=1000 + i, title=title, class_name="Fake", pid=4000 + i % 7,
                                   exe_path=path, create_time=100 + i % 7, minimized=(i % 5 == 3),
                                   zorder=i))
    _fg = 1000


def enumerate_windows(show_minimized: bool = True, show_untitled: bool = False) -> list[WindowInfo]:
    if not _windows:
        _init(int(os.environ.get("AYDA_FAKE_WINDOWS", "12")))
    return _decorate([w for w in _windows if show_minimized or not w.minimized])


def window_icon(hwnd: int, exe_path: str, size: int) -> QImage:
    name = os.path.basename(exe_path) or "?"
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor.fromHsv(hash(name.lower()) % 360, 150, 210))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(1, 1, size - 2, size - 2, size / 5, size / 5)
    p.setPen(QColor("white"))
    f = QFont()
    f.setPixelSize(int(size * 0.55))
    f.setBold(True)
    p.setFont(f)
    p.drawText(img.rect(), Qt.AlignmentFlag.AlignCenter, name[0].upper())
    p.end()
    return img


def foreground_window() -> int:
    if not _windows:
        enumerate_windows()
    return _fg


def force_foreground(hwnd: int, restore: bool = True) -> bool:
    global _fg
    _fg = hwnd
    return True


def is_window(hwnd: int) -> bool:
    return any(w.hwnd == hwnd for w in _windows)


def close_window(hwnd: int) -> bool:
    _windows[:] = [w for w in _windows if w.hwnd != hwnd]
    return True


def set_round_corners(hwnd: int) -> None:
    pass


# --- превью (для проверки логики без Windows) ---------------------------------
# Журнал вызовов: тесты смотрят, что и в каком порядке делалось с окнами
calls: list[tuple] = []
_topmost: set[int] = set()


def zorder_snapshot() -> list[int]:
    if not _windows:
        enumerate_windows()
    return [w.hwnd for w in sorted(_windows, key=lambda w: w.zorder)]


def is_topmost(hwnd: int) -> bool:
    return hwnd in _topmost


def is_minimized(hwnd: int) -> bool:
    return any(w.hwnd == hwnd and w.minimized for w in _windows)


def is_hung(hwnd: int) -> bool:
    return False


def is_fullscreen(hwnd: int) -> bool:
    return False


def set_topmost(hwnd: int, on: bool) -> bool:
    calls.append(("topmost", hwnd, on))
    (_topmost.add if on else _topmost.discard)(hwnd)
    return True


def place_below(hwnd: int, above: int) -> bool:
    calls.append(("below", hwnd, above))
    return True


def get_placement(hwnd: int):
    return {"hwnd": hwnd, "max": hwnd % 2 == 0}


def show_no_activate(hwnd: int) -> None:
    calls.append(("show", hwnd))
    for w in _windows:
        if w.hwnd == hwnd:
            w.minimized = False


def restore_minimized(hwnd: int, placement) -> None:
    calls.append(("minimize", hwnd))
    for w in _windows:
        if w.hwnd == hwnd:
            w.minimized = True


def was_maximized(placement) -> bool:
    return bool(placement and placement.get("max"))


def maximize(hwnd: int) -> None:
    calls.append(("maximize", hwnd))


# --- избранное ------------------------------------------------------------------
launched: list[tuple] = []


def process_details(pid: int) -> dict:
    return {"aumid": "", "cmdline": f"fake.exe --pid {pid}"}


def launch(exe_path: str, aumid: str = "", args: str = "") -> bool:
    launched.append((exe_path, aumid, args))
    return True


def app_icon(exe_path: str, size: int) -> QImage:
    return window_icon(0, exe_path, size)


# --- закрытие и завершение -------------------------------------------------------
killed: list[int] = []


def list_processes() -> list[tuple[int, int, str]]:
    import ntpath
    seen = {}
    for w in _windows:
        seen.setdefault(w.pid, (w.pid, 1, ntpath.basename(w.exe_path)))
    return list(seen.values())


def processes_by_path(exe_path: str) -> list[int]:
    return sorted({w.pid for w in _windows if w.exe_path.lower() == exe_path.lower()})


def kill_process(pid: int) -> str:
    if pid == 4006:  # имитация процесса, запущенного от администратора
        return "denied"
    killed.append(pid)
    _windows[:] = [w for w in _windows if w.pid != pid]
    return "ok"


def is_admin() -> bool:
    return False


def relaunch_as_admin(exe: str, params: str, cwd: str) -> bool:
    calls.append(("runas", exe, params))
    return True


# --- M7: отметки и действия контекстного меню ----------------------------------
def is_elevated(pid: int) -> bool:
    return pid == 4006


def monitors() -> list:
    return [(1, (0, 0, 1920, 1040)), (2, (1920, 0, 3840, 1040))]


def monitor_index(hwnd: int, mons=None) -> int:
    return 2 if hwnd % 4 == 1 else 1


def minimize(hwnd: int) -> None:
    calls.append(("minimize_cmd", hwnd))


def toggle_maximize(hwnd: int) -> None:
    calls.append(("toggle_max", hwnd))


def center_window(hwnd: int) -> None:
    calls.append(("center", hwnd))


def move_to_next_monitor(hwnd: int) -> bool:
    calls.append(("next_monitor", hwnd))
    return True


def open_folder_of(path: str) -> bool:
    calls.append(("open_folder", path))
    return True


def file_properties(path: str) -> bool:
    calls.append(("properties", path))
    return True


def capture_window(hwnd: int):
    if is_minimized(hwnd):
        return None
    img = QImage(320, 200, QImage.Format.Format_ARGB32)
    img.fill(QColor("#3a6ea5"))
    return img


def _decorate(items):
    for w in items:
        w.extra.setdefault("elevated", w.pid == 4006)
        w.extra.setdefault("hung", w.hwnd % 9 == 4)
        w.extra.setdefault("monitor", monitor_index(w.hwnd))
        w.extra.setdefault("monitors", 2)
    return items


# --- M8 ---------------------------------------------------------------------
def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    return (100, 100, 900, 700)


def set_click_through(hwnd: int, on: bool) -> None:
    calls.append(("click_through", hwnd, on))


def windows_build() -> int:
    return 0


def set_backdrop(hwnd: int, kind: str, tint_argb: int, dark: bool) -> str:
    calls.append(("backdrop", hwnd, kind))
    return "none"


# --- M9 ---------------------------------------------------------------------
def get_layout(hwnd: int) -> dict | None:
    w = next((x for x in _windows if x.hwnd == hwnd), None)
    if w is None:
        return None
    return {"rect": [100 + hwnd % 7 * 20, 80, 900, 700], "state": "min" if w.minimized else "normal",
            "restore_max": False}


def set_layout(hwnd: int, layout: dict) -> bool:
    calls.append(("layout", hwnd, layout.get("state")))
    return True


def add_window(title: str, exe_path: str) -> int:
    """Для проверок: «запустилось» новое окно."""
    from .types import WindowInfo
    hwnd = max(w.hwnd for w in _windows) + 1
    _windows.append(WindowInfo(hwnd=hwnd, title=title, class_name="Fake", pid=5000 + hwnd,
                               exe_path=exe_path, create_time=float(hwnd), minimized=False, zorder=0))
    return hwnd


# --- программы в трее и миниатюры (для проверок) ---------------------------------
def enumerate_tray_apps(visible_pids, visible_apps):
    from .types import WindowInfo
    apps = [(9001, "Steam", r"C:\Program Files (x86)\Steam\steam.exe"),
            (9002, "Telegram", r"C:\Users\u\AppData\Roaming\Telegram Desktop\TelegramTray.exe")]
    return [WindowInfo(hwnd=h, title=tt, class_name="Hidden", pid=h, exe_path=p, create_time=float(h),
                       zorder=10_000 + h, extra={"tray": True}) for h, tt, p in apps
            if p.lower() not in visible_apps]


def show_hidden_window(hwnd: int) -> bool:
    calls.append(("show_hidden", hwnd))
    return hwnd != 9001          # «Steam» не показывает окно — проверка запуска копии


def find_tray_icon(tip, names):
    calls.append(("find_icon", tip, tuple(names)))
    found = [n for n in [tip] + list(names) if n and n.lower().startswith(("telegram", "steam client"))]
    return (10, 10, 30, 30) if found else None


def tray_tooltips(exe_path):
    return ["Telegram"] if "telegram" in (exe_path or "").lower() else []


def program_names(exe_path):
    return ["Steam"] if "steam" in (exe_path or "").lower() else []


def tray_icon_choices():
    return ["Telegram", "Steam Client Bootstrapper", "Громкость"]


def open_overflow() -> bool:
    calls.append(("overflow",))
    return True


def click_at(rect, right=True) -> None:
    calls.append(("click", rect, right))


def tray_button_names():
    return ["'Telegram'", "'Громкость'"]


def thumb_register(dest_hwnd: int, src_hwnd: int):
    calls.append(("thumb", src_hwnd))
    return src_hwnd


def thumb_unregister(h) -> None:
    calls.append(("thumb_off", h))


def thumb_source_size(h):
    return (1280, 800)


def thumb_update(h, rect) -> bool:
    calls.append(("thumb_rect", h, rect))
    return True
