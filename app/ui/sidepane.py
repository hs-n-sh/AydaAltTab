# -*- coding: utf-8 -*-
"""Режим «меню сбоку»: меню стоит у левого или правого края экрана, а на остальной
части экрана показывается живая миниатюра окна текущей строки (DWM-миниатюра).

Окно под курсором при этом не поднимается и не разворачивается.

Фон панели прозрачный. DWM рисует миниатюру только в обычном (не «послойном») окне,
поэтому панель — это два окна:
* окно миниатюры — ровно по размеру миниатюры, его фон не виден;
* прозрачное окно надписей — заголовок крупно по центру, «Окно свёрнуто», а если
  миниатюры нет (не запущенная программа) — крупный значок.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from .. import winapi
from ..i18n import t
from ..winapi.types import WindowInfo

log = logging.getLogger("ayda.sidepane")

TITLE_GAP = 16    # между надписями и миниатюрой
_FLAGS = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
          | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)


class _ThumbWindow(QWidget):
    """Окно-приёмник DWM-миниатюры. Размер совпадает с миниатюрой, фон не виден."""

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

    def paintEvent(self, _e):  # noqa: N802
        QPainter(self).fillRect(self.rect(), QColor(0, 0, 0))


class _LabelWindow(QWidget):
    """Прозрачное окно с надписями поверх области панели."""

    def __init__(self, pane: "SidePane"):
        super().__init__(None)
        self.pane = pane
        self.setWindowFlags(_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def paintEvent(self, _e):  # noqa: N802
        self.pane.paint_labels(self)


class SidePane:
    def __init__(self, theme, font: QFont, icon_for):
        self.theme = theme
        self.icon_for = icon_for        # функция: WindowInfo -> QPixmap
        self.font = QFont(font)
        self.item: WindowInfo | None = None
        self.area = QRect()             # область панели на экране (логические пиксели)
        self._thumb = None
        self._thumb_hwnd = 0
        self._thumb_win = _ThumbWindow()
        self._labels = _LabelWindow(self)

    # --- оформление ----------------------------------------------------------
    def setFont(self, font: QFont) -> None:  # noqa: N802
        self.font = QFont(font)
        self._layout()

    def _title_font(self) -> QFont:
        f = QFont(self.font)
        f.setPointSizeF(max(12.0, self.font.pointSizeF() * 1.8))
        f.setBold(True)
        return f

    def _state_font(self) -> QFont:
        f = QFont(self.font)
        f.setPointSizeF(max(10.0, self.font.pointSizeF() * 1.25))
        return f

    def _header_h(self) -> int:
        h = QFontMetrics(self._title_font()).height() * 2   # заголовок — до двух строк
        if self.item is not None and self.item.minimized:
            h += QFontMetrics(self._state_font()).height() + 6
        return h

    # --- показ ---------------------------------------------------------------
    def isVisible(self) -> bool:  # noqa: N802
        return self._labels.isVisible()

    def set_area(self, rect: QRect) -> None:
        self.area = QRect(rect)
        self._labels.setGeometry(self.area)
        if not self._labels.isVisible():
            self._labels.show()
            if winapi.IS_WINDOWS:
                winapi.set_topmost(int(self._labels.winId()), True)
        self._layout()

    def show_item(self, it: WindowInfo | None) -> None:
        self.item = it
        self._layout()

    def hide(self) -> None:
        self._drop_thumb()
        self.item = None
        self._thumb_win.hide()
        self._labels.hide()

    def update(self) -> None:
        self._labels.update()

    # --- миниатюра -----------------------------------------------------------
    def _wants_thumb(self, it: WindowInfo | None) -> bool:
        # Свёрнутые окна тоже: DWM хранит их последнее содержимое
        return bool(it is not None and it.hwnd > 0 and not it.extra.get("not_running"))

    def _drop_thumb(self) -> None:
        if self._thumb is not None:
            try:
                winapi.thumb_unregister(self._thumb)
            except Exception:
                log.debug("Миниатюра не снята", exc_info=True)
        self._thumb = None
        self._thumb_hwnd = 0

    def has_thumb(self) -> bool:
        return self._thumb is not None and self._thumb_win.isVisible()

    def _layout(self) -> None:
        """Подбирает окно миниатюры под размер окна строки и перерисовывает надписи."""
        it = self.item
        if not self._labels.isVisible() or not self._wants_thumb(it):
            self._drop_thumb()
            self._thumb_win.hide()
            self._labels.update()
            return
        tw = self._thumb_win
        if self._thumb_hwnd != it.hwnd:
            self._drop_thumb()
            try:
                self._thumb = winapi.thumb_register(int(tw.winId()), it.hwnd)
            except Exception:
                log.debug("Миниатюра %s не создана", it.hwnd, exc_info=True)
                self._thumb = None
            self._thumb_hwnd = it.hwnd if self._thumb is not None else 0
        sw, sh = winapi.thumb_source_size(self._thumb) if self._thumb is not None else (0, 0)
        avail = self.area.adjusted(0, self._header_h() + TITLE_GAP, 0, 0)
        if sw < 50 or sh < 50 or avail.width() <= 0 or avail.height() <= 0:
            # Пустая миниатюра (у некоторых свёрнутых окон) — вместо неё значок
            self._drop_thumb()
            tw.hide()
            self._labels.update()
            return
        dpr = tw.devicePixelRatioF() or 1.0
        # Вписываем с сохранением пропорций, не крупнее исходного размера
        scale = min(avail.width() * dpr / sw, avail.height() * dpr / sh, 1.0)
        w, h = max(1, int(sw * scale / dpr)), max(1, int(sh * scale / dpr))
        x = avail.left() + (avail.width() - w) // 2
        tw.setGeometry(QRect(x, avail.top(), w, h))
        if not tw.isVisible():
            tw.show()
            if winapi.IS_WINDOWS:
                winapi.set_topmost(int(tw.winId()), True)
        dpr = tw.devicePixelRatioF() or 1.0
        winapi.thumb_update(self._thumb, (0, 0, int(w * dpr), int(h * dpr)))
        self._labels.update()

    # --- надписи --------------------------------------------------------------
    def _outlined(self, p: QPainter, rect: QRect, text: str, font: QFont, color: QColor) -> None:
        """Текст с обводкой по центру: читается на любом фоне (фон панели прозрачный)."""
        fm = QFontMetrics(font)
        path = QPainterPath()
        x = rect.left() + (rect.width() - fm.horizontalAdvance(text)) / 2
        y = rect.top() + (rect.height() + fm.ascent() - fm.descent()) / 2
        path.addText(QPointF(x, y), font, text)
        halo = QColor(0, 0, 0, 170) if color.lightness() > 128 else QColor(255, 255, 255, 200)
        p.setPen(QPen(halo, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPath(path)

    @staticmethod
    def _title_lines(text: str, font: QFont, width: int) -> list[str]:
        """Заголовок по словам в одну-две строки (вторая обрезается многоточием)."""
        fm = QFontMetrics(font)
        if fm.horizontalAdvance(text) <= width:
            return [text]
        words, first = text.split(" "), ""
        while words and fm.horizontalAdvance((first + " " + words[0]).strip()) <= width:
            first = (first + " " + words.pop(0)).strip()
        if not first:
            return [fm.elidedText(text, Qt.TextElideMode.ElideRight, width)]
        rest = " ".join(words)
        return [first, fm.elidedText(rest, Qt.TextElideMode.ElideRight, width)] if rest else [first]

    def paint_labels(self, widget: QWidget) -> None:
        it = self.item
        if it is None:
            return
        p = QPainter(widget)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        th = self.theme
        w = widget.width()
        title_font = self._title_font()
        line_h = QFontMetrics(title_font).height()
        lines = self._title_lines(it.title or t("row.untitled"), title_font, w - 16)
        # Одна строка — по центру двухстрочного места
        y = line_h // 2 if len(lines) == 1 else 0
        for line in lines:
            self._outlined(p, QRect(0, y, w, line_h), line, title_font, QColor(th.text))
            y += line_h
        if it.minimized:
            sf = self._state_font()
            self._outlined(p, QRect(0, line_h * 2 + 3, w, QFontMetrics(sf).height()),
                           t("side.minimized"), sf, QColor(th.accent))
        if self.has_thumb():
            return  # миниатюру рисует сама система в своём окне
        # Нет миниатюры: крупный значок и состояние по центру области
        area = widget.rect().adjusted(0, self._header_h() + TITLE_GAP, 0, 0)
        pm: QPixmap = self.icon_for(it)
        size = min(128, area.width() // 3, area.height() // 3)
        cy = area.center().y()
        if pm is not None and not pm.isNull() and size > 0:
            p.drawPixmap(QRect(area.center().x() - size // 2, cy - size, size, size), pm)
        if it.extra.get("not_running"):
            state = t("row.not_running")
        elif it.minimized:
            state = ""   # «Окно свёрнуто» уже написано сверху
        else:
            state = t("side.no_preview")
        if state:
            sf = self._state_font()
            self._outlined(p, QRect(area.left(), cy + 12, area.width(), QFontMetrics(sf).height()),
                           state, sf, QColor(th.text))
