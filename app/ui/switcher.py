# -*- coding: utf-8 -*-
"""Главное всплывающее меню переключения окон."""
from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from .. import keys, winapi
from ..config import Config
from ..i18n import t
from ..model import OrderTracker, filter_items, sort_items
from ..preview import PreviewManager
from ..theme import Theme
from ..winapi.types import WindowInfo
from .grid import WindowGrid
from .hints import HintBar, build_hints

log = logging.getLogger("ayda.switcher")

MARGIN = 10
SPACING = 8


class Switcher(QWidget):
    notify = Signal(str)   # короткое сообщение пользователю (через трей)

    def __init__(self, config: Config, theme: Theme):
        super().__init__(None)
        self.config = config
        self.theme = theme
        self.tracker = OrderTracker()
        self.all_items: list[WindowInfo] = []
        self.prev_foreground = 0
        self._anchor_top: int | None = None
        self._switching = False
        self._session = 0  # номер открытия меню (защита от запоздалых событий)
        self._icons: dict[int, QPixmap] = {}
        self._dpr = 1.0

        self.setWindowTitle("AydaAltTab")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

        ap = config.get("appearance")
        self.ui_font = QFont(ap["font_family"], max(6, int(ap["font_size"])))
        icon_size = max(12, min(64, int(ap["icon_size"])))
        self._local_keys: dict = {}
        self.preview = PreviewManager(self._menu_hwnd, self)

        self.hints = HintBar(theme, self.ui_font, self)
        self.hints.clicked.connect(self._on_hint_clicked)
        self.search = QLineEdit(self)
        self.search.setFont(self.ui_font)
        self.search.setPlaceholderText(t("search.placeholder"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)
        self.search.installEventFilter(self)
        self.grid = WindowGrid(theme, self.ui_font, icon_size, bool(ap["show_exe"]),
                               self._icon_for, self)
        self.grid.activated.connect(lambda _i: self.activate_current())
        self.grid.middleClicked.connect(self._close_index)
        self.grid.currentChanged.connect(self._on_current_changed)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        lay.setSpacing(SPACING)
        lay.addWidget(self.hints)
        lay.addWidget(self.search)
        lay.addWidget(self.grid, 1)
        self.apply_config(theme)

    # --- настройки ---------------------------------------------------------
    def apply_config(self, theme: Theme | None = None) -> None:
        """Применяет настройки на лету (после правки setting.json)."""
        ap = self.config.get("appearance")
        bh = self.config.get("behavior")
        self.ui_font = QFont(ap["font_family"], max(6, int(ap["font_size"])))
        self.hints.set_font(self.ui_font)
        self.search.setFont(self.ui_font)
        self.grid.set_font(self.ui_font)
        self.grid.icon_size = max(12, min(64, int(ap["icon_size"])))
        self.grid.show_exe = bool(ap["show_exe"])
        self.search.setPlaceholderText(t("search.placeholder"))
        self._icons.clear()
        self._local_keys = keys.build_local_map(self.config.get("hotkeys"))
        self.preview.delay_ms = max(0, min(5000, int(bh["preview_delay_ms"])))
        self.preview.skip_fullscreen = bool(bh["preview_skip_fullscreen"])
        self.preview.restore_minimized = bool(bh["preview_restore_minimized"])
        self.apply_theme(theme or self.theme)

    # --- оформление --------------------------------------------------------
    def apply_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.hints.theme = theme
        self.grid.theme = theme
        self.hints.set_hints(build_hints(self.config.get("hotkeys"), theme))
        hint_mode = self.config.get("appearance.hints")
        self.hints.setVisible(hint_mode != "hidden")
        th = theme
        self.search.setStyleSheet(
            f"QLineEdit {{ background: {th.search_bg.name()}; color: {th.text.name()};"
            f" border: 1px solid {th.search_border.name()}; border-radius: 6px; padding: 4px 8px;"
            f" selection-background-color: {th.accent.name()}; }}"
            f"QLineEdit:focus {{ border: 1px solid {th.accent.name()}; }}")
        self.grid.scroll.setStyleSheet(
            f"QScrollBar:horizontal {{ background: transparent; height: 10px; }}"
            f"QScrollBar::handle:horizontal {{ background: {th.badge.name()}; border-radius: 4px;"
            f" min-width: 24px; margin: 2px; }}"
            f"QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; }}"
            f"QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}")
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), self.theme.bg)
        pen = QPen(self.theme.border)
        pen.setWidth(1)
        p.setPen(pen)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    # --- иконки ------------------------------------------------------------
    def _icon_for(self, it: WindowInfo) -> QPixmap:
        pm = self._icons.get(it.hwnd)
        if pm is not None:
            return pm
        size = self.grid.icon_size
        img = None
        try:
            img = winapi.window_icon(it.hwnd, it.exe_path, int(size * self._dpr))
        except Exception as e:  # иконка не критична
            log.debug("Иконка %s: %s", it.hwnd, e)
        if img is not None and not img.isNull():
            px = int(size * self._dpr)
            pm = QPixmap.fromImage(img.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        else:
            pm = self._fallback_icon(int(size * self._dpr))
        pm.setDevicePixelRatio(self._dpr)
        self._icons[it.hwnd] = pm
        return pm

    def _fallback_icon(self, px: int) -> QPixmap:
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(self.theme.badge, max(1.0, px / 16)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        m = px * 0.12
        p.drawRoundedRect(QRect(int(m), int(m), int(px - 2 * m), int(px - 2 * m)), px / 8, px / 8)
        p.drawLine(int(m), int(px * 0.34), int(px - m), int(px * 0.34))
        p.end()
        return pm

    def _menu_hwnd(self) -> int:
        return int(self.winId()) if self.isVisible() else 0

    def _on_current_changed(self, index: int) -> None:
        it = self.grid.current_item()
        if self.isVisible() and it is not None:
            self.preview.schedule(it.hwnd)

    # --- открытие / закрытие -----------------------------------------------
    def toggle_or_step(self, back: bool = False) -> None:
        """Горячая клавиша: открыть меню, а если уже открыто — следующая/предыдущая строка."""
        if self.isVisible():
            self.grid.move("prev" if back else "next")
            return
        self.open_menu(back)

    def open_menu(self, back: bool = False) -> None:
        self._session += 1
        self.prev_foreground = winapi.foreground_window()
        # Текущее активное окно и так наверху — его не поднимаем
        self.preview.begin(skip_hwnds={self.prev_foreground})
        screen = self._target_screen()
        self._dpr = screen.devicePixelRatio()
        self._icons.clear()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.reload(select_hwnd=self.prev_foreground)
        if back and self.grid.items:
            self.grid.move("prev")
        self._anchor_top = None
        self.update_geometry(screen, recenter=True)
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self._on_current_changed(self.grid.current)
        if winapi.IS_WINDOWS:
            hwnd = int(self.winId())
            winapi.set_round_corners(hwnd)
            QTimer.singleShot(0, lambda: winapi.foreground_window() == hwnd
                              or winapi.force_foreground(hwnd, restore=False))

    def dismiss(self, restore_focus: bool) -> None:
        if not self.isVisible():
            return
        self.preview.end_cancel()
        self.hide()
        if restore_focus and self.prev_foreground and winapi.is_window(self.prev_foreground):
            winapi.force_foreground(self.prev_foreground, restore=False)

    def activate_current(self) -> None:
        it = self.grid.current_item()
        if it is None:
            return
        self._switching = True
        try:
            self.preview.end_commit(it.hwnd)
            # Пока меню активно, Windows разрешает нам передать фокус другому окну
            ok = winapi.force_foreground(it.hwnd, restore=True)
            self.hide()
        finally:
            self._switching = False
        # Некоторые программы «отбирают» фокус обратно — проверяем и повторяем один раз
        QTimer.singleShot(150, lambda: self._verify_activation(it, ok))

    def _verify_activation(self, it: WindowInfo, first_ok: bool) -> None:
        if not winapi.is_window(it.hwnd) or winapi.foreground_window() == it.hwnd:
            return
        if winapi.force_foreground(it.hwnd, restore=True):
            return
        log.warning("Окно %s (%s) не активировано, первая попытка: %s", it.hwnd, it.exe_name, first_ok)
        key = "error.activate_elevated" if it.access_denied else "error.activate_failed"
        self.notify.emit(t(key, title=it.title))

    def hideEvent(self, event):  # noqa: N802
        # Страховка: при любом скрытии меню окна возвращаются на место
        self.preview.end_cancel()
        super().hideEvent(event)

    # --- данные ------------------------------------------------------------
    def reload(self, select_hwnd: int = 0) -> None:
        bh = self.config.get("behavior")
        try:
            items = winapi.enumerate_windows(bool(bh["show_minimized"]), bool(bh["show_untitled"]))
        except Exception:
            log.exception("Ошибка перечисления окон")
            items = []
        self.tracker.update(items)
        self.all_items = sort_items(items, bh["sort_mode"], self.tracker)
        self._apply_filter(select_hwnd=select_hwnd)

    def _apply_filter(self, select_hwnd: int = 0, keep_index: int | None = None) -> None:
        query = self.search.text()
        items = filter_items(self.all_items, query)
        if not self.all_items:
            self.grid.empty_text = t("empty.no_windows")
        elif query.strip():
            self.grid.empty_text = t("empty.no_match")
        else:
            self.grid.empty_text = t("empty.no_windows")
        idx = 0
        if select_hwnd:
            idx = next((i for i, it in enumerate(items) if it.hwnd == select_hwnd), 0)
        elif keep_index is not None:
            idx = keep_index
        self.grid.set_items(items, idx)

    def _on_search(self, _text: str) -> None:
        cur = self.grid.current_item()
        self._apply_filter(select_hwnd=cur.hwnd if cur else 0)
        if self.isVisible():
            self.update_geometry(self.screen(), recenter=False)

    def _close_index(self, index: int) -> None:
        if not (0 <= index < len(self.grid.items)):
            return
        it = self.grid.items[index]
        winapi.close_window(it.hwnd)
        # Даём приложению время закрыться и обновляем список, оставаясь на той же позиции
        QTimer.singleShot(350, lambda: self._refresh_keep(index))

    def _refresh_keep(self, index: int) -> None:
        if not self.isVisible():
            return
        bh = self.config.get("behavior")
        items = winapi.enumerate_windows(bool(bh["show_minimized"]), bool(bh["show_untitled"]))
        self.tracker.update(items)
        self.all_items = sort_items(items, bh["sort_mode"], self.tracker)
        self._apply_filter(keep_index=index)
        self.update_geometry(self.screen(), recenter=False)

    # --- геометрия ---------------------------------------------------------
    def _target_screen(self):
        mode = self.config.get("behavior.screen")
        if mode == "primary":
            return QGuiApplication.primaryScreen()
        return QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()

    def update_geometry(self, screen, recenter: bool) -> None:
        ap = self.config.get("appearance")
        avail = screen.availableGeometry()
        full = screen.geometry()
        col_w = max(200, int(full.width() * max(10, min(50, ap["column_width_percent"])) / 100))
        max_h = int(avail.height() * max(30, min(100, ap["max_height_percent"])) / 100)
        self.grid.col_w = col_w

        search_h = QFontMetrics(self.ui_font).height() + 14
        self.search.setFixedHeight(search_h)

        def chrome_for(width: int) -> int:
            hints_h = self.hints.height_for(width) if not self.hints.isHidden() else 0
            self.hints.setFixedHeight(hints_h)
            return 2 * MARGIN + (hints_h + SPACING if hints_h else 0) + search_h + SPACING

        n = len(self.grid.items)
        row_h = self.grid.row_h
        user_rows = int(ap["max_rows_per_column"])
        # Ширина зависит от числа столбцов, а высота подсказок — от ширины: считаем в два прохода
        rows = 1
        for cols_guess in (1, 2):
            width = cols_guess * col_w + (cols_guess - 1) * WindowGrid.GAP
            chrome = chrome_for(width)
            rows = max(1, (max_h - chrome) // row_h)
            if self.grid.needs_scroll(n, rows):
                rows = max(1, (max_h - chrome - WindowGrid.SB_H - 6) // row_h)
            if user_rows > 0:
                rows = min(rows, user_rows)
            self.grid.max_rows = rows
            cols, _, _ = self.grid.layout_info()
            if cols == cols_guess:
                break
        content = self.grid.content_size()
        chrome = chrome_for(content.width())
        w = content.width() + 2 * MARGIN
        h = min(chrome + content.height(), max(max_h, chrome + row_h))
        self.grid._update_scrollbar()

        x = avail.left() + (avail.width() - w) // 2
        if recenter or self._anchor_top is None:
            y = avail.top() + (avail.height() - h) // 2
            self._anchor_top = y
        else:
            y = self._anchor_top
        y = max(avail.top(), min(y, avail.bottom() - h))
        self.setGeometry(QRect(x, y, w, h))

    # --- клавиатура --------------------------------------------------------
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is self.search and event.type() == QEvent.Type.KeyPress:
            return self._handle_key(event)
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):  # noqa: N802
        if not self._handle_key(event):
            super().keyPressEvent(event)

    def _handle_key(self, event) -> bool:
        key = event.key()
        mods = event.modifiers()
        K = Qt.Key
        nav = {K.Key_Down: "down", K.Key_Up: "up", K.Key_PageDown: "pagedown",
               K.Key_PageUp: "pageup"}
        if key in nav:
            self.grid.move(nav[key])
            return True
        if key in (K.Key_Left, K.Key_Right):
            cols, _, scroll = self.grid.layout_info()
            # В одном столбце стрелки двигают курсор в строке поиска
            if cols > 1 or scroll:
                self.grid.move("left" if key == K.Key_Left else "right")
                return True
            return False
        if key in (K.Key_Home, K.Key_End) and (not self.search.text() or mods & Qt.KeyboardModifier.ControlModifier):
            self.grid.move("home" if key == K.Key_Home else "end")
            return True
        if key in (K.Key_Return, K.Key_Enter):
            self.activate_current()
            return True
        if key == K.Key_Escape:
            if self.search.text():
                self.search.clear()
            else:
                self.dismiss(restore_focus=True)
            return True
        if key == K.Key_Tab:
            self.grid.move("next" if not mods & Qt.KeyboardModifier.ShiftModifier else "prev")
            return True
        action = keys.lookup(self._local_keys, event)
        if action:
            self.run_action(action)
            return True
        if K.Key_F1 <= key <= K.Key_F12:
            return True  # свободные F-клавиши не должны попадать в поиск
        return False

    def run_action(self, action: str) -> None:
        """Действие из строки подсказок / клавиши. Реализуются по этапам M4–M9."""
        log.debug("Действие %s", action)
        self.notify.emit(t("msg.not_implemented"))

    def _on_hint_clicked(self, action: str) -> None:
        self.run_action(action)
        self.search.setFocus()

    # --- фокус -------------------------------------------------------------
    def changeEvent(self, event):  # noqa: N802
        if event.type() == QEvent.Type.ActivationChange and self.isVisible():
            if not self.isActiveWindow() and not self._switching \
                    and self.config.get("behavior.close_on_focus_loss"):
                session = self._session
                QTimer.singleShot(0, lambda: self._dismiss_if_inactive(session))
        super().changeEvent(event)

    def _dismiss_if_inactive(self, session: int) -> None:
        if session == self._session and self.isVisible() and not self.isActiveWindow():
            self.dismiss(restore_focus=False)
