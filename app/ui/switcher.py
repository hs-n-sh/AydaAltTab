# -*- coding: utf-8 -*-
"""Главное всплывающее меню переключения окон."""
from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen, QPixmap
import datetime
import ntpath

from PySide6.QtCore import QPoint, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QLabel, QLineEdit, QMenu, QToolTip, QVBoxLayout, QWidget

from .. import actions, keys, paths, winapi
from ..config import Config, read_json, write_json_atomic
from ..i18n import t
from ..model import OrderTracker, next_sort_mode, sort_items
from ..search import filter_items
from ..preview import PreviewManager
from ..rules import compile_rules
from ..store import AppEntry, AppList
from ..theme import Theme
from ..winapi.types import WindowInfo
from .confirm import ConfirmDialog
from .help import HelpDialog
from .grid import WindowGrid, describe
from .hints import HintBar, build_hints
from .sidepane import SidePane

log = logging.getLogger("ayda.switcher")

MARGIN = 10
SPACING = 8


FILTER_FAVORITES = "favorites"
FILTER_EXCLUDED = "excluded"
FILTER_TRAY = "tray"


class Switcher(QWidget):
    notify = Signal(str)   # короткое сообщение пользователю (через трей)
    save_config = Signal()  # меню изменило настройки (например, сортировку) — сохранить файл
    settings_requested = Signal()
    passthrough_changed = Signal(bool)
    profile_restore = Signal(str)       # восстановить профиль (выполняет AppController)  # Ctrl+F12: меню пропускает ввод в окно под ним

    def __init__(self, config: Config, theme: Theme):
        super().__init__(None)
        self.config = config
        self.theme = theme
        self.tracker = OrderTracker()
        self._hints_shown = True        # строка подсказок в этом открытии меню (F12)
        self.favorites = AppList(paths.FAVORITES_FILE)
        self.favorites.load()
        self.excluded = AppList(paths.EXCLUDED_FILE)
        self.excluded.load()
        self.tray_pinned = AppList(paths.TRAY_PINNED_FILE)   # программы трея в общем списке
        self.tray_pinned.load()
        self.tray_menu = AppList(paths.TRAY_MENU_FILE)       # Enter — меню значка в трее
        self.tray_menu.load()
        self.tray_items: list[WindowInfo] = []   # программы, спрятанные в трей
        self.side: SidePane | None = None        # панель миниатюры (режим «меню сбоку»)
        self.filter_mode: str | None = None
        self.marked: set[int] = set()   # hwnd отмеченных строк
        self._modal = False             # открыто окно подтверждения — не закрываться по потере фокуса
        self.all_items: list[WindowInfo] = []
        self.prev_foreground = 0
        self._anchor_top: int | None = None
        self._switching = False
        self._session = 0  # номер открытия меню (защита от запоздалых событий)
        self._icons: dict[int, QPixmap] = {}
        self._dpr = 1.0
        self.passthrough = False        # режим Ctrl+F12
        self._digits = ""               # первая цифра номера в режиме 01–99 (ждём вторую)
        self.workspaces = None          # WorkspaceManager (задаёт AppController)
        self.hold_active = False        # режим удержания: ждём отпускания модификатора
        self._translucent = False       # режим F11 (не запоминается)
        self._backdrop = "none"         # фон меню из настроек
        self._backdrop_on = False       # фон включён на окне (размытие / Acrylic / Mica)
        self._backdrop_pending = False  # смена фона ждёт скрытия меню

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
        # Индикатор режима справа в строке поиска: сортировка и фильтр
        self.status = QLabel(self.search)
        self.status.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.grid = WindowGrid(theme, self.ui_font, icon_size, bool(ap["show_exe"]),
                               self._icon_for, self)
        self.grid.activated.connect(lambda _i: self.activate_current())
        self.grid.middleClicked.connect(self._close_index)
        self.grid.currentChanged.connect(self._on_current_changed)
        self.grid.mark_provider = self._mark_of
        self.grid.checked_provider = lambda it: it.hwnd in self.marked
        self.grid.markToggled.connect(self._toggle_mark_index)
        self.grid.count_provider = lambda it: self._app_counts.get(it.app_id, 1)
        self.grid.contextRequested.connect(self._context_at)
        self._app_counts: dict[str, int] = {}
        # Сведения об окне (F1): подсказка рядом с меню, едет за курсором
        self.info = QLabel(None)
        self.info.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.info.setTextFormat(Qt.TextFormat.RichText)
        self.info.setWordWrap(True)
        self.info.setMargin(10)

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
        self._update_placeholder()
        self._icons.clear()
        self._local_keys = keys.build_local_map(self.config.get("hotkeys"))
        self._rules = compile_rules(self.config.get("exclusion_rules"))
        self.preview.delay_ms = max(0, min(5000, int(bh["preview_delay_ms"])))
        self.preview.skip_fullscreen = bool(bh["preview_skip_fullscreen"])
        self.preview.restore_minimized = bool(bh["preview_restore_minimized"])
        # В режиме «меню сбоку» — всегда один столбец
        self.grid.max_columns = 1 if int(ap.get("columns", 2)) == 1 or self._side_mode() else 2
        numbering = bh.get("row_numbering", "off")
        self.grid.numbering = numbering if numbering in ("off", "1-0", "01-99") else "off"
        self._clear_digits()
        if self.side is not None:
            self.side.setFont(self.ui_font)
            if not self._side_mode():
                self._hide_side()
        self.apply_theme(theme or self.theme)
        self._set_backdrop_mode(str(ap.get("backdrop", "none")))

    # --- фон: размытие / Acrylic / Mica ----------------------------------------
    def _set_backdrop_mode(self, mode: str) -> None:
        if mode not in ("none", "blur", "acrylic", "mica"):
            mode = "none"
        if mode == self._backdrop and not self._backdrop_pending:
            return
        self._backdrop = mode
        if self.isVisible():
            self._backdrop_pending = True  # применится после закрытия меню
            return
        self._backdrop_pending = False
        want = mode != "none" and winapi.IS_WINDOWS
        if want != self.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, want)
            # Прозрачный фон задаётся при создании окна — пересоздаём его
            if self.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
                self.destroy()
                self.create()
        self._backdrop_on = False

    def _apply_backdrop(self) -> None:
        """После показа окна: включить выбранный фон (Windows)."""
        if not winapi.IS_WINDOWS or self._backdrop == "none":
            self._backdrop_on = False
            return
        tint = QColor(self.theme.bg)
        tint.setAlpha(int(255 * self._backdrop_density()))
        try:
            actual = winapi.set_backdrop(int(self.winId()), self._backdrop, tint.rgba(), self.theme.dark)
        except Exception:
            log.exception("Фон меню %s", self._backdrop)
            actual = "none"
        self._backdrop_on = actual != "none"
        log.debug("Фон меню: %s (запрошен %s)", actual, self._backdrop)
        self.update()

    def _backdrop_density(self) -> float:
        return max(0, min(100, int(self.config.get("appearance.backdrop_opacity")))) / 100

    # --- оформление --------------------------------------------------------
    def apply_theme(self, theme: Theme) -> None:
        if self.side is not None:
            self.side.theme = theme
            self.side.update()
        self.theme = theme
        self.hints.theme = theme
        self.grid.theme = theme
        self.hints.set_hints(build_hints(self.config.get("hotkeys"), theme))
        self.hints.setVisible(self._hints_shown)
        self._update_placeholder()
        th = theme
        self.search.setStyleSheet(
            f"QLineEdit {{ background: {th.search_bg.name()}; color: {th.text.name()};"
            f" border: 1px solid {th.search_border.name()}; border-radius: 6px; padding: 4px 8px;"
            f" selection-background-color: {th.accent.name()}; }}"
            f"QLineEdit:focus {{ border: 1px solid {th.accent.name()}; }}"
            # Курсор в строке поиска (ни одна строка не выбрана) — рамка заметнее
            f"QLineEdit[onsearch=\"true\"] {{ border: 2px solid {th.accent.name()}; padding: 3px 7px; }}")
        self.status.setStyleSheet(f"color: {th.text_dim.name()}; background: transparent;")
        self.info.setStyleSheet(f"QLabel {{ background: {th.search_bg.name()}; color: {th.text.name()};"
                                f" border: 1px solid {th.border.name()}; }}")
        self.info.setFont(self.ui_font)
        self.grid.scroll.setStyleSheet(
            f"QScrollBar:horizontal {{ background: transparent; height: 10px; }}"
            f"QScrollBar::handle:horizontal {{ background: {th.badge.name()}; border-radius: 4px;"
            f" min-width: 24px; margin: 2px; }}"
            f"QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; }}"
            f"QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}")
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        bg = QColor(self.theme.bg)
        if self.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            if self._backdrop_on and self._backdrop == "mica":
                bg = QColor(0, 0, 0, 0)  # Mica рисует сама система
            elif self._backdrop_on:
                # Цвет подложки уже задан системному размытию — сверху лишь лёгкий слой
                bg.setAlpha(int(255 * self._backdrop_density() / 3))
        p.fillRect(self.rect(), bg)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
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
            if it.extra.get("not_running"):
                img = winapi.app_icon(it.exe_path, int(size * self._dpr))
            else:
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
        # Подсказка мыши относится к строке под мышью — при смене курсора убираем её
        QToolTip.hideText()
        on_search = index < 0
        if bool(self.search.property("onsearch")) != on_search:
            self.search.setProperty("onsearch", on_search)
            self.search.style().unpolish(self.search)
            self.search.style().polish(self.search)
        it = self.grid.current_item()
        if self.isVisible():
            if self._side_mode():
                if self.side is not None:
                    self.side.show_item(it)
            elif it is None or it.hwnd <= 0 or it.extra.get("tray"):
                self.preview.schedule(0)
            else:
                self.preview.schedule(it.hwnd)
        if self.info.isVisible():
            self._show_info()

    # --- режим «меню сбоку» ---------------------------------------------------
    def _side_mode(self) -> bool:
        return self.config.get("behavior.menu_mode") == "side"

    def _ensure_side(self) -> SidePane:
        if self.side is None:
            self.side = SidePane(self.theme, self.ui_font, self._icon_for)
        return self.side

    def _place_side(self, screen) -> None:
        """Панель миниатюры занимает часть экрана по другую сторону от меню."""
        if not self._side_mode() or self.passthrough:
            self._hide_side()
            return
        pane = self._ensure_side()
        avail = screen.availableGeometry()
        g = self.geometry()
        gap = 12
        if self.config.get("behavior.side_position") == "left":
            left, right = g.right() + 1 + gap, avail.right() - gap
        else:
            left, right = avail.left() + gap, g.left() - 1 - gap
        if right - left < 200:
            self._hide_side()
            return
        pane.setGeometry(QRect(left, avail.top() + gap, right - left + 1, avail.height() - 2 * gap))
        if not pane.isVisible():
            pane.show()
            if winapi.IS_WINDOWS:
                winapi.set_topmost(int(pane.winId()), True)
        pane.show_item(self.grid.current_item())

    def _hide_side(self) -> None:
        if self.side is not None and self.side.isVisible():
            self.side.hide()

    # --- открытие / закрытие -----------------------------------------------
    def toggle_or_step(self, back: bool = False) -> None:
        """Горячая клавиша: открыть меню, а если уже открыто — следующая/предыдущая строка."""
        if self.passthrough:
            self.leave_passthrough()
            return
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
        # При каждом открытии фильтр сброшен, сортировка сохраняется
        self.filter_mode = None
        self.marked.clear()
        self._translucent = False
        self.setWindowOpacity(1.0)
        # Строка подсказок: всегда или только после F12 в этом открытии
        self._hints_shown = bool(self.config.get("appearance.show_hints"))
        self.hints.setVisible(self._hints_shown)
        self._update_placeholder()
        if back:
            self.reload(select_hwnd=self.prev_foreground)
            if self.grid.items:
                self.grid.move("prev")
        else:
            # Курсор — на предыдущем приложении (окно, активное до текущего)
            self.reload()
            self.grid.set_current(self._previous_index(), force=True)
        self._anchor_top = None
        self.update_geometry(screen, recenter=True)
        self._place_side(screen)
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self._on_current_changed(self.grid.current)
        if winapi.IS_WINDOWS:
            hwnd = int(self.winId())
            winapi.set_round_corners(hwnd)
            self._apply_backdrop()
            QTimer.singleShot(0, lambda: winapi.foreground_window() == hwnd
                              or winapi.force_foreground(hwnd, restore=False))

    def _previous_index(self) -> int:
        """Строка окна, бывшего активным перед текущим (ближайшее в z-порядке)."""
        best, best_z = -1, None
        for i, it in enumerate(self.grid.items):
            if it.hwnd <= 0 or it.hwnd == self.prev_foreground:
                continue
            if best_z is None or it.zorder < best_z:
                best, best_z = i, it.zorder
        if best >= 0:
            return best
        cur = next((i for i, it in enumerate(self.grid.items) if it.hwnd == self.prev_foreground), 0)
        return cur if self.grid.items else -1

    def _update_placeholder(self) -> None:
        key = self.config.get("hotkeys.toggle_hints") or ""
        text = t("search.placeholder")
        if key:
            text = t("search.placeholder_hints", key=key) + text
        self.search.setPlaceholderText(text)

    def toggle_hints(self) -> None:
        """F12: показать / скрыть строку подсказок (до следующего открытия меню)."""
        self._hints_shown = not self._hints_shown
        self.hints.setVisible(self._hints_shown)
        self._update_placeholder()
        if self.isVisible():
            # Высота меню изменилась — центрируем заново
            self.update_geometry(self.screen(), recenter=True)

    def dismiss(self, restore_focus: bool) -> None:
        if not self.isVisible():
            return
        self.preview.end_cancel()
        self.hide()
        if restore_focus and self.prev_foreground and winapi.is_window(self.prev_foreground):
            winapi.force_foreground(self.prev_foreground, restore=False)

    def activate_current(self) -> None:
        if self.grid.current < 0 and self.grid.items:
            # Enter в строке поиска — первая найденная строка
            self.grid.set_current(0)
        it = self.grid.current_item()
        if it is None:
            return
        if it.extra.get("not_running"):
            self._launch(it)
            return
        if it.extra.get("tray"):
            self._activate_tray(it)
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

    def _launch(self, it: WindowInfo) -> None:
        entry: AppEntry = it.extra["entry"]
        self.preview.end_cancel()
        if winapi.launch(entry.exe_path, entry.aumid, entry.args):
            self.hide()
        else:
            self.notify.emit(t("error.launch_failed", name=entry.name or entry.exe_name))

    # --- программы из трея -------------------------------------------------
    @staticmethod
    def _tray_names(it: WindowInfo) -> list[str]:
        """Чем значок может быть подписан: подсказки из реестра, описание exe, заголовок, имя exe."""
        names: list[str] = []
        try:
            names += winapi.tray_tooltips(it.exe_path)
            names += winapi.program_names(it.exe_path) if it.exe_path else []
        except Exception:
            log.exception("Подсказки значка %s", it.exe_name)
        names += [it.title or "", ntpath.splitext(ntpath.basename(it.exe_path or it.exe_name))[0]]
        out: list[str] = []
        for n in names:
            if n and n not in out:
                out.append(n)
        return out

    def _activate_tray(self, it: WindowInfo) -> None:
        """Enter на программе из трея: меню значка (если отмечено Alt+F6) или показать окно."""
        self.preview.end_cancel()
        self.hide()
        if it.app_id in self.tray_menu:
            self._open_tray_menu(it, overflow_tried=False)
            return
        if winapi.show_hidden_window(it.hwnd):
            winapi.force_foreground(it.hwnd, restore=True)
            return
        # Окно не показалось — запускаем программу: обычно она сама показывает своё окно
        log.info("Окно %s (%s) из трея не показалось — запуск exe", it.hwnd, it.exe_name)
        if not it.exe_path or not winapi.launch(it.exe_path, "", ""):
            self.notify.emit(t("error.launch_failed", name=it.title or it.exe_name))

    def _open_tray_menu(self, it: WindowInfo, overflow_tried: bool) -> None:
        entry = next((e for e in self.tray_menu.entries() if e.id.lower() == it.app_id), None)
        tip = entry.tip if entry else ""
        try:
            rect = winapi.find_tray_icon(tip, self._tray_names(it))
        except Exception:
            log.exception("Поиск значка в трее")
            rect = None
        if rect is not None:
            winapi.click_at(rect, right=True)
            return
        if not overflow_tried:
            # Значок может быть в скрытой области — раскрываем её и ищем ещё раз
            try:
                opened = winapi.open_overflow()
            except Exception:
                log.exception("Не открылась скрытая область трея")
                opened = False
            if opened:
                QTimer.singleShot(400, lambda: self._open_tray_menu(it, overflow_tried=True))
                return
        try:
            log.warning("Значок %s (подсказка %r, имена %s) в трее не найден. Кнопки трея: %s",
                        it.exe_name, tip, self._tray_names(it), winapi.tray_button_names())
        except Exception:
            log.exception("Список кнопок трея")
        self.notify.emit(t("msg.tray_icon_not_found", name=it.title or it.exe_name,
                           key=self.config.get("hotkeys.tray_menu") or "Alt+F6"))

    def _tray_entry(self, it: WindowInfo) -> AppEntry:
        return AppEntry(id=it.app_id, exe_path=it.exe_path, name=it.title)

    def _choose_tray_tip(self, it: WindowInfo) -> str:
        """Подсказка значка программы: из реестра Windows, а если её нет — выбор из списка значков."""
        try:
            tips = winapi.tray_tooltips(it.exe_path)
        except Exception:
            log.exception("Подсказки значка из реестра")
            tips = []
        if tips:
            return tips[0].split("\n", 1)[0]
        try:
            choices = winapi.tray_icon_choices()
        except Exception:
            log.exception("Список значков трея")
            choices = []
        if not choices:
            return ""
        menu = QMenu(self)
        menu.setFont(self.ui_font)
        head = menu.addAction(t("tray.pick_icon", name=it.title or it.exe_name))
        head.setEnabled(False)
        menu.addSeparator()
        picked: list[str] = []
        for c in choices:
            menu.addAction(c).triggered.connect(lambda _c=False, v=c: picked.append(v))
        r = self.grid.item_rect(self.grid.current) if self.grid.current >= 0 else None
        pos = self.grid.mapToGlobal(QPoint(r.left() + 40, r.bottom())) if r is not None \
            else self.search.mapToGlobal(QPoint(0, self.search.height()))
        self._modal = True
        try:
            menu.exec(pos)
        finally:
            self._modal = False
        if self.isVisible():
            self.activateWindow()
            self.search.setFocus()
        return picked[0] if picked else ""

    def toggle_tray_mark(self, target: AppList) -> None:
        """Ctrl+F6 / Alt+F6: отметка программы трея (повторное нажатие снимает)."""
        it = self.grid.current_item()
        if it is None or not it.extra.get("tray"):
            self.notify.emit(t("msg.not_tray", key=self.config.get("hotkeys.filter_tray") or "F6"))
            return
        name = it.title or it.exe_name
        pinned = target is self.tray_pinned
        if it.app_id in target:
            target.remove(it.app_id)
            self.notify.emit(t("msg.tray_unpinned" if pinned else "msg.tray_menu_off", name=name))
        elif pinned:
            target.add(self._tray_entry(it))
            self.notify.emit(t("msg.tray_pinned", name=name))
        else:
            entry = self._tray_entry(it)
            entry.tip = self._choose_tray_tip(it)
            target.add(entry)
            if entry.tip:
                self.notify.emit(t("msg.tray_menu_tip", name=name, tip=entry.tip))
            else:
                self.notify.emit(t("msg.tray_menu_on", name=name))
        for x in self.tray_items:
            x.extra["tray_pin"] = x.app_id in self.tray_pinned
            x.extra["tray_menu"] = x.app_id in self.tray_menu
        self._refilter(keep_hwnd=it.hwnd)

    def hold_released(self) -> None:
        """Отпущен модификатор (режим удержания или Alt+Tab) — переключиться на выбранное окно."""
        if not self.hold_active:
            return
        self.hold_active = False
        if self.isVisible() and not self._modal and not self.passthrough:
            self.activate_current()

    def hideEvent(self, event):  # noqa: N802
        self.hold_active = False
        # Страховка: при любом скрытии меню окна возвращаются на место
        self.preview.end_cancel()
        self.info.hide()
        self._hide_side()
        if self.passthrough:
            self._passthrough_off()
        super().hideEvent(event)
        if self._backdrop_pending:
            QTimer.singleShot(0, lambda: self._set_backdrop_mode(self._backdrop))

    # --- данные ------------------------------------------------------------
    def _collect(self) -> None:
        bh = self.config.get("behavior")
        try:
            items = winapi.enumerate_windows(bool(bh["show_minimized"]), bool(bh["show_untitled"]))
        except Exception:
            log.exception("Ошибка перечисления окон")
            items = []
        self.tracker.update(items)
        self.all_items = sort_items(items, bh["sort_mode"], self.tracker)
        self._collect_tray()

    def _collect_tray(self) -> None:
        """Программы в трее ищем, только когда они нужны: открыт список F6 или есть отмеченные."""
        self.tray_items = []
        if self.filter_mode != FILTER_TRAY and not self.tray_pinned.entries():
            return
        try:
            tray = winapi.enumerate_tray_apps({it.pid for it in self.all_items},
                                              {it.app_id for it in self.all_items})
        except Exception:
            log.exception("Ошибка поиска программ в трее")
            tray = []
        for it in tray:
            it.extra["tray_pin"] = it.app_id in self.tray_pinned
            it.extra["tray_menu"] = it.app_id in self.tray_menu
        self.tray_items = sorted(tray, key=lambda i: (i.title or i.exe_name).lower())

    def reload(self, select_hwnd: int = 0) -> None:
        self._collect()
        self._apply_filter(select_hwnd=select_hwnd)

    def _by_rule(self, it: WindowInfo) -> bool:
        return it.hwnd > 0 and any(r.matches(it) for r in self._rules)

    def _is_excluded(self, it: WindowInfo) -> bool:
        return it.app_id in self.excluded or self._by_rule(it)

    def _mark_of(self, it: WindowInfo) -> str | None:
        if self._is_excluded(it):
            return "excl"
        if it.app_id in self.favorites:
            return "fav"
        return None

    @staticmethod
    def _pseudo_item(entry: AppEntry, n: int) -> WindowInfo:
        """Строка для программы из списка, которая сейчас не запущена."""
        return WindowInfo(hwnd=-(n + 1), title=entry.name or entry.exe_name, class_name="", pid=0,
                          exe_path=entry.exe_path, extra={"not_running": True, "entry": entry})

    def _count_apps(self) -> None:
        counts: dict[str, int] = {}
        for it in self.all_items:
            counts[it.app_id] = counts.get(it.app_id, 0) + 1
        self._app_counts = counts

    def _base_items(self) -> list[WindowInfo]:
        running = {it.app_id for it in self.all_items}
        if self.filter_mode == FILTER_FAVORITES:
            items = [it for it in self.all_items
                     if it.app_id in self.favorites and not self._is_excluded(it)]
            rest = [e for e in self.favorites.entries() if e.id.lower() not in running]
        elif self.filter_mode == FILTER_EXCLUDED:
            items = [it for it in self.all_items if self._is_excluded(it)]
            rest = [e for e in self.excluded.entries() if e.id.lower() not in running]
        elif self.filter_mode == FILTER_TRAY:
            return [it for it in self.tray_items if not self._is_excluded(it)]
        else:
            # Отмеченные Ctrl+F6 программы трея — в конце общего списка
            return ([it for it in self.all_items if not self._is_excluded(it)]
                    + [it for it in self.tray_items
                       if it.extra.get("tray_pin") and not self._is_excluded(it)])
        # Не запущенные — внизу, в порядке добавления
        rest.sort(key=lambda e: e.added)
        return items + [self._pseudo_item(e, n) for n, e in enumerate(rest)]

    def _empty_text(self, base: list[WindowInfo], query: str) -> str:
        hk = self.config.get("hotkeys")
        if base and query.strip():
            return t("empty.no_match", query=query.strip())
        if self.filter_mode == FILTER_FAVORITES:
            return t("empty.no_favorites", key=hk.get("favorite", ""))
        if self.filter_mode == FILTER_EXCLUDED:
            return t("empty.no_excluded", key=hk.get("exclude", ""))
        if self.filter_mode == FILTER_TRAY:
            return t("empty.no_tray")
        if self.all_items:
            return t("empty.all_excluded", key=hk.get("filter_excluded", ""))
        return t("empty.no_windows")

    def _apply_filter(self, select_hwnd: int = 0, keep_index: int | None = None,
                      search_pos: bool = False) -> None:
        query = self.search.text()
        self._count_apps()
        alive = {it.hwnd for it in self.all_items} | {it.hwnd for it in self.tray_items}
        self.marked &= alive
        self.grid.check_slot = bool(self.marked)
        base = self._base_items()
        items = filter_items(base, query)
        self.grid.empty_text = self._empty_text(base, query)
        self._update_status()
        idx = 0
        if search_pos:
            idx = -1
        elif select_hwnd:
            idx = next((i for i, it in enumerate(items) if it.hwnd == select_hwnd), 0)
        elif keep_index is not None:
            idx = keep_index
        self.grid.set_items(items, idx)

    def _on_search(self, text: str) -> None:
        self.hold_active = False  # начали искать — переключаемся только по Enter
        if text:
            # Пока набирается запрос, курсор в строке поиска: ↓ — первая строка, ↑ — последняя
            self._apply_filter(search_pos=True)
        else:
            cur = self.grid.current_item()
            self._apply_filter(select_hwnd=cur.hwnd if cur else 0)
            if cur is None:
                self.grid.set_current(self._previous_index(), force=True)
        if self.isVisible():
            self.update_geometry(self.screen(), recenter=False)

    def _close_index(self, index: int) -> None:
        if not (0 <= index < len(self.grid.items)):
            return
        it = self.grid.items[index]
        if it.hwnd <= 0:  # не запущенная программа — закрывать нечего
            return
        winapi.close_window(it.hwnd)
        # Даём приложению время закрыться и обновляем список, оставаясь на той же позиции
        QTimer.singleShot(350, lambda: self._refresh_keep(index))

    def _refresh_keep(self, index: int) -> None:
        if not self.isVisible():
            return
        self._collect()
        self._apply_filter(keep_index=index)
        # После закрытия окон меню заново центрируется по высоте
        self.update_geometry(self.screen(), recenter=True)

    # --- геометрия ---------------------------------------------------------
    def _target_screen(self):
        mode = self.config.get("behavior.screen")
        if mode == "primary":
            return QGuiApplication.primaryScreen()
        if mode == "active" and self.prev_foreground:
            scr = self._screen_of_window(self.prev_foreground)
            if scr is not None:
                return scr
        return QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()

    @staticmethod
    def _screen_of_window(hwnd: int):
        """Экран, на котором центр окна (координаты Windows — в физических пикселях)."""
        try:
            left, top, right, bottom = winapi.window_rect(hwnd)
        except Exception:
            return None
        cx, cy = (left + right) // 2, (top + bottom) // 2
        for scr in QGuiApplication.screens():
            g = scr.geometry()
            # В Qt 6 у экрана начало — в физических пикселях, размер — в логических
            dpr = scr.devicePixelRatio()
            if g.x() <= cx < g.x() + g.width() * dpr and g.y() <= cy < g.y() + g.height() * dpr:
                return scr
        return None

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

        def rows_for(width: int) -> int:
            chrome = chrome_for(width)
            rows = max(1, (max_h - chrome) // row_h)
            if self.grid.needs_scroll(n, rows):
                rows = max(1, (max_h - chrome - WindowGrid.SB_H - 6) // row_h)
            if user_rows > 0:
                rows = min(rows, user_rows)
            return rows

        # Высота строки подсказок зависит от ширины (перенос), поэтому строки считаем для той
        # ширины, которая получится: сначала один столбец, если не влезло — два
        self.grid.force_two = False
        rows = rows_for(col_w)
        if self.grid.max_columns > 1 and n > rows:
            self.grid.force_two = True
            rows = rows_for(2 * col_w + WindowGrid.GAP)
        self.grid.max_rows = rows
        content = self.grid.content_size()
        chrome = chrome_for(content.width())
        w = content.width() + 2 * MARGIN
        h = min(chrome + content.height(), max(max_h, chrome + row_h))
        self.grid._update_scrollbar()

        if self._side_mode():
            off = int(full.width() * max(0, min(40, int(self.config.get("behavior.side_offset_percent")))) / 100)
            if self.config.get("behavior.side_position") == "left":
                x = max(avail.left(), full.left() + off)
            else:
                x = min(avail.right() + 1 - w, full.right() + 1 - off - w)
        else:
            x = avail.left() + (avail.width() - w) // 2
        if recenter or self._anchor_top is None:
            y = avail.top() + (avail.height() - h) // 2
            self._anchor_top = y
        else:
            y = self._anchor_top
        y = max(avail.top(), min(y, avail.bottom() - h))
        self.setGeometry(QRect(x, y, w, h))
        if self.isVisible():
            self._place_side(screen)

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
            if self._digits:
                self._clear_digits()
            elif self.info.isVisible():
                self.info.hide()
            elif self.search.text():
                self.search.clear()
            elif self.marked:
                self.marked.clear()
                self._refilter()
            else:
                self.dismiss(restore_focus=True)
            return True
        if self._handle_digit(event):
            return True
        if key == K.Key_Menu or (key == K.Key_F10 and mods == Qt.KeyboardModifier.ShiftModifier):
            self._context_for_current()
            return True
        if key == K.Key_Space and not self.search.text() and not (
                mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            self.toggle_mark_current()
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
        """Действие из строки подсказок / клавиши. Остальные появятся на этапах M5–M9."""
        log.debug("Действие %s", action)
        handler = {
            "sort": self.cycle_sort,
            "favorite": lambda: self.toggle_mark(self.favorites, self.excluded),
            "unfavorite": lambda: self.remove_mark(self.favorites),
            "exclude": lambda: self.toggle_mark(self.excluded, self.favorites),
            "unexclude": lambda: self.remove_mark(self.excluded),
            "screenshot": lambda: self._shot_current(False),
            "screenshot_file": lambda: self._shot_current(True),
            "profile_save": self.save_profile,
            "profile_open": self.open_profile_menu,
            "toggle_hints": self.toggle_hints,
            "filter_favorites": lambda: self.toggle_filter(FILTER_FAVORITES),
            "filter_excluded": lambda: self.toggle_filter(FILTER_EXCLUDED),
            "filter_tray": lambda: self.toggle_filter(FILTER_TRAY),
            "tray_pin": lambda: self.toggle_tray_mark(self.tray_pinned),
            "tray_menu": lambda: self.toggle_tray_mark(self.tray_menu),
            "mark": self.toggle_mark_current,
            "close": self.action_close,
            "close_all": self.action_close_all,
            "kill": self.action_kill,
            "kill_all": self.action_kill_all,
            "help": self.show_help,
            "info": self.toggle_info,
            "screenshots": self.open_screenshots,
            "transparency": self.toggle_transparency,
            "passthrough": self.enter_passthrough,
            "settings": self.open_settings,
        }.get(action)
        if handler:
            handler()
        else:
            self.notify.emit(t("msg.not_implemented"))

    def _refilter(self, keep_hwnd: int = 0, keep_index: int | None = None) -> None:
        if keep_hwnd:
            self._apply_filter(select_hwnd=keep_hwnd)
        else:
            self._apply_filter(keep_index=keep_index if keep_index is not None else self.grid.current)
        if self.isVisible():
            self.update_geometry(self.screen(), recenter=False)

    def cycle_sort(self) -> None:
        mode = next_sort_mode(self.config.get("behavior.sort_mode"))
        self.config.set("behavior.sort_mode", mode)
        self.save_config.emit()
        cur = self.grid.current_item()
        self.all_items = sort_items(self.all_items, mode, self.tracker)
        self._refilter(keep_hwnd=cur.hwnd if cur and cur.hwnd > 0 else 0)

    def toggle_mark(self, target: AppList, other: AppList) -> None:
        """Добавить в список или убрать (контекстное меню). Избранное и исключённые взаимоисключающие."""
        it = self.grid.current_item()
        if it is None:
            return
        app_id = (it.extra["entry"].id if it.extra.get("not_running") else it.app_id)
        if app_id in target:
            self.remove_mark(target)
        else:
            self.add_mark(target, other)

    def remove_mark(self, target: AppList) -> None:
        """Ctrl+F3 / Ctrl+F4: убрать программу текущей строки из избранного / исключённых."""
        it = self.grid.current_item()
        if it is None:
            return
        app_id = (it.extra["entry"].id if it.extra.get("not_running") else it.app_id)
        if app_id not in target:
            self.notify.emit(t("msg.not_in_favorites") if target is self.favorites else t("msg.not_in_excluded"))
            return
        target.remove(app_id)
        self._refilter(keep_index=self.grid.current)

    def add_mark(self, target: AppList, other: AppList) -> None:
        """F3 / F4: добавить программу текущей строки в избранное / исключённые."""
        it = self.grid.current_item()
        if it is None:
            return
        app_id = (it.extra["entry"].id if it.extra.get("not_running") else it.app_id)
        if self._by_rule(it) and app_id not in self.excluded:
            self.notify.emit(t("msg.excluded_by_rule"))
            return
        if app_id in target:
            self.notify.emit(t("msg.already_favorite") if target is self.favorites else t("msg.already_excluded"))
            return
        else:
            if it.extra.get("not_running"):
                entry = it.extra["entry"]
            else:
                details = winapi.process_details(it.pid) if it.pid else {}
                entry = AppEntry(id=app_id, exe_path=it.exe_path, name=it.title,
                                 aumid=details.get("aumid", ""), cmdline=details.get("cmdline", ""))
            other.remove(app_id)
            target.add(entry)
        # Строка могла исчезнуть из текущего вида — остаёмся на той же позиции
        self._refilter(keep_index=self.grid.current)

    def toggle_filter(self, mode: str) -> None:
        cur = self.grid.current_item()
        self.filter_mode = None if self.filter_mode == mode else mode
        if mode == FILTER_TRAY:
            self._collect_tray()
        self._refilter(keep_hwnd=cur.hwnd if cur and cur.hwnd > 0 else 0)

    # --- M5: отметки, закрытие, завершение процессов --------------------------
    def _toggle_mark_index(self, index: int) -> None:
        if 0 <= index < len(self.grid.items):
            it = self.grid.items[index]
            if it.hwnd > 0:
                self.marked ^= {it.hwnd}
                self._refilter(keep_index=index)

    def toggle_mark_current(self) -> None:
        """Ins / Пробел: отметить строку и перейти к следующей."""
        i = self.grid.current
        if not (0 <= i < len(self.grid.items)) or self.grid.items[i].hwnd <= 0:
            return
        self.marked ^= {self.grid.items[i].hwnd}
        self._refilter(keep_index=min(i + 1, len(self.grid.items) - 1))

    def _current_running(self) -> WindowInfo | None:
        it = self.grid.current_item()
        return it if it is not None and it.hwnd > 0 else None

    @staticmethod
    def _line(it: WindowInfo) -> str:
        title = it.title or t("row.untitled")
        return f"{title} — {it.exe_name} (PID {it.pid})"

    def _confirm(self, title: str, lines: list[str], warning: str = "", yes_text: str = "") -> bool:
        self._modal = True
        try:
            dlg = ConfirmDialog(self, self.theme, self.ui_font, title, lines, warning, yes_text)
            dlg.adjustSize()
            g = self.geometry()
            dlg.move(g.center().x() - dlg.width() // 2, g.center().y() - dlg.height() // 2)
            ok = dlg.exec() == ConfirmDialog.DialogCode.Accepted
        finally:
            self._modal = False
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
        if winapi.IS_WINDOWS and self.isVisible():
            winapi.force_foreground(int(self.winId()), restore=False)
        return ok

    def _marked_items(self) -> list[WindowInfo]:
        return [it for it in self.all_items if it.hwnd in self.marked]

    def _after_change(self, closed: list[WindowInfo] | None = None) -> None:
        """Обновить список через мгновение (программе нужно время закрыться)."""
        index = self.grid.current
        QTimer.singleShot(350, lambda: self._refresh_keep(index))
        for it in closed or []:
            QTimer.singleShot(3000, lambda it=it: self._check_closed(it))

    def _check_closed(self, it: WindowInfo) -> None:
        if self.isVisible() and winapi.is_window(it.hwnd):
            self.notify.emit(t("msg.not_closed", title=it.title, key=self.config.get("hotkeys.kill")))

    def action_close(self) -> None:
        """F7: закрыть окно (как крестиком) или все отмеченные."""
        if self.marked:
            items = self._marked_items()
            if self.config.get("behavior.confirm_group") and not self._confirm(
                    t("confirm.close_marked", n=len(items)), [self._line(i) for i in items]):
                return
            self.marked.clear()
        else:
            it = self._current_running()
            if it is None:
                return
            items = [it]
        for it in items:
            winapi.close_window(it.hwnd)
        self._after_change(items)

    def action_close_all(self) -> None:
        """Ctrl+F7: закрыть все окна той же программы (тот же exe)."""
        if self.marked:
            self.notify.emit(t("msg.marked_only"))
            return
        it = self._current_running()
        if it is None:
            return
        items = [w for w in self.all_items if w.app_id == it.app_id]
        if self.config.get("behavior.confirm_group") and not self._confirm(
                t("confirm.close_all", name=it.exe_name, n=len(items)), [self._line(i) for i in items]):
            return
        for w in items:
            winapi.close_window(w.hwnd)
        self._after_change(items)

    def action_kill(self) -> None:
        """F8: завершить процесс текущей строки или процессы всех отмеченных."""
        if self.marked:
            items = self._marked_items()
            pids = sorted({i.pid for i in items})
            title = t("confirm.kill_marked", n=len(pids))
            force = bool(self.config.get("behavior.confirm_group"))
        else:
            it = self._current_running()
            if it is None:
                return
            items, pids = [it], [it.pid]
            title = t("confirm.kill", name=it.exe_name)
            force = False
        if self._kill(pids, items, title, force):
            self.marked.clear()

    def action_kill_all(self) -> None:
        """Ctrl+F8: завершить все процессы, запущенные из того же exe."""
        if self.marked:
            self.notify.emit(t("msg.marked_only"))
            return
        it = self._current_running()
        if it is None:
            return
        pids = winapi.processes_by_path(it.exe_path) or [it.pid]
        items = [w for w in self.all_items if w.app_id == it.app_id]
        self._kill(pids, items, t("confirm.kill_all", name=it.exe_name, n=len(pids)),
                   force=bool(self.config.get("behavior.confirm_group")))

    def _kill(self, pids: list[int], items: list[WindowInfo], title: str, force: bool) -> bool:
        names = {i.pid: i.exe_path or i.exe_name for i in items}
        fallback = items[0].exe_path if items else ""
        allowed, warn = [], False
        for pid in pids:
            kind = actions.classify(names.get(pid, fallback), pid)
            if kind in ("own", "critical"):
                log.warning("Процесс %s (%s) защищён и не будет завершён", pid, names.get(pid, fallback))
                self.notify.emit(t("error.kill_protected", name=actions.ntpath.basename(names.get(pid, fallback))))
                continue
            warn = warn or kind == "warn"
            allowed.append(pid)
        if not allowed:
            return False
        lines = [self._line(i) for i in items if i.pid in allowed]
        windowless = [p for p in allowed if p not in {i.pid for i in items}]
        lines += [t("confirm.pid_no_window", pid=p) for p in windowless]
        need = force or warn or bool(self.config.get("behavior.confirm_kill"))
        if need and not self._confirm(title, lines, t("confirm.warn_explorer") if warn else "",
                                      t("confirm.kill_yes")):
            return False
        denied = []
        for pid in allowed:
            res = winapi.kill_process(pid)
            log.info("Завершение процесса %s: %s", pid, res)
            if res == "denied":
                denied.append(pid)
        if denied:
            self.notify.emit(t("error.kill_denied", n=len(denied)))
        self._after_change()
        return True

    # --- M6: справка и настройки ---------------------------------------------
    def show_help(self) -> None:
        """Ctrl+F1: справка поверх меню; после закрытия меню снова активно."""
        self.preview.end_cancel()
        self._modal = True
        try:
            dlg = HelpDialog(self, self.theme, self.ui_font, self.config.get("hotkeys"))
            screen = self.screen().availableGeometry()
            dlg.resize(int(screen.width() * 0.45), int(screen.height() * 0.7))
            dlg.move(screen.center().x() - dlg.width() // 2, screen.center().y() - dlg.height() // 2)
            dlg.exec()
        finally:
            self._modal = False
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
        if winapi.IS_WINDOWS and self.isVisible():
            winapi.force_foreground(int(self.winId()), restore=False)
        self._on_current_changed(self.grid.current)

    def open_settings(self) -> None:
        """F12: меню закрывается, открывается окно настроек."""
        self.dismiss(restore_focus=False)
        self.settings_requested.emit()

    # --- M7: сведения, контекстное меню, снимки ----------------------------------
    def toggle_info(self) -> None:
        if self.info.isVisible():
            self.info.hide()
        else:
            self._show_info()

    def _show_info(self) -> None:
        it = self.grid.current_item()
        r = self.grid.item_rect(self.grid.current) if it is not None else None
        if it is None or r is None:
            self.info.hide()
            return
        self.info.setText(describe(it, rich=True, count=self._app_counts.get(it.app_id, 1)))
        self.info.setMaximumWidth(max(320, self.grid.col_w))
        self.info.adjustSize()
        row_top = self.grid.mapToGlobal(r.topLeft())
        geo = self.geometry()
        avail = self.screen().availableGeometry()
        x = geo.right() + 6
        if x + self.info.width() > avail.right():
            x = geo.left() - 6 - self.info.width()
        y = max(avail.top(), min(row_top.y(), avail.bottom() - self.info.height()))
        self.info.move(x, y)
        self.info.show()
        self.info.raise_()

    def _context_for_current(self) -> None:
        i = self.grid.current
        r = self.grid.item_rect(i)
        if r is None:
            return
        self._context_at(i, self.grid.mapToGlobal(QPoint(r.left() + 40, r.bottom())))

    def _context_at(self, index: int, pos: QPoint) -> None:
        """Контекстное меню строки (правая кнопка, клавиша Menu, Shift+F10)."""
        if not (0 <= index < len(self.grid.items)):
            return
        it = self.grid.items[index]
        running = it.hwnd > 0
        hk = self.config.get("hotkeys")
        menu = QMenu(self)
        menu.setFont(self.ui_font)

        def add(text, fn, key="", enabled=True):
            a = QAction(text + (f"\t{key}" if key else ""), menu)
            a.setEnabled(enabled)
            a.triggered.connect(fn)
            menu.addAction(a)
            return a

        if self.marked:
            n = len(self._marked_items())
            add(t("ctx.close_marked", n=n), self.action_close, hk.get("close", ""))
            add(t("ctx.kill_marked", n=n), self.action_kill, hk.get("kill", ""))
            menu.addSeparator()
        mark = self._mark_of(it)
        if mark == "fav":
            add(t("ctx.unfavorite"), lambda: self.run_action("unfavorite"), hk.get("unfavorite") or hk.get("favorite", ""))
        else:
            add(t("ctx.favorite"), lambda: self.run_action("favorite"), hk.get("favorite", ""))
        if mark == "excl":
            add(t("ctx.unexclude"), lambda: self.run_action("unexclude"), hk.get("unexclude") or hk.get("exclude", ""))
        else:
            add(t("ctx.exclude"), lambda: self.run_action("exclude"), hk.get("exclude", ""))
        menu.addSeparator()
        if running:
            add(t("ctx.minimize"), lambda: self._window_op(winapi.minimize, it))
            add(t("ctx.maximize"), lambda: self._window_op(winapi.toggle_maximize, it))
            topmost = winapi.is_topmost(it.hwnd) and self.preview.shown_hwnd != it.hwnd
            add(t("ctx.untopmost") if topmost else t("ctx.topmost"),
                lambda: self._window_op(lambda h: winapi.set_topmost(h, not topmost), it))
            add(t("ctx.next_monitor"), lambda: self._window_op(winapi.move_to_next_monitor, it),
                enabled=it.extra.get("monitors", 1) > 1)
            add(t("ctx.center"), lambda: self._window_op(winapi.center_window, it))
            menu.addSeparator()
        add(t("ctx.copy_title"), lambda: self._copy(it.title))
        add(t("ctx.copy_path"), lambda: self._copy(it.exe_path), enabled=bool(it.exe_path))
        add(t("ctx.open_folder"), lambda: winapi.open_folder_of(it.exe_path), enabled=bool(it.exe_path))
        add(t("ctx.properties"), lambda: winapi.file_properties(it.exe_path), enabled=bool(it.exe_path))
        if running:
            menu.addSeparator()
            add(t("ctx.shot_clipboard"), lambda: self.screenshot(it, to_file=False), hk.get("screenshot", ""))
            add(t("ctx.shot_file"), lambda: self.screenshot(it, to_file=True), hk.get("screenshot_file", ""))
            menu.addSeparator()
            add(t("ctx.close"), self.action_close, hk.get("close", ""), enabled=not self.marked)
            add(t("ctx.close_all"), self.action_close_all, hk.get("close_all", ""), enabled=not self.marked)
            add(t("ctx.kill"), self.action_kill, hk.get("kill", ""), enabled=not self.marked)
            add(t("ctx.kill_all"), self.action_kill_all, hk.get("kill_all", ""), enabled=not self.marked)
        if self.workspaces is not None:
            from .profiles_menu import fill_profiles_menu
            sub = menu.addMenu(t("profiles.menu"))
            items = self._profile_items()
            fill_profiles_menu(sub, self.workspaces.names(), self.profile_restore.emit, self.save_profile,
                               t("profiles.save_marked", n=len(items)) if self.marked
                               else t("profiles.save_list", n=len(items)), busy=self.workspaces.busy)
        menu.addSeparator()
        add(t("ctx.info"), self.toggle_info, hk.get("info", ""))
        add(t("ctx.settings"), self.open_settings, hk.get("settings", ""))
        self._modal = True
        try:
            menu.exec(pos)
        finally:
            self._modal = False
        if self.isVisible():
            self.activateWindow()
            self.search.setFocus()

    # --- профили (M9) --------------------------------------------------------
    def _profile_items(self) -> list[WindowInfo]:
        """Окна для нового профиля: отмеченные, а без отметок — все запущенные в списке."""
        src = self._marked_items() if self.marked else self.grid.items
        return [it for it in src if it.hwnd > 0]

    def windows_for_profile(self) -> list[WindowInfo]:
        """Окна для профиля из трея: все окна, кроме исключённых."""
        bh = self.config.get("behavior")
        try:
            items = winapi.enumerate_windows(True, bool(bh["show_untitled"]))
        except Exception:
            log.exception("Ошибка перечисления окон")
            return []
        return [it for it in items if not self._is_excluded(it) and int(it.hwnd) != self._menu_hwnd()]

    def save_profile(self) -> None:
        from .profiles_menu import ask_profile_name
        items = self._profile_items()
        if not items:
            self.notify.emit(t("profiles.nothing"))
            return
        self.preview.end_cancel()
        self._modal = True
        try:
            name = ask_profile_name(self, self.workspaces.unique_name(t("profiles.default_name")), len(items),
                                    self.workspaces.names())
        finally:
            self._modal = False
        if self.isVisible():
            self.activateWindow()
            self.search.setFocus()
        if name:
            ws = self.workspaces.save_from(name, items)
            self.notify.emit(t("profiles.saved", name=name, n=len(ws.windows)))

    def _shot_current(self, to_file: bool) -> None:
        it = self._current_running()
        if it is None:
            self.notify.emit(t("error.screenshot_failed"))
            return
        self.screenshot(it, to_file)

    def open_profile_menu(self) -> None:
        """Alt+F11: выбрать профиль для восстановления."""
        if self.workspaces is None:
            return
        names = self.workspaces.names()
        if not names:
            self.notify.emit(t("profiles.none_saved"))
            return
        menu = QMenu(self)
        menu.setFont(self.ui_font)
        for name in names:
            menu.addAction(name).triggered.connect(lambda _c=False, n=name: self.profile_restore.emit(n))
        r = self.grid.item_rect(self.grid.current) if self.grid.current >= 0 else None
        pos = self.grid.mapToGlobal(QPoint(r.left() + 40, r.bottom())) if r is not None \
            else self.search.mapToGlobal(QPoint(0, self.search.height()))
        self._modal = True
        try:
            menu.exec(pos)
        finally:
            self._modal = False
        if self.isVisible():
            self.activateWindow()
            self.search.setFocus()

    def _window_op(self, fn, it: WindowInfo) -> None:
        """Действие над окном из контекстного меню; меню остаётся открытым и в фокусе."""
        self.preview.end_cancel()
        try:
            fn(it.hwnd)
        except Exception:
            log.exception("Действие над окном %s", it.hwnd)
        if winapi.IS_WINDOWS and self.isVisible():
            QTimer.singleShot(150, lambda: winapi.force_foreground(int(self.winId()), restore=False))
        self._after_change()

    def _copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text or "")
        self.notify.emit(t("msg.copied"))

    def _screenshots_dir(self):
        custom = (self.config.get("system.screenshots_dir") or "").strip()
        from pathlib import Path
        return Path(custom) if custom else paths.SCREENSHOTS_DIR

    def screenshot(self, it: WindowInfo, to_file: bool) -> None:
        """Снимок окна в буфер обмена или в файл «программа_дата_время.png»."""
        img = winapi.capture_window(it.hwnd)
        if img is None or img.isNull():
            self.notify.emit(t("error.screenshot_minimized") if it.minimized and not self.preview.shown_hwnd == it.hwnd
                             else t("error.screenshot_failed"))
            return
        if not to_file:
            QGuiApplication.clipboard().setImage(img)
            self.notify.emit(t("msg.screenshot_clipboard"))
            return
        folder = self._screenshots_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            log.error("Папка скриншотов %s: %s", folder, e)
        stem = ntpath.splitext(it.exe_name)[0] or "window"
        name = f"{stem}_{datetime.datetime.now():%Y-%m-%d_%H-%M-%S}.png"
        path = folder / name
        if img.save(str(path), "PNG"):
            self.notify.emit(t("msg.screenshot_saved", name=name))
        else:
            self.notify.emit(t("error.screenshot_failed"))

    def open_screenshots(self) -> None:
        """F10: открыть папку скриншотов (создаётся при необходимости)."""
        folder = self._screenshots_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self.dismiss(restore_focus=False)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # --- M8: полупрозрачность (F11) и работа под меню (Ctrl+F12) -------------------
    def _opacity(self) -> float:
        return max(10, min(95, int(self.config.get("appearance.transparency_percent")))) / 100

    def toggle_transparency(self) -> None:
        """F11: полупрозрачное меню (уровень — в настройках, состояние не запоминается)."""
        self._translucent = not self._translucent
        self.setWindowOpacity(self._opacity() if self._translucent else 1.0)
        self._update_status()

    def enter_passthrough(self) -> None:
        """Ctrl+F12: меню полупрозрачное и пропускает мышь, клавиатура идёт в окно текущей строки."""
        it = self._current_running()
        if it is None or not winapi.is_window(it.hwnd):
            self.notify.emit(t("error.passthrough_no_window"))
            return
        self.info.hide()
        self._hide_side()
        self.passthrough = True
        self.setWindowOpacity(self._opacity())
        hwnd = int(self.winId())
        if winapi.IS_WINDOWS:
            winapi.set_click_through(hwnd, True)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        # Окно строки становится по-настоящему активным, меню остаётся поверх
        self.preview.end_commit(it.hwnd)
        winapi.force_foreground(it.hwnd, restore=True)
        winapi.set_topmost(hwnd, True)
        self._update_status()
        self.passthrough_changed.emit(True)
        self.notify.emit(t("msg.passthrough_on", title=it.title or it.exe_name,
                           key=self.config.get("hotkeys.passthrough") or self.config.get("hotkeys.show")))

    def _passthrough_off(self) -> None:
        self.passthrough = False
        if winapi.IS_WINDOWS and self.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
            winapi.set_click_through(int(self.winId()), False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self._translucent = False
        self.setWindowOpacity(1.0)
        self.passthrough_changed.emit(False)

    def leave_passthrough(self) -> None:
        """Возврат в меню (Ctrl+F10 или Win+End): меню непрозрачное, курсор на той же строке."""
        if not self.passthrough:
            return
        self._passthrough_off()
        if not self.isVisible():
            return
        target = winapi.foreground_window()
        # После работы в окне Esc оставляет активным именно его
        if target and target != int(self.winId()):
            self.prev_foreground = target
        self._session += 1
        self.preview.begin(skip_hwnds={target})
        cur = self.grid.current_item()
        self.reload(select_hwnd=cur.hwnd if cur else 0)
        self.update_geometry(self.screen(), recenter=False)
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
        if winapi.IS_WINDOWS:
            hwnd = int(self.winId())
            QTimer.singleShot(0, lambda: winapi.force_foreground(hwnd, restore=False))

    # --- M9: выбор строки по номеру --------------------------------------------
    def _handle_digit(self, event) -> bool:
        """Цифры при включённой нумерации выбирают строку и переключают на неё.

        Если строка поиска начинается с «#» (поиск по PID), цифры идут в поиск.
        """
        if self.grid.numbering == "off" or self.search.text().startswith("#"):
            return False
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if mods != Qt.KeyboardModifier.NoModifier or not (Qt.Key.Key_0 <= event.key() <= Qt.Key.Key_9):
            return False
        d = event.key() - Qt.Key.Key_0
        if self.grid.numbering == "1-0":
            self._pick_number(10 if d == 0 else d)
            return True
        if not self._digits:
            self._digits = str(d)
            self._update_status()
            return True
        n = int(self._digits + str(d))
        self._clear_digits()
        self._pick_number(n)
        return True

    def _clear_digits(self) -> None:
        if self._digits:
            self._digits = ""
            self._update_status()

    def _pick_number(self, n: int) -> None:
        idx = self.grid.index_for_number(n)
        if idx < 0:
            return
        self.grid.set_current(idx)
        self.activate_current()

    def _update_status(self) -> None:
        parts = [t(f"sort.{self.config.get('behavior.sort_mode')}")]
        if self._digits:
            parts.insert(0, f"№ {self._digits}_")
        if self.filter_mode:
            parts.append(t(f"filter.{self.filter_mode}"))
        if self.marked:
            parts.append(t("status.marked", n=len(self.marked)))
        self.status.setText("  ·  ".join(parts))
        self.status.adjustSize()
        self.hints.active = {f"filter_{self.filter_mode}"} if self.filter_mode else set()
        if self._translucent:
            self.hints.active.add("transparency")
        if self.passthrough:
            self.hints.active.add("passthrough")
        self.hints.update()
        self._place_status()

    def _place_status(self) -> None:
        clear_w = 26  # место под кнопку очистки поиска
        w = self.status.sizeHint().width()
        h = self.search.height()
        self.status.setGeometry(self.search.width() - w - clear_w, 0, w, h)
        self.search.setTextMargins(0, 0, w + 6, 0)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._place_status()

    def _on_hint_clicked(self, action: str) -> None:
        self.run_action(action)
        self.search.setFocus()

    # --- фокус -------------------------------------------------------------
    def changeEvent(self, event):  # noqa: N802
        if event.type() == QEvent.Type.ActivationChange and self.isVisible() and not self.passthrough:
            if not self.isActiveWindow() and not self._switching and not self._modal \
                    and self.config.get("behavior.close_on_focus_loss"):
                session = self._session
                QTimer.singleShot(0, lambda: self._dismiss_if_inactive(session))
        super().changeEvent(event)

    def _dismiss_if_inactive(self, session: int) -> None:
        if session == self._session and self.isVisible() and not self.isActiveWindow() \
                and not self._modal and not self.passthrough:
            self.dismiss(restore_focus=False)
