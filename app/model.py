# -*- coding: utf-8 -*-
"""Модель списка: порядок «как в панели задач», сортировки и поиск."""
from __future__ import annotations

from .winapi.types import WindowInfo

SORT_MODES = ("taskbar", "start_asc", "start_desc")


class OrderTracker:
    """Запоминает, когда мы впервые увидели окно и приложение.

    Порядок кнопок панели задач не документирован, поэтому приближаем его:
    приложения идут в порядке появления, окна одного приложения — подряд,
    внутри группы — в порядке появления окон. При первом запуске порядок
    берётся по времени старта процессов.
    """

    def __init__(self) -> None:
        self._win_seq: dict[int, int] = {}
        self._app_seq: dict[str, int] = {}
        self._counter = 0

    def update(self, items: list[WindowInfo]) -> None:
        new = [it for it in items if it.hwnd not in self._win_seq]
        # Старые процессы раньше; внутри процесса окно ниже в z-порядке — обычно старше
        new.sort(key=lambda it: (it.create_time or 1 << 62, -it.zorder))
        for it in new:
            self._counter += 1
            self._win_seq[it.hwnd] = self._counter
            self._app_seq.setdefault(it.app_id, self._counter)
        alive_hwnds = {it.hwnd for it in items}
        alive_apps = {it.app_id for it in items}
        for h in [h for h in self._win_seq if h not in alive_hwnds]:
            del self._win_seq[h]
        for a in [a for a in self._app_seq if a not in alive_apps]:
            del self._app_seq[a]

    # --- сохранение порядка программ между запусками (data/order.json) ------
    def to_json(self) -> dict:
        return {"counter": self._counter, "apps": dict(self._app_seq)}

    def load_json(self, data: dict) -> None:
        if not isinstance(data, dict):
            return
        apps = data.get("apps")
        if isinstance(apps, dict):
            self._app_seq = {str(k): int(v) for k, v in apps.items() if isinstance(v, int)}
        counter = data.get("counter")
        if isinstance(counter, int):
            self._counter = max(counter, max(self._app_seq.values(), default=0))

    def window_seq(self, it: WindowInfo) -> int:
        return self._win_seq.get(it.hwnd, 1 << 62)

    def app_seq(self, it: WindowInfo) -> int:
        return self._app_seq.get(it.app_id, 1 << 62)


def sort_items(items: list[WindowInfo], mode: str, tracker: OrderTracker) -> list[WindowInfo]:
    if mode == "start_asc":
        return sorted(items, key=lambda it: (it.create_time or 1 << 62, tracker.window_seq(it)))
    if mode == "start_desc":
        return sorted(items, key=lambda it: (-(it.create_time or 0), -tracker.window_seq(it)))
    return sorted(items, key=lambda it: (tracker.app_seq(it), tracker.window_seq(it)))


def next_sort_mode(mode: str) -> str:
    i = SORT_MODES.index(mode) if mode in SORT_MODES else -1
    return SORT_MODES[(i + 1) % len(SORT_MODES)]


def matches(it: WindowInfo, query: str) -> bool:
    """Простой поиск: все слова запроса должны встречаться в заголовке или имени exe.
    Слово вида #1234 — поиск по началу PID. (Нечёткий поиск и транслит — этап M7.)"""
    q = query.strip().lower()
    if not q:
        return True
    hay = f"{it.title}\n{it.exe_name}".lower()
    for tok in q.split():
        if tok.startswith("#") and len(tok) > 1:
            if not str(it.pid).startswith(tok[1:]):
                return False
        elif tok not in hay:
            return False
    return True


def filter_items(items: list[WindowInfo], query: str) -> list[WindowInfo]:
    return [it for it in items if matches(it, query)]
