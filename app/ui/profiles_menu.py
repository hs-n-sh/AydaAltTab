# -*- coding: utf-8 -*-
"""Подменю «Профили» (общее для трея и контекстного меню строки)."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QInputDialog, QLineEdit, QMenu, QMessageBox, QWidget

from .. import winapi
from ..i18n import t


def fill_profiles_menu(menu: QMenu, names: list[str], on_restore: Callable[[str], None],
                       on_save: Callable[[], None], save_text: str = "", busy: bool = False) -> None:
    menu.clear()
    for name in names:
        a = menu.addAction(name)
        a.setEnabled(not busy)
        a.triggered.connect(lambda _c=False, n=name: on_restore(n))
    if not names:
        a = menu.addAction(t("profiles.none"))
        a.setEnabled(False)
    menu.addSeparator()
    menu.addAction(save_text or t("profiles.save")).triggered.connect(lambda _c=False: on_save())


def _bring_front(dlg: QWidget) -> None:
    dlg.raise_()
    dlg.activateWindow()
    if winapi.IS_WINDOWS:
        hwnd = int(dlg.winId())
        winapi.set_topmost(hwnd, True)
        winapi.force_foreground(hwnd, restore=False)


def _confirm_replace(parent: QWidget | None, name: str) -> bool:
    box = QMessageBox(QMessageBox.Icon.Question, t("profiles.save_title"),
                      t("profiles.replace_confirm", name=name),
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    QTimer.singleShot(0, lambda: _bring_front(box))
    return box.exec() == QMessageBox.StandardButton.Yes


def ask_profile_name(parent: QWidget | None, default: str, count: int, existing=()) -> str:
    """Имя нового профиля ('' — отмена). Если такое имя уже есть — спросить о замене.

    Окно ставится поверх всех и активируется принудительно: меню программы само
    «поверх всех», а из трея Windows не отдаёт фокус новому окну без этого.
    """
    text = default
    while True:
        dlg = QInputDialog(parent)
        dlg.setWindowTitle(t("profiles.save_title"))
        dlg.setLabelText(t("profiles.save_prompt", n=count))
        dlg.setTextEchoMode(QLineEdit.EchoMode.Normal)
        dlg.setTextValue(text)
        dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
        QTimer.singleShot(0, lambda d=dlg: _bring_front(d))
        if dlg.exec() != QInputDialog.DialogCode.Accepted:
            return ""
        text = dlg.textValue().strip()
        if not text:
            return ""
        # «Нет» — вернуться к вводу имени с тем же текстом
        if text not in existing or _confirm_replace(parent, text):
            return text
