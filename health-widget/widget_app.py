import ctypes
import json
import os
from pathlib import Path
import threading
import time

import webview

from activity_tracker import ActivityTracker
from config_store import APP_DIR, ConfigStore, MAX_SIZES, MIN_SIZES, token_compact_rect
from health_store import HealthDataStore, frontend_data
from sound_engine import SoundEngine
from tray import WidgetTray
from wallpaper_blur import WallpaperBlurCache
import win32_glass as wg

UI_DIR = os.path.join(APP_DIR, "ui")
UI_INDEX_PATH = os.path.join(UI_DIR, "index.html")
UI_INDEX_URI = Path(UI_INDEX_PATH).resolve().as_uri()
REMINDER_INDEX_PATH = os.path.join(UI_DIR, "reminder.html")
REMINDER_INDEX_URI = Path(REMINDER_INDEX_PATH).resolve().as_uri()
WALLPAPER_BLUR_PATH = os.path.join(UI_DIR, "wallpaper_blur.jpg")

WINDOW_TITLE = "每日运动与健康 液态玻璃小组件"
REMINDER_TITLE = "久坐起身提醒"
REMINDER_LOGICAL_W = 388
REMINDER_LOGICAL_H = 122

LOG_PATH = os.path.join(APP_DIR, "widget.log")
LOG_MAX_BYTES = 512 * 1024
_LOG_LOCK = threading.Lock()


def _log_error(msg: str):
    try:
        with _LOG_LOCK:
            if os.path.isfile(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX_BYTES:
                try:
                    with open(LOG_PATH, "rb") as rf:
                        rf.seek(-LOG_MAX_BYTES // 2, os.SEEK_END)
                        tail = rf.read()
                    with open(LOG_PATH, "wb") as wf:
                        wf.write(tail)
                except Exception:
                    pass
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except Exception:
        pass


def _attach_desktop_bottom_hook(form):
    """Subclass WinForms HWND to intercept WM_WINDOWPOSCHANGING and lock Z-order to HWND_BOTTOM."""
    import System.Windows.Forms as WinForms

    class DesktopBottomHook(WinForms.NativeWindow):
        def WndProc(self, m):
            if m.Msg == wg.WM_WINDOWPOSCHANGING:
                try:
                    ptr = int(m.LParam.ToInt64())
                    if ptr:
                        wp = ctypes.cast(ptr, ctypes.POINTER(wg.WINDOWPOS)).contents
                        wp.hwndInsertAfter = wg.HWND_BOTTOM
                        wp.flags = wp.flags & (~wg.SWP_NOZORDER)
                except Exception:
                    pass
            super().WndProc(m)

    hook = DesktopBottomHook()
    hook.AssignHandle(form.Handle)
    return hook


class _CoalescingJsWorker:
    """Isolated per-window JS push thread that coalesces keyed updates so stale ticks never pile up."""

    def __init__(self, name: str, get_window_fn, stop_event: threading.Event):
        self._get_window = get_window_fn
        self._stop_event = stop_event
        self._cond = threading.Condition()
        self._keyed = {}     # key -> script (overwrites older pending script for same key)
        self._order = []     # FIFO of keys or (None, script) for non-coalesced calls
        self._thread = threading.Thread(target=self._run, daemon=True, name=name)
        self._thread.start()

    def push(self, script: str, coalesce_key: str | None = None):
        if self._stop_event.is_set():
            return
        with self._cond:
            if coalesce_key is not None:
                if coalesce_key not in self._keyed:
                    self._order.append(("key", coalesce_key))
                self._keyed[coalesce_key] = script
            else:
                self._order.append(("raw", script))
            self._cond.notify()

    def wake(self):
        with self._cond:
            self._cond.notify_all()

    def _run(self):
        while not self._stop_event.is_set():
            script = None
            with self._cond:
                while not self._order and not self._stop_event.is_set():
                    self._cond.wait(timeout=0.5)
                if self._stop_event.is_set():
                    break
                kind, val = self._order.pop(0)
                if kind == "key":
                    script = self._keyed.pop(val, None)
                else:
                    script = val
            if not script:
                continue
            win = self._get_window()
            if win is not None and not self._stop_event.is_set():
                try:
                    win.evaluate_js(script)
                except Exception:
                    pass


def reminder_rect(wa, scale):
    l, t, r, _ = wa
    pw, ph = round(REMINDER_LOGICAL_W * scale), round(REMINDER_LOGICAL_H * scale)
    return l + (r-l-pw)//2, t + round(16*scale), pw, ph


class WidgetController:
    def __init__(self, config: ConfigStore):
        self.config = config
        self.mode = "compact"
        self._compact_rect = None
        self._popup_rect = None
        self._data_lock = threading.RLock()
        self._data_seq = 0
        self._write_seq = 0
        self._audio_lock = threading.RLock()
        self.sound = SoundEngine(on_error=lambda msg: _log_error(f"audio: {msg}"))
        self._audio_phase = "working"
        self._audio_reset_seq = 0
        self._preview_timer = None
        self._bgm_preview = False
        self._bgm_playing = False
        self._privacy_mask = True
        self._state_seq = 0

        self.store = HealthDataStore()
        self.wp_cache = WallpaperBlurCache(WALLPAPER_BLUR_PATH)
        self.wp_meta = self.wp_cache.ensure_blurred()

        self.window = None
        self.reminder_window = None
        self.tray = None
        self.latest_data = None
        self._last_today_iso = ""

        self._stop_event = threading.Event()
        self._loaded_event = threading.Event()
        self._reminder_loaded_event = threading.Event()
        self._refresh_lock = threading.Lock()
        self._refresh_flag_lock = threading.Lock()
        self._is_refreshing = False
        self._suppress_geo_save = False
        self._geo_lock = threading.Lock()
        self._geo_timer = None
        self._mode_gen = 0

        self._hwnd = 0
        self._form = None
        self._bottom_hook = None
        self._rem_hwnd = 0
        self._rem_form = None
        self._reminder_should_show = False

        self._nav_handlers = []
        self._cleanup_lock = threading.Lock()
        self._cleaned_up = False

        self._drag_lock = threading.Lock()
        self._drag_ctx = None

        # Isolated per-window JS push workers
        self._main_js = _CoalescingJsWorker(
            "MainJsPushWorker",
            lambda: self.window if self._loaded_event.is_set() else None,
            self._stop_event,
        )
        self._rem_js = _CoalescingJsWorker(
            "ReminderJsPushWorker",
            lambda: self.reminder_window if self._reminder_loaded_event.is_set() else None,
            self._stop_event,
        )

        self.tracker = ActivityTracker(
            get_settings_fn=self.config.snapshot,
            on_state_change=self._on_tracker_tick,
            on_popup_visibility=self._on_popup_visibility,
            on_break_completed=self._on_break_completed,
        )

    def _push_main_js(self, script: str, coalesce_key: str | None = None):
        self._main_js.push(script, coalesce_key=coalesce_key)

    def _push_rem_js(self, script: str, coalesce_key: str | None = None):
        if not self._reminder_loaded_event.is_set():
            return
        self._rem_js.push(script, coalesce_key=coalesce_key)

    def _cancel_geo_timer(self):
        with self._geo_lock:
            if self._geo_timer is not None:
                self._geo_timer.cancel()
                self._geo_timer = None

    def _invoke_ui(self, fn, form=None, async_call=True):
        target_form = form if form is not None else self._form
        if target_form is None:
            return
        try:
            import System.Windows.Forms as WinForms

            if target_form.IsDisposed:
                return
            invoker = WinForms.MethodInvoker(fn)
            if target_form.InvokeRequired:
                if async_call:
                    target_form.BeginInvoke(invoker)
                else:
                    target_form.Invoke(invoker)
            else:
                fn()
        except Exception as exc:
            _log_error(f"_invoke_ui error: {exc}")

    def _get_scale(self, hwnd=None) -> float:
        h = hwnd or self._hwnd
        if h:
            return wg.get_dpi_scale(h)
        return 1.0

    def _effective_dark(self) -> bool:
        pref = self.config.get("glass_theme", "dark")
        if pref == "dark":
            return True
        if pref == "light":
            return False
        return wg.is_windows_dark_mode()

    def _get_privacy_mask(self) -> bool:
        with self._data_lock:
            if self.mode != "expanded":
                self._privacy_mask = True
                return True
            return bool(self._privacy_mask)

    def _get_wallpaper_alignment(self, override_px=None, override_py=None):
        scale = self._get_scale()
        if self._hwnd:
            px, py, pw, ph = wg.get_window_rect(self._hwnd)
        else:
            px = (self.config.get("x") or 0) * scale
            py = (self.config.get("y") or 0) * scale
            pw, ph = (round(v * scale) for v in self.config.get_mode_size(self.mode))
        if override_px is not None and override_py is not None:
            px, py = override_px, override_py
        l, t, r, b = wg.monitor_bounds(px + pw // 2, py + ph // 2)
        # CSS scales the complete blurred image to this monitor's physical extent.
        sw, sh = max(pw, r-l), max(ph, b-t)
        lx = round(max(0, min(px-l, sw-pw)) / scale, 2)
        ly = round(max(0, min(py-t, sh-ph)) / scale, 2)
        return {
            "ok": bool(self.wp_meta.get("ok")),
            "version": self.wp_meta.get("version", 0),
            "screen_lw": round(sw / scale, 2),
            "screen_lh": round(sh / scale, 2),
            "win_lx": lx,
            "win_ly": ly,
        }

    def _push_wallpaper_alignment(self, override_px=None, override_py=None):
        wp = self._get_wallpaper_alignment(override_px, override_py)
        payload = json.dumps(wp, ensure_ascii=False)
        self._push_main_js(f"window.onWallpaperSync && window.onWallpaperSync({payload})", coalesce_key="wallpaper")

    def _apply_initial_glass(self, form=None, hwnd=None, is_popup=False):
        f = form if form is not None else self._form
        h = hwnd if hwnd is not None else self._hwnd
        if not h or f is None:
            return
        from System.Drawing import Color

        try:
            f.BackColor = Color.FromArgb(0, 0, 0)
            if hasattr(f, "webview") and f.webview is not None:
                f.webview.DefaultBackgroundColor = Color.Transparent
        except Exception:
            pass
        wg.apply_per_pixel_glass(h)
        if is_popup:
            wg.configure_topmost_noactivate_popup(h)
        else:
            wg.hide_from_taskbar_and_alttab(h)

    def _clear_size_bounds(self):
        if self._form is None or self._form.IsDisposed:
            return
        from System.Drawing import Size

        self._form.MinimumSize = Size(0, 0)
        self._form.MaximumSize = Size(0, 0)

    def _apply_size_bounds(self, mode: str):
        if self._form is None or self._form.IsDisposed:
            return
        from System.Drawing import Size

        scale = self._get_scale()
        min_w, min_h = MIN_SIZES[mode]
        max_w, max_h = MAX_SIZES[mode]
        self._form.MinimumSize = Size(0, 0)
        self._form.MaximumSize = Size(int(round(max_w * scale)), int(round(max_h * scale)))
        self._form.MinimumSize = Size(int(round(min_w * scale)), int(round(min_h * scale)))

    def _attach_navigation_guard(self, form, allowed_uri: str):
        if form is None:
            return
        try:
            wv = getattr(form, "webview", None)
            if wv is None:
                return
            try:
                wv.AllowExternalDrop = False
            except Exception:
                pass
            core = getattr(wv, "CoreWebView2", None)
            if core is None:
                return
            allowed = allowed_uri.lower()

            def _on_nav_starting(sender, args):
                try:
                    uri = str(getattr(args, "Uri", "") or "")
                    base_uri = uri.split("#", 1)[0].split("?", 1)[0].lower()
                    if base_uri != allowed:
                        args.Cancel = True
                except Exception:
                    pass

            def _on_new_window(sender, args):
                try:
                    args.Handled = True
                except Exception:
                    pass

            self._nav_handlers.extend([_on_nav_starting, _on_new_window])
            core.NavigationStarting += _on_nav_starting
            core.NewWindowRequested += _on_new_window

            settings = getattr(core, "Settings", None)
            if settings is not None:
                for attr, val in (
                    ("IsZoomControlEnabled", False),
                    ("IsPinchZoomEnabled", False),
                    ("IsStatusBarEnabled", False),
                    ("AreDefaultContextMenusEnabled", False),
                ):
                    try:
                        setattr(settings, attr, val)
                    except Exception:
                        pass
        except Exception as exc:
            _log_error(f"Navigation guard attach skipped: {exc}")

    def _wait_for_native_form(self, win, label="main", max_wait_sec=20.0):
        if win is None:
            return None
        deadline = time.monotonic() + max_wait_sec
        while time.monotonic() < deadline and not self._stop_event.is_set():
            cand = getattr(win, "native", None)
            if cand is not None:
                try:
                    if cand.IsHandleCreated:
                        return cand
                except Exception:
                    return cand
            time.sleep(0.04)
        _log_error(f"Timed out waiting for pywebview native form handle ({label}).")
        return None

    def _setup_main_window(self):
        form = self._wait_for_native_form(self.window, "main", max_wait_sec=25.0)
        if form is None:
            return False
        self._form = form
        self._hwnd = int(form.Handle.ToInt64())

        def init_main_on_ui():
            import System.Windows.Forms as WinForms

            try:
                self._bottom_hook = _attach_desktop_bottom_hook(form)
            except Exception as exc:
                _log_error(f"Bottom hook attach failed: {exc}")

            def on_sys_theme_change():
                self._apply_initial_glass()
                self._push_state()
                self._push_reminder_state()

            form.update_title_bar_theme = on_sys_theme_change
            self._apply_size_bounds(self.mode)
            self._place_initial_window()
            self._apply_initial_glass()
            wg.pin_to_desktop_bottom(self._hwnd)

            def on_size_changed(sender, e):
                if form.WindowState == WinForms.FormWindowState.Minimized:
                    def _recover():
                        time.sleep(0.14)

                        def _do_restore():
                            try:
                                if not form.IsDisposed and form.WindowState == WinForms.FormWindowState.Minimized:
                                    form.WindowState = WinForms.FormWindowState.Normal
                                    wg.pin_to_desktop_bottom(self._hwnd)
                                    self._push_wallpaper_alignment()
                            except Exception:
                                pass

                        self._invoke_ui(_do_restore)

                    threading.Thread(target=_recover, daemon=True).start()
                    return
                if not self._suppress_geo_save and self._drag_ctx is None:
                    self._schedule_geometry_save()

            def on_location_changed(sender, e):
                if self._suppress_geo_save or self._drag_ctx is not None:
                    return
                if form.WindowState == WinForms.FormWindowState.Minimized:
                    return
                self._push_wallpaper_alignment()
                self._schedule_geometry_save()

            def on_deactivate(sender, e):
                wg.pin_to_desktop_bottom(self._hwnd)
                self._push_main_js("window.onWidgetBlur && window.onWidgetBlur()")

            form.LocationChanged += on_location_changed
            form.SizeChanged += on_size_changed
            form.Deactivate += on_deactivate

        self._invoke_ui(init_main_on_ui, form=form, async_call=False)
        return True

    def _setup_reminder_window_async(self):
        """Initialize the hidden reminder popup independently so it NEVER blocks main window reveal."""
        rem_form = self._wait_for_native_form(self.reminder_window, "reminder", max_wait_sec=30.0)
        if rem_form is None:
            return
        self._rem_form = rem_form
        self._rem_hwnd = int(rem_form.Handle.ToInt64())

        def init_rem_on_ui():
            if rem_form.IsDisposed:
                return

            def _guard_hidden(sender, e):
                if not self._reminder_should_show and rem_form.Visible:
                    try:
                        rem_form.Visible = False
                    except Exception:
                        pass
                    wg.hide_window(self._rem_hwnd)

            rem_form.VisibleChanged += _guard_hidden
            rem_form.Shown += _guard_hidden
            self._apply_initial_glass(form=rem_form, hwnd=self._rem_hwnd, is_popup=True)
            if not self._reminder_should_show:
                try:
                    rem_form.Visible = False
                except Exception:
                    pass
                wg.hide_window(self._rem_hwnd)

        self._invoke_ui(init_rem_on_ui, form=rem_form, async_call=False)
        self._reminder_loaded_event.wait(timeout=10.0)
        self._invoke_ui(
            lambda: self._attach_navigation_guard(self._rem_form, REMINDER_INDEX_URI),
            form=self._rem_form,
            async_call=False,
        )
        # Re-sync visibility in case popup was requested while reminder window was still initializing
        if self._reminder_should_show:
            self._on_popup_visibility(True)
        else:
            self._on_popup_visibility(False)

    def _place_initial_window(self):
        if not self._hwnd:
            return
        scale = self._get_scale()
        w, h = self.config.get_mode_size("compact")
        pw, ph = int(round(w * scale)), int(round(h * scale))

        saved_x = self.config.get("x")
        saved_y = self.config.get("y")
        if saved_x is None or saved_y is None:
            peer = token_compact_rect()
            if peer:
                saved_x, saved_y = peer[0], peer[1] + peer[3] + 14
        if saved_x is None or saved_y is None:
            wa = wg.get_monitor_work_area_for_window(self._hwnd)
            wa_l, wa_t, wa_r, wa_b = wa
            margin = int(round(24 * scale))
            px = wa_r - pw - margin
            py = wa_t + margin + int(round(310 * scale))
        else:
            px = int(round(saved_x * scale))
            py = int(round(saved_y * scale))
            wa = wg.get_monitor_work_area_for_point(px + pw // 2, py + ph // 2)
        px, py = wg.compact_position(px, py, pw, ph, wa)
        self._compact_rect = (px, py, pw, ph)
        if self.mode == "expanded":
            px, py, pw, ph = self._expanded_rect(self._compact_rect, wa, scale)

        self._suppress_geo_save = True
        try:
            wg.set_window_bounds(self._hwnd, px, py, pw, ph)
        finally:
            self._suppress_geo_save = False
        self._push_wallpaper_alignment(px, py)

    def _schedule_geometry_save(self):
        with self._geo_lock:
            if self._geo_timer is not None:
                self._geo_timer.cancel()
            gen = self._mode_gen
            timer = threading.Timer(0.35, self._persist_current_geometry, kwargs={"expected_gen": gen})
            timer.daemon = True
            self._geo_timer = timer
            timer.start()

    def _persist_current_geometry(self, override_rect=None, override_mode=None, expected_gen=None):
        if expected_gen is not None:
            with self._geo_lock:
                if expected_gen != self._mode_gen:
                    return
        if override_rect is not None:
            px, py, pw, ph = override_rect
        elif self._hwnd:
            px, py, pw, ph = wg.get_window_rect(self._hwnd)
        else:
            return
        if pw <= 0 or ph <= 0:
            return
        scale = self._get_scale()
        lx = int(round(px / scale))
        ly = int(round(py / scale))
        lw = int(round(pw / scale))
        lh = int(round(ph / scale))
        mode = override_mode or self.mode
        with self._geo_lock:
            if expected_gen is not None and expected_gen != self._mode_gen:
                return
            changes = {f"{mode}_width": lw, f"{mode}_height": lh}
            if mode == "compact" and override_rect is not None:
                changes.update(x=lx, y=ly)
                self._compact_rect = override_rect
            if any(self.config.get(k) != v for k, v in changes.items()):
                self.config.update(**changes)

    # ---- Smooth Pointer-Capture Move & 8-Direction Resize ----
    def begin_pointer_op(self, edge: str, seq=None):
        if not self._hwnd or edge not in wg.VALID_POINTER_EDGES:
            return False
        self._cancel_geo_timer()
        mx, my = wg.get_cursor_pos()
        wx, wy, ww, wh = wg.get_window_rect(self._hwnd)
        if ww <= 0 or wh <= 0:
            return False
        scale = self._get_scale()
        mode = self.mode
        min_w, min_h = MIN_SIZES[mode]
        max_w, max_h = MAX_SIZES[mode]
        wa = wg.get_monitor_work_area_for_window(self._hwnd)
        with self._drag_lock:
            self._drag_ctx = {
                "seq": seq,
                "edge": edge,
                "mode": mode,
                "start_mx": mx,
                "start_my": my,
                "start_x": wx,
                "start_y": wy,
                "start_w": ww,
                "start_h": wh,
                "min_w": int(round(min_w * scale)),
                "min_h": int(round(min_h * scale)),
                "max_w": int(round(max_w * scale)),
                "max_h": int(round(max_h * scale)),
                "wa": wa,
            }
        return True

    def step_pointer_op(self):
        with self._drag_lock:
            ctx = self._drag_ctx
        if not ctx or not self._hwnd:
            return None

        mx, my = wg.get_cursor_pos()
        dx = mx - ctx["start_mx"]
        dy = my - ctx["start_my"]
        edge = ctx["edge"]
        ml, mt, mr, mb = ctx["wa"]

        x = ctx["start_x"]
        y = ctx["start_y"]
        w = ctx["start_w"]
        h = ctx["start_h"]
        min_w, max_w = ctx["min_w"], ctx["max_w"]
        min_h, max_h = ctx["min_h"], ctx["max_h"]

        if edge == "move":
            vx1, vy1, vx2, vy2 = wg.get_virtual_screen_bounds()
            x = max(vx1, min(x + dx, vx2 - w))
            y = max(vy1, min(y + dy, vy2 - h))
        else:
            right_edge = x + w
            bottom_edge = y + h
            if "e" in edge:
                w = max(min_w, min(max_w, w + dx, mr - x))
            if "s" in edge:
                h = max(min_h, min(max_h, h + dy, mb - y))
            if "w" in edge:
                new_x = max(ml, min(right_edge - min_w, x + dx))
                new_w = min(max_w, right_edge - new_x)
                x = right_edge - new_w
                w = new_w
            if "n" in edge:
                new_y = max(mt, min(bottom_edge - min_h, y + dy))
                new_h = min(max_h, bottom_edge - new_y)
                y = bottom_edge - new_h
                h = new_h

        self._invoke_ui(lambda: wg.set_window_bounds(self._hwnd, x, y, w, h), async_call=False)
        return self._get_wallpaper_alignment(x, y)

    def end_pointer_op(self, seq=None):
        with self._drag_lock:
            ctx = self._drag_ctx
            if ctx is None:
                return False
            if seq is not None and ctx.get("seq") is not None and ctx.get("seq") != seq:
                return False
            self._drag_ctx = None
        if ctx and self._hwnd:
            x, y, w, h = wg.get_window_rect(self._hwnd)
            # Always clamp into nearest physical monitor's work area so multi-monitor dead zones are impossible
            wa = wg.get_monitor_work_area_for_point(x + w // 2, y + h // 2)
            cx, cy = wg.clamp_position_to_work_area(x, y, w, h, wa)
            if cx != x or cy != y:
                self._invoke_ui(lambda: wg.set_window_bounds(self._hwnd, cx, cy, w, h), async_call=False)
                x, y = cx, cy
            rect = (x, y, w, h)
            if ctx["mode"] == "compact" or ctx["edge"] != "move":
                self._persist_current_geometry(override_rect=rect, override_mode=ctx["mode"])
            self._push_wallpaper_alignment(x, y)
            return True
        return False

    # ---- State & Data Push ----
    def get_ui_state(self):
        with self._data_lock:
            self._state_seq += 1
            seq = self._state_seq
        snap = self.config.snapshot()
        snap["state_seq"] = seq
        snap["mode"] = self.mode
        snap["bgm_preview"] = self._bgm_preview
        snap["privacy_mask"] = self._get_privacy_mask()
        snap["effective_theme"] = "dark" if self._effective_dark() else "light"
        snap["autostart"] = self.is_autostart_enabled()
        snap["refreshing"] = self._is_refreshing
        snap["wallpaper"] = self._get_wallpaper_alignment()
        return snap

    def _push_state(self):
        payload = json.dumps(self.get_ui_state(), ensure_ascii=False)
        self._push_main_js(f"window.onHostState && window.onHostState({payload})", coalesce_key="state")

    def _public_data(self):
        with self._data_lock:
            if self.latest_data is None:
                self.latest_data = self.store.load()
                self._data_seq += 1
            return dict(frontend_data(self.latest_data, self._get_privacy_mask()),
                        data_seq=self._data_seq)

    def _push_data(self, sync_privacy=False):
        with self._data_lock:
            self._data_seq += 1
            data = self._public_data()
            payload = json.dumps(data, ensure_ascii=False)
            script = f"window.onHealthData && window.onHealthData({payload})"
            if sync_privacy:
                state = json.dumps(self.get_ui_state(), ensure_ascii=False)
                script = f"window.onHostState?.({state});" + script
            self._push_main_js(script, coalesce_key="data")
            return data

    def _get_reminder_wallpaper_alignment(self):
        scale = self._get_scale(self._rem_hwnd) if self._rem_hwnd else self._get_scale()
        sw = self.wp_meta.get("screen_w", 1920)
        sh = self.wp_meta.get("screen_h", 1080)
        px, py, _, _ = self._popup_rect or reminder_rect(wg.get_primary_work_area(), scale)
        lx, ly = round(px / scale, 2), round(py / scale, 2)
        return {
            "ok": bool(self.wp_meta.get("ok")),
            "version": self.wp_meta.get("version", 0),
            "screen_lw": round(sw / scale, 2),
            "screen_lh": round(sh / scale, 2),
            "win_lx": lx,
            "win_ly": ly,
        }

    def _push_reminder_state(self, tracker_snap=None):
        t = dict(tracker_snap) if tracker_snap is not None else self.tracker.snapshot()
        t["effective_theme"] = "dark" if self._effective_dark() else "light"
        t["today_breaks"] = self.store.get_today_stand_breaks()
        main_payload = json.dumps(t, ensure_ascii=False)
        self._push_main_js(f"window.onTrackerUpdate && window.onTrackerUpdate({main_payload})", coalesce_key="tracker")
        if self._rem_hwnd and self._popup_rect and self._reminder_should_show:
            t["wallpaper"] = self._get_reminder_wallpaper_alignment()
            rem_payload = json.dumps(t, ensure_ascii=False)
            self._push_rem_js(f"window.onReminderUpdate && window.onReminderUpdate({rem_payload})", coalesce_key="reminder")

    def _on_tracker_tick(self, snap):
        with self._audio_lock:
            if snap["phase"] != self.tracker.phase or snap["reset_seq"] != self.tracker.reset_seq:
                return
            phase = snap["phase"]
            changed = phase != self._audio_phase
            reset = snap["reset_seq"] != self._audio_reset_seq
            previous = self._audio_phase
            self._audio_phase = phase
            self._audio_reset_seq = snap["reset_seq"]
            ended_preview = self._bgm_preview and (changed or reset)
            if ended_preview:
                self._cancel_preview_locked()
            self._sync_bgm_locked()
            if changed and self.config.get("sound_enabled"):
                cue = {"reminding": "stand_up", "break_done": "break_done"}.get(phase)
                if phase == "working" and previous == "break_done":
                    cue = "resume_work"
                if cue:
                    self.sound.chime(cue)
        if ended_preview:
            self._push_state()
        if changed and self.tray:
            self.tray.update_menu()
        self._push_reminder_state(snap)

    def _sync_bgm_locked(self):
        wanted = self._bgm_preview or (self.tracker.phase == "resting"
                                      and self.config.get("reminder_enabled")
                                      and self.config.get("bgm_enabled"))
        if wanted != self._bgm_playing:
            self.sound.set_bgm(wanted)
            self._bgm_playing = wanted

    def _cancel_preview_locked(self):
        if self._preview_timer:
            self._preview_timer.cancel()
            self._preview_timer = None
        self._bgm_preview = False

    def stop_preview(self):
        with self._audio_lock:
            if not self._bgm_preview:
                return
            self._cancel_preview_locked()
            self._sync_bgm_locked()
        self._push_state()

    def preview_bgm(self):
        with self._audio_lock:
            if self._bgm_preview:
                self._cancel_preview_locked()
            elif self.tracker.phase != "resting" and self.mode == "expanded":
                self._bgm_preview = True
                self._preview_timer = threading.Timer(24, self.stop_preview)
                self._preview_timer.daemon = True
                self._preview_timer.start()
            self._sync_bgm_locked()
        self._push_state()
        return self.get_ui_state()

    def toggle_audio(self, key):
        if key not in ("sound_enabled", "bgm_enabled"):
            raise ValueError("无效音频选项")
        with self._audio_lock:
            self.config.update(**{key: not self.config.get(key)})
            if key == "bgm_enabled":
                self._cancel_preview_locked()
                self._sync_bgm_locked()
        self._push_state()
        if self.tray:
            self.tray.update_menu()
        return self.get_ui_state()

    def _on_popup_visibility(self, visible: bool):
        self._popup_rect = None
        self._reminder_should_show = bool(visible)
        if not self._rem_hwnd or self._rem_form is None:
            return

        def _toggle_ui():
            if self._rem_form is None or self._rem_form.IsDisposed:
                return
            if self._reminder_should_show:
                scale = self._get_scale(self._rem_hwnd)
                px, py, pw, ph = reminder_rect(wg.get_primary_work_area(), scale)
                wg.configure_topmost_noactivate_popup(self._rem_hwnd)
                try:
                    self._rem_form.Visible = True
                except Exception:
                    pass
                wg.show_topmost_noactivate(self._rem_hwnd, px, py, pw, ph)
                self._popup_rect = px, py, pw, ph
                self._push_reminder_state()
            else:
                self._push_rem_js("window.onReminderHidden && window.onReminderHidden()", coalesce_key="reminder")
                wg.hide_window(self._rem_hwnd)
                try:
                    self._rem_form.Visible = False
                except Exception:
                    pass

        self._invoke_ui(_toggle_ui, form=self._rem_form, async_call=True)

    def _on_break_completed(self):
        self.store.record_stand_break()
        self._push_reminder_state()

    # ---- Mode Origin Prediction & Atomic Window Resize ----
    def _expanded_rect(self, compact, wa, scale):
        peer = wg.token_window_rect()
        if peer is None:
            fallback = token_compact_rect()
            if fallback:
                peer = tuple(round(v * scale) for v in fallback)
        size = tuple(round(v * scale) for v in self.config.get_mode_size("expanded"))
        return wg.compute_expanded_rect(compact, size, wa, peer, round(14 * scale))

    def _compute_target_geometry(self, target_mode: str):
        x0, y0, w0, h0 = wg.get_window_rect(self._hwnd)
        scale = self._get_scale()
        if target_mode == "expanded":
            wa = wg.get_monitor_work_area_for_window(self._hwnd)
            x1, y1, w1, h1 = self._expanded_rect((x0, y0, w0, h0), wa, scale)
        else:
            if self._compact_rect:
                x1, y1, w1, h1 = self._compact_rect
            else:
                w1, h1 = (round(v * scale) for v in self.config.get_mode_size("compact"))
                x1, y1 = (round((self.config.get(k) or 0) * scale) for k in ("x", "y"))
            wa = wg.get_monitor_work_area_for_point(x1 + w1 // 2, y1 + h1 // 2)
            x1, y1 = wg.compact_position(x1, y1, w1, h1, wa)
        anchor_right = abs(x1+w1-x0-w0) < abs(x1-x0)
        anchor_bottom = abs(y1+h1-y0-h0) < abs(y1-y0)
        ox = "right" if anchor_right else "left"
        oy = "bottom" if anchor_bottom else "top"
        return {
            "x1": int(x1),
            "y1": int(y1),
            "w1": int(w1),
            "h1": int(h1),
            "target_lw": int(round(w1 / scale)),
            "target_lh": int(round(h1 / scale)),
            "origin": f"{ox} {oy}",
        }

    def preview_mode_origin(self, target_mode: str):
        if target_mode not in ("compact", "expanded") or not self._hwnd:
            return "right top"
        return self._compute_target_geometry(target_mode)["origin"]

    def switch_mode_window(self, target_mode: str):
        if target_mode not in ("compact", "expanded") or not self._hwnd:
            return None
        with self._geo_lock:
            self._mode_gen += 1
            if self._geo_timer is not None:
                self._geo_timer.cancel()
                self._geo_timer = None

        cur_mode = self.mode
        if target_mode == cur_mode:
            x, y, w, h = wg.get_window_rect(self._hwnd)
            scale = self._get_scale()
            return {
                "origin": self.preview_mode_origin(target_mode),
                "target_lw": int(round(w / scale)),
                "target_lh": int(round(h / scale)),
                "state": self.get_ui_state(),
                "wallpaper": self._get_wallpaper_alignment(x, y),
            }

        geo = self._compute_target_geometry(target_mode)
        x1, y1, w1, h1 = geo["x1"], geo["y1"], geo["w1"], geo["h1"]

        with self._data_lock:
            self.mode = target_mode
            if target_mode == "compact":
                self._privacy_mask = True
                self._push_data()
        if target_mode == "compact":
            self.stop_preview()

        def _apply_once():
            if self._form is None or self._form.IsDisposed:
                return
            self._suppress_geo_save = True
            try:
                self._clear_size_bounds()
                wg.set_window_bounds(self._hwnd, x1, y1, w1, h1)
                self._apply_size_bounds(target_mode)
            finally:
                self._suppress_geo_save = False

        self._invoke_ui(_apply_once, async_call=False)
        if self.tray:
            self.tray.update_menu()

        return {
            "origin": geo["origin"],
            "target_lw": geo["target_lw"],
            "target_lh": geo["target_lh"],
            "state": self.get_ui_state(),
            "wallpaper": self._get_wallpaper_alignment(x1, y1),
        }

    def toggle_mode(self):
        nxt = "compact" if self.mode == "expanded" else "expanded"
        self._push_main_js(f"window.triggerSmoothMode && window.triggerSmoothMode('{nxt}')")
        return self.get_ui_state()

    def set_glass_theme(self, theme: str):
        if theme not in ("dark", "light", "auto"):
            return self.get_ui_state()
        self.config.update(glass_theme=theme)
        self._push_state()
        self._push_reminder_state()
        if self.tray:
            self.tray.update_menu()
        return self.get_ui_state()

    def cycle_glass_theme(self):
        nxt = "light" if self._effective_dark() else "dark"
        return self.set_glass_theme(nxt)

    def set_language(self, lang: str):
        if lang not in ("zh", "en"):
            return self.get_ui_state()
        self.config.update(language=lang)
        self._push_state()
        self._push_reminder_state()
        if self.tray:
            self.tray.update_menu()
        return self.get_ui_state()

    def cycle_language(self):
        nxt = "zh" if self.config.get("language", "en") == "en" else "en"
        return self.set_language(nxt)

    def toggle_privacy_mask(self, value=None):
        """Compact mode strictly enforces privacy mask; unlocking is only allowed in expanded mode."""
        with self._data_lock:
            if self.mode != "expanded":
                self._privacy_mask = True
            else:
                self._privacy_mask = (not self._privacy_mask) if value is None else bool(value)
            self._push_state()
            self._push_data(sync_privacy=True)
        if self.tray:
            self.tray.update_menu()
        return self.get_ui_state()

    def toggle_reminder_enabled(self, value=None):
        nxt = (not self.config.get("reminder_enabled", True)) if value is None else bool(value)
        self.config.update(reminder_enabled=nxt)
        if not nxt:
            self.stop_preview()
        self.tracker.tick()
        self._push_state()
        self._push_reminder_state()
        if self.tray:
            self.tray.update_menu()
        return self.get_ui_state()

    def update_reminder_intervals(self, work_minutes: int, break_minutes: int, snooze_minutes: int):
        self.config.update(
            work_minutes=work_minutes,
            break_minutes=break_minutes,
            snooze_minutes=snooze_minutes,
        )
        self._push_state()
        self._push_reminder_state()
        if self.tray:
            self.tray.update_menu()
        return self.get_ui_state()

    def is_autostart_enabled(self) -> bool:
        return wg.get_autostart_enabled()

    def toggle_autostart(self):
        target = not wg.get_autostart_enabled()
        if not wg.set_autostart_enabled(target, os.path.abspath(__file__)):
            error = "开机自启设置失败" if self.config.get("language") == "zh" else "Could not change autostart"
            self._push_main_js(f"window.onHostError?.({json.dumps(error)})")
            return {"ok": False, "error": error}
        self._push_state()
        if self.tray:
            self.tray.update_menu()
        return self.get_ui_state()

    def open_excel(self):
        path = self.store.excel_path
        if os.path.isfile(path):
            try:
                os.startfile(path)
                return {"ok": True}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": "表格文件不存在"}

    def open_data_folder(self):
        try:
            os.startfile(APP_DIR)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def reset_geometry(self):
        with self._geo_lock:
            self._mode_gen += 1
            if self._geo_timer is not None:
                self._geo_timer.cancel()
                self._geo_timer = None
        self.config.reset_geometry()

        def _reset_ui():
            self._clear_size_bounds()
            self._place_initial_window()
            self._apply_size_bounds(self.mode)

        self._invoke_ui(_reset_ui, async_call=False)
        self._push_state()
        return self.get_ui_state()

    # ---- Excel Data & Write-Back ----
    def refresh_sync(self, force_wallpaper=True):
        with self._refresh_lock:
            with self._refresh_flag_lock:
                self._is_refreshing = True
            self._push_state()
            try:
                if force_wallpaper:
                    self.wp_meta = self.wp_cache.ensure_blurred()
                    self._push_wallpaper_alignment()
                    self._push_reminder_state()
                with self._data_lock:
                    generation = self._write_seq
                data = self.store.load()
                with self._data_lock:
                    if generation == self._write_seq:
                        self.latest_data = data
                        self._last_today_iso = data.get("today_iso", "")
                        self._push_data()
            except Exception as exc:
                _log_error(f"refresh_sync error: {exc}")
            finally:
                with self._refresh_flag_lock:
                    self._is_refreshing = False
            self._push_state()
            return self._public_data()

    def refresh_async(self, force_wallpaper=True):
        with self._refresh_flag_lock:
            if self._is_refreshing:
                return False
            self._is_refreshing = True

        def _run():
            try:
                self.refresh_sync(force_wallpaper=force_wallpaper)
            except Exception as exc:
                _log_error(f"refresh_async error: {exc}")
                with self._refresh_flag_lock:
                    self._is_refreshing = False

        threading.Thread(target=_run, daemon=True, name="RefreshThread").start()
        return True

    def _publish_write(self, data):
        # Called with _data_lock held. Only a committed write invalidates an in-flight load.
        self._write_seq += 1
        self.latest_data = data
        return {"ok": True, "data": self._push_data()}

    def _editable_version(self, section, row, expected):
        if not self._get_privacy_mask():
            return expected
        current = self.store.load()
        entry = next((item for item in current[section] if item["row"] == row), None)
        if not current["ok"] or not entry:
            raise ValueError("找不到该行，请刷新后重试")
        if entry.get("any_sensitive") or entry.get("sensitive"):
            raise ValueError("该行包含隐私信息，请先在展开模式解锁")
        return expected or current["file_version"]

    def toggle_day_done(self, row: int, done=None, expected_version=None, expected_date_key=None):
        try:
            with self._data_lock:
                data = self.store.toggle_day_done(
                    int(row), done=done, expected_version=expected_version, expected_date_key=expected_date_key
                )
                return self._publish_write(data)
        except Exception as exc:
            _log_error(f"toggle_day_done error: {exc}")
            return {"ok": False, "error": str(exc)}

    def step_pelvic_count(self, row: int, iso_date: str, delta: int = 1, expected_version=None, expected_date_key=None):
        try:
            with self._data_lock:
                data = self.store.step_pelvic_count(
                    int(row), str(iso_date), int(delta),
                    expected_version=expected_version, expected_date_key=expected_date_key
                )
                return self._publish_write(data)
        except Exception as exc:
            _log_error(f"step_pelvic_count error: {exc}")
            return {"ok": False, "error": str(exc)}

    def update_schedule_row(
        self, row: int, plan: str, duration: str, note: str, done: bool,
        expected_version=None, expected_date_key=None
    ):
        try:
            with self._data_lock:
                expected_version = self._editable_version("schedule", int(row), expected_version)
                data = self.store.update_schedule_row(
                    int(row), plan, duration, note, bool(done),
                    expected_version=expected_version, expected_date_key=expected_date_key
                )
                return self._publish_write(data)
        except Exception as exc:
            _log_error(f"update_schedule_row error: {exc}")
            return {"ok": False, "error": str(exc)}

    def update_condition_row(
        self, row: int, status: str, action: str,
        expected_version=None, expected_name=None
    ):
        try:
            with self._data_lock:
                expected_version = self._editable_version("conditions", int(row), expected_version)
                data = self.store.update_condition_row(
                    int(row), status, action,
                    expected_version=expected_version, expected_name=expected_name
                )
                return self._publish_write(data)
        except Exception as exc:
            _log_error(f"update_condition_row error: {exc}")
            return {"ok": False, "error": str(exc)}

    def _background_loop(self):
        try:
            self.refresh_sync(force_wallpaper=True)
        except Exception as exc:
            _log_error(f"Initial refresh error: {exc}")

        last_wp_check = time.monotonic()
        while not self._stop_event.wait(3.0):
            try:
                now_iso = time.strftime("%Y-%m-%d")
                need_wp = (time.monotonic() - last_wp_check) >= 300.0
                if self.store.has_external_change() or now_iso != self._last_today_iso or need_wp:
                    if need_wp:
                        last_wp_check = time.monotonic()
                    self.refresh_sync(force_wallpaper=need_wp)
            except Exception as exc:
                _log_error(f"Background watch error: {exc}")

    def start_background_services(self):
        # 1. Start independent reminder window setup thread immediately (never blocks main widget)
        threading.Thread(target=self._setup_reminder_window_async, daemon=True, name="ReminderInitThread").start()

        # 2. Setup and reveal main desktop widget promptly
        if self._setup_main_window():
            self.tray = WidgetTray(self)
            self.tray.start()

            self._loaded_event.wait(timeout=8.0)
            self._invoke_ui(
                lambda: self._attach_navigation_guard(self._form, UI_INDEX_URI),
                form=self._form,
                async_call=False,
            )
            self._push_wallpaper_alignment()
            self._invoke_ui(lambda: wg.show_window_at_bottom(self._hwnd), form=self._form, async_call=False)
            self.tracker.start()
            self._push_reminder_state()
            threading.Thread(target=self._background_loop, daemon=True, name="WatchLoop").start()

    def cleanup_hooks(self):
        with self._cleanup_lock:
            if self._cleaned_up:
                return
            self._cleaned_up = True
        self._stop_event.set()
        self.tracker.stop()
        with self._audio_lock:
            self._cancel_preview_locked()
            self.sound.close()
        self._main_js.wake()
        self._rem_js.wake()
        self._cancel_geo_timer()
        if self._bottom_hook is not None:
            hook = self._bottom_hook
            self._bottom_hook = None
            try:
                self._invoke_ui(lambda: hook.ReleaseHandle(), async_call=False)
            except Exception:
                pass
        if self.tray:
            self.tray.stop()

    def quit_app(self):
        self.cleanup_hooks()
        if self.reminder_window:
            try:
                self.reminder_window.destroy()
            except Exception:
                pass
        if self.window:
            try:
                self.window.destroy()
            except Exception:
                pass


class JsBridgeApi:
    """Exposed to main widget UI via window.pywebview.api.*"""

    def __init__(self, controller: WidgetController):
        self._c = controller

    def get_initial_payload(self):
        t = self._c.tracker.snapshot()
        t["effective_theme"] = "dark" if self._c._effective_dark() else "light"
        t["today_breaks"] = self._c.store.get_today_stand_breaks()
        return {
            "state": self._c.get_ui_state(),
            "data": self._c._public_data(),
            "tracker": t,
        }

    def begin_pointer_op(self, edge="move", seq=None):
        return self._c.begin_pointer_op(edge, seq=seq)

    def step_pointer_op(self):
        return self._c.step_pointer_op()

    def end_pointer_op(self, seq=None):
        return self._c.end_pointer_op(seq=seq)

    def preview_mode_origin(self, target_mode):
        return self._c.preview_mode_origin(target_mode)

    def switch_mode_window(self, target_mode):
        return self._c.switch_mode_window(target_mode)

    def refresh(self):
        return self._c.refresh_async(force_wallpaper=True)

    def cycle_glass_theme(self):
        return self._c.cycle_glass_theme()

    def toggle_audio(self, key):
        return self._c.toggle_audio(key)

    def preview_sound(self):
        self._c.sound.chime("stand_up")

    def preview_bgm(self):
        return self._c.preview_bgm()

    def stop_preview(self):
        self._c.stop_preview()

    def cycle_language(self):
        return self._c.cycle_language()

    def toggle_privacy_mask(self):
        return self._c.toggle_privacy_mask()

    def toggle_reminder_enabled(self):
        return self._c.toggle_reminder_enabled()

    def update_reminder_intervals(self, work_minutes, break_minutes, snooze_minutes):
        return self._c.update_reminder_intervals(work_minutes, break_minutes, snooze_minutes)

    def preview_reminder(self):
        return self._c.tracker.preview_reminder()

    def start_break_now(self):
        return self._c.tracker.start_break_now()

    def start_next_session(self):
        return self._c.tracker.start_next_session()

    def reset_work_timer(self):
        return self._c.tracker.skip_or_reset()

    def toggle_day_done(self, row, done=None, expected_version=None, expected_date_key=None):
        return self._c.toggle_day_done(
            row, done=done, expected_version=expected_version, expected_date_key=expected_date_key
        )

    def step_pelvic_count(self, row, iso_date, delta=1, expected_version=None, expected_date_key=None):
        return self._c.step_pelvic_count(
            row, iso_date, delta=delta, expected_version=expected_version, expected_date_key=expected_date_key
        )

    def update_schedule_row(self, row, plan, duration, note, done, expected_version=None, expected_date_key=None):
        return self._c.update_schedule_row(
            row, plan, duration, note, done,
            expected_version=expected_version, expected_date_key=expected_date_key
        )

    def update_condition_row(self, row, status, action, expected_version=None, expected_name=None):
        return self._c.update_condition_row(
            row, status, action, expected_version=expected_version, expected_name=expected_name
        )

    def open_excel(self):
        return self._c.open_excel()

    def open_data_folder(self):
        return self._c.open_data_folder()

    def toggle_autostart(self):
        return self._c.toggle_autostart()

    def reset_geometry(self):
        return self._c.reset_geometry()

    def quit_app(self):
        threading.Thread(target=self._c.quit_app, daemon=True).start()
        return True


class ReminderBridgeApi:
    """Exposed to always-on-top reminder popup UI via window.pywebview.api.*"""

    def __init__(self, controller: WidgetController):
        self._c = controller

    def get_tracker_state(self):
        t = self._c.tracker.snapshot()
        t["effective_theme"] = "dark" if self._c._effective_dark() else "light"
        t["today_breaks"] = self._c.store.get_today_stand_breaks()
        t["wallpaper"] = self._c._get_reminder_wallpaper_alignment()
        return t

    def dismiss_preview(self):
        return self._c.tracker.dismiss_preview()

    def start_break(self):
        if self._c.tracker.preview_active:
            return self.dismiss_preview()
        return self._c.tracker.start_break_now()

    def start_next(self):
        return self._c.tracker.start_next_session()

    def snooze(self):
        return self._c.tracker.snooze()

    def skip_break(self):
        if self._c.tracker.preview_active:
            return self.dismiss_preview()
        return self._c.tracker.skip_or_reset()


def main():
    instance_lock = wg.SingleInstanceLock()
    if not instance_lock.acquire():
        return

    try:
        config = ConfigStore()
        controller = WidgetController(config)
        api = JsBridgeApi(controller)
        rem_api = ReminderBridgeApi(controller)

        mode = controller.mode
        init_w, init_h = config.get_mode_size(mode)
        min_w, min_h = MIN_SIZES[mode]

        window = webview.create_window(
            title=WINDOW_TITLE,
            url=UI_INDEX_URI,
            js_api=api,
            width=init_w,
            height=init_h,
            min_size=(min_w, min_h),
            resizable=True,
            frameless=True,
            transparent=True,
            shadow=False,
            hidden=True,
            on_top=False,
            focus=False,
            background_color="#000000",
        )
        controller.window = window

        reminder_window = webview.create_window(
            title=REMINDER_TITLE,
            url=REMINDER_INDEX_URI,
            js_api=rem_api,
            width=REMINDER_LOGICAL_W,
            height=REMINDER_LOGICAL_H,
            resizable=False,
            frameless=True,
            transparent=True,
            shadow=False,
            hidden=True,
            on_top=True,
            focus=False,
            background_color="#000000",
        )
        controller.reminder_window = reminder_window

        window.events.loaded += lambda: controller._loaded_event.set()
        window.events.closed += controller.cleanup_hooks
        reminder_window.events.loaded += lambda: controller._reminder_loaded_event.set()

        cache_dir = os.path.join(APP_DIR, ".webview2_cache")
        os.makedirs(cache_dir, exist_ok=True)
        webview.start(
            func=controller.start_background_services,
            gui="edgechromium",
            debug=False,
            private_mode=False,
            storage_path=cache_dir,
        )
    except Exception as exc:
        import traceback

        _log_error(f"Fatal error: {exc}\n{traceback.format_exc()}")
        raise
    finally:
        instance_lock.release()


if __name__ == "__main__":
    main()
