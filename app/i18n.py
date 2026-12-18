# -*- coding: utf-8 -*-
"""Локализация: плоские ключи из Lang/<код>.json, запасной язык — en."""
from __future__ import annotations

import json
import locale
import logging

from . import paths

log = logging.getLogger("ayda.i18n")

_strings: dict[str, str] = {}
_fallback: dict[str, str] = {}
current_lang = "en"


def _load(code: str) -> dict[str, str]:
    try:
        data = json.loads((paths.LANG_DIR / f"{code}.json").read_text(encoding="utf-8-sig"))
        return {k: v for k, v in data.items() if isinstance(v, str)}
    except (OSError, ValueError) as e:
        log.warning("Языковой файл %s не загружен: %s", code, e)
        return {}


def system_language() -> str:
    try:
        import ctypes
        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()  # type: ignore[attr-defined]
        primary = lcid & 0x3FF
        return {0x19: "ru", 0x09: "en"}.get(primary, "en")
    except Exception:
        loc = (locale.getlocale()[0] or "").lower()
        return "ru" if loc.startswith("ru") else "en"


def available_languages() -> list[str]:
    try:
        return sorted(p.stem for p in paths.LANG_DIR.glob("*.json"))
    except OSError:
        return ["en"]


def language_name(code: str) -> str:
    """Название языка из его файла (ключ _language)."""
    try:
        data = json.loads((paths.LANG_DIR / f"{code}.json").read_text(encoding="utf-8-sig"))
        return str(data.get("_language") or code)
    except (OSError, ValueError):
        return code


def set_language(code: str) -> None:
    global _strings, _fallback, current_lang
    if code in ("", "auto"):
        code = system_language()
    current_lang = code
    _fallback = _load("en")
    _strings = _fallback if code == "en" else _load(code)


def t(key: str, /, **kwargs) -> str:
    s = _strings.get(key) or _fallback.get(key) or key
    if kwargs:
        try:
            s = s.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            pass
    return s
