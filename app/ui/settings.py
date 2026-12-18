# -*- coding: utf-8 -*-
"""Окно настроек (F12 или меню трея). Изменения применяются сразу; «Отменить»
возвращает всё, как было при открытии окна, включая списки."""
from __future__ import annotations

import copy
import logging

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QFont, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFontComboBox,
                               QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QKeySequenceEdit,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QScrollArea, QSpinBox, QTableWidget, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, REPO_URL, __version__, i18n, keys, paths
from ..config import DEFAULTS, Config
from ..i18n import t
from ..rules import RULE_TYPES, is_valid_pattern
from ..store import AppList

log = logging.getLogger("ayda.settings")

# Порядок действий на вкладке «Клавиши»
HOTKEY_ORDER = ("show", "show_back", "info", "help", "sort", "favorite", "exclude",
                "filter_favorites", "filter_excluded", "close", "close_all", "kill", "kill_all",
                "mark", "screenshots", "transparency", "passthrough", "settings")


def _key_to_text(seq: QKeySequence) -> str:
    if seq.isEmpty():
        return ""
    text = QKeySequence(seq[0]).toString(QKeySequence.SequenceFormat.PortableText)
    # Клавиша Windows в Qt называется Meta
    return text.replace("Meta+", "Win+")


def _text_to_key(text: str) -> QKeySequence:
    return QKeySequence.fromString((text or "").replace("Win+", "Meta+"),
                                   QKeySequence.SequenceFormat.PortableText)


class SettingsDialog(QDialog):
    changed = Signal()          # настройка изменена — применить
    lists_changed = Signal()    # изменены избранное / исключённые
    exit_requested = Signal()

    def __init__(self, config: Config, favorites: AppList, excluded: AppList, parent=None):
        super().__init__(parent)
        self.config = config
        self.favorites = favorites
        self.excluded = excluded
        self._snapshot = copy.deepcopy(config.data)
        self._fav_snapshot = copy.deepcopy(favorites.entries())
        self._exc_snapshot = copy.deepcopy(excluded.entries())
        self._loading = False
        self.setWindowTitle(f"{APP_NAME} — {t('settings.title')}")
        self.setMinimumSize(640, 560)

        root = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        root.addWidget(self.tabs, 1)
        self.tabs.addTab(self._tab_general(), t("settings.tab.general"))
        self.tabs.addTab(self._tab_keys(), t("settings.tab.keys"))
        self.tabs.addTab(self._tab_view(), t("settings.tab.view"))
        self.tabs.addTab(self._tab_preview(), t("settings.tab.preview"))
        self.tabs.addTab(self._tab_lists(), t("settings.tab.lists"))
        self.tabs.addTab(self._tab_service(), t("settings.tab.service"))

        bottom = QHBoxLayout()
        b_exit = QPushButton(t("settings.exit_app"), self)
        b_exit.clicked.connect(self._exit)
        b_cancel = QPushButton(t("settings.cancel"), self)
        b_cancel.clicked.connect(self.revert)
        b_ok = QPushButton(t("settings.done"), self)
        b_ok.setDefault(True)
        b_ok.clicked.connect(self.accept)
        bottom.addWidget(b_exit)
        bottom.addStretch(1)
        bottom.addWidget(b_cancel)
        bottom.addWidget(b_ok)
        root.addLayout(bottom)

    # --- помощники привязки -------------------------------------------------
    def _set(self, path: str, value) -> None:
        if self._loading or self.config.get(path) == value:
            return
        self.config.set(path, value)
        self.changed.emit()

    def _check(self, path: str, label: str) -> QCheckBox:
        w = QCheckBox(label)
        w.setChecked(bool(self.config.get(path)))
        w.toggled.connect(lambda v: self._set(path, bool(v)))
        return w

    def _combo(self, path: str, options: list[tuple[str, str]]) -> QComboBox:
        w = QComboBox()
        for value, label in options:
            w.addItem(label, value)
        cur = self.config.get(path)
        idx = max(0, w.findData(cur))
        w.setCurrentIndex(idx)
        w.currentIndexChanged.connect(lambda _i: self._set(path, w.currentData()))
        return w

    def _spin(self, path: str, lo: int, hi: int, step: int = 1, suffix: str = "",
              special: str = "") -> QSpinBox:
        w = QSpinBox()
        w.setRange(lo, hi)
        w.setSingleStep(step)
        if suffix:
            w.setSuffix(suffix)
        if special:
            w.setSpecialValueText(special)
        w.setValue(int(self.config.get(path)))
        w.valueChanged.connect(lambda v: self._set(path, int(v)))
        return w

    @staticmethod
    def _note(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        return lbl

    @staticmethod
    def _page(inner: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setFrameShape(QScrollArea.Shape.NoFrame)
        sc.setWidget(inner)
        return sc

    # --- вкладки ------------------------------------------------------------
    def _tab_general(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        langs = [("auto", t("settings.lang_auto"))] + [
            (c, i18n.language_name(c)) for c in i18n.available_languages()]
        f.addRow(t("settings.language"), self._combo("language", langs))
        f.addRow(self._note(t("settings.language_note")))
        f.addRow(t("settings.screen"), self._combo("behavior.screen", [
            ("cursor", t("settings.screen_cursor")), ("primary", t("settings.screen_primary"))]))
        f.addRow(t("settings.sort_mode"), self._combo("behavior.sort_mode", [
            ("taskbar", t("sort.taskbar")), ("start_asc", t("sort.start_asc")),
            ("start_desc", t("sort.start_desc"))]))
        f.addRow(self._check("behavior.close_on_focus_loss", t("settings.close_on_focus_loss")))
        f.addRow(self._check("behavior.show_minimized", t("settings.show_minimized")))
        f.addRow(self._check("behavior.show_untitled", t("settings.show_untitled")))
        f.addRow(self._check("behavior.confirm_kill", t("settings.confirm_kill")))
        f.addRow(self._check("behavior.confirm_group", t("settings.confirm_group")))
        f.addRow(self._check("system.tray_icon", t("settings.tray_icon")))
        f.addRow(self._note(t("settings.tray_note")))
        f.addRow(self._check("system.autostart", t("settings.autostart")))
        return self._page(w)

    def _tab_keys(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(self._note(t("settings.keys_note")))
        form = QFormLayout()
        self._key_edits: dict[str, QKeySequenceEdit] = {}
        for action in HOTKEY_ORDER:
            row = QHBoxLayout()
            ed = QKeySequenceEdit(_text_to_key(self.config.get(f"hotkeys.{action}", "")))
            if hasattr(ed, "setMaximumSequenceLength"):
                ed.setMaximumSequenceLength(1)
            ed.editingFinished.connect(lambda a=action, e=ed: self._key_changed(a, e))
            clear = QToolButton()
            clear.setText("✕")
            clear.setToolTip(t("settings.key_clear"))
            clear.clicked.connect(lambda _c=False, a=action, e=ed: (e.clear(), self._key_changed(a, e)))
            reset = QToolButton()
            reset.setText("↺")
            reset.setToolTip(t("settings.key_default"))
            reset.clicked.connect(lambda _c=False, a=action, e=ed: (
                e.setKeySequence(_text_to_key(DEFAULTS["hotkeys"][a])), self._key_changed(a, e)))
            row.addWidget(ed, 1)
            row.addWidget(clear)
            row.addWidget(reset)
            label = t(f"action.{action}") + (" ★" if action in keys.GLOBAL_ACTIONS else "")
            form.addRow(label, row)
            self._key_edits[action] = ed
        lay.addLayout(form)
        self.keys_problems = QLabel()
        self.keys_problems.setWordWrap(True)
        self.keys_problems.setStyleSheet("color: #d13438;")
        lay.addWidget(self.keys_problems)
        lay.addStretch(1)
        self._update_key_problems()
        return self._page(w)

    def _key_changed(self, action: str, ed: QKeySequenceEdit) -> None:
        text = _key_to_text(ed.keySequence())
        if action in keys.GLOBAL_ACTIONS and text and "+" not in text:
            # Глобальная клавиша без модификатора перехватит обычный ввод во всех программах
            self.keys_problems.setText(t("settings.global_needs_modifier"))
            ed.setKeySequence(_text_to_key(self.config.get(f"hotkeys.{action}", "")))
            return
        self._set(f"hotkeys.{action}", text)
        self._update_key_problems()

    def _update_key_problems(self) -> None:
        problems = keys.check_hotkeys(self.config.get("hotkeys"))
        self.keys_problems.setText("\n".join(problems))

    def _tab_view(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.addRow(t("settings.theme"), self._combo("appearance.theme", [
            ("system", t("settings.theme_system")), ("light", t("settings.theme_light")),
            ("dark", t("settings.theme_dark"))]))
        font = QFontComboBox()
        font.setCurrentFont(QFont(self.config.get("appearance.font_family")))
        font.currentFontChanged.connect(lambda fnt: self._set("appearance.font_family", fnt.family()))
        f.addRow(t("settings.font"), font)
        f.addRow(t("settings.font_size"), self._spin("appearance.font_size", 7, 24, suffix=" pt"))
        f.addRow(t("settings.icon_size"), self._spin("appearance.icon_size", 16, 48, 2, " px"))
        f.addRow(t("settings.column_width"), self._spin("appearance.column_width_percent", 15, 50, suffix=" %"))
        f.addRow(t("settings.max_height"), self._spin("appearance.max_height_percent", 30, 95, 5, " %"))
        f.addRow(t("settings.max_rows"), self._spin("appearance.max_rows_per_column", 0, 60,
                                                    special=t("settings.max_rows_auto")))
        f.addRow(self._check("appearance.show_exe", t("settings.show_exe")))
        f.addRow(t("settings.hints"), self._combo("appearance.hints", [
            ("all", t("settings.hints_all")), ("hidden", t("settings.hints_hidden"))]))
        return self._page(w)

    def _tab_preview(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.addRow(self._note(t("settings.preview_note")))
        f.addRow(t("settings.preview_delay"), self._spin("behavior.preview_delay_ms", 0, 3000, 100,
                                                         " ms", t("settings.preview_off")))
        f.addRow(self._check("behavior.preview_restore_minimized", t("settings.preview_restore_minimized")))
        f.addRow(self._check("behavior.preview_skip_fullscreen", t("settings.preview_skip_fullscreen")))
        return self._page(w)

    # --- списки -------------------------------------------------------------
    def _tab_lists(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        g_fav = QGroupBox(t("settings.favorites"))
        lf = QVBoxLayout(g_fav)
        self.fav_list = QListWidget()
        lf.addWidget(self.fav_list)
        row = QHBoxLayout()
        row.addWidget(QLabel(t("settings.launch_args")))
        self.fav_args = QLineEdit()
        self.fav_args.setPlaceholderText(t("settings.launch_args_hint"))
        self.fav_args.editingFinished.connect(self._fav_args_changed)
        row.addWidget(self.fav_args, 1)
        b = QPushButton(t("settings.remove"))
        b.clicked.connect(lambda: self._remove_selected(self.fav_list, self.favorites))
        row.addWidget(b)
        lf.addLayout(row)
        self.fav_list.currentItemChanged.connect(self._fav_selected)
        lay.addWidget(g_fav)

        g_exc = QGroupBox(t("settings.excluded"))
        le = QVBoxLayout(g_exc)
        self.exc_list = QListWidget()
        le.addWidget(self.exc_list)
        b = QPushButton(t("settings.remove"))
        b.clicked.connect(lambda: self._remove_selected(self.exc_list, self.excluded))
        r2 = QHBoxLayout()
        r2.addStretch(1)
        r2.addWidget(b)
        le.addLayout(r2)
        lay.addWidget(g_exc)

        g_rules = QGroupBox(t("settings.rules"))
        lr = QVBoxLayout(g_rules)
        lr.addWidget(self._note(t("settings.rules_note")))
        self.rules = QTableWidget(0, 2)
        self.rules.setHorizontalHeaderLabels([t("settings.rule_type"), t("settings.rule_pattern")])
        self.rules.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.rules.setColumnWidth(0, 170)
        self.rules.verticalHeader().hide()
        self.rules.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        lr.addWidget(self.rules)
        r3 = QHBoxLayout()
        r3.addStretch(1)
        b_add = QPushButton(t("settings.rule_add"))
        b_add.clicked.connect(lambda: self._add_rule("exe", ""))
        b_del = QPushButton(t("settings.remove"))
        b_del.clicked.connect(self._remove_rule)
        r3.addWidget(b_add)
        r3.addWidget(b_del)
        lr.addLayout(r3)
        lay.addWidget(g_rules)

        self._fill_lists()
        return w

    def _fill_lists(self) -> None:
        for lst, store in ((self.fav_list, self.favorites), (self.exc_list, self.excluded)):
            lst.clear()
            for e in sorted(store.entries(), key=lambda e: e.added):
                item = QListWidgetItem(f"{e.name or e.exe_name}  —  {e.exe_path}")
                item.setData(Qt.ItemDataRole.UserRole, e.id)
                lst.addItem(item)
        self._loading = True
        self.rules.setRowCount(0)
        for r in self.config.get("exclusion_rules") or []:
            if isinstance(r, dict):
                self._add_rule(r.get("type", "exe"), str(r.get("pattern", "")), save=False)
        self._loading = False

    def _fav_selected(self, item, _prev=None) -> None:
        entry = self._entry(self.favorites, item)
        self.fav_args.setEnabled(entry is not None and not entry.aumid)
        self.fav_args.setText(entry.args if entry else "")

    @staticmethod
    def _entry(store: AppList, item):
        if item is None:
            return None
        app_id = item.data(Qt.ItemDataRole.UserRole)
        return next((e for e in store.entries() if e.id.lower() == str(app_id).lower()), None)

    def _fav_args_changed(self) -> None:
        entry = self._entry(self.favorites, self.fav_list.currentItem())
        if entry and entry.args != self.fav_args.text():
            entry.args = self.fav_args.text()
            self.favorites.save()
            self.lists_changed.emit()

    def _remove_selected(self, lst: QListWidget, store: AppList) -> None:
        item = lst.currentItem()
        if item is None:
            return
        store.remove(str(item.data(Qt.ItemDataRole.UserRole)))
        lst.takeItem(lst.row(item))
        self.lists_changed.emit()

    def _add_rule(self, kind: str, pattern: str, save: bool = True) -> None:
        row = self.rules.rowCount()
        self.rules.insertRow(row)
        combo = QComboBox()
        for k in RULE_TYPES:
            combo.addItem(t(f"settings.rule_{k}"), k)
        combo.setCurrentIndex(max(0, combo.findData(kind)))
        combo.currentIndexChanged.connect(lambda _i: self._save_rules())
        self.rules.setCellWidget(row, 0, combo)
        edit = QLineEdit(pattern)
        edit.setPlaceholderText(t("settings.rule_placeholder"))
        edit.editingFinished.connect(self._save_rules)
        self.rules.setCellWidget(row, 1, edit)
        if save:
            edit.setFocus()

    def _remove_rule(self) -> None:
        row = self.rules.currentRow()
        if row >= 0:
            self.rules.removeRow(row)
            self._save_rules()

    def _save_rules(self) -> None:
        if self._loading:
            return
        rules = []
        for row in range(self.rules.rowCount()):
            combo = self.rules.cellWidget(row, 0)
            edit = self.rules.cellWidget(row, 1)
            kind, pattern = combo.currentData(), edit.text().strip()
            ok = is_valid_pattern(kind, pattern)
            edit.setStyleSheet("" if ok or not pattern else "color: #d13438;")
            if ok:
                rules.append({"type": kind, "pattern": pattern})
        self._set("exclusion_rules", rules)

    # --- сервис -------------------------------------------------------------
    def _tab_service(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        info = QLabel(f"<b>{APP_NAME} {__version__}</b><br>{t('settings.folder')}: {paths.BASE_DIR}"
                      f"<br><a href='{REPO_URL}'>{REPO_URL}</a> · GPL-3.0")
        info.setOpenExternalLinks(True)
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        lay.addWidget(info)
        for text, target in ((t("settings.open_folder"), paths.BASE_DIR),
                             (t("settings.open_log"), paths.LOGS_DIR / "aydaalttab.log")):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, p=target: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))))
            lay.addWidget(b)
        lay.addWidget(self._check("system.debug_log", t("settings.debug_log")))
        b_reset = QPushButton(t("settings.reset"))
        b_reset.clicked.connect(self._reset)
        lay.addWidget(b_reset)
        lay.addStretch(1)
        return w

    def _reset(self) -> None:
        if QMessageBox.question(self, APP_NAME, t("settings.reset_confirm")) != QMessageBox.StandardButton.Yes:
            return
        self.config.data = copy.deepcopy(DEFAULTS)
        self.changed.emit()
        self._reopen_hint()

    def _reopen_hint(self) -> None:
        QMessageBox.information(self, APP_NAME, t("settings.reopen"))
        self.accept()

    # --- завершение ---------------------------------------------------------
    def revert(self) -> None:
        """«Отменить»: вернуть настройки и списки к состоянию при открытии окна."""
        self.config.data = copy.deepcopy(self._snapshot)
        for store, snap in ((self.favorites, self._fav_snapshot), (self.excluded, self._exc_snapshot)):
            store._items = {e.id.lower(): e for e in copy.deepcopy(snap)}
            store.save()
        self.changed.emit()
        self.lists_changed.emit()
        self.reject()

    def _exit(self) -> None:
        self.accept()
        self.exit_requested.emit()
