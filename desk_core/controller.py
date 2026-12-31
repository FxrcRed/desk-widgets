"""Controller lifecycle shared by the standalone launchers and Desk Widgets."""
from itertools import count
import threading
import time

from .unified_config import LANGUAGES, OPTIONS


class TrayProxy:
    def __init__(self, host):
        self.host = host

    def update_menu(self):
        self.host.update_tray_menu()


class CardRuntime:
    def _init_runtime(self, host, manage_tray, manage_autostart):
        self.host = host
        self._preference_lock = host._settings_lock if host is not None else threading.RLock()
        self._state_seq = count(1)
        self.manage_tray = host is None and manage_tray
        self.manage_autostart = host is None and manage_autostart
        self.tray = TrayProxy(host) if host is not None else None
        self._stop_event = threading.Event()
        self._loaded_event = threading.Event()
        self._cleanup_lock = threading.Lock()
        self._workers = set()
        self._ready = False

    def _launch(self, fn, name):
        def run():
            try:
                if not self._stop_event.is_set():
                    fn()
            finally:
                with self._cleanup_lock:
                    self._workers.discard(threading.current_thread())

        with self._cleanup_lock:
            if self._stop_event.is_set():
                return
            thread = threading.Thread(target=run, daemon=True, name=name)
            self._workers.add(thread)
            thread.start()

    def _start_tray(self, factory):
        if self.manage_tray:
            self.tray = factory(self)
            self.tray.start()

    def _reveal(self):
        def apply():
            if self._stop_event.is_set():
                return
            self._ready = True
            self.apply_visibility()
            if self.host is not None:
                self.host.schedule_rebalance("reveal")

        self._invoke_ui(apply, async_call=False)

    def apply_visibility(self):
        """Run on the WinForms thread, including on initial reveal."""
        if not self._ready or self._stop_event.is_set():
            return
        if self.host is None or self.host.is_widget_visible(self.widget_id):
            self.native.show_window_at_bottom(self._hwnd)
            self._push_wallpaper_alignment()
        else:
            self.native.hide_window(self._hwnd)

    def _setting(self, key, value):
        if self.host is not None and key in OPTIONS:
            self.host.set_preference(key, value)
        else:
            self.config.update(**{key: value})
            self.publish_settings()
            if self.tray:
                self.tray.update_menu()
        return self.get_ui_state()

    def publish_settings(self):
        self._push_state()

    def _effective_theme(self):
        pref = self.config.get("glass_theme", "dark")
        if pref == "auto":
            return "dark" if self.native.is_windows_dark_mode() else "light"
        return pref

    def set_glass_theme(self, theme):
        if theme in OPTIONS["glass_theme"]:
            with self._preference_lock:
                return self._setting("glass_theme", theme)
        return self.get_ui_state()

    def cycle_glass_theme(self):
        next_theme = {"dark": "light", "light": "clear", "clear": "dark"}
        with self._preference_lock:
            return self.set_glass_theme(next_theme[self._effective_theme()])

    def set_language(self, lang):
        if lang in LANGUAGES:
            with self._preference_lock:
                return self._setting("language", lang)
        return self.get_ui_state()

    def cycle_language(self):
        with self._preference_lock:
            return self.set_language("zh" if self.config.get("language", "en") == "en" else "en")

    def is_autostart_enabled(self):
        if self.host is not None:
            return self.host.is_autostart_enabled()
        return self.manage_autostart and self.native.get_autostart_enabled()

    def toggle_autostart(self):
        if self.host is not None:
            ok = self.host.toggle_autostart()
        else:
            ok = self.manage_autostart and self.native.set_autostart_enabled(
                not self.is_autostart_enabled(), self.script_path
            )
            if ok:
                self._push_state()
                if self.tray:
                    self.tray.update_menu()
        if not ok:
            error = "开机自启设置失败" if self.config.get("language") == "zh" else "Could not change autostart"
            return {"ok": False, "error": error}
        return self.get_ui_state()

    def _push_blur(self, collapse_desktop=False):
        arg = "{collapseDesktop:true}" if collapse_desktop else ""
        script = f"window.onWidgetBlur && window.onWidgetBlur({arg})"
        push = getattr(self, "_push_main_js", None) or self._push_js
        push(script)

    def _handle_deactivate(self):
        if self._bottom_hook is None:
            self.native.pin_to_desktop_bottom(self._hwnd)
        self._push_blur(False)
        if self.mode != "expanded" or self._drag_ctx is not None:
            return
        if self.native.is_desktop_foreground():
            self._push_blur(True)
            return

        def _recheck():
            if not self._stop_event.wait(0.05):
                if (
                    self.mode == "expanded"
                    and self._drag_ctx is None
                    and self.native.is_desktop_foreground()
                ):
                    self._push_blur(True)

        self._launch(_recheck, "DesktopBlurCheck")

    def _stop_extras(self):
        pass

    def cleanup_hooks(self):
        with self._cleanup_lock:
            if self._stop_event.is_set():
                return
            self._stop_event.set()
            self._loaded_event.set()  # interrupt a pending startup wait
        for worker in self._js_workers:
            worker.wake()
        try:
            self._stop_extras()
        finally:
            def release():
                if self._bottom_hook is not None:
                    self._bottom_hook.ReleaseHandle()
                    self._bottom_hook = None

            # A synchronous dispatch also drains any in-progress hook installation.
            self._invoke_ui(release, async_call=False)
            if self.manage_tray and self.tray:
                self.tray.stop()

    def join_workers(self, deadline):
        with self._cleanup_lock:
            workers = list(self._workers)
        for worker in [*self._js_workers, *workers]:
            if worker is not threading.current_thread():
                worker.join(max(0, deadline - time.monotonic()))

    def quit_app(self):
        if self.host is not None:
            return self.host.quit_all()
        self.cleanup_hooks()
        for window in (getattr(self, "reminder_window", None), self.window):
            if window:
                try:
                    window.destroy()
                except Exception:
                    pass
        self.join_workers(time.monotonic() + 2)
