# -*- coding: utf-8 -*-
"""Подменю «Профили» (общее для трея и контекстного меню строки)."""
from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QInputDialog, QLineEdit, QMenu, QWidget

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
    """Имя нового профиля ('' — отмена)."""
    text, ok = QInputDialog.getText(parent, t("profiles.save_title"), t("profiles.save_prompt", n=count),
                                    QLineEdit.EchoMode.Normal, default)
    return text.strip() if ok else ""
