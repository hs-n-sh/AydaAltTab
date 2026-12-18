# -*- coding: utf-8 -*-
"""Окно справки (Ctrl+F1). Текст — Lang/help_<язык>.html; вместо {hk:действие}
подставляются текущие клавиши из setting.json. Закрывается крестиком или Esc."""
from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QTextBrowser, QToolButton, QVBoxLayout

from .. import APP_NAME, __version__, i18n, paths
from ..i18n import t


def load_help(hotkeys: dict) -> str:
    for code in (i18n.current_lang, "en"):
        p = paths.LANG_DIR / f"help_{code}.html"
        if p.exists():
            text = p.read_text(encoding="utf-8-sig")
            break
    else:
        return f"<p>{html.escape(t('help.missing'))}</p>"
    text = text.replace("{version}", __version__)
    return re.sub(r"\{hk:([a-z_]+)\}",
                  lambda m: f"<b>{html.escape(hotkeys.get(m.group(1), '') or '—')}</b>", text)


class HelpDialog(QDialog):
    def __init__(self, parent, theme, font, hotkeys: dict):
        super().__init__(parent)
        self.theme = theme
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setFont(font)
        th = theme
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 14)
        head = QHBoxLayout()
        title = QLabel(f"{APP_NAME} {__version__} — {t('help.title')}", self)
        f = title.font()
        f.setBold(True)
        title.setFont(f)
        close = QToolButton(self)
        close.setText("✕")
        close.setToolTip(t("help.close"))
        close.setAutoRaise(True)
        close.clicked.connect(self.reject)
        head.addWidget(title, 1)
        head.addWidget(close)
        lay.addLayout(head)
        self.view = QTextBrowser(self)
        self.view.setOpenExternalLinks(True)
        self.view.document().setDefaultStyleSheet(
            f"body {{ color: {th.text.name()}; }} h2 {{ margin-top: 14px; }}"
            f"td {{ padding: 2px 10px 2px 0; }} b {{ color: {th.accent.name()}; }}"
            f"a {{ color: {th.accent.name()}; }}")
        self.view.setHtml(load_help(hotkeys))
        lay.addWidget(self.view, 1)
        self.setStyleSheet(
            f"QDialog {{ background: {th.bg.name()}; }} QLabel {{ color: {th.text.name()}; }}"
            f"QTextBrowser {{ background: {th.bg.name()}; border: none; }}"
            f"QToolButton {{ color: {th.text_dim.name()}; font-size: 14px; padding: 2px 6px; }}"
            f"QToolButton:hover {{ color: {th.danger.name()}; }}")

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setPen(QPen(self.theme.border))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(e)
