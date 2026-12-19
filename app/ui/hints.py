# -*- coding: utf-8 -*-
"""Строка подсказок над поиском: «значок — клавиша». Переносится на несколько строк,
каждый элемент кликабелен и имеет всплывающую подсказку."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QToolTip, QWidget

from ..i18n import t


@dataclass
class Hint:
    action: str        # имя действия (ключ в hotkeys)
    glyph: str
    color: QColor
    keys: str          # текст клавиши, например «F7 / Ctrl+F7»
    tip: str
    rect: QRect = None  # type: ignore[assignment]


def build_hints(hotkeys: dict, theme) -> list[Hint]:
    """Список подсказок в порядке из ТЗ. Пары (одиночное / групповое) объединены в одну ячейку."""
    red = theme.danger
    yellow = theme.star_fav
    black = theme.star_excl
    plain = theme.text
    k = lambda name: hotkeys.get(name, "")  # noqa: E731
    pair = lambda a, b: f"{k(a)} / {k(b)}" if k(b) else k(a)  # noqa: E731
    triple = lambda a, b, c: " / ".join(x for x in (k(a), k(b), k(c)) if x)  # noqa: E731
    return [
        Hint("help", "?", plain, k("help"), t("hint.help")),
        Hint("info", "ⓘ", plain, k("info"), t("hint.info")),
        Hint("sort", "⇅", plain, k("sort"), t("hint.sort")),
        Hint("favorite", "★", yellow, pair("favorite", "unfavorite"), t("hint.favorite")),
        Hint("exclude", "★", black, pair("exclude", "unexclude"), t("hint.exclude")),
        Hint("filter_favorites", "★⌕", yellow, k("filter_favorites"), t("hint.filter_favorites")),
        Hint("filter_excluded", "★⌕", black, k("filter_excluded"), t("hint.filter_excluded")),
        Hint("filter_tray", "▴", plain, triple("filter_tray", "tray_pin", "tray_menu"), t("hint.tray")),
        Hint("close", "✕", red, pair("close", "close_all"), t("hint.close")),
        Hint("kill", "⚡", red, pair("kill", "kill_all"), t("hint.kill")),
        Hint("mark", "☑", plain, k("mark"), t("hint.mark")),
        Hint("screenshot", "▣", plain, triple("screenshot", "screenshot_file", "screenshots"), t("hint.screenshot")),
        Hint("transparency", "◐", plain, k("transparency"), t("hint.transparency")),
        Hint("passthrough", "◐↓", plain, k("passthrough"), t("hint.passthrough")),
        Hint("settings", "⚙", plain, k("settings"), t("hint.settings")),
        Hint("profile_open", "▤", plain, pair("profile_save", "profile_open"), t("hint.profiles")),
        Hint("toggle_hints", "☰", plain, k("toggle_hints"), t("hint.toggle_hints")),
    ]


class HintBar(QWidget):
    clicked = Signal(str)

    H_GAP = 14
    V_GAP = 4

    def __init__(self, theme, font: QFont, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.hints: list[Hint] = []
        self.active: set[str] = set()   # включённые режимы (фильтры) подсвечиваются
        self.setFont(font)
        self._key_font = QFont(font)
        self._key_font.setPointSizeF(max(6.0, font.pointSizeF() * 0.85))
        self.setMouseTracking(True)

    def set_font(self, font: QFont) -> None:
        self.setFont(font)
        self._key_font = QFont(font)
        self._key_font.setPointSizeF(max(6.0, font.pointSizeF() * 0.85))
        self.update()

    def set_hints(self, hints: list[Hint]) -> None:
        self.hints = hints
        self.update()

    def _item_size(self, h: Hint) -> QSize:
        fm, fk = QFontMetrics(self.font()), QFontMetrics(self._key_font)
        return QSize(fm.horizontalAdvance(h.glyph) + 4 + fk.horizontalAdvance(h.keys), fm.height())

    def height_for(self, width: int) -> int:
        """Высота при заданной ширине (с переносом строк); одновременно раскладывает элементы."""
        if not self.hints:
            return 0
        x, y, line_h = 0, 0, QFontMetrics(self.font()).height()
        for h in self.hints:
            s = self._item_size(h)
            if x > 0 and x + s.width() > width:
                x = 0
                y += line_h + self.V_GAP
            h.rect = QRect(x, y, s.width(), line_h)
            x += s.width() + self.H_GAP
        return y + line_h

    def resizeEvent(self, e):  # noqa: N802
        self.height_for(self.width())
        super().resizeEvent(e)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        fm = QFontMetrics(self.font())
        for h in self.hints:
            if h.rect is None:
                continue
            if h.action in self.active:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(self.theme.selection)
                p.drawRoundedRect(h.rect.adjusted(-4, -1, 4, 1), 4, 4)
            p.setFont(self.font())
            p.setPen(h.color)
            gw = fm.horizontalAdvance(h.glyph)
            p.drawText(QRect(h.rect.left(), h.rect.top(), gw, h.rect.height()),
                       Qt.AlignmentFlag.AlignVCenter, h.glyph)
            p.setFont(self._key_font)
            p.setPen(self.theme.text_dim)
            p.drawText(QRect(h.rect.left() + gw + 4, h.rect.top(), h.rect.width() - gw - 4,
                             h.rect.height()), Qt.AlignmentFlag.AlignVCenter, h.keys)

    def _hint_at(self, pos: QPoint) -> Hint | None:
        for h in self.hints:
            if h.rect is not None and h.rect.adjusted(-4, -2, 4, 2).contains(pos):
                return h
        return None

    def mouseMoveEvent(self, e):  # noqa: N802
        h = self._hint_at(e.position().toPoint())
        self.setCursor(Qt.CursorShape.PointingHandCursor if h else Qt.CursorShape.ArrowCursor)
        if h:
            QToolTip.showText(e.globalPosition().toPoint(), f"{h.tip}  ({h.keys})", self)
        else:
            QToolTip.hideText()

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            h = self._hint_at(e.position().toPoint())
            if h:
                self.clicked.emit(h.action)
