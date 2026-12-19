# -*- coding: utf-8 -*-
"""Окно настроек (F11 или меню трея). Изменения применяются сразу; «Отменить»
возвращает всё, как было при открытии окна, включая списки."""
from __future__ import annotations

import copy
import datetime
from pathlib import Path
import json
import logging

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QFileDialog, QFontComboBox,
                               QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QKeySequenceEdit,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QScrollArea, QSpinBox, QTableWidget, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, REPO_URL, __version__, i18n, keys, paths
from ..config import DEFAULTS, Config, _merge, read_json, write_json_atomic
from ..i18n import t
from ..rules import RULE_TYPES, is_valid_pattern
from ..store import AppList
from ..theme import list_custom_themes

log = logging.getLogger("ayda.settings")

# Порядок действий на вкладке «Клавиши»
HOTKEY_ORDER = ("show", "show_back", "help", "info", "sort", "favorite", "unfavorite", "exclude",
                "unexclude", "filter_favorites", "filter_excluded", "filter_tray",
                "tray_pin", "tray_menu", "close", "close_all", "kill",
                "kill_all", "mark", "screenshot", "screenshot_file", "screenshots", "transparency",
                "passthrough", "settings", "profile_save", "profile_open", "toggle_hints")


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
    profile_restore = Signal(str)
    check_updates_requested = Signal()

    def __init__(self, config: Config, favorites: AppList, excluded: AppList, workspaces=None, parent=None,
                 tray_lists: tuple[AppList, AppList] | None = None):
        super().__init__(parent)
        self.workspaces = workspaces
        self._ws_snapshot = read_json(paths.WORKSPACES_FILE, None)
        self.config = config
        self.favorites = favorites
        self.excluded = excluded
        self._snapshot = copy.deepcopy(config.data)
        self._fav_snapshot = copy.deepcopy(favorites.entries())
        self._exc_snapshot = copy.deepcopy(excluded.entries())
        self.tray_pinned, self.tray_menu = tray_lists if tray_lists else (None, None)
        self._tray_snaps = [(st, copy.deepcopy(st.entries())) for st in (self.tray_pinned, self.tray_menu) if st]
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
        if workspaces is not None:
            self.tabs.addTab(self._tab_profiles(), t("settings.tab.profiles"))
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
            ("cursor", t("settings.screen_cursor")), ("active", t("settings.screen_active")),
            ("primary", t("settings.screen_primary"))]))
        f.addRow(t("settings.sort_mode"), self._combo("behavior.sort_mode", [
            ("start_asc", t("sort.start_asc")),
            ("start_desc", t("sort.start_desc"))]))
        f.addRow(t("settings.numbering"), self._combo("behavior.row_numbering", [
            ("off", t("settings.numbering_off")), ("1-0", t("settings.numbering_10")),
            ("01-99", t("settings.numbering_99"))]))
        f.addRow(self._note(t("settings.numbering_note")))
        f.addRow(t("settings.menu_mode"), self._combo("behavior.menu_mode", [
            ("raise", t("settings.menu_mode_raise")), ("side", t("settings.menu_mode_side"))]))
        f.addRow(t("settings.side_position"), self._combo("behavior.side_position", [
            ("right", t("settings.side_right")), ("left", t("settings.side_left"))]))
        f.addRow(t("settings.side_offset"), self._spin("behavior.side_offset_percent", 0, 40, 1, " %"))
        f.addRow(self._note(t("settings.menu_mode_note")))
        f.addRow(self._check("behavior.hold_mode", t("settings.hold_mode")))
        f.addRow(self._note(t("settings.hold_mode_note")))
        f.addRow(self._check("behavior.replace_alt_tab", t("settings.replace_alt_tab")))
        f.addRow(self._note(t("settings.replace_alt_tab_note")))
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
        # Тема из файла Themes/*.qss
        row = QHBoxLayout()
        themes = [("", t("settings.custom_theme_none"))] + [(n, n) for n in list_custom_themes(paths.THEMES_DIR)]
        cur = self.config.get("appearance.custom_theme")
        if cur and cur not in [n for n, _ in themes]:
            themes.append((cur, cur))
        row.addWidget(self._combo("appearance.custom_theme", themes), 1)
        b_themes = QPushButton(t("settings.open_themes"))
        b_themes.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.THEMES_DIR))))
        row.addWidget(b_themes)
        f.addRow(t("settings.custom_theme"), row)
        # Акцентный цвет
        row = QHBoxLayout()
        self.accent_btn = QPushButton()
        self.accent_btn.clicked.connect(self._pick_accent)
        b_sys = QPushButton(t("settings.accent_system"))
        b_sys.clicked.connect(lambda: self._set_accent(""))
        row.addWidget(self.accent_btn, 1)
        row.addWidget(b_sys)
        f.addRow(t("settings.accent"), row)
        self._show_accent()
        f.addRow(t("settings.backdrop"), self._combo("appearance.backdrop", [
            ("none", t("settings.backdrop_none")), ("blur", t("settings.backdrop_blur")),
            ("acrylic", t("settings.backdrop_acrylic")), ("mica", t("settings.backdrop_mica"))]))
        f.addRow(t("settings.backdrop_opacity"), self._spin("appearance.backdrop_opacity", 0, 100, 5, " %"))
        f.addRow(self._note(t("settings.backdrop_note")))
        f.addRow(t("settings.transparency"), self._spin("appearance.transparency_percent", 10, 95, 5, " %"))
        font = QFontComboBox()
        font.setCurrentFont(QFont(self.config.get("appearance.font_family")))
        font.currentFontChanged.connect(lambda fnt: self._set("appearance.font_family", fnt.family()))
        f.addRow(t("settings.font"), font)
        f.addRow(t("settings.font_size"), self._spin("appearance.font_size", 7, 24, suffix=" pt"))
        f.addRow(t("settings.icon_size"), self._spin("appearance.icon_size", 16, 48, 2, " px"))
        f.addRow(t("settings.column_width"), self._spin("appearance.column_width_percent", 15, 50, suffix=" %"))
        f.addRow(t("settings.max_height"), self._spin("appearance.max_height_percent", 30, 95, 5, " %"))
        f.addRow(t("settings.columns"), self._combo("appearance.columns", [
            (2, t("settings.columns_two")), (1, t("settings.columns_one"))]))
        f.addRow(t("settings.max_rows"), self._spin("appearance.max_rows_per_column", 0, 60,
                                                    special=t("settings.max_rows_auto")))
        f.addRow(self._check("appearance.show_exe", t("settings.show_exe")))
        f.addRow(self._check("appearance.show_hints", t("settings.show_hints")))
        f.addRow(self._note(t("settings.show_hints_note")))
        return self._page(w)

    def _show_accent(self) -> None:
        val = self.config.get("appearance.accent") or ""
        if val and QColor(val).isValid():
            c = QColor(val)
            fg = "#000000" if c.lightness() > 140 else "#ffffff"
            self.accent_btn.setText(val)
            self.accent_btn.setStyleSheet(f"background: {c.name()}; color: {fg};")
        else:
            self.accent_btn.setText(t("settings.accent_pick"))
            self.accent_btn.setStyleSheet("")

    def _pick_accent(self) -> None:
        start = QColor(self.config.get("appearance.accent") or "#0a64d6")
        c = QColorDialog.getColor(start, self, t("settings.accent"))
        if c.isValid():
            self._set_accent(c.name())

    def _set_accent(self, value: str) -> None:
        self._set("appearance.accent", value)
        self._show_accent()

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

        self.tray_lists: list[tuple[QListWidget, AppList]] = []
        if self.tray_pinned is not None:
            g_tray = QGroupBox(t("settings.tray_lists"))
            lt = QHBoxLayout(g_tray)
            for store, title in ((self.tray_pinned, t("settings.tray_pinned")),
                                 (self.tray_menu, t("settings.tray_menu"))):
                col = QVBoxLayout()
                col.addWidget(QLabel(title))
                lst = QListWidget()
                col.addWidget(lst)
                b = QPushButton(t("settings.remove"))
                b.clicked.connect(lambda _=False, l=lst, s=store: self._remove_selected(l, s))
                rb = QHBoxLayout()
                rb.addStretch(1)
                rb.addWidget(b)
                col.addLayout(rb)
                lt.addLayout(col)
                self.tray_lists.append((lst, store))
            lay.addWidget(g_tray)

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
        for lst, store in [(self.fav_list, self.favorites), (self.exc_list, self.excluded)] + self.tray_lists:
            lst.clear()
            for e in sorted(store.entries(), key=lambda e: e.added):
                tip = f"  [{e.tip}]" if getattr(e, "tip", "") else ""
                item = QListWidgetItem(f"{e.name or e.exe_name}{tip}  —  {e.exe_path}")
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

    # --- профили ------------------------------------------------------------
    def _tab_profiles(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(self._note(t("settings.profiles_note")))
        self.profiles_list = QListWidget()
        self.profiles_list.itemDoubleClicked.connect(lambda _i: self._profile_restore())
        lay.addWidget(self.profiles_list, 1)
        row = QHBoxLayout()
        for text, fn in ((t("settings.profile_restore"), self._profile_restore),
                         (t("settings.profile_rename"), self._profile_rename),
                         (t("settings.profile_delete"), self._profile_delete)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self._fill_profiles()
        self.workspaces.changed.connect(self._fill_profiles)
        return w

    def _fill_profiles(self) -> None:
        cur = self.profiles_list.currentItem()
        cur_name = cur.data(Qt.ItemDataRole.UserRole) if cur else None
        self.profiles_list.clear()
        for ws in self.workspaces.store.items:
            when = datetime.datetime.fromtimestamp(ws.created).strftime("%Y-%m-%d %H:%M") if ws.created else ""
            item = QListWidgetItem(t("settings.profile_line", name=ws.name, n=len(ws.windows), when=when))
            item.setData(Qt.ItemDataRole.UserRole, ws.name)
            self.profiles_list.addItem(item)
            if ws.name == cur_name:
                self.profiles_list.setCurrentItem(item)

    def _selected_profile(self) -> str:
        item = self.profiles_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

    def _profile_restore(self) -> None:
        name = self._selected_profile()
        if name:
            self.profile_restore.emit(name)

    def _profile_rename(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        old = self._selected_profile()
        if not old:
            return
        new, ok = QInputDialog.getText(self, APP_NAME, t("settings.profile_new_name"), text=old)
        new = new.strip()
        if ok and new and new != old and not self.workspaces.rename(old, new):
            QMessageBox.warning(self, APP_NAME, t("settings.profile_exists", name=new))

    def _profile_delete(self) -> None:
        name = self._selected_profile()
        if name and QMessageBox.question(self, APP_NAME, t("settings.profile_delete_confirm", name=name)) \
                == QMessageBox.StandardButton.Yes:
            self.workspaces.remove(name)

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
        upd = QHBoxLayout()
        upd.addWidget(self._check("system.check_updates", t("settings.check_updates")), 1)
        b_upd = QPushButton(t("settings.check_now"))
        b_upd.clicked.connect(self.check_updates_requested)
        upd.addWidget(b_upd)
        lay.addLayout(upd)
        lay.addWidget(self._note(t("settings.check_updates_note")))
        for text, fn in ((t("settings.export"), self._export), (t("settings.import"), self._import)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            lay.addWidget(b)
        b_reset = QPushButton(t("settings.reset"))
        b_reset.clicked.connect(self._reset)
        lay.addWidget(b_reset)
        lay.addStretch(1)
        return w

    # --- экспорт / импорт ---------------------------------------------------
    def _export(self) -> None:
        name = f"{APP_NAME}-settings-{datetime.date.today():%Y-%m-%d}.json"
        path, _ = QFileDialog.getSaveFileName(self, t("settings.export_title"), str(paths.BASE_DIR / name),
                                              t("settings.files_filter"))
        if not path:
            return
        bundle = {
            "app": APP_NAME, "version": __version__, "format": 1,
            "settings": self.config.data,
            "favorites": read_json(paths.FAVORITES_FILE, None),
            "excluded": read_json(paths.EXCLUDED_FILE, None),
            "workspaces": read_json(paths.WORKSPACES_FILE, None),
        }
        try:
            write_json_atomic(Path(path), bundle)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        QMessageBox.information(self, APP_NAME, t("settings.export_done", path=path))

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, t("settings.import_title"), str(paths.BASE_DIR),
                                              t("settings.files_filter"))
        if not path:
            return
        try:
            bundle = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            ok = isinstance(bundle, dict) and bundle.get("app") == APP_NAME \
                and isinstance(bundle.get("settings"), dict)
        except (OSError, ValueError):
            ok = False
        if not ok:
            QMessageBox.warning(self, APP_NAME, t("settings.import_bad"))
            return
        if QMessageBox.question(self, APP_NAME, t("settings.import_confirm")) != QMessageBox.StandardButton.Yes:
            return
        self.config.data = _merge(DEFAULTS, bundle["settings"])
        for key, file in (("favorites", paths.FAVORITES_FILE), ("excluded", paths.EXCLUDED_FILE),
                          ("workspaces", paths.WORKSPACES_FILE)):
            if bundle.get(key) is not None:
                write_json_atomic(file, bundle[key])
        self.favorites.load()
        self.excluded.load()
        if self.workspaces is not None:
            self.workspaces.reload()
        log.info("Импортированы настройки из %s", path)
        self.changed.emit()
        self.lists_changed.emit()
        self._reopen_hint()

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
        for store, snap in self._tray_snaps:
            store._items = {e.id.lower(): e for e in copy.deepcopy(snap)}
            store.save()
        if self.workspaces is not None:
            if self._ws_snapshot is not None:
                write_json_atomic(paths.WORKSPACES_FILE, self._ws_snapshot)
            elif paths.WORKSPACES_FILE.exists():
                write_json_atomic(paths.WORKSPACES_FILE, {"schema": 1, "items": []})
            self.workspaces.reload()
        self.changed.emit()
        self.lists_changed.emit()
        self.reject()

    def _exit(self) -> None:
        self.accept()
        self.exit_requested.emit()
