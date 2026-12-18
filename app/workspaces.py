# -*- coding: utf-8 -*-
"""Профили (рабочие места): набор программ и расположение их окон (этап M9).

Файл data/workspaces.json:
    {"schema": 1, "items": [{"name": ..., "created": ..., "windows": [...]}]}

Сохранение: для каждого окна запоминаются путь exe, AUMID (приложения Магазина),
аргументы запуска, заголовок, класс окна, прямоугольник и состояние
(обычное / развёрнуто / свёрнуто).

Восстановление:
1. Уже открытые окна той же программы получают сохранённое расположение
   (сначала окно с тем же заголовком, затем с тем же классом, затем любое).
2. Для недостающих окон программа запускается, и её новые окна по мере
   появления (до 20 с) расставляются по местам.
"""
from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field

from PySide6.QtCore import QObject, QTimer, Signal

from . import paths, winapi
from .config import read_json, write_json_atomic
from .winapi.types import WindowInfo

log = logging.getLogger("ayda.workspaces")

SCHEMA = 1
WAIT_SECONDS = 20
POLL_MS = 500


@dataclass
class WsWindow:
    exe_path: str
    aumid: str = ""
    args: str = ""
    title: str = ""
    class_name: str = ""
    rect: list = field(default_factory=list)
    state: str = "normal"
    restore_max: bool = False

    @property
    def layout(self) -> dict:
        return {"rect": self.rect, "state": self.state, "restore_max": self.restore_max}


@dataclass
class Workspace:
    name: str
    created: float = field(default_factory=time.time)
    windows: list[WsWindow] = field(default_factory=list)


def args_from_cmdline(cmdline: str) -> str:
    """Аргументы из командной строки процесса (без пути к самой программе)."""
    s = (cmdline or "").strip()
    if not s:
        return ""
    if s.startswith('"'):
        end = s.find('"', 1)
        rest = s[end + 1:] if end > 0 else ""
    else:
        sp = s.find(" ")
        rest = s[sp + 1:] if sp > 0 else ""
    return rest.strip()


class WorkspaceStore:
    def __init__(self, path=None):
        self.path = path or paths.WORKSPACES_FILE
        self.items: list[Workspace] = []

    def load(self) -> None:
        data = read_json(self.path, {})
        raw_items = data.get("items", []) if isinstance(data, dict) else []
        self.items = []
        for raw in raw_items:
            if not isinstance(raw, dict) or not raw.get("name"):
                continue
            wins = []
            for rw in raw.get("windows", []):
                if isinstance(rw, dict) and rw.get("exe_path"):
                    known = {k: rw[k] for k in WsWindow.__dataclass_fields__ if k in rw}
                    try:
                        wins.append(WsWindow(**known))
                    except TypeError:
                        continue
            self.items.append(Workspace(str(raw["name"]), float(raw.get("created", 0) or 0), wins))

    def save(self) -> None:
        write_json_atomic(self.path, {"schema": SCHEMA, "items": [asdict(ws) for ws in self.items]})

    def names(self) -> list[str]:
        return [ws.name for ws in self.items]

    def get(self, name: str) -> Workspace | None:
        return next((ws for ws in self.items if ws.name == name), None)

    def put(self, ws: Workspace) -> None:
        """Добавить или заменить профиль с тем же именем."""
        for i, old in enumerate(self.items):
            if old.name == ws.name:
                self.items[i] = ws
                break
        else:
            self.items.append(ws)
        self.save()

    def remove(self, name: str) -> None:
        self.items = [ws for ws in self.items if ws.name != name]
        self.save()

    def rename(self, old: str, new: str) -> bool:
        if not new or (new != old and self.get(new)):
            return False
        ws = self.get(old)
        if ws is None:
            return False
        ws.name = new
        self.save()
        return True


def capture(name: str, items: list[WindowInfo]) -> Workspace:
    """Снимок окон в профиль (не запущенные программы и окна без пути пропускаются)."""
    ws = Workspace(name)
    for it in items:
        if it.hwnd <= 0 or it.extra.get("not_running") or not it.exe_path:
            continue
        try:
            layout = winapi.get_layout(it.hwnd)
        except Exception:
            log.exception("Положение окна %s", it.hwnd)
            layout = None
        if not layout:
            continue
        details = {}
        try:
            details = winapi.process_details(it.pid) if it.pid else {}
        except Exception:
            log.debug("Сведения о процессе %s недоступны", it.pid)
        ws.windows.append(WsWindow(
            exe_path=it.exe_path, aumid=details.get("aumid", ""),
            args=args_from_cmdline(details.get("cmdline", "")) if not details.get("aumid") else "",
            title=it.title, class_name=it.class_name, rect=list(layout["rect"]),
            state=layout["state"], restore_max=bool(layout.get("restore_max"))))
    return ws


def _pick(candidates: list[WindowInfo], want: WsWindow) -> WindowInfo | None:
    for test in (lambda c: c.title == want.title, lambda c: c.class_name == want.class_name, lambda c: True):
        for c in candidates:
            if test(c):
                return c
    return None


class WorkspaceManager(QObject):
    """Хранилище профилей и восстановление (запуск программ и ожидание их окон)."""
    finished = Signal(str, int, int, list)   # имя, расставлено окон, запущено программ, не найдено (exe)
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.store = WorkspaceStore()
        self.store.load()
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        self._job: dict | None = None

    # --- хранилище ---------------------------------------------------------
    def names(self) -> list[str]:
        return self.store.names()

    def save_from(self, name: str, items: list[WindowInfo]) -> Workspace:
        ws = capture(name, items)
        self.store.put(ws)
        log.info("Профиль «%s» сохранён: %d окон", name, len(ws.windows))
        self.changed.emit()
        return ws

    def remove(self, name: str) -> None:
        self.store.remove(name)
        self.changed.emit()

    def rename(self, old: str, new: str) -> bool:
        ok = self.store.rename(old, new)
        if ok:
            self.changed.emit()
        return ok

    def reload(self) -> None:
        self.store.load()
        self.changed.emit()

    def unique_name(self, base: str) -> str:
        names = set(self.names())
        if base not in names:
            return base
        n = 2
        while f"{base} {n}" in names:
            n += 1
        return f"{base} {n}"

    @property
    def busy(self) -> bool:
        return self._job is not None

    # --- восстановление ----------------------------------------------------
    def restore(self, name: str, launch_missing: bool = True) -> bool:
        ws = self.store.get(name)
        if ws is None or self._job is not None:
            return False
        current = winapi.enumerate_windows(True, False)
        used: set[int] = set()
        placed = 0
        pending: list[WsWindow] = []
        for want in ws.windows:
            cands = [c for c in current if c.hwnd not in used and c.exe_path.lower() == want.exe_path.lower()]
            got = _pick(cands, want)
            if got is not None:
                used.add(got.hwnd)
                if self._apply(got.hwnd, want):
                    placed += 1
            else:
                pending.append(want)
        launched = 0
        failed: list[str] = []
        if launch_missing:
            still = []
            for want in pending:
                if winapi.launch(want.exe_path, want.aumid, want.args):
                    launched += 1
                    still.append(want)
                else:
                    failed.append(want.exe_path)
            pending = still
        else:
            failed = [w.exe_path for w in pending]
            pending = []
        self._job = {"name": name, "pending": pending, "known": {c.hwnd for c in current},
                     "placed": placed, "launched": launched, "failed": failed,
                     "deadline": time.monotonic() + WAIT_SECONDS}
        log.info("Профиль «%s»: расставлено %d, запущено %d", name, placed, launched)
        if pending:
            self._timer.start()
        else:
            self._finish()
        return True

    def _apply(self, hwnd: int, want: WsWindow) -> bool:
        try:
            return winapi.set_layout(hwnd, want.layout)
        except Exception:
            log.exception("Не удалось расставить окно %s", hwnd)
            return False

    def _poll(self) -> None:
        job = self._job
        if job is None:
            self._timer.stop()
            return
        try:
            current = winapi.enumerate_windows(True, False)
        except Exception:
            current = []
        new = [c for c in current if c.hwnd not in job["known"]]
        for c in new:
            for want in job["pending"]:
                if c.exe_path.lower() == want.exe_path.lower():
                    job["known"].add(c.hwnd)
                    job["pending"].remove(want)
                    if self._apply(c.hwnd, want):
                        job["placed"] += 1
                    # Многие программы сами двигают окно сразу после запуска — повторяем позже
                    QTimer.singleShot(1500, lambda h=c.hwnd, w=want: winapi.is_window(h) and self._apply(h, w))
                    break
        if not job["pending"] or time.monotonic() > job["deadline"]:
            job["failed"].extend(w.exe_path for w in job["pending"])
            self._finish()

    def _finish(self) -> None:
        self._timer.stop()
        job, self._job = self._job, None
        if job:
            self.finished.emit(job["name"], job["placed"], job["launched"], job["failed"])
