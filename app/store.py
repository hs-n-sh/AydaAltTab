# -*- coding: utf-8 -*-
"""Списки программ: избранное (data/favorites.json) и исключённые (data/excluded.json).

Программа определяется по полному пути exe (без учёта регистра), а не по окну:
отметка сохраняется после перезапуска программы и Windows.
Запись хранит всё, что нужно для запуска не запущенного избранного.
"""
from __future__ import annotations

import logging
import ntpath
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import read_json, write_json_atomic

log = logging.getLogger("ayda.store")

SCHEMA = 1


@dataclass
class AppEntry:
    id: str                 # нормализованный путь exe (WindowInfo.app_id)
    exe_path: str
    name: str = ""          # подпись в списке (заголовок окна на момент добавления)
    aumid: str = ""         # приложения Магазина Windows запускаются по нему
    args: str = ""          # аргументы запуска (пока пусто; редактор — в настройках, M6)
    cmdline: str = ""       # исходная командная строка (для справки)
    tip: str = ""           # программы трея: текст подсказки значка (для поиска значка)
    added: float = field(default_factory=time.time)

    @property
    def exe_name(self) -> str:
        return ntpath.basename(self.exe_path)


class AppList:
    def __init__(self, path: Path):
        self.path = path
        self._items: dict[str, AppEntry] = {}

    def load(self) -> None:
        data = read_json(self.path, {})
        items = data.get("items", []) if isinstance(data, dict) else []
        self._items.clear()
        for raw in items:
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            known = {k: raw[k] for k in AppEntry.__dataclass_fields__ if k in raw}
            try:
                e = AppEntry(**known)
            except TypeError:
                continue
            self._items[e.id.lower()] = e

    def save(self) -> None:
        write_json_atomic(self.path, {"schema": SCHEMA,
                                      "items": [asdict(e) for e in self._items.values()]})

    def __contains__(self, app_id: str) -> bool:
        return app_id.lower() in self._items

    def entries(self) -> list[AppEntry]:
        return list(self._items.values())

    def add(self, entry: AppEntry) -> None:
        self._items[entry.id.lower()] = entry
        self.save()

    def remove(self, app_id: str) -> bool:
        if self._items.pop(app_id.lower(), None) is not None:
            self.save()
            return True
        return False
