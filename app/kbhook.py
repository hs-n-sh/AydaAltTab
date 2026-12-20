# -*- coding: utf-8 -*-
"""Низкоуровневый хук клавиатуры (этап M10): замена Alt+Tab и режим удержания.

* Замена Alt+Tab: Tab при зажатом Alt перехватывается (система его не видит),
  программа открывает своё меню; Alt+Shift+Tab — назад.
* Режим удержания: меню открыто горячей клавишей, пока зажат её модификатор
  (Win, Alt или Ctrl); отпускание модификатора — переключение на выбранное окно.

Состояние модификаторов отслеживается по настоящим (не синтетическим) нажатиям:
программа сама иногда посылает синтетический Alt, чтобы получить фокус, и это не
должно считаться отпусканием клавиши.

Хук работает в отдельном потоке со своим циклом сообщений: если интерфейс занят,
клавиатура во всей системе не тормозит. В интерфейс события идут сигналами Qt.

Ограничение Windows: пока активно окно программы, запущенной от администратора,
хук обычной программы нажатий не видит (перезапустите AydaAltTab от администратора).
"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading

from PySide6.QtCore import QObject, Signal

log = logging.getLogger("ayda.kbhook")

VK_TAB, VK_SHIFT, VK_CONTROL, VK_MENU = 0x09, 0x10, 0x11, 0x12
VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU = 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5
VK_LWIN, VK_RWIN = 0x5B, 0x5C

# Группы модификаторов: имя → коды клавиш
GROUPS = {
    "alt": {VK_MENU, VK_LMENU, VK_RMENU},
    "ctrl": {VK_CONTROL, VK_LCONTROL, VK_RCONTROL},
    "win": {VK_LWIN, VK_RWIN},
    "shift": {VK_SHIFT, VK_LSHIFT, VK_RSHIFT},
}


def hold_groups(mods: int) -> set[str]:
    """Модификаторы RegisterHotKey → группы для удержания (Shift не считается: им выбирают «назад»)."""
    from .hotkeys import MOD_ALT, MOD_CONTROL, MOD_WIN
    groups = set()
    if mods & MOD_ALT:
        groups.add("alt")
    if mods & MOD_CONTROL:
        groups.add("ctrl")
    if mods & MOD_WIN:
        groups.add("win")
    return groups


class HookLogic:
    """Решения хука без Win32 — отдельно, чтобы проверять без Windows."""

    def __init__(self):
        self.alt_tab = False                # перехватывать Alt+Tab
        self.down: set[int] = set()         # физически нажатые клавиши (по настоящим событиям)
        self.hold: set[str] = set()         # группы, отпускание которых завершает удержание
        self._swallowed_tab = False
        self.on_alt_tab = lambda back: None
        self.on_hold_released = lambda: None

    def group_down(self, name: str) -> bool:
        return bool(self.down & GROUPS[name])

    def start_hold(self, groups: set[str]) -> None:
        # Удерживать имеет смысл только то, что сейчас действительно зажато
        self.hold = {g for g in groups if self.group_down(g)}

    def stop_hold(self) -> None:
        self.hold = set()

    def key(self, vk: int, is_down: bool, injected: bool) -> bool:
        """Событие клавиши. True — проглотить (система его не получит)."""
        if not injected:
            if is_down:
                self.down.add(vk)
            else:
                self.down.discard(vk)
                if self.hold and any(vk in GROUPS[g] for g in self.hold) \
                        and not any(self.group_down(g) for g in self.hold):
                    self.hold = set()
                    self.on_hold_released()
        if vk == VK_TAB and not injected:
            if is_down and self.alt_tab and self.group_down("alt") \
                    and not self.group_down("ctrl") and not self.group_down("win"):
                self._swallowed_tab = True
                self.on_alt_tab(self.group_down("shift"))
                return True
            if not is_down and self._swallowed_tab:
                self._swallowed_tab = False
                return True
        return False


class KeyboardHook(QObject):
    alt_tab = Signal(bool)        # True — Alt+Shift+Tab (назад)
    hold_released = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.logic = HookLogic()
        self.logic.on_alt_tab = self.alt_tab.emit
        self.logic.on_hold_released = self.hold_released.emit
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._proc = None
        self.available = sys.platform == "win32"

    @property
    def running(self) -> bool:
        return self._thread is not None

    def set_alt_tab(self, on: bool) -> None:
        self.logic.alt_tab = on

    def start_hold(self, mods: int) -> None:
        self.logic.start_hold(hold_groups(mods))

    def stop_hold(self) -> None:
        self.logic.stop_hold()

    # --- поток хука ----------------------------------------------------------
    def start(self) -> bool:
        if not self.available or self._thread is not None:
            return self._thread is not None
        ready = threading.Event()
        result = {"ok": False}
        self._thread = threading.Thread(target=self._run, args=(ready, result), name="kbhook", daemon=True)
        self._thread.start()
        ready.wait(3)
        if not result["ok"]:
            self._thread = None
            return False
        log.info("Хук клавиатуры установлен")
        return True

    def stop(self) -> None:
        if self._thread is None:
            return
        from .winapi import _api as w
        w.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
        self._thread.join(2)
        self._thread = None
        self.logic.down.clear()
        self.logic.stop_hold()
        log.info("Хук клавиатуры снят")

    def _run(self, ready: threading.Event, result: dict) -> None:
        from ctypes import wintypes as wt
        from .winapi import _api as w
        self._thread_id = w.GetCurrentThreadId()
        logic = self.logic

        def proc(code, wparam, lparam):
            if code == 0:
                kb = ctypes.cast(lparam, ctypes.POINTER(w.KBDLLHOOKSTRUCT)).contents
                is_down = wparam in (0x0100, 0x0104)   # WM_KEYDOWN, WM_SYSKEYDOWN
                injected = bool(kb.flags & 0x10)       # LLKHF_INJECTED
                try:
                    if logic.key(kb.vkCode, is_down, injected):
                        return 1
                except Exception:  # хук не должен падать
                    log.exception("Ошибка в хуке клавиатуры")
            return w.CallNextHookEx(None, code, wparam, lparam)

        self._proc = w.LowLevelKeyboardProc(proc)
        hook = w.SetWindowsHookExW(13, self._proc, w.GetModuleHandleW(None), 0)  # WH_KEYBOARD_LL
        if not hook:
            log.error("SetWindowsHookEx: ошибка %s", ctypes.get_last_error())
            ready.set()
            return
        result["ok"] = True
        ready.set()
        msg = wt.MSG()
        while w.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        w.UnhookWindowsHookEx(hook)
