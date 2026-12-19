# -*- coding: utf-8 -*-
"""Проверка обновлений через GitHub Releases (этап M10, по умолчанию выключена).

Программа ничего не скачивает и не устанавливает сама: при новой версии
показывается сообщение и пункт в меню трея, который открывает страницу выпуска.
Запрос — только к api.github.com, без каких-либо данных о пользователе.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, QTimer, Signal

from . import APP_NAME, REPO_URL, __version__

log = logging.getLogger("ayda.updates")

CHECK_INTERVAL_MS = 24 * 60 * 60 * 1000
FIRST_CHECK_DELAY_MS = 60 * 1000


def api_url() -> str:
    owner_repo = REPO_URL.rstrip("/").split("github.com/")[-1]
    return f"https://api.github.com/repos/{owner_repo}/releases/latest"


def parse_version(text: str) -> tuple[int, ...]:
    """'v0.9.1' → (0, 9, 1); всё, что не похоже на версию, → ()."""
    m = re.search(r"(\d+(?:\.\d+)*)", text or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def is_newer(remote: str, local: str = __version__) -> bool:
    r, loc = parse_version(remote), parse_version(local)
    if not r or not loc:
        return False
    n = max(len(r), len(loc))
    return r + (0,) * (n - len(r)) > loc + (0,) * (n - len(loc))


def fetch_latest(timeout: float = 15) -> dict:
    req = urllib.request.Request(api_url(), headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{APP_NAME}/{__version__}",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — адрес фиксированный
        data = json.loads(resp.read().decode("utf-8"))
    return {"version": str(data.get("tag_name") or data.get("name") or ""),
            "url": str(data.get("html_url") or f"{REPO_URL}/releases"),
            "notes": str(data.get("body") or "")[:2000]}


class UpdateChecker(QObject):
    # Результат: версия, адрес страницы; manual — проверка по кнопке (сообщать и об отсутствии обновлений)
    available = Signal(str, str, bool)
    up_to_date = Signal(bool)
    failed = Signal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self.check(manual=False))
        self._busy = False
        self.latest: tuple[str, str] | None = None   # (версия, адрес), если есть новее

    def set_enabled(self, on: bool) -> None:
        if on and not self._timer.isActive():
            # Первая проверка — через минуту после запуска, затем раз в сутки
            QTimer.singleShot(FIRST_CHECK_DELAY_MS, lambda: self._timer.isActive() and self.check(False))
            self._timer.start(CHECK_INTERVAL_MS)
        elif not on:
            self._timer.stop()

    def check(self, manual: bool) -> None:
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._work, args=(manual,), name="updates", daemon=True).start()

    def _work(self, manual: bool) -> None:
        try:
            info = fetch_latest()
        except urllib.error.HTTPError as e:
            log.info("Проверка обновлений: HTTP %s", e.code)
            self._busy = False
            # 404 — в репозитории ещё нет ни одного выпуска
            self.failed.emit("no_releases" if e.code == 404 else f"HTTP {e.code}", manual)
            return
        except Exception as e:  # сеть недоступна, лимит GitHub и т. п.
            log.info("Проверка обновлений не удалась: %s", e)
            self._busy = False
            self.failed.emit(str(e), manual)
            return
        self._busy = False
        log.info("Последний выпуск: %s (у нас %s)", info["version"], __version__)
        if is_newer(info["version"]):
            self.latest = (info["version"], info["url"])
            self.available.emit(info["version"], info["url"], manual)
        else:
            self.up_to_date.emit(manual)
