# -*- coding: utf-8 -*-
"""Пути портативной программы.

Все пути считаются от папки программы: рядом с AydaAltTab.exe в сборке
или от корня исходников при запуске через run.bat. Реестр и профиль
пользователя не используются.
"""
from __future__ import annotations

import sys
from pathlib import Path


def _detect_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        # PyInstaller: exe лежит в корне, библиотеки — в lib/
        return Path(sys.executable).resolve().parent
    # Исходники: app/paths.py -> корень проекта
    return Path(__file__).resolve().parent.parent


BASE_DIR = _detect_base_dir()
LANG_DIR = BASE_DIR / "Lang"
THEMES_DIR = BASE_DIR / "Themes"
DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "cache"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
LOGS_DIR = BASE_DIR / "logs"
SETTINGS_FILE = BASE_DIR / "setting.json"
FAVORITES_FILE = DATA_DIR / "favorites.json"
EXCLUDED_FILE = DATA_DIR / "excluded.json"
TRAY_PINNED_FILE = DATA_DIR / "tray_pinned.json"   # программы трея в общем списке
TRAY_MENU_FILE = DATA_DIR / "tray_menu.json"       # программы трея: Enter открывает меню значка
WORKSPACES_FILE = DATA_DIR / "workspaces.json"
ORDER_FILE = DATA_DIR / "order.json"


def asset(name: str) -> Path:
    """Путь к ресурсу (иконка и т. п.): в сборке — внутри lib/, в исходниках — assets/."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        p = Path(meipass) / "assets" / name
        if p.exists():
            return p
    return BASE_DIR / "assets" / name


def ensure_dirs() -> None:
    """Создаёт рабочие папки, если их нет (портативная программа может лежать где угодно)."""
    for d in (DATA_DIR, CACHE_DIR, LOGS_DIR):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
