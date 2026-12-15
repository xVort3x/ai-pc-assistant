from __future__ import annotations

import logging
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QLockFile, QStandardPaths
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .ui.widgets import clear_caches, warm_icons
from .bootstrap import build_services, config_dir
from .core.shortcuts import shortcuts_from
from .core.snippets import snippets_from
from .core.startup import set_run_at_login
from .ui import fonts, icons, theme
from .ui.expansion import ExpansionService
from .ui.hotkey import GlobalHotkey
from .ui.hover_band import install_hover_band
from .ui.main_window import TABS, LauncherWindow
from .ui.shortcuts import ShortcutManager


def _tab_roots() -> dict[str, str]:
    L = QStandardPaths.StandardLocation
    loc = {"Home": L.HomeLocation, "Desktop": L.DesktopLocation, "Downloads": L.DownloadLocation, "Documents": L.DocumentsLocation,
           "Pictures": L.PicturesLocation, "Music": L.MusicLocation, "Videos": L.MoviesLocation}
    return {n: QStandardPaths.writableLocation(loc[n]) or str(Path.home()) for n, _ in TABS}


def main() -> int:
    cfg = config_dir()
    logging.basicConfig(filename=cfg / "assistant.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    try:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY: let the launcher take focus when summoned
    except Exception:
        pass
    app.setApplicationName("AI PC Assistant")
    app.setWindowIcon(icons.app_icon())        # every dialog and message box inherits it
    fonts.ensure_registered()
    app.aboutToQuit.connect(clear_caches)

    lock = QLockFile(str(Path(tempfile.gettempdir()) / "pcassistant.lock"))
    if not lock.tryLock(100):
        return 0                                    # already running

    L = QStandardPaths.StandardLocation
    known = {"downloads": QStandardPaths.writableLocation(L.DownloadLocation),
             "documents": QStandardPaths.writableLocation(L.DocumentsLocation),
             "pictures": QStandardPaths.writableLocation(L.PicturesLocation),
             "music": QStandardPaths.writableLocation(L.MusicLocation),
             "videos": QStandardPaths.writableLocation(L.MoviesLocation),
             "desktop": QStandardPaths.writableLocation(L.DesktopLocation)}
    services = build_services(known_folders={k: v for k, v in known.items() if v})
    theme.apply_theme(services.settings.value.theme, app)
    set_run_at_login(services.settings.value.run_at_login)   # keep the Run key in sync with the setting
    hotkey = GlobalHotkey(lambda: win.toggle(), services.settings.value.hotkey)
    clip_hotkey = GlobalHotkey(lambda: win.summon_clipboard(), services.settings.value.clipboard_hotkey,
                               hotkey_id=0xA12)
    notes_hotkey = GlobalHotkey(lambda: win.quick_note(), services.settings.value.notes_hotkey,
                                hotkey_id=0xA13)
    def dispatch(sc):
        """A shortcut opens an app, one of the launcher's features, a web address or a file."""
        if sc.kind == "feature":
            win.open_feature(sc.target)
        elif sc.kind == "url":
            services.launcher.open_url(sc.target)
        else:
            services.launcher.launch(sc.target)

    shortcuts = ShortcutManager(lambda sc: dispatch(sc))
    expansion = ExpansionService(snippets_from(services.settings.value.snippets),
                                 enabled=services.settings.value.expand_snippets_globally)
    tray_ref: list = []

    def on_saved(st):
        theme.apply_theme(st.theme, app)
        if st.hotkey != hotkey.spec and not hotkey.rebind(st.hotkey) and tray_ref:
            tray_ref[0].showMessage("AI PC Assistant", f"{st.hotkey} is taken by another app; keeping {hotkey.spec}.")
        if st.clipboard_hotkey != clip_hotkey.spec and not clip_hotkey.rebind(st.clipboard_hotkey) and tray_ref:
            tray_ref[0].showMessage("AI PC Assistant",
                                    f"{st.clipboard_hotkey} is taken by another app; clipboard history keeps {clip_hotkey.spec}.")
        if st.notes_hotkey != notes_hotkey.spec:
            notes_hotkey.rebind(st.notes_hotkey)
        shortcuts.sync(shortcuts_from(st.app_shortcuts))
        expansion.update(snippets_from(st.snippets), st.expand_snippets_globally)
        set_run_at_login(st.run_at_login)
        if tray_ref:
            tray_ref[0].setToolTip(f"AI PC Assistant — press {hotkey.spec}")

    win = LauncherWindow(services, _tab_roots(), on_settings_saved=on_saved,
                         on_shortcuts_changed=lambda: shortcuts.sync(shortcuts_from(services.settings.value.app_shortcuts)))
    band = install_hover_band(app, win)          # one gray wash under the pointer, scoped to this launcher
    warm_icons(services.index.entries(), limit=1000)     # icons are ready before the launcher opens
    if services.index.needs_refresh():
        services.index.refresh_async(lambda _n: (win._refresh(), warm_icons(services.index.entries(), limit=1000)))

    tray = QSystemTrayIcon(icons.app_icon(), app)
    menu = QMenu()
    for text, fn in (("Open launcher", win.summon), ("Clipboard history", win.summon_clipboard),
                     ("New note", win.quick_note),
                     ("Settings…", lambda: (win.summon(), win.open_settings())),
                     ("Reindex apps", win._reindex)):
        a = QAction(text, menu); a.triggered.connect(fn); menu.addAction(a)
    menu.addSeparator()
    quit_a = QAction("Quit", menu); quit_a.triggered.connect(app.quit); menu.addAction(quit_a)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: win.toggle() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.setToolTip(f"AI PC Assistant — press {hotkey.spec}")
    tray.show(); tray_ref.append(tray)
    # say how to summon it: the hotkey is configurable, so this is the only reliable hint
    tray.showMessage("AI PC Assistant", f"Press {hotkey.spec} to open the launcher · "
                                        f"{clip_hotkey.spec} for the clipboard",
                     QSystemTrayIcon.MessageIcon.Information, 5000)
    shortcuts.failed.connect(lambda name, spec: tray.showMessage(
        "AI PC Assistant", f"{spec} is already taken; {name} has no shortcut.", QSystemTrayIcon.MessageIcon.Warning, 6000))
    win.timer_fired.connect(lambda label: tray.showMessage(
        "AI PC Assistant", f"Timer finished: {label}" if label else "Timer finished",
        QSystemTrayIcon.MessageIcon.Information, 8000))

    app.installNativeEventFilter(hotkey)
    app.installNativeEventFilter(clip_hotkey)
    app.installNativeEventFilter(notes_hotkey)
    if not hotkey.register() and sys.platform == "win32":
        tray.showMessage("AI PC Assistant", f"{hotkey.spec} is already in use by another app. Change it in Settings or use the tray icon.")
    if not clip_hotkey.register() and sys.platform == "win32":
        logging.getLogger(__name__).info("clipboard hotkey %s unavailable", clip_hotkey.spec)
    if not notes_hotkey.register() and sys.platform == "win32":
        logging.getLogger(__name__).info("notes hotkey %s unavailable", notes_hotkey.spec)
    shortcuts.sync(shortcuts_from(services.settings.value.app_shortcuts))
    app.aboutToQuit.connect(hotkey.unregister)
    app.aboutToQuit.connect(clip_hotkey.unregister)
    app.aboutToQuit.connect(notes_hotkey.unregister)
    app.aboutToQuit.connect(shortcuts.stop)
    app.aboutToQuit.connect(expansion.stop)

    win.summon()
    return app.exec()
