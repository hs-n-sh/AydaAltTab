# -*- coding: utf-8 -*-
"""Фасад системного слоя.

На Windows используются настоящие вызовы Win32 (ctypes). На других системах
подключается демонстрационный backend (fake) — он нужен только для разработки
и проверки интерфейса, в сборке для Windows не используется.
"""
from __future__ import annotations

import sys

from .types import WindowInfo

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    from .windows import (close_window, enumerate_windows, force_foreground,  # noqa: F401
                          foreground_window, is_window, set_round_corners)
    from .icons import window_icon  # noqa: F401
else:
    from .fake import (close_window, enumerate_windows, force_foreground,  # noqa: F401
                       foreground_window, is_window, set_round_corners, window_icon)

__all__ = ["WindowInfo", "IS_WINDOWS", "enumerate_windows", "window_icon", "force_foreground",
           "foreground_window", "is_window", "close_window", "set_round_corners"]
