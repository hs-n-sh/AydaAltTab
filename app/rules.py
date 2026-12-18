# -*- coding: utf-8 -*-
"""Правила исключений из настроек: скрывать окна по маске exe, по заголовку
(регулярное выражение) или по классу окна.

Формат в setting.json:
  "exclusion_rules": [
    {"type": "exe",   "pattern": "steamwebhelper.exe"},
    {"type": "title", "pattern": "^Microsoft Text Input"},
    {"type": "class", "pattern": "Chrome_WidgetWin_*"}
  ]
Маски exe и класса — как в проводнике (* и ?), без учёта регистра.
"""
from __future__ import annotations

import fnmatch
import logging
import re

from .winapi.types import WindowInfo

log = logging.getLogger("ayda.rules")

RULE_TYPES = ("exe", "title", "class")


class Rule:
    def __init__(self, kind: str, pattern: str):
        self.kind = kind
        self.pattern = pattern
        self._re = None
        if kind == "title":
            try:
                self._re = re.compile(pattern, re.IGNORECASE)
            except re.error as e:
                log.warning("Неверное регулярное выражение %r: %s", pattern, e)

    def matches(self, it: WindowInfo) -> bool:
        if self.kind == "exe":
            return fnmatch.fnmatch(it.exe_name.lower(), self.pattern.lower())
        if self.kind == "class":
            return fnmatch.fnmatch(it.class_name.lower(), self.pattern.lower())
        if self.kind == "title":
            return bool(self._re and self._re.search(it.title))
        return False


def compile_rules(raw) -> list[Rule]:
    rules = []
    for r in raw if isinstance(raw, list) else []:
        if isinstance(r, dict) and r.get("type") in RULE_TYPES and str(r.get("pattern", "")).strip():
            rules.append(Rule(r["type"], str(r["pattern"]).strip()))
    return rules


def is_valid_pattern(kind: str, pattern: str) -> bool:
    if not pattern.strip():
        return False
    if kind == "title":
        try:
            re.compile(pattern)
        except re.error:
            return False
    return True
