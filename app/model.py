# -*- coding: utf-8 -*-
"""Модель списка: сортировка по времени запуска с группировкой окон одной программы."""
from __future__ import annotations

from .winapi.types import WindowInfo

SORT_MODES = ("start_asc", "start_desc")


class OrderTracker:
    """Порядок, в котором программа впервые увидела окна (для окон одного процесса,
    у которых одинаковое время запуска)."""

    def __init__(self) -> None:
        self._win_seq: dict[int, int] = {}
        self._counter = 0

    def update(self, items: list[WindowInfo]) -> None:
        new = [it for it in items if it.hwnd not in self._win_seq]
        # Ниже в z-порядке — обычно старше
        new.sort(key=lambda it: -it.zorder)
        for it in new:
            self._counter += 1
            self._win_seq[it.hwnd] = self._counter
        alive = {it.hwnd for it in items}
        for h in [h for h in self._win_seq if h not in alive]:
            del self._win_seq[h]

    def window_seq(self, it: WindowInfo) -> int:
        return self._win_seq.get(it.hwnd, 1 << 62)


def sort_items(items: list[WindowInfo], mode: str, tracker: OrderTracker) -> list[WindowInfo]:
    """Сначала ранние (start_asc) или поздние (start_desc); окна одной программы идут подряд,
    группа стоит по самому раннему (или позднему) своему окну.

    В extra каждой строки: group — номер группы среди многооконных (для подсветки),
    group_size — сколько окон в группе.
    """
    desc = mode == "start_desc"
    big = 1 << 62

    def win_key(it: WindowInfo):
        t = it.create_time or (0 if desc else big)
        return (-t, -tracker.window_seq(it)) if desc else (t, tracker.window_seq(it))

    groups: dict[str, list[WindowInfo]] = {}
    for it in items:
        groups.setdefault(it.app_id, []).append(it)
    ordered = []
    for members in groups.values():
        members.sort(key=win_key)
        ordered.append(members)
    ordered.sort(key=lambda g: win_key(g[0]))
    result: list[WindowInfo] = []
    multi = 0
    for members in ordered:
        size = len(members)
        for it in members:
            it.extra["group_size"] = size
            it.extra["group"] = multi
        if size > 1:
            multi += 1
        result.extend(members)
    return result


def next_sort_mode(mode: str) -> str:
    i = SORT_MODES.index(mode) if mode in SORT_MODES else -1
    return SORT_MODES[(i + 1) % len(SORT_MODES)]
