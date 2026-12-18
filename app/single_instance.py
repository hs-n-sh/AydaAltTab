# -*- coding: utf-8 -*-
"""Один экземпляр программы: именованный мьютекс + локальный канал для команд.

Повторный запуск передаёт команду работающей копии (show / exit / settings)
и завершается.
"""
from __future__ import annotations

import getpass
import hashlib
import logging
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

log = logging.getLogger("ayda.instance")


def _key() -> str:
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return "AydaAltTab-" + hashlib.sha1(user.encode("utf-8", "ignore")).hexdigest()[:12]


class SingleInstance(QObject):
    command = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.name = _key()
        self._mutex = None
        self._server: QLocalServer | None = None

    def is_primary(self) -> bool:
        if sys.platform == "win32":
            from .winapi import _api as w
            import ctypes
            self._mutex = w.CreateMutexW(None, False, "Local\\" + self.name)
            if ctypes.get_last_error() == w.ERROR_ALREADY_EXISTS:
                return False
            return True
        # Не Windows (разработка): проверяем, отвечает ли сервер
        sock = QLocalSocket()
        sock.connectToServer(self.name)
        alive = sock.waitForConnected(200)
        sock.abort()
        return not alive

    def send(self, cmd: str) -> bool:
        sock = QLocalSocket()
        sock.connectToServer(self.name)
        if not sock.waitForConnected(1500):
            log.error("Работающая копия не отвечает")
            return False
        sock.write(cmd.encode("utf-8"))
        sock.flush()
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()
        return True

    def listen(self) -> None:
        QLocalServer.removeServer(self.name)
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_connection)
        if not self._server.listen(self.name):
            log.error("Не удалось открыть канал команд: %s", self._server.errorString())

    def _on_connection(self) -> None:
        sock = self._server.nextPendingConnection()
        if sock is None:
            return

        def read():
            data = bytes(sock.readAll()).decode("utf-8", "ignore").strip()
            if data:
                self.command.emit(data)
            sock.disconnectFromServer()

        if sock.bytesAvailable():
            read()
        else:
            sock.readyRead.connect(read)
