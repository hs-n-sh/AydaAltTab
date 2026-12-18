# -*- coding: utf-8 -*-
"""Автозапуск при входе в Windows: значение в HKCU\\...\\Run (только по желанию пользователя).

Программа портативная, поэтому при каждом старте путь обновляется — если папку
перенесли, автозапуск продолжит работать.
"""
from __future__ import annotations

import logging
import sys

from . import paths

log = logging.getLogger("ayda.autostart")

_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_NAME = "AydaAltTab"


def command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    # Из исходников: pythonw без окна консоли (если есть рядом с python.exe)
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        exe = exe[:-len("python.exe")] + "pythonw.exe"
    return f'"{exe}" "{paths.BASE_DIR / "AydaAltTab.py"}"'


def apply(enabled: bool) -> bool:
    """Включить/выключить автозапуск. True — успешно (или не Windows)."""
    if sys.platform != "win32":
        return True
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, _NAME, 0, winreg.REG_SZ, command())
            else:
                try:
                    winreg.DeleteValue(k, _NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError as e:
        log.error("Автозапуск (%s): %s", enabled, e)
        return False
