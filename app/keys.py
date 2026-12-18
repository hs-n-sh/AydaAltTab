# -*- coding: utf-8 -*-
"""Клавиши внутри меню: разбор строк из setting.json и проверка конфликтов."""
from __future__ import annotations

from PySide6.QtCore import QKeyCombination, Qt
from PySide6.QtGui import QKeySequence

from .hotkeys import parse_hotkey
from .i18n import t

# Глобальные сочетания (работают из любой программы), остальные — только в меню
GLOBAL_ACTIONS = ("show", "show_back")


def to_combination(text: str) -> QKeyCombination | None:
    """'Ctrl+F7' -> QKeyCombination. None — пусто или не разобрано."""
    text = (text or "").strip()
    if not text:
        return None
    seq = QKeySequence.fromString(text, QKeySequence.SequenceFormat.PortableText)
    if seq.isEmpty() or seq.count() != 1 or seq[0].key() == Qt.Key.Key_unknown:
        return None
    return seq[0]


def event_combination(event) -> QKeyCombination:
    """Комбинация из события клавиатуры без признака «цифровой блок»."""
    mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    return QKeyCombination(mods, Qt.Key(event.key()))


def _norm(c: QKeyCombination) -> tuple[int, int]:
    return int(c.keyboardModifiers().value), int(c.key().value)


def build_local_map(hotkeys: dict) -> dict[tuple[int, int], str]:
    result: dict[tuple[int, int], str] = {}
    for action, text in hotkeys.items():
        if action in GLOBAL_ACTIONS:
            continue
        c = to_combination(text)
        if c is not None:
            result.setdefault(_norm(c), action)
    return result


def lookup(local_map: dict[tuple[int, int], str], event) -> str | None:
    return local_map.get(_norm(event_combination(event)))


def check_hotkeys(hotkeys: dict) -> list[str]:
    """Список проблем: неразборчивые сочетания и одинаковые клавиши у разных действий."""
    problems: list[str] = []
    seen: dict[tuple[int, int], str] = {}
    for action, text in hotkeys.items():
        if not text:
            continue
        if action in GLOBAL_ACTIONS:
            if parse_hotkey(text) is None:
                problems.append(t("error.hotkey_unparsed", action=action, key=text))
            continue
        c = to_combination(text)
        if c is None:
            problems.append(t("error.hotkey_unparsed", action=action, key=text))
            continue
        key = _norm(c)
        if key in seen:
            problems.append(t("error.hotkey_duplicate", key=text, first=seen[key], second=action))
        else:
            seen[key] = action
    return problems
