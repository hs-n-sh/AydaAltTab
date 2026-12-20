# -*- coding: utf-8 -*-
"""Запуск приложения: настройки, язык, один экземпляр, трей, горячие клавиши, меню.

Аргументы командной строки:
  --show    показать меню в уже работающей копии (или запустить и показать)
  --exit    завершить работающую копию
  --debug   подробный лог
  --settings открыть настройки
  --replace занять место работающей копии (перезапуск от администратора)
"""
from __future__ import annotations

import logging
import sys

import json

from PySide6.QtCore import QFileSystemWatcher, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication

from . import APP_NAME, REPO_URL, __version__, autostart, i18n, keys, paths
from .config import Config
from .hotkeys import HotkeyManager
from .i18n import t
from .logging_utils import setup_logging
from .single_instance import SingleInstance
from .theme import build_palette, build_theme
from .ui.switcher import Switcher
from .ui.tray import Tray
from .workspaces import WorkspaceManager
from .kbhook import KeyboardHook
from .updates import UpdateChecker

log = logging.getLogger("ayda")


class AppController:
    def __init__(self, app: QApplication, config: Config, instance: SingleInstance):
        self.app = app
        self.config = config
        self.instance = instance
        self.theme = self._build_theme()
        app.setPalette(build_palette(self.theme))
        app.setStyleSheet(self.theme.qss)
        self.switcher = Switcher(config, self.theme)
        self.workspaces = WorkspaceManager(app)
        self.workspaces.finished.connect(self._profile_restored)
        self.switcher.workspaces = self.workspaces
        self.settings_dialog = None
        from . import winapi
        self.tray = Tray(app.windowIcon(), show_admin=winapi.IS_WINDOWS and not winapi.is_admin(),
                         profile_names=self.workspaces.names, profiles_busy=lambda: self.workspaces.busy)
        self.tray.profile_restore.connect(self.restore_profile)
        self.tray.profile_save.connect(self.save_profile_from_tray)
        self.switcher.profile_restore.connect(self.restore_profile)
        self.tray.admin_requested.connect(self.relaunch_as_admin)
        self.tray.show_requested.connect(lambda: self.switcher.open_menu())
        self.tray.settings_requested.connect(self.open_settings)
        self.switcher.settings_requested.connect(self.open_settings)
        self.tray.exit_requested.connect(self.quit)
        self.switcher.notify.connect(self.notify)
        self.switcher.save_config.connect(self.save_config)
        self.switcher.passthrough_changed.connect(self._passthrough_changed)
        if config.get("system.tray_icon"):
            self.tray.show()
        # Хук клавиатуры: замена Alt+Tab и режим удержания (M10)
        self.kbhook = KeyboardHook(app)
        self.kbhook.alt_tab.connect(self._on_alt_tab)
        self.kbhook.hold_released.connect(self.switcher.hold_released)
        self._update_hook(initial=True)
        # Проверка обновлений (M10, по умолчанию выключена)
        self.updates = UpdateChecker(app)
        self.updates.available.connect(self._update_available)
        self.updates.up_to_date.connect(self._up_to_date)
        self.updates.failed.connect(self._update_failed)
        self.tray.update_requested.connect(self._open_update_page)
        self.updates.set_enabled(bool(config.get("system.check_updates")))
        self.hotkeys = HotkeyManager()
        self.hotkeys.triggered.connect(self.on_hotkey)
        self.register_hotkeys()
        instance.command.connect(self.on_command)
        self._check_hotkeys()
        # Портативность: если папку перенесли, обновляем путь в автозапуске
        if config.get("system.autostart"):
            autostart.apply(True)
        self._autostart = bool(config.get("system.autostart"))
        # Слежение за setting.json: правки применяются без перезапуска
        self._config_snapshot = json.dumps(config.data, sort_keys=True)
        self._watcher = QFileSystemWatcher(self.app)
        self._watch_config()
        self._watcher.fileChanged.connect(lambda _p: self._reload_timer.start())
        self._watcher.directoryChanged.connect(lambda _p: self._reload_timer.start())
        self._reload_timer = QTimer(self.app)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.setInterval(300)
        self._reload_timer.timeout.connect(self.reload_config)

    def _build_theme(self):
        ap = self.config.get("appearance")
        return build_theme(ap["theme"], ap.get("accent", ""), ap.get("custom_theme", ""), paths.THEMES_DIR)

    def _watch_config(self) -> None:
        path = str(self.config.path)
        folder = str(self.config.path.parent)
        if folder not in self._watcher.directories():
            self._watcher.addPath(folder)
        if self.config.path.exists() and path not in self._watcher.files():
            # Атомарная запись заменяет файл — после каждой правки добавляем заново
            self._watcher.addPath(path)

    def reload_config(self) -> None:
        self._watch_config()
        if not self.config.path.exists():
            return
        try:
            json.loads(self.config.path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            log.error("setting.json содержит ошибку, изменения не применены: %s", e)
            self.notify(t("error.settings_invalid"))
            return
        self.config.load()
        snap = json.dumps(self.config.data, sort_keys=True)
        if snap == self._config_snapshot:
            return
        self._config_snapshot = snap
        log.info("setting.json изменён — применяю настройки")
        self.apply_settings()
        self._check_hotkeys()
        self.notify(t("msg.settings_applied"))

    def apply_settings(self) -> None:
        """Применить текущие настройки ко всему приложению (без перезапуска)."""
        i18n.set_language(self.config.get("language"))
        self.theme = self._build_theme()
        self.app.setPalette(build_palette(self.theme))
        self.app.setStyleSheet(self.theme.qss)
        self.switcher.apply_config(self.theme)
        if self.config.get("system.tray_icon"):
            self.tray.show()
        else:
            self.tray.hide()
        auto = bool(self.config.get("system.autostart"))
        if auto != self._autostart:
            if autostart.apply(auto):
                self._autostart = auto
            else:
                self.notify(t("error.autostart"))
        self._update_hook()
        self.updates.set_enabled(bool(self.config.get("system.check_updates")))
        # Пока открыто окно настроек, глобальные клавиши сняты (чтобы их можно было записать)
        if self.settings_dialog is None:
            self.register_hotkeys()

    def open_settings(self) -> None:
        from .ui.settings import SettingsDialog
        if self.settings_dialog is not None:
            self.settings_dialog.raise_()
            self.settings_dialog.activateWindow()
            return
        self.hotkeys.unregister_all()
        dlg = SettingsDialog(self.config, self.switcher.favorites, self.switcher.excluded, self.workspaces)
        dlg.profile_restore.connect(self.restore_profile)
        dlg.check_updates_requested.connect(lambda: self.updates.check(manual=True))
        self.settings_dialog = dlg
        self._settings_timer = QTimer(dlg)
        self._settings_timer.setSingleShot(True)
        self._settings_timer.setInterval(250)
        self._settings_timer.timeout.connect(self._settings_apply)
        dlg.changed.connect(self._settings_timer.start)
        dlg.exit_requested.connect(self.quit)
        dlg.finished.connect(self._settings_closed)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _settings_apply(self) -> None:
        self.save_config()
        self.apply_settings()

    def _settings_closed(self, _result: int) -> None:
        if self._settings_timer.isActive():
            self._settings_timer.stop()
        self.settings_dialog = None
        self._settings_apply()
        self._check_hotkeys()

    def save_config(self) -> None:
        """Сохранение настроек самой программой (без сообщения «настройки применены»)."""
        self.config.save()
        self._config_snapshot = json.dumps(self.config.data, sort_keys=True)

    def _check_hotkeys(self) -> None:
        problems = keys.check_hotkeys(self.config.get("hotkeys"))
        for p in problems:
            log.warning("Конфликт клавиш: %s", p)
        if problems:
            self.notify(t("error.hotkey_conflict", details="; ".join(problems[:3])))

    def register_hotkeys(self) -> None:
        self.hotkeys.unregister_all()
        busy = []
        for name in keys.GLOBAL_ACTIONS:
            key = self.config.get(f"hotkeys.{name}")
            if key and not self.hotkeys.register(name, key):
                busy.append(key)
        if busy:
            self.notify(t("error.hotkey_busy", key=", ".join(busy)))

    def _passthrough_changed(self, on: bool) -> None:
        """Ctrl+F12: пока меню пропускает ввод в окно под ним, вернуться можно глобальной клавишей."""
        key = self.config.get("hotkeys.passthrough")
        if on:
            if key and not self.hotkeys.register("passthrough", key):
                self.notify(t("error.hotkey_busy", key=key))
        else:
            self.hotkeys.unregister("passthrough")

    def on_hotkey(self, name: str) -> None:
        if name == "passthrough" or (name in ("show", "show_back") and self.switcher.passthrough):
            self.switcher.leave_passthrough()
        elif name in ("show", "show_back"):
            back = name == "show_back"
            if self.config.get("behavior.hold_mode") and self.kbhook.running:
                from .hotkeys import parse_hotkey
                parsed = parse_hotkey(self.config.get(f"hotkeys.{name}") or "")
                self._open_held(back, parsed[0] if parsed else 0)
            else:
                self.switcher.toggle_or_step(back=back)

    # --- удержание и Alt+Tab (M10) -----------------------------------------
    def _open_held(self, back: bool, mods: int) -> None:
        """Открыть меню (или шагнуть) в режиме удержания: отпускание модификатора — переключение."""
        was_open = self.switcher.isVisible()
        self.switcher.toggle_or_step(back=back)
        if not self.switcher.isVisible():
            return
        # Курсор при открытии уже стоит на предыдущем приложении — короткое нажатие
        # переключает на него, как в Alt+Tab
        if not was_open:
            self.kbhook.start_hold(mods)
            self.switcher.hold_active = bool(self.kbhook.logic.hold)

    def _on_alt_tab(self, back: bool) -> None:
        from .hotkeys import MOD_ALT
        self._open_held(back, MOD_ALT)

    def _update_hook(self, initial: bool = False) -> None:
        bh = self.config.get("behavior")
        need = bool(bh.get("hold_mode")) or bool(bh.get("replace_alt_tab"))
        self.kbhook.set_alt_tab(bool(bh.get("replace_alt_tab")))
        if need and not self.kbhook.running:
            if self.kbhook.available and not self.kbhook.start():
                self.notify(t("error.hook_failed"))
        elif not need and self.kbhook.running:
            self.kbhook.stop()

    # --- обновления (M10) --------------------------------------------------
    def _update_available(self, version: str, url: str, manual: bool) -> None:
        self.tray.set_update(version)
        self.notify(t("updates.available", version=version))
        if manual:
            self._info(t("updates.available_open", version=version), url)

    def _up_to_date(self, manual: bool) -> None:
        if manual:
            self._info(t("updates.up_to_date", version=__version__))

    def _update_failed(self, error: str, manual: bool) -> None:
        if manual:
            self._info(t("updates.no_releases") if error == "no_releases" else t("updates.failed", error=error))

    def _info(self, text: str, url: str = "") -> None:
        from PySide6.QtWidgets import QMessageBox
        parent = self.settings_dialog
        if url:
            if QMessageBox.question(parent, APP_NAME, text) == QMessageBox.StandardButton.Yes:
                self._open_update_page()
        else:
            QMessageBox.information(parent, APP_NAME, text)

    def _open_update_page(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        url = self.updates.latest[1] if self.updates.latest else f"{REPO_URL}/releases"
        QDesktopServices.openUrl(QUrl(url))

    def on_command(self, cmd: str) -> None:
        log.info("Команда от второй копии: %s", cmd)
        if cmd == "exit":
            self.quit()
        elif cmd == "settings":
            self.open_settings()
        else:
            self.switcher.open_menu()

    def relaunch_as_admin(self) -> None:
        """Перезапуск с правами администратора: нужен, чтобы управлять окнами «от админа»."""
        from . import winapi
        if getattr(sys, "frozen", False):
            exe, params = sys.executable, "--replace"
        else:
            exe, params = sys.executable, f'"{paths.BASE_DIR / "AydaAltTab.py"}" --replace'
        # Освобождаем клавиши и мьютекс заранее, чтобы новая копия могла их занять
        self.hotkeys.unregister_all()
        self.instance.release()
        if winapi.relaunch_as_admin(exe, params, str(paths.BASE_DIR)):
            log.info("Запущена копия от администратора, завершаюсь")
            self.quit()
            return
        log.info("Перезапуск от администратора отменён")
        self.instance.is_primary()
        self.instance.listen()
        self.register_hotkeys()
        self.notify(t("error.relaunch_failed"))

    # --- профили (M9) ------------------------------------------------------
    def save_profile_from_tray(self) -> None:
        from .ui.profiles_menu import ask_profile_name
        items = self.switcher.windows_for_profile()
        name = ask_profile_name(None, self.workspaces.unique_name(t("profiles.default_name")), len(items),
                                self.workspaces.names())
        if name:
            ws = self.workspaces.save_from(name, items)
            self.notify(t("profiles.saved", name=name, n=len(ws.windows)))

    def restore_profile(self, name: str) -> None:
        if self.workspaces.busy:
            self.notify(t("profiles.busy"))
            return
        self.switcher.dismiss(restore_focus=False)
        if not self.workspaces.restore(name):
            self.notify(t("profiles.not_found", name=name))

    def _profile_restored(self, name: str, placed: int, launched: int, failed: list) -> None:
        text = t("profiles.restored", name=name, placed=placed, launched=launched)
        if failed:
            import ntpath
            text += "\n" + t("profiles.failed", list=", ".join(sorted({ntpath.basename(f) for f in failed})))
        self.notify(text)

    def notify(self, text: str) -> None:
        log.info("Сообщение: %s", text)
        self.tray.message(text)

    def quit(self) -> None:
        self.hotkeys.unregister_all()
        self.kbhook.stop()
        self.tray.hide()
        self.app.quit()


def _elevate_if_needed(config: Config, instance: SingleInstance, argv: list[str]) -> bool:
    """Настройка «запускать от имени администратора»: перезапуск через UAC.
    True — запущена копия с правами, эта копия завершается. При отказе в UAC работаем без прав."""
    from . import winapi
    if not winapi.IS_WINDOWS or not config.get("system.run_as_admin") or "--no-admin" in argv:
        return False
    if winapi.is_admin():
        return False
    if getattr(sys, "frozen", False):
        exe, params = sys.executable, "--replace"
    else:
        exe, params = sys.executable, f'"{paths.BASE_DIR / "AydaAltTab.py"}" --replace'
    extra = " ".join(a for a in argv[1:] if a in ("--settings", "--show", "--debug"))
    instance.release()
    if winapi.relaunch_as_admin(exe, f"{params} {extra}".strip(), str(paths.BASE_DIR)):
        log.info("Запущена копия от имени администратора")
        return True
    log.info("Запуск от имени администратора отменён — работаем без прав")
    instance.is_primary()
    return False


def run(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    config = Config()
    paths.ensure_dirs()
    config.load()
    setup_logging(debug="--debug" in argv or bool(config.get("system.debug_log")))
    log.info("%s %s, Python %s, папка %s", APP_NAME, __version__, sys.version.split()[0], paths.BASE_DIR)
    i18n.set_language(config.get("language"))

    # Масштаб 125 % / 150 %: без округления, чтобы текст и значки были чёткими
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setStyle("Fusion")  # одинаковый вид окон и меню в светлой и тёмной теме
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    icon_path = paths.asset("icon.ico")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    instance = SingleInstance()
    if "--replace" in argv:
        # Перезапуск: ждём, пока прежняя копия освободит место
        instance.wait_primary(10)
    elif not instance.is_primary():
        cmd = "exit" if "--exit" in argv else ("settings" if "--settings" in argv else "show")
        instance.send(cmd)
        return 0
    if "--exit" in argv:
        return 0
    if _elevate_if_needed(config, instance, argv):
        return 0
    instance.listen()

    controller = AppController(app, config, instance)
    if "--settings" in argv:
        QTimer.singleShot(100, controller.open_settings)
    elif "--show" in argv:
        QTimer.singleShot(100, controller.switcher.open_menu)
    return app.exec()
