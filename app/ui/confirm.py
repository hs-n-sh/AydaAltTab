# -*- coding: utf-8 -*-
"""Окно подтверждения в оформлении меню: заголовок, список затрагиваемого, «Да» / «Нет».
Enter — да, Esc — нет."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton,
                               QVBoxLayout)

from ..i18n import t


class ConfirmDialog(QDialog):
    def __init__(self, parent, theme, font, title: str, lines: list[str], warning: str = "",
                 yes_text: str = ""):
        super().__init__(parent)
        self.theme = theme
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setFont(font)
        th = theme
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        head = QLabel(title, self)
        head.setWordWrap(True)
        f = head.font()
        f.setBold(True)
        head.setFont(f)
        lay.addWidget(head)
        if lines:
            lst = QListWidget(self)
            lst.addItems(lines)
            lst.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            lst.setSelectionMode(QListWidget.SelectionMode.NoSelection)
            row_h = lst.fontMetrics().height() + 6
            lst.setFixedHeight(min(10, len(lines)) * row_h + 8)
            lay.addWidget(lst)
        if warning:
            warn = QLabel(warning, self)
            warn.setWordWrap(True)
            warn.setStyleSheet(f"color: {th.danger.name()};")
            lay.addWidget(warn)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.yes = QPushButton(yes_text or t("confirm.yes"), self)
        self.no = QPushButton(t("confirm.no"), self)
        self.yes.clicked.connect(self.accept)
        self.no.clicked.connect(self.reject)
        self.yes.setDefault(True)
        btns.addWidget(self.yes)
        btns.addWidget(self.no)
        lay.addLayout(btns)
        self.setStyleSheet(
            f"QDialog {{ background: {th.bg.name()}; color: {th.text.name()}; }}"
            f"QLabel {{ color: {th.text.name()}; }}"
            f"QListWidget {{ background: {th.search_bg.name()}; color: {th.text.name()};"
            f" border: 1px solid {th.search_border.name()}; border-radius: 6px; }}"
            f"QPushButton {{ background: {th.search_bg.name()}; color: {th.text.name()};"
            f" border: 1px solid {th.search_border.name()}; border-radius: 6px; padding: 5px 16px; }}"
            f"QPushButton:default {{ background: {th.danger.name()}; color: white; border: none; }}"
            f"QPushButton:focus {{ outline: none; border: 1px solid {th.accent.name()}; }}")
        self.setMinimumWidth(420)
        self.yes.setFocus()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setPen(QPen(self.theme.border))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.accept()
        elif e.key() == Qt.Key.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(e)
