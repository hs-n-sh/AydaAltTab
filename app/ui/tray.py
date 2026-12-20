# -*- coding: utf-8 -*-
"""Иконка в области уведомлений (можно отключить в настройках)."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..i18n import t


class Tray(QObject):
    show_requested = Signal()
    settings_requested = Signal()
    exit_requested = Signal()
    admin_requested = Signal()
    profile_restore = Signal(str)
    profile_save = Signal()
    update_requested = Signal()

    def __init__(self, icon: QIcon, parent=None, show_admin: bool = False,
                 profile_names=lambda: [], profiles_busy=lambda: False):
        super().__init__(parent)
        self.icon = QSystemTrayIcon(icon, self)
        self.icon.setToolTip(t("tray.tooltip"))
        self.menu = QMenu()
        a_show = QAction(t("tray.show"), self.menu)
        a_show.triggered.connect(self.show_requested)
        a_settings = QAction(t("tray.settings"), self.menu)
        a_settings.triggered.connect(self.settings_requested)
        a_exit = QAction(t("tray.exit"), self.menu)
        a_exit.triggered.connect(self.exit_requested)
        self.menu.addAction(a_show)
        self.menu.addAction(a_settings)
        if show_admin:
            a_admin = QAction(t("tray.run_as_admin"), self.menu)
            a_admin.triggered.connect(self.admin_requested)
            self.menu.addAction(a_admin)
        # Профили: список строится при каждом открытии меню
        self.profiles = self.menu.addMenu(t("profiles.menu"))
        self._profile_names = profile_names
        self._profiles_busy = profiles_busy
        self.profiles.aboutToShow.connect(self._fill_profiles)
        self._fill_profiles()
        self.menu.addSeparator()
        self.menu.addAction(a_exit)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._on_activated)

    def set_update(self, version: str) -> None:
        """Пункт «Скачать версию X» в начале меню трея."""
        text = t("updates.tray_item", version=version)
        if getattr(self, "_update_action", None) is None:
            self._update_action = QAction(text, self.menu)
            self._update_action.triggered.connect(self.update_requested)
            first = self.menu.actions()[0]
            self.menu.insertAction(first, self._update_action)
            self.menu.insertSeparator(first)
        else:
            self._update_action.setText(text)

    def _fill_profiles(self) -> None:
        from .profiles_menu import fill_profiles_menu
        fill_profiles_menu(self.profiles, self._profile_names(), self.profile_restore.emit,
                           self.profile_save.emit, busy=self._profiles_busy())

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_requested.emit()

    def show(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.icon.show()

    def hide(self) -> None:
        self.icon.hide()

    def message(self, text: str) -> None:
        if self.icon.isVisible():
            self.icon.showMessage("AydaAltTab", text, QSystemTrayIcon.MessageIcon.Information, 2500)
