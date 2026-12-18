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
    return [w for w in _windows if show_minimized or not w.minimized]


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
