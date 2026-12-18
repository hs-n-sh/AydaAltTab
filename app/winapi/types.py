# -*- coding: utf-8 -*-
"""Платформенно-независимое описание окна."""
from __future__ import annotations

import ntpath
from dataclasses import dataclass, field


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    pid: int
    exe_path: str = ""
    # Время создания процесса (FILETIME, 100-нс интервалы); 0 — неизвестно
    create_time: int = 0
    minimized: bool = False
    # Позиция в z-порядке на момент перечисления (0 — самое верхнее окно)
    zorder: int = 0
    # Доступ к процессу запрещён (обычно — запущен от администратора)
    access_denied: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def exe_name(self) -> str:
        return ntpath.basename(self.exe_path) if self.exe_path else ""

    @property
    def app_id(self) -> str:
        """Идентичность приложения: нормализованный путь exe (или имя, если путь недоступен)."""
        return (self.exe_path or self.exe_name or f"pid:{self.pid}").lower()
