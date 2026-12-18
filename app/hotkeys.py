# -*- coding: utf-8 -*-
"""Глобальные сочетания клавиш через RegisterHotKey (без низкоуровневых хуков).

Сообщения WM_HOTKEY приходят в очередь потока; Qt передаёт их в
QAbstractNativeEventFilter, где мы их и ловим.
"""
from __future__ import annotations

import ctypes
import logging
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

log = logging.getLogger("ayda.hotkeys")

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000

_MODS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL, "shift": MOD_SHIFT,
         "win": MOD_WIN, "meta": MOD_WIN}

VK: dict[str, int] = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "pause": 0x13,
    "capslock": 0x14, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "pageup": 0x21, "pgup": 0x21,
    "pagedown": 0x22, "pgdown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "printscreen": 0x2C, "print": 0x2C, "insert": 0x2D, "ins": 0x2D,
    "delete": 0x2E, "del": 0x2E, "apps": 0x5D, "menu": 0x5D, "scrolllock": 0x91,
    "num0": 0x60, "num1": 0x61, "num2": 0x62, "num3": 0x63, "num4": 0x64, "num5": 0x65,
    "num6": 0x66, "num7": 0x67, "num8": 0x68, "num9": 0x69, "num*": 0x6A, "num+": 0x6B,
    "num-": 0x6D, "num.": 0x6E, "num/": 0x6F,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
VK.update({chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)})
VK.update({str(d): 0x30 + d for d in range(10)})


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """'Shift+Win+End' -> (модификаторы, виртуальный код). None — если не разобрать."""
    if not text:
        return None
    parts = [p.strip().lower() for p in text.replace(" ", "").split("+")]
    # «Ctrl++» — плюс как клавиша
    if text.endswith("++"):
        parts = parts[:-2] + ["="]
    mods, vk = 0, None
    for p in parts:
        if p in _MODS:
            mods |= _MODS[p]
        elif p in VK and vk is None:
            vk = VK[p]
        else:
            return None
    if vk is None:
        return None
    return mods, vk


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self._callback = callback
        from .winapi._api import MSG, WM_HOTKEY
        self._MSG = MSG
        self._WM_HOTKEY = WM_HOTKEY

    def nativeEventFilter(self, event_type, message):  # noqa: N802 (имя из Qt)
        if event_type == b"windows_generic_MSG" or event_type == "windows_generic_MSG":
            msg = self._MSG.from_address(int(message))
            if msg.message == self._WM_HOTKEY:
                self._callback(int(msg.wParam))
                return True, 0
        return False, 0


class HotkeyManager(QObject):
    """Регистрирует именованные глобальные сочетания и излучает triggered(имя)."""

    triggered = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ids: dict[int, str] = {}
        self._next_id = 0xA100
        self._filter = None
        self.enabled = sys.platform == "win32"
        if self.enabled:
            self._filter = _Filter(self._on_hotkey)
            QCoreApplication.instance().installNativeEventFilter(self._filter)

    def _on_hotkey(self, hk_id: int) -> None:
        name = self._ids.get(hk_id)
        if name:
            self.triggered.emit(name)

    def register(self, name: str, text: str) -> bool:
        """Регистрирует сочетание. False — если не разобрано или уже занято другой программой."""
        if not self.enabled:
            return True
        parsed = parse_hotkey(text)
        if not parsed:
            log.error("Не удалось разобрать сочетание %r для %s", text, name)
            return False
        mods, vk = parsed
        from .winapi import _api as w
        hk_id = self._next_id
        self._next_id += 1
        if not w.RegisterHotKey(None, hk_id, mods | MOD_NOREPEAT, vk):
            log.error("Сочетание %s (%s) занято: ошибка %s", text, name, ctypes.get_last_error())
            return False
        self._ids[hk_id] = name
        log.info("Зарегистрировано сочетание %s -> %s", text, name)
        return True

    def unregister_all(self) -> None:
        if not self.enabled:
            return
        from .winapi import _api as w
        for hk_id in list(self._ids):
            w.UnregisterHotKey(None, hk_id)
        self._ids.clear()

    def unregister(self, name: str) -> None:
        """Снять одно сочетание по имени действия."""
        if not self.enabled:
            return
        from .winapi import _api as w
        for hk_id, n in list(self._ids.items()):
            if n == name:
                w.UnregisterHotKey(None, hk_id)
                del self._ids[hk_id]
