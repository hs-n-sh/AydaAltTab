# -*- coding: utf-8 -*-
"""Цвета оформления: светлая / тёмная / системная тема + акцентный цвет Windows."""
from __future__ import annotations

import sys
from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette


@dataclass
class Theme:
    dark: bool
    bg: QColor
    border: QColor
    text: QColor
    text_dim: QColor
    accent: QColor
    selection: QColor
    hover: QColor
    search_bg: QColor
    search_border: QColor
    badge: QColor
    star_fav: QColor
    star_excl: QColor
    danger: QColor


def _reg_dword(path: str, name: str) -> int | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            val, _ = winreg.QueryValueEx(k, name)
            return int(val)
    except OSError:
        return None


def system_is_dark() -> bool:
    v = _reg_dword(r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                   "AppsUseLightTheme")
    return v == 0


def system_accent() -> QColor | None:
    v = _reg_dword(r"Software\Microsoft\Windows\DWM", "AccentColor")
    if v is None:
        return None
    # Формат ABGR
    return QColor(v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)


def build_theme(mode: str) -> Theme:
    dark = system_is_dark() if mode == "system" else mode == "dark"
    accent = system_accent() or QColor("#0a64d6" if not dark else "#4c9ef8")
    if dark:
        sel = QColor(accent)
        sel.setAlpha(110)
        hov = QColor(255, 255, 255, 18)
        return Theme(True, QColor("#202124"), QColor("#3c3f44"), QColor("#ececec"),
                     QColor("#9aa0a6"), accent, sel, hov, QColor("#2b2d31"), QColor("#45484e"),
                     QColor("#8a9099"), QColor("#f5c518"), QColor("#c8c8c8"), QColor("#ff5c5c"))
    sel = QColor(accent)
    sel.setAlpha(60)
    hov = QColor(0, 0, 0, 14)
    return Theme(False, QColor("#fbfbfb"), QColor("#c9ccd1"), QColor("#1f1f1f"),
                 QColor("#6b7075"), accent, sel, hov, QColor("#ffffff"), QColor("#c9ccd1"),
                 QColor("#7a7f85"), QColor("#e6b400"), QColor("#202020"), QColor("#d13438"))


def build_palette(th: Theme) -> QPalette:
    """Палитра для обычных окон (настройки, меню трея) в цветах темы."""
    pal = QPalette()
    R = QPalette.ColorRole
    base = th.search_bg
    pal.setColor(R.Window, th.bg)
    pal.setColor(R.WindowText, th.text)
    pal.setColor(R.Base, base)
    pal.setColor(R.AlternateBase, th.bg)
    pal.setColor(R.Text, th.text)
    pal.setColor(R.Button, base)
    pal.setColor(R.ButtonText, th.text)
    pal.setColor(R.ToolTipBase, base)
    pal.setColor(R.ToolTipText, th.text)
    pal.setColor(R.Highlight, th.accent)
    pal.setColor(R.HighlightedText, QColor("white"))
    pal.setColor(R.PlaceholderText, th.text_dim)
    pal.setColor(R.Link, th.accent)
    pal.setColor(QPalette.ColorGroup.Disabled, R.Text, th.text_dim)
    pal.setColor(QPalette.ColorGroup.Disabled, R.WindowText, th.text_dim)
    pal.setColor(QPalette.ColorGroup.Disabled, R.ButtonText, th.text_dim)
    return pal
