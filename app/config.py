# -*- coding: utf-8 -*-
"""Настройки программы (setting.json).

* Значения по умолчанию описаны в DEFAULTS.
* Отсутствующие или испорченные ключи берутся из DEFAULTS — файл можно
  спокойно править руками.
* Запись атомарная: сначала во временный файл, затем замена; прошлая
  версия сохраняется как setting.json.bak.
"""
from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
from typing import Any

from . import paths

log = logging.getLogger("ayda.config")

SCHEMA = 5

DEFAULTS: dict[str, Any] = {
    "schema": SCHEMA,
    # auto | ru | en (имя файла в папке Lang без .json)
    "language": "auto",
    "hotkeys": {
        # Глобальные (работают из любой программы)
        "show": "Win+End",
        "show_back": "Shift+Win+End",
        # Внутри меню
        "help": "F1",
        "info": "Ctrl+F1",
        "sort": "F2",
        # F3 / Ctrl+F3 — в избранное / в исключённые, повторное нажатие убирает
        "favorite": "F3",
        "unfavorite": "",
        "exclude": "Ctrl+F3",
        "unexclude": "",
        "filter_favorites": "F5",
        "filter_excluded": "F4",
        "close": "F7",
        "close_all": "Ctrl+F7",
        "kill": "F8",
        "kill_all": "Ctrl+F8",
        "mark": "F6",
        "screenshot": "F9",
        "screenshot_file": "Alt+F9",
        "screenshots": "Ctrl+F9",
        "transparency": "F10",
        "passthrough": "Ctrl+F10",
        "settings": "F11",
        "profile_save": "Ctrl+F11",
        "profile_open": "Alt+F11",
        "toggle_hints": "F12",
    },
    "appearance": {
        # system | light | dark
        "theme": "system",
        # Имя файла темы в папке Themes (без .qss); пусто — встроенная тема
        "custom_theme": "",
        # Акцентный цвет "#RRGGBB"; пусто — как в Windows
        "accent": "",
        # Фон меню: none | blur | acrylic | mica (mica — Windows 11)
        "backdrop": "none",
        # Плотность подложки при размытии / Acrylic / Mica, %
        "backdrop_opacity": 75,
        "font_family": "Segoe UI",
        "font_size": 10,
        "icon_size": 32,
        # Ширина одного столбца, % от ширины экрана
        "column_width_percent": 30,
        # Максимальная высота меню, % от высоты рабочей области
        "max_height_percent": 90,
        # Столбцов не больше: 1 (при переполнении — прокрутка) или 2
        "columns": 2,
        # 0 = сколько поместится
        "max_rows_per_column": 0,
        # Непрозрачность меню в режимах F11 / Ctrl+F12, %
        "transparency_percent": 55,
        "show_exe": True,
        # Строка подсказок над поиском: всегда (True) или только по F12 (False)
        "show_hints": False,
    },
    "behavior": {
        # Задержка показа окна под курсором, мс (0 = выкл.)
        "preview_delay_ms": 500,
        # Не поднимать окна во весь экран (игры, видео)
        "preview_skip_fullscreen": True,
        # Разворачивать свёрнутые окна для показа (и сворачивать обратно)
        "preview_restore_minimized": True,
        "close_on_focus_loss": True,
        # cursor | active | primary — на каком экране показывать меню
        "screen": "cursor",
        "show_minimized": True,
        "show_untitled": False,
        # off | 1-0 | 01-99
        "row_numbering": "off",
        # start_asc | start_desc (окна одной программы — рядом)
        "sort_mode": "start_asc",
        "confirm_kill": True,
        "confirm_group": True,
        # Режим удержания: отпускание модификатора горячей клавиши — переключение
        "hold_mode": False,
        # Заменить системный Alt+Tab этим меню (низкоуровневый хук клавиатуры)
        "replace_alt_tab": False,
        # raise — поднимать окно под курсором; side — меню у края экрана, рядом миниатюра окна
        "menu_mode": "raise",
        # left | right — у какого края стоит меню в режиме side
        "side_position": "right",
        # Отступ меню от края экрана, % ширины экрана
        "side_offset_percent": 10,
    },
    # Правила исключений (см. app/rules.py)
    "exclusion_rules": [],
    "system": {
        # Запускать от имени администратора (окно UAC при запуске): нужно, чтобы управлять
        # окнами программ, запущенных от администратора
        "run_as_admin": True,
        "tray_icon": True,
        "autostart": False,
        "check_updates": False,
        "debug_log": False,
        "screenshots_dir": "",
    },
}


def _migrate(loaded: Any) -> bool:
    """Перенос старых настроек на новую схему. True — файл изменился."""
    if not isinstance(loaded, dict):
        return False
    changed = False
    schema = loaded.get("schema", 1) if isinstance(loaded.get("schema"), int) else 1
    if schema < 2:
        # 0.9: новая раскладка клавиш — меню берёт новые значения, глобальные сохраняются
        hk = loaded.get("hotkeys") if isinstance(loaded.get("hotkeys"), dict) else {}
        loaded["hotkeys"] = {k: hk[k] for k in ("show", "show_back") if k in hk}
        ap = loaded.get("appearance") if isinstance(loaded.get("appearance"), dict) else {}
        if ap.get("max_height_percent") == 80:
            ap["max_height_percent"] = 90
        if "hints" in ap:
            ap["show_hints"] = ap.pop("hints") != "hidden"
        loaded["appearance"] = ap
        changed = True
    if schema < 3:
        # 0.9 (промежуточная версия): список исключённых на Ctrl+F5
        hk = loaded.get("hotkeys")
        if isinstance(hk, dict) and hk.get("filter_excluded") == "F6":
            hk["filter_excluded"] = "Ctrl+F5"
        changed = True
    if schema < 4:
        # 0.9: F3 / Ctrl+F3 переключают избранное / исключённые, F4 — фильтр исключённых;
        # строка подсказок по умолчанию скрыта (F12)
        hk = loaded.get("hotkeys")
        if isinstance(hk, dict):
            old = {"favorite": "F3", "unfavorite": "Ctrl+F3", "exclude": "F4",
                   "unexclude": "Ctrl+F4", "filter_excluded": "Ctrl+F5"}
            new = {"favorite": "F3", "unfavorite": "", "exclude": "Ctrl+F3",
                   "unexclude": "", "filter_excluded": "F4"}
            for k, v in old.items():
                if hk.get(k, v) == v:
                    hk[k] = new[k]
        ap = loaded.get("appearance")
        if isinstance(ap, dict):
            ap["show_hints"] = False
        changed = True
    if schema < 5:
        # 0.9: отметить строку — F6 вместо Ins; значки по умолчанию 32
        hk = loaded.get("hotkeys")
        if isinstance(hk, dict):
            if hk.get("mark", "Ins") == "Ins":
                hk["mark"] = "F6"
            for k in ("filter_tray", "tray_pin", "tray_menu"):   # убранная функция «программы в трее»
                hk.pop(k, None)
        ap = loaded.get("appearance")
        if isinstance(ap, dict) and ap.get("icon_size", 24) == 24:
            ap["icon_size"] = 32
        changed = True
    bh = loaded.get("behavior")
    if isinstance(bh, dict) and bh.get("sort_mode") == "taskbar":
        bh["sort_mode"] = "start_asc"   # режим «как в панели задач» убран
        changed = True
    return changed


def _merge(defaults: Any, loaded: Any) -> Any:
    """Глубокое слияние: берём из loaded только ключи с подходящим типом."""
    if isinstance(defaults, dict):
        result = {}
        src = loaded if isinstance(loaded, dict) else {}
        for key, dval in defaults.items():
            result[key] = _merge(dval, src[key]) if key in src else copy.deepcopy(dval)
        # Неизвестные ключи сохраняем (на случай более новой версии файла)
        for key, lval in src.items():
            if key not in result:
                result[key] = lval
        return result
    if isinstance(defaults, bool):
        return loaded if isinstance(loaded, bool) else defaults
    if isinstance(defaults, (int, float)) and not isinstance(defaults, bool):
        if isinstance(loaded, (int, float)) and not isinstance(loaded, bool):
            return type(defaults)(loaded)
        return defaults
    if isinstance(defaults, str):
        return loaded if isinstance(loaded, str) else defaults
    return loaded if loaded is not None else defaults


class Config:
    def __init__(self, path: Path = paths.SETTINGS_FILE):
        self.path = path
        self.data: dict[str, Any] = copy.deepcopy(DEFAULTS)

    # --- доступ -------------------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    # --- файл ---------------------------------------------------------------
    def load(self) -> None:
        if not self.path.exists():
            log.info("Файл настроек не найден, создаю %s", self.path)
            self.save()
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            log.error("Не удалось прочитать %s: %s — использую значения по умолчанию", self.path, e)
            return
        migrated = _migrate(loaded)
        self.data = _merge(DEFAULTS, loaded)
        self.data["schema"] = SCHEMA
        if migrated:
            log.info("setting.json обновлён до схемы %s", SCHEMA)
            self.save()

    def save(self) -> None:
        write_json_atomic(self.path, self.data)


def write_json_atomic(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if path.exists():
            bak = path.with_suffix(path.suffix + ".bak")
            try:
                if bak.exists():
                    bak.unlink()
                path.replace(bak)
            except OSError:
                pass
        os.replace(tmp, path)
    except OSError as e:
        log.error("Не удалось сохранить %s: %s", path, e)


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as e:
        log.error("Не удалось прочитать %s: %s", path, e)
        return default
