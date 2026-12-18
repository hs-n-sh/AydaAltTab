# -*- coding: utf-8 -*-
"""Закрытие окон и завершение процессов (этап M5): защита системных процессов."""
from __future__ import annotations

import ntpath
import os

# Без этих процессов Windows перестаёт работать или перезагружается — никогда не трогаем
CRITICAL = {
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "lsass.exe",
    "services.exe", "dwm.exe", "fontdrvhost.exe", "lsaiso.exe", "memory compression",
    "secure system", "svchost.exe", "sihost.exe", "ctfmon.exe", "logonui.exe",
}
# Можно, но с обязательным предупреждением (пропадут панель задач и рабочий стол)
WARN = {"explorer.exe", "applicationframehost.exe"}


def classify(exe_path_or_name: str, pid: int) -> str:
    """'own' — сама программа, 'critical' — нельзя, 'warn' — с предупреждением, 'ok'."""
    if pid == os.getpid():
        return "own"
    name = ntpath.basename(exe_path_or_name or "").lower()
    if pid in (0, 4) or name in CRITICAL:
        return "critical"
    if name in WARN:
        return "warn"
    return "ok"
