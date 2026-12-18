# -*- coding: utf-8 -*-
"""Показ окна под курсором меню «поверх всех, но без переключения» (этап M3).

Как работает:
* курсор остановился на строке → через задержку (0,5 с по умолчанию)
  окно поднимается поверх всех (TOPMOST) без активации; меню остаётся выше;
* свёрнутое окно разворачивается без активации;
* курсор ушёл → окну возвращается прежнее состояние: снимается «поверх всех»,
  оно встаёт на своё место в z-порядке, свёрнутое снова сворачивается;
* Enter (commit) → окно остаётся развёрнутым (если было свёрнуто из
  развёрнутого — снова разворачивается на весь экран) и становится активным;
* Esc / потеря фокуса (cancel) → всё возвращается как было.

Окна во весь экран (игры, видео) и зависшие окна не трогаем.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QObject, QTimer

from . import winapi

log = logging.getLogger("ayda.preview")


@dataclass
class _Shown:
    hwnd: int
    set_topmost: bool       # мы поставили «поверх всех» (окно не было таким само)
    was_minimized: bool
    placement: object       # сохранённое расположение (для свёрнутых)


class PreviewManager(QObject):
    def __init__(self, menu_hwnd: Callable[[], int], parent=None):
        super().__init__(parent)
        self._menu_hwnd = menu_hwnd
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)
        self._pending = 0
        self._shown: _Shown | None = None
        self._snapshot: list[int] = []
        self._skip: set[int] = set()
        self.delay_ms = 500
        self.skip_fullscreen = True
        self.restore_minimized = True

    # --- сессия меню -------------------------------------------------------
    def begin(self, skip_hwnds: set[int] | None = None) -> None:
        """Меню открылось: запоминаем исходный z-порядок окон."""
        self.end_cancel()
        self._skip = set(skip_hwnds or ())
        try:
            self._snapshot = winapi.zorder_snapshot()
        except Exception:
            log.exception("Не удалось снять z-порядок")
            self._snapshot = []

    def schedule(self, hwnd: int) -> None:
        """Курсор встал на строку: старое окно возвращаем сразу, новое — после задержки."""
        self._timer.stop()
        if self._shown and self._shown.hwnd != hwnd:
            self._undo(self._shown)
            self._shown = None
        self._pending = hwnd
        if self.delay_ms > 0 and hwnd and not (self._shown and self._shown.hwnd == hwnd):
            self._timer.start(self.delay_ms)

    def end_cancel(self) -> None:
        """Esc / потеря фокуса: вернуть всё как было."""
        self._timer.stop()
        self._pending = 0
        if self._shown:
            self._undo(self._shown)
            self._shown = None

    def end_commit(self, hwnd: int) -> None:
        """Enter: окно остаётся на экране и будет активировано вызывающим кодом."""
        self._timer.stop()
        self._pending = 0
        shown, self._shown = self._shown, None
        if shown is None:
            return
        if shown.hwnd != hwnd:
            self._undo(shown)
            return
        try:
            if shown.set_topmost:
                winapi.set_topmost(hwnd, False)
            if shown.was_minimized and winapi.was_maximized(shown.placement):
                winapi.maximize(hwnd)
        except Exception:
            log.exception("Ошибка завершения превью %s", hwnd)

    @property
    def shown_hwnd(self) -> int:
        return self._shown.hwnd if self._shown else 0

    # --- внутреннее --------------------------------------------------------
    def _on_timeout(self) -> None:
        hwnd = self._pending
        if not hwnd or hwnd in self._skip or not winapi.is_window(hwnd):
            return
        try:
            if winapi.is_hung(hwnd):
                log.debug("Окно %s не отвечает — превью пропущено", hwnd)
                return
            minimized = winapi.is_minimized(hwnd)
            if minimized and not self.restore_minimized:
                return
            if not minimized and self.skip_fullscreen and winapi.is_fullscreen(hwnd):
                log.debug("Окно %s во весь экран — превью пропущено", hwnd)
                return
            placement = winapi.get_placement(hwnd) if minimized else None
            if minimized:
                winapi.show_no_activate(hwnd)
            made_topmost = False
            if not winapi.is_topmost(hwnd):
                made_topmost = winapi.set_topmost(hwnd, True)
                if not made_topmost:
                    # Обычно так бывает с окнами, запущенными от администратора
                    log.info("Окно %s не удалось поднять (нет прав?)", hwnd)
            self._shown = _Shown(hwnd, made_topmost, minimized, placement)
            self._raise_menu()
        except Exception:
            log.exception("Ошибка превью окна %s", hwnd)

    def _raise_menu(self) -> None:
        menu = self._menu_hwnd()
        if menu:
            winapi.set_topmost(menu, True)

    def _undo(self, shown: _Shown) -> None:
        hwnd = shown.hwnd
        if not winapi.is_window(hwnd):
            return
        try:
            if shown.set_topmost:
                winapi.set_topmost(hwnd, False)
                above = self._original_above(hwnd)
                if above:
                    winapi.place_below(hwnd, above)
            if shown.was_minimized:
                winapi.restore_minimized(hwnd, shown.placement)
        except Exception:
            log.exception("Ошибка возврата окна %s", hwnd)

    def _original_above(self, hwnd: int) -> int:
        """Ближайшее окно, стоявшее над hwnd до открытия меню (и не «поверх всех»)."""
        try:
            idx = self._snapshot.index(hwnd)
        except ValueError:
            return 0
        menu = self._menu_hwnd()
        for above in reversed(self._snapshot[:idx]):
            if above != menu and winapi.is_window(above) and not winapi.is_topmost(above):
                return above
        return 0
