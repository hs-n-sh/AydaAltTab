# -*- coding: utf-8 -*-
"""Сетка окон: 1–2 столбца с балансировкой, при переполнении — постраничная прокрутка
по столбцам (горизонтальная полоса внизу + индикатор «1–46 из 137»).

Раскладка «по столбцам»: сверху вниз в первом столбце, затем во втором.
"""
from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QScrollBar, QToolTip, QWidget

from ..i18n import t
from ..winapi.types import WindowInfo


class WindowGrid(QWidget):
    activated = Signal(int)        # двойной клик по строке
    currentChanged = Signal(int)
    middleClicked = Signal(int)
    markToggled = Signal(int)      # Ctrl+клик по строке
    contextRequested = Signal(int, QPoint)  # правая кнопка: строка и точка на экране

    GAP = 8          # между столбцами
    PAD_X = 8        # внутренний отступ строки
    SB_H = 10        # высота полосы прокрутки
    MAX_COLUMNS = 2

    def __init__(self, theme, font: QFont, icon_size: int, show_exe: bool,
                 icon_provider: Callable[[WindowInfo], QPixmap], parent=None):
        super().__init__(parent)
        self.theme = theme
        self.icon_size = icon_size
        self.show_exe = show_exe
        self.icon_provider = icon_provider
        self.items: list[WindowInfo] = []
        self.current = -1
        self.hover = -1
        self.max_rows = 10
        self.col_w = 300
        self.col_offset = 0
        self.empty_text = ""
        # Функция «звезда строки»: 'fav' | 'excl' | None
        self.mark_provider: Callable[[WindowInfo], str | None] = lambda _it: None
        self._star_slot = False
        # Отмеченные строки (множественный выбор): функция «отмечена ли строка»
        self.checked_provider: Callable[[WindowInfo], bool] = lambda _it: False
        # Число окон той же программы (для отметки-счётчика)
        self.count_provider: Callable[[WindowInfo], int] = lambda _it: 1
        self.check_slot = False
        # Нумерация строк: off | 1-0 | 01-99 (номера — на текущей странице)
        self.numbering = "off"
        # Столбцов не больше (1 или 2); force_two — два столбца даже при n <= max_rows
        # (в один столбец строки не помещаются из-за переноса строки подсказок)
        self.max_columns = self.MAX_COLUMNS
        self.force_two = False
        self.setFont(font)
        self._small = QFont(font)
        self._small.setPointSizeF(max(6.0, font.pointSizeF() * 0.9))
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll = QScrollBar(Qt.Orientation.Horizontal, self)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.valueChanged.connect(self._on_scroll)
        self.scroll.hide()

    def set_font(self, font: QFont) -> None:
        self.setFont(font)
        self._small = QFont(font)
        self._small.setPointSizeF(max(6.0, font.pointSizeF() * 0.9))
        self.update()

    # --- размеры -----------------------------------------------------------
    @property
    def row_h(self) -> int:
        return max(self.icon_size, QFontMetrics(self.font()).height()) + 10

    def layout_info(self) -> tuple[int, int, bool]:
        """(столбцов, строк в столбце, нужна прокрутка)."""
        n, r = len(self.items), max(1, self.max_rows)
        if self.max_columns <= 1:
            return (1, max(n, 1), False) if n <= r else (1, r, True)
        if n <= r and not (self.force_two and n > 1):
            return 1, max(n, 1), False
        if n <= r * 2:
            return 2, math.ceil(n / 2), False
        return 2, r, True

    def needs_scroll(self, n: int, rows: int) -> bool:
        return n > max(1, rows) * max(1, self.max_columns)

    def content_size(self) -> QSize:
        cols, per_col, scroll = self.layout_info()
        w = cols * self.col_w + (cols - 1) * self.GAP
        h = per_col * self.row_h + ((self.SB_H + 6) if scroll else 0)
        return QSize(w, h)

    # --- данные ------------------------------------------------------------
    def set_items(self, items: list[WindowInfo], current: int = 0) -> None:
        self.items = items
        self.hover = -1
        self.col_offset = 0
        # Место под звезду резервируем, если она есть хоть у одной строки (ровные столбцы)
        self._star_slot = any(self.mark_provider(it) for it in items)
        self._update_scrollbar()
        self.set_current(current if items else -1, force=True)

    def set_current(self, index: int, force: bool = False) -> None:
        """index = -1 — курсор в строке поиска (ни одна строка не выбрана)."""
        if self.items and index >= 0:
            index = min(index, len(self.items) - 1)
        else:
            index = -1
        changed = index != self.current
        self.current = index
        self._ensure_visible(index)
        self.update()
        if changed or force:
            self.currentChanged.emit(index)

    def current_item(self) -> WindowInfo | None:
        return self.items[self.current] if 0 <= self.current < len(self.items) else None

    # --- навигация ---------------------------------------------------------
    def move(self, kind: str) -> None:
        if not self.items:
            return
        cols, per_col, _scroll = self.layout_info()
        n, i = len(self.items), self.current
        if i < 0:
            # Из строки поиска: вниз — первая строка, вверх — последняя
            if kind in ("down", "next", "right", "pagedown", "home"):
                self.set_current(0)
            elif kind in ("up", "prev", "left", "pageup", "end"):
                self.set_current(n - 1)
            return
        if kind == "down":
            # Движение по кругу через строку поиска
            i = -1 if i >= n - 1 else i + 1
        elif kind == "up":
            i -= 1          # с первой строки — в строку поиска (-1)
        elif kind == "next":       # с переходом по кругу (повтор горячей клавиши)
            i = (i + 1) % n
        elif kind == "prev":
            i = (i - 1) % n
        elif kind == "right":
            i = min(i + per_col, n - 1) if cols > 1 or _scroll else i
        elif kind == "left":
            i = max(i - per_col, 0) if cols > 1 or _scroll else i
        elif kind == "pagedown":
            i += cols * per_col
        elif kind == "pageup":
            i = max(0, i - cols * per_col)
        elif kind == "home":
            i = 0
        elif kind == "end":
            i = n - 1
        self.set_current(i)

    # --- прокрутка ---------------------------------------------------------
    def _max_offset(self) -> int:
        cols, per_col, scroll = self.layout_info()
        if not scroll:
            return 0
        return max(0, math.ceil(len(self.items) / per_col) - cols)

    def _update_scrollbar(self) -> None:
        cols, per_col, scroll = self.layout_info()
        self.scroll.setVisible(scroll)
        self.scroll.blockSignals(True)
        self.scroll.setRange(0, self._max_offset())
        self.scroll.setPageStep(cols)
        self.scroll.setValue(self.col_offset)
        self.scroll.blockSignals(False)
        self._place_scrollbar()

    def _place_scrollbar(self) -> None:
        cols, per_col, scroll = self.layout_info()
        if not scroll:
            return
        fm = QFontMetrics(self._small)
        label_w = fm.horizontalAdvance(t("page.indicator", first=9999, last=9999, total=9999)) + 12
        y = per_col * self.row_h + 3
        self.scroll.setGeometry(label_w, y, max(40, self.width() - label_w), self.SB_H)

    def _on_scroll(self, value: int) -> None:
        self.col_offset = value
        self.hover = -1
        self.update()

    def _ensure_visible(self, index: int) -> None:
        cols, per_col, scroll = self.layout_info()
        if not scroll or index < 0:
            return
        col = index // per_col
        if col < self.col_offset:
            self.col_offset = col
        elif col >= self.col_offset + cols:
            self.col_offset = col - cols + 1
        self.col_offset = max(0, min(self.col_offset, self._max_offset()))
        self.scroll.blockSignals(True)
        self.scroll.setValue(self.col_offset)
        self.scroll.blockSignals(False)

    # --- геометрия строк ---------------------------------------------------
    def _start(self) -> int:
        cols, per_col, scroll = self.layout_info()
        return self.col_offset * per_col if scroll else 0

    def item_rect(self, index: int) -> QRect | None:
        cols, per_col, _ = self.layout_info()
        rel = index - self._start()
        if rel < 0 or rel >= cols * per_col or index >= len(self.items):
            return None
        col, row = divmod(rel, per_col)
        return QRect(col * (self.col_w + self.GAP), row * self.row_h, self.col_w, self.row_h)

    def index_at(self, pos: QPoint) -> int:
        cols, per_col, _ = self.layout_info()
        col = pos.x() // (self.col_w + self.GAP)
        if col < 0 or col >= cols or pos.x() - col * (self.col_w + self.GAP) >= self.col_w:
            return -1
        row = pos.y() // self.row_h
        if row < 0 or row >= per_col:
            return -1
        i = self._start() + col * per_col + row
        return i if i < len(self.items) else -1

    # --- отрисовка ---------------------------------------------------------
    def resizeEvent(self, e):  # noqa: N802
        self._place_scrollbar()
        super().resizeEvent(e)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if not self.items:
            p.setPen(self.theme.text_dim)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       self.empty_text)
            return
        cols, per_col, scroll = self.layout_info()
        start = self._start()
        for i in range(start, min(len(self.items), start + cols * per_col)):
            r = self.item_rect(i)
            if r is not None:
                self._paint_row(p, r, self.items[i], i == self.current, i == self.hover, i - start + 1)
        if scroll:
            last = min(len(self.items), start + cols * per_col)
            p.setFont(self._small)
            p.setPen(self.theme.text_dim)
            p.drawText(QRect(0, per_col * self.row_h, self.scroll.x() - 6, self.SB_H + 6),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       t("page.indicator", first=start + 1, last=last, total=len(self.items)))

    def number_label(self, n: int) -> str:
        """Подпись номера строки на странице ('' — без номера)."""
        if self.numbering == "1-0":
            return str(n % 10) if n <= 10 else ""
        if self.numbering == "01-99":
            return f"{n:02d}" if n <= 99 else ""
        return ""

    def index_for_number(self, n: int) -> int:
        """Номер на странице → индекс строки (-1, если такой строки нет)."""
        cols, per_col, _ = self.layout_info()
        if n < 1 or n > cols * per_col:
            return -1
        i = self._start() + n - 1
        return i if i < len(self.items) else -1

    def _paint_row(self, p: QPainter, r: QRect, it: WindowInfo, selected: bool, hovered: bool,
                   number: int = 0) -> None:
        th = self.theme
        # Окна одной программы — общим оттенком (соседние группы чередуются)
        if it.extra.get("group_size", 1) > 1:
            shade = QColor(th.accent)
            shade.setAlpha(12 if it.extra.get("group", 0) % 2 == 0 else 26)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(shade)
            p.drawRect(r.adjusted(0, 0, 0, 0))
        if selected or hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(th.selection if selected else th.hover)
            p.drawRoundedRect(r.adjusted(0, 1, 0, -1), 6, 6)
        x = r.left() + self.PAD_X
        right = r.right() - self.PAD_X
        not_running = bool(it.extra.get("not_running"))
        # Номер строки
        if self.numbering != "off":
            fm = QFontMetrics(self._small)
            slot = fm.horizontalAdvance("00") + 6
            label = self.number_label(number)
            if label:
                p.setFont(self._small)
                p.setPen(th.accent if selected else th.text_dim)
                p.drawText(QRect(x, r.top(), slot - 6, r.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, label)
            x += slot
        # Галочка множественного выбора
        if self.check_slot:
            if self.checked_provider(it):
                box = QRectF(x, r.center().y() - 7 + 1, 14, 14)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(th.accent)
                p.drawRoundedRect(box, 3, 3)
                pen = QPen(QColor("white"))
                pen.setWidthF(2.0)
                p.setPen(pen)
                p.drawPolyline([QPointF(box.left() + 3, box.center().y()),
                                QPointF(box.left() + 6, box.bottom() - 3.5),
                                QPointF(box.right() - 3, box.top() + 3.5)])
            x += 14 + 6
        if not_running:
            p.setOpacity(0.5)
        # Звезда: жёлтая — избранное, чёрная — исключённое
        if self._star_slot:
            mark = self.mark_provider(it)
            if mark:
                star = 14
                paint_star(p, QRectF(x, r.center().y() - star / 2 + 1, star, star),
                           th.star_fav if mark == "fav" else th.star_excl,
                           QColor(0, 0, 0, 90) if mark == "fav" else
                           (QColor("#5a5a5a") if th.dark else QColor(0, 0, 0, 0)))
            x += 14 + 6
        # Иконка
        pm = self.icon_provider(it)
        if pm is not None and not pm.isNull():
            s = self.icon_size
            p.drawPixmap(QRect(x, r.center().y() - s // 2 + 1, s, s), pm)
        x += self.icon_size + 8
        # Имя exe справа
        if self.show_exe and it.exe_name:
            fm = QFontMetrics(self._small)
            max_w = int(r.width() * 0.35)
            exe = fm.elidedText(it.exe_name, Qt.TextElideMode.ElideMiddle, max_w)
            ew = fm.horizontalAdvance(exe)
            p.setFont(self._small)
            p.setPen(th.text_dim)
            p.drawText(QRect(right - ew, r.top(), ew, r.height()), Qt.AlignmentFlag.AlignVCenter, exe)
            right -= ew + 10
        # Отметки справа налево: число окон, монитор, «не отвечает», щит, свёрнуто / не запущено
        right = self._paint_badges(p, r, it, right, not_running)
        # Заголовок
        fm = QFontMetrics(self.font())
        title = it.title or t("row.untitled")
        avail = max(0, right - x)
        shown = fm.elidedText(title, Qt.TextElideMode.ElideRight, avail)
        p.setFont(self.font())
        hl = it.extra.get("hl") if it.title else None
        if not hl:
            p.setPen(th.text if it.title else th.text_dim)
            p.drawText(QRect(x, r.top(), avail, r.height()), Qt.AlignmentFlag.AlignVCenter, shown)
        else:
            self._paint_highlighted(p, QRect(x, r.top(), avail, r.height()), shown, hl, fm)
        p.setOpacity(1.0)

    def _paint_highlighted(self, p: QPainter, rect: QRect, text: str, hl: set, fm: QFontMetrics) -> None:
        """Заголовок с подсветкой совпавших букв (цвет акцента + подчёркивание)."""
        th = self.theme
        under = QFont(self.font())
        under.setUnderline(True)
        x = rect.left()
        # Разбиваем на отрезки с одинаковым признаком подсветки
        runs, cur, flag = [], "", None
        for i, ch in enumerate(text):
            f = i in hl and not (ch == "…" and i == len(text) - 1)
            if flag is None or f == flag:
                cur += ch
            else:
                runs.append((cur, flag))
                cur = ch
            flag = f
        if cur:
            runs.append((cur, bool(flag)))
        for run, on in runs:
            p.setFont(under if on else self.font())
            p.setPen(th.accent if on else th.text)
            wdt = QFontMetrics(p.font()).horizontalAdvance(run)
            p.drawText(QRect(x, rect.top(), wdt + 2, rect.height()), Qt.AlignmentFlag.AlignVCenter, run)
            x += wdt
            if x > rect.right():
                break
        p.setFont(self.font())

    def _paint_badges(self, p: QPainter, r: QRect, it: WindowInfo, right: int, not_running: bool) -> int:
        th = self.theme
        fm_s = QFontMetrics(self._small)
        cy = r.center().y() + 1
        p.setFont(self._small)

        def text_badge(text: str, color: QColor, boxed: bool) -> None:
            nonlocal right
            tw = fm_s.horizontalAdvance(text)
            bw = tw + (8 if boxed else 0)
            box = QRect(right - bw, cy - fm_s.height() // 2 - 1, bw, fm_s.height() + 2)
            if boxed:
                pen = QPen(color)
                pen.setWidthF(1.0)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(box, 4, 4)
            p.setPen(color)
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            right -= bw + 6

        if not_running:
            text_badge(t("row.not_running"), th.text_dim, False)
            return right - 4
        if it.extra.get("tray"):
            text_badge(t("row.tray_badge"), th.badge, True)
            if it.extra.get("tray_menu"):
                text_badge("☰", th.badge, False)
            if it.extra.get("tray_pin"):
                text_badge("📌", th.badge, False)
            return right - 4
        count = self.count_provider(it)
        if count > 1:
            text_badge(f"×{count}", th.badge, False)
        if it.extra.get("monitors", 1) > 1 and it.extra.get("monitor"):
            text_badge(str(it.extra["monitor"]), th.badge, True)
        if it.extra.get("hung"):
            text_badge("!", th.danger, True)
        if it.extra.get("elevated"):
            self._paint_shield(p, QRectF(right - 12, cy - 7, 12, 14))
            right -= 12 + 6
        if it.minimized:
            bw, by = 12, cy - 1
            pen = QPen(th.badge)
            pen.setWidthF(1.5)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRect(right - bw, by - 6, bw, 12), 2, 2)
            p.drawLine(right - bw + 3, by + 3, right - 3, by + 3)
            right -= bw + 6
        return right - 4

    def _paint_shield(self, p: QPainter, rc: QRectF) -> None:
        """Щит «запущено от администратора»."""
        path = QPainterPath()
        path.moveTo(rc.center().x(), rc.top())
        path.lineTo(rc.right(), rc.top() + rc.height() * 0.22)
        path.cubicTo(rc.right(), rc.top() + rc.height() * 0.7, rc.center().x() + 2, rc.bottom() - 1,
                     rc.center().x(), rc.bottom())
        path.cubicTo(rc.center().x() - 2, rc.bottom() - 1, rc.left(), rc.top() + rc.height() * 0.7,
                     rc.left(), rc.top() + rc.height() * 0.22)
        path.closeSubpath()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#e8a317"))
        p.drawPath(path)
        p.setBrush(QColor("#2f6fd6"))
        half = QPainterPath()
        half.addRect(QRectF(rc.center().x(), rc.top(), rc.width() / 2, rc.height() / 2))
        p.drawPath(path.intersected(half))
        half2 = QPainterPath()
        half2.addRect(QRectF(rc.left(), rc.center().y(), rc.width() / 2, rc.height() / 2))
        p.drawPath(path.intersected(half2))
        p.restore()

    # --- мышь --------------------------------------------------------------
    def mouseMoveEvent(self, e):  # noqa: N802
        i = self.index_at(e.position().toPoint())
        if i != self.hover:
            self.hover = i
            self.update()
            if i >= 0:
                it = self.items[i]
                QToolTip.showText(e.globalPosition().toPoint(), describe(it, count=self.count_provider(it)), self)
            else:
                QToolTip.hideText()

    def leaveEvent(self, _e):  # noqa: N802
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):  # noqa: N802
        i = self.index_at(e.position().toPoint())
        if i < 0:
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self.set_current(i)
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.markToggled.emit(i)
        elif e.button() == Qt.MouseButton.RightButton:
            self.set_current(i)
            self.contextRequested.emit(i, e.globalPosition().toPoint())
        elif e.button() == Qt.MouseButton.MiddleButton:
            self.middleClicked.emit(i)

    def mouseDoubleClickEvent(self, e):  # noqa: N802
        i = self.index_at(e.position().toPoint())
        if i >= 0 and e.button() == Qt.MouseButton.LeftButton:
            self.set_current(i)
            self.activated.emit(i)

    def wheelEvent(self, e):  # noqa: N802
        cols, per_col, scroll = self.layout_info()
        step = -1 if e.angleDelta().y() > 0 else 1
        if scroll:
            self.scroll.setValue(self.scroll.value() + step)
        else:
            self.move("down" if step > 0 else "up")


def paint_star(p: QPainter, rect: QRectF, fill: QColor, outline: QColor) -> None:
    """Пятиконечная звезда, вписанная в rect."""
    import math as _m
    cx, cy = rect.center().x(), rect.center().y() + rect.height() * 0.04
    ro = min(rect.width(), rect.height()) / 2
    ri = ro * 0.45
    path = QPainterPath()
    for k in range(10):
        ang = -_m.pi / 2 + k * _m.pi / 5
        rad = ro if k % 2 == 0 else ri
        pt = QPointF(cx + rad * _m.cos(ang), cy + rad * _m.sin(ang))
        path.moveTo(pt) if k == 0 else path.lineTo(pt)
    path.closeSubpath()
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(fill)
    if outline.alpha():
        pen = QPen(outline)
        pen.setWidthF(1.0)
        p.setPen(pen)
    else:
        p.setPen(Qt.PenStyle.NoPen)
    p.drawPath(path)
    p.restore()


def describe(it: WindowInfo, rich: bool = False, count: int = 1) -> str:
    """Сведения об окне: для всплывающей подсказки и F1."""
    if it.extra.get("not_running"):
        lines = [it.title, it.exe_path, t("row.not_running")]
    else:
        state = []
        if it.minimized:
            state.append(t("row.minimized"))
        if it.extra.get("hung"):
            state.append(t("row.hung"))
        if it.extra.get("elevated"):
            state.append(t("row.elevated"))
        lines = [it.title or t("row.untitled"), it.exe_path or it.exe_name,
                 f"PID {it.pid}" + (f" · {t('row.monitor', n=it.extra['monitor'])}"
                                    if it.extra.get("monitor") else "")]
        lines.append(", ".join(state) if state else t("row.normal"))
        if count > 1:
            lines.append(t("row.windows", n=count))
    if not rich:
        return "\n".join(lines)
    import html
    head, *rest = [html.escape(x) for x in lines]
    return f"<b>{head}</b><br>" + "<br>".join(rest)
