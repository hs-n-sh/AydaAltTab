# -*- coding: utf-8 -*-
"""Подменю «Профили» (общее для трея и контекстного меню строки)."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QInputDialog, QLineEdit, QMenu, QWidget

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


def ask_profile_name(parent: QWidget | None, default: str, count: int) -> str:
    """Имя нового профиля ('' — отмена).

    Окно ставится поверх всех и активируется принудительно: меню программы само
    «поверх всех», а из трея Windows не отдаёт фокус новому окну без этого.
    """
    dlg = QInputDialog(parent)
    dlg.setWindowTitle(t("profiles.save_title"))
    dlg.setLabelText(t("profiles.save_prompt", n=count))
    dlg.setTextEchoMode(QLineEdit.EchoMode.Normal)
    dlg.setTextValue(default)
    dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    dlg.setWindowModality(Qt.WindowModality.ApplicationModal)

    def bring_front() -> None:
        dlg.raise_()
        dlg.activateWindow()
        if winapi.IS_WINDOWS:
            hwnd = int(dlg.winId())
            winapi.set_topmost(hwnd, True)
            winapi.force_foreground(hwnd, restore=False)

    QTimer.singleShot(0, bring_front)
    ok = dlg.exec() == QInputDialog.DialogCode.Accepted
    return dlg.textValue().strip() if ok else ""
