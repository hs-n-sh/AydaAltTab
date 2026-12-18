# -*- coding: utf-8 -*-
"""Поиск по списку окон (этап M7).

Каждое слово запроса должно найтись в заголовке или имени программы:
1) как подстрока;
2) по первым буквам слов («vsc» → Visual Studio Code);
3) буквами вразбивку (подпоследовательность), если первая буква стоит в начале слова
   и совпадение не растянуто — чтобы короткие запросы не находили всё подряд.
Для каждого слова пробуются варианты: как набрано, транслитом («нотепад» → notepad)
и в другой раскладке («тщеузфв» → notepad, «ijhn» → шорт).
Слово вида #1234 ищет по началу PID.
Возвращаются позиции совпавших букв заголовка — для подсветки.
"""
from __future__ import annotations

from .winapi.types import WindowInfo

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}
_EN = "qwertyuiop[]asdfghjkl;'zxcvbnm,.`"
_RU = "йцукенгшщзхъфывапролджэячсмитьбюё"
_EN_TO_RU = dict(zip(_EN, _RU))
_RU_TO_EN = dict(zip(_RU, _EN))


def variants(token: str) -> list[str]:
    out = [token]
    tr = "".join(_TRANSLIT.get(c, c) for c in token)
    if tr != token:
        out.append(tr)
    for table in (_RU_TO_EN, _EN_TO_RU):
        sw = "".join(table.get(c, c) for c in token)
        if sw != token and sw not in out:
            out.append(sw)
    return out


def _word_start(s: str, i: int) -> bool:
    return i == 0 or not s[i - 1].isalnum() or (s[i].isupper() and s[i - 1].islower())


def _subsequence(text: str, low: str, tok: str) -> list[int] | None:
    """Буквы tok по порядку в text; первая — в начале слова; разброс ограничен."""
    if len(tok) < 2:
        return None
    for start in range(len(low)):
        if low[start] != tok[0] or not _word_start(text, start):
            continue
        pos, j = [start], start + 1
        for c in tok[1:]:
            j = low.find(c, j)
            if j < 0:
                break
            pos.append(j)
            j += 1
        else:
            if pos[-1] - pos[0] <= len(tok) * 3 + 2:
                return pos
    return None


def _acronym(text: str, low: str, tok: str) -> list[int] | None:
    """Первые буквы слов: «vsc» → Visual Studio Code."""
    if len(tok) < 2:
        return None
    starts = [i for i in range(len(text)) if text[i].isalnum() and _word_start(text, i)]
    for k in range(len(starts)):
        if low[starts[k]] != tok[0]:
            continue
        pos = [starts[k]]
        for c, idx in zip(tok[1:], starts[k + 1:]):
            if low[idx] != c:
                break
            pos.append(idx)
        if len(pos) == len(tok):
            return pos
    return None


def _find(text: str, tok: str) -> list[int] | None:
    low = text.lower()
    i = low.find(tok)
    if i >= 0:
        return list(range(i, i + len(tok)))
    return _subsequence(text, low, tok) or _acronym(text, low, tok)


def match(it: WindowInfo, query: str) -> tuple[bool, set[int]]:
    """(подходит ли строка, позиции букв заголовка для подсветки)."""
    hl: set[int] = set()
    for raw in query.lower().split():
        if raw.startswith("#") and len(raw) > 1:
            if not str(it.pid).startswith(raw[1:]):
                return False, set()
            continue
        found = False
        for tok in variants(raw):
            pos = _find(it.title, tok)
            if pos is not None:
                hl.update(pos)
                found = True
                break
            if _find(it.exe_name, tok) is not None:
                found = True
                break
        if not found:
            return False, set()
    return True, hl


def filter_items(items: list[WindowInfo], query: str) -> list[WindowInfo]:
    """Отбор строк; позиции подсветки сохраняются в it.extra['hl']."""
    result = []
    q = query.strip()
    for it in items:
        if not q:
            it.extra.pop("hl", None)
            result.append(it)
            continue
        ok, hl = match(it, q)
        if ok:
            it.extra["hl"] = hl
            result.append(it)
    return result
