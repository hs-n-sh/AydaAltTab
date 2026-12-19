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
                          foreground_window, get_placement, is_fullscreen, is_hung, is_minimized,
                          is_topmost, is_window, maximize, place_below, restore_minimized,
                          set_round_corners, set_topmost, show_no_activate, was_maximized,
                          zorder_snapshot, process_details, launch,
                          list_processes, processes_by_path, kill_process, is_admin,
                          relaunch_as_admin, is_elevated, monitors, minimize, toggle_maximize, center_window, move_to_next_monitor, open_folder_of, file_properties, capture_window, get_layout, set_layout,
                          window_rect, set_click_through, set_backdrop, windows_build)
    from .icons import app_icon, window_icon  # noqa: F401
    from .windows import thumb_register, thumb_unregister, thumb_source_size, thumb_update  # noqa: F401
    from .tray import (enumerate_tray_apps, show_hidden_window, find_tray_icon,  # noqa: F401
                       open_overflow, click_at, tray_button_names, tray_tooltips, program_names, tray_icon_choices)
else:
    from .fake import (enumerate_tray_apps, show_hidden_window, find_tray_icon,  # noqa: F401
                       open_overflow, click_at, tray_button_names, tray_tooltips, program_names, tray_icon_choices, thumb_register,
                       thumb_unregister, thumb_source_size, thumb_update)
    from .fake import (close_window, enumerate_windows, force_foreground,  # noqa: F401
                       foreground_window, get_placement, is_fullscreen, is_hung, is_minimized,
                       is_topmost, is_window, maximize, place_below, restore_minimized,
                       set_round_corners, set_topmost, show_no_activate, was_maximized,
                       window_icon, zorder_snapshot, process_details, launch, app_icon,
                       list_processes, processes_by_path, kill_process, is_admin,
                       relaunch_as_admin, is_elevated, monitors, minimize, toggle_maximize, center_window, move_to_next_monitor, open_folder_of, file_properties, capture_window, get_layout, set_layout,
                          window_rect, set_click_through, set_backdrop, windows_build)

__all__ = ["WindowInfo", "IS_WINDOWS", "enumerate_windows", "window_icon", "force_foreground",
           "foreground_window", "is_window", "close_window", "set_round_corners",
           "zorder_snapshot", "is_topmost", "is_minimized", "is_hung", "is_fullscreen",
           "set_topmost", "place_below", "get_placement", "show_no_activate",
           "restore_minimized", "was_maximized", "maximize", "process_details", "launch",
           "app_icon", "list_processes", "processes_by_path", "kill_process", "is_admin",
           "relaunch_as_admin"] + [n.strip() for n in "is_elevated, monitors, minimize, toggle_maximize, center_window, move_to_next_monitor, open_folder_of, file_properties, capture_window, window_rect, set_click_through, set_backdrop, windows_build, get_layout, set_layout, enumerate_tray_apps, show_hidden_window, find_tray_icon, open_overflow, click_at, tray_button_names, tray_tooltips, program_names, tray_icon_choices, thumb_register, thumb_unregister, thumb_source_size, thumb_update".split(",")]
