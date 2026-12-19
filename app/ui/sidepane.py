# -*- coding: utf-8 -*-
"""Режим «меню сбоку»: меню стоит у левого или правого края экрана, а на остальной
части экрана показывается живая миниатюра окна текущей строки (DWM-миниатюра).

Окно под курсором при этом не поднимается и не разворачивается. Для свёрнутых окон,
программ в трее и не запущенных программ вместо миниатюры — значок и заголовок.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QFont, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from .. import winapi
from ..i18n import t
from ..winapi.types import WindowInfo

log = logging.getLogger("ayda.sidepane")

PAD = 24          # поля панели
TITLE_GAP = 12    # между заголовком и миниатюрой


class SidePane(QWidget):
    def __init__(self, theme, font: QFont, icon_for, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.icon_for = icon_for        # функция: WindowInfo -> QPixmap
        self.setFont(font)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
                            | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.item: WindowInfo | None = None
        self._thumb = None
        self._thumb_hwnd = 0
        self._thumb_rect = QRect()

    # --- данные ------------------------------------------------------------
    def show_item(self, it: WindowInfo | None) -> None:
        self.item = it
        self._update_thumb()
        self.update()

    def clear(self) -> None:
        self._drop_thumb()
        self.item = None

    def hideEvent(self, e):  # noqa: N802
        self.clear()
        super().hideEvent(e)

    # --- миниатюра ----------------------------------------------------------
    def _wants_thumb(self, it: WindowInfo | None) -> bool:
        # Свёрнутые окна тоже: DWM хранит их последнее содержимое
        return bool(it is not None and it.hwnd > 0
                    and not it.extra.get("tray") and not it.extra.get("not_running"))

    def _drop_thumb(self) -> None:
        if self._thumb is not None:
            try:
                winapi.thumb_unregister(self._thumb)
            except Exception:
                log.debug("Миниатюра не снята", exc_info=True)
        self._thumb = None
        self._thumb_hwnd = 0
        self._thumb_rect = QRect()

    def _area(self) -> QRect:
        """Область под миниатюру (логические пиксели виджета)."""
        title_h = self.fontMetrics().height() * 2 if self.item else 0
        if self.item is not None and self.item.minimized:
            title_h += self.fontMetrics().height() + 4   # строка «Окно свёрнуто»
        return self.rect().adjusted(PAD, PAD + title_h + TITLE_GAP, -PAD, -PAD)

    def _update_thumb(self) -> None:
        it = self.item
        if not self.isVisible() or not self._wants_thumb(it):
            self._drop_thumb()
            return
        if self._thumb_hwnd != it.hwnd:
            self._drop_thumb()
            try:
                self._thumb = winapi.thumb_register(int(self.winId()), it.hwnd)
            except Exception:
                log.debug("Миниатюра %s не создана", it.hwnd, exc_info=True)
                self._thumb = None
            self._thumb_hwnd = it.hwnd if self._thumb is not None else 0
        if self._thumb is None:
            return
        sw, sh = winapi.thumb_source_size(self._thumb)
        area = self._area()
        dpr = self.devicePixelRatioF()
        if sw < 50 or sh < 50 or area.width() <= 0 or area.height() <= 0:
            # Пустая миниатюра (у некоторых свёрнутых окон) — рисуем значок
            self._drop_thumb()
            return
        # Вписываем с сохранением пропорций, не крупнее исходного размера
        aw, ah = area.width() * dpr, area.height() * dpr
        scale = min(aw / sw, ah / sh, 1.0)
        tw, th = int(sw * scale), int(sh * scale)
        x = int(area.left() * dpr + (aw - tw) / 2)
        y = int(area.top() * dpr + (ah - th) / 2)
        winapi.thumb_update(self._thumb, (x, y, x + tw, y + th))
        self._thumb_rect = QRect(int(x / dpr), int(y / dpr), int(tw / dpr), int(th / dpr))

    def resizeEvent(self, e):  # noqa: N802
        self._update_thumb()
        super().resizeEvent(e)

    # --- рисование ----------------------------------------------------------
    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        th = self.theme
        p.fillRect(self.rect(), th.bg.darker(110) if not th.dark else th.bg.darker(130))
        p.setPen(th.border)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        it = self.item
        if it is None:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fm = self.fontMetrics()
        title_rect = QRect(PAD, PAD, self.width() - 2 * PAD, fm.height() * 2)
        p.setPen(th.text)
        f = QFont(self.font())
        f.setBold(True)
        p.setFont(f)
        title = it.title or t("row.untitled")
        p.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, title_rect.width()))
        if it.minimized:
            p.setFont(self.font())
            p.setPen(th.accent)
            p.drawText(QRect(PAD, title_rect.bottom() + 1, title_rect.width(), fm.height() + 4),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t("side.minimized"))
        if self._thumb is not None and self._thumb_rect.isValid():
            return  # миниатюру рисует сама система
        # Нет миниатюры: крупный значок и состояние
        area = self._area()
        pm: QPixmap = self.icon_for(it)
        size = min(96, area.width() // 3, area.height() // 3)
        if pm is not None and not pm.isNull() and size > 0:
            p.drawPixmap(QRect(area.center().x() - size // 2, area.center().y() - size, size, size), pm)
        if it.extra.get("not_running"):
            state = t("row.not_running")
        elif it.extra.get("tray"):
            state = t("row.tray")
        elif it.minimized:
            state = t("row.minimized")
        else:
            state = t("side.no_preview")
        p.setFont(self.font())
        p.setPen(th.text_dim)
        p.drawText(QRect(area.left(), area.center().y() + 12, area.width(), fm.height() * 2),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, state)
