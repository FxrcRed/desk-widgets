import json
import os
from pathlib import Path
import threading
import time

import webview

if __package__:
    from .config_store import APP_DIR, ConfigStore, MAX_SIZES, MIN_SIZES, default_position_below_siblings
    from .ddl_store import DdlStore
    from .project_scanner import resolve_projects_root, scan_projects
    from .tray import WidgetTray
    from desk_core.wallpaper_blur import WallpaperBlurCache
    from desk_core import win32_glass as wg
else:
    from config_store import APP_DIR, ConfigStore, MAX_SIZES, MIN_SIZES, default_position_below_siblings
    from ddl_store import DdlStore
    from project_scanner import resolve_projects_root, scan_projects
    from tray import WidgetTray
    from wallpaper_blur import WallpaperBlurCache
    import win32_glass as wg

from desk_core.controller import CardRuntime
from desk_core.js_worker import _CoalescingJsWorker

UI_DIR = os.path.join(APP_DIR, "ui")
UI_INDEX_PATH = os.path.join(UI_DIR, "index.html")
UI_INDEX_URI = Path(UI_INDEX_PATH).resolve().as_uri()
WALLPAPER_BLUR_PATH = os.path.join(UI_DIR, "wallpaper_blur.jpg")

WINDOW_TITLE = "DDL 与项目提醒 液态玻璃小组件"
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


class WidgetController(CardRuntime):
    widget_id = "ddl"
    native = wg
    script_path = os.path.abspath(__file__)

    def __init__(self, config: ConfigStore, projects_root: Path | None = None, *, host=None,
                 manage_tray=True, manage_autostart=True):
        self._init_runtime(host, manage_tray, manage_autostart)
        self.config = config
        self.projects_root = (
            Path(projects_root).resolve()
            if projects_root is not None
            else resolve_projects_root(config.get("projects_root", ""))
        )
        self.ddl_store = DdlStore()
        self.wp_cache = WallpaperBlurCache(WALLPAPER_BLUR_PATH)
        self.wp_meta = self.wp_cache.ensure_blurred()

        self.window = None
        self._last_scan = None
        self._data_lock = threading.Lock()
        self._data_seq = 0
        self.latest_data = None

        self._refresh_lock = threading.Lock()
        self._refresh_flag_lock = threading.Lock()
        self._is_refreshing = False
        self._placing_window = False
        self._compact_scale = 1.0
        self._compact_home = None

        self._hwnd = 0
        self._form = None
        self._bottom_hook = None
        self._nav_guard_attached = False
        self._nav_handler = None
        self._new_win_handler = None
        self.mode = "compact"

        self._drag_lock = threading.Lock()
        self._drag_ctx = None

        self._js = _CoalescingJsWorker(
            "DdlJsPushWorker",
            lambda: self.window if self._loaded_event.is_set() else None,
            self._stop_event,
        )

        self._js_workers = (self._js,)

    def _push_js(self, script: str, coalesce_key: str | None = None):
        self._js.push(script, coalesce_key=coalesce_key)

    def _invoke_ui(self, fn, async_call=True):
        form = self._form
        if form is None:
            return
        try:
            import System.Windows.Forms as WinForms

            if form.IsDisposed:
                return
            invoker = WinForms.MethodInvoker(fn)
            if form.InvokeRequired:
                if async_call:
                    form.BeginInvoke(invoker)
                else:
                    form.Invoke(invoker)
            else:
                fn()
        except Exception as exc:
            _log_error(f"_invoke_ui error: {exc}")

    def _get_scale(self) -> float:
        if self._hwnd:
            return wg.get_dpi_scale(self._hwnd)
        return 1.0

    def _refresh_wallpaper(self, force=False):
        size = None
        if self._hwnd:
            left, top, right, bottom = wg.get_monitor_bounds_for_window(self._hwnd)
            size = (right - left, bottom - top)
        if force or size != (self.wp_meta.get("screen_w"), self.wp_meta.get("screen_h")):
            self.wp_meta = self.wp_cache.ensure_blurred(size)

    def _get_wallpaper_alignment(self):
        scale = self._get_scale()
        if self._hwnd:
            px, py, pw, ph = wg.get_window_rect(self._hwnd)
            left, top, right, bottom = wg.get_monitor_bounds_for_window(self._hwnd)
            sw, sh = max(right - left, pw), max(bottom - top, ph)
            dx = max(0, min(px - left, sw - pw))
            dy = max(0, min(py - top, sh - ph))
        else:
            sw, sh = self.wp_meta.get("screen_w", 1920), self.wp_meta.get("screen_h", 1080)
            dx = dy = 0
        return {
            "ok": bool(self.wp_meta.get("ok")),
            "version": self.wp_meta.get("version", 0),
            "dpr": scale,
            "screen_lw": round(sw / scale, 2),
            "screen_lh": round(sh / scale, 2),
            "win_lx": round(dx / scale, 2),
            "win_ly": round(dy / scale, 2),
        }

    def _push_wallpaper_alignment(self):
        wp = self._get_wallpaper_alignment()
        payload = json.dumps(wp, ensure_ascii=False)
        self._push_js(f"window.onWallpaperSync && window.onWallpaperSync({payload})", coalesce_key="wp")

    def _apply_initial_glass(self):
        if not self._hwnd or self._form is None:
            return
        from System.Drawing import Color

        try:
            self._form.BackColor = Color.FromArgb(0, 0, 0)
            if hasattr(self._form, "webview") and self._form.webview is not None:
                self._form.webview.DefaultBackgroundColor = Color.Transparent
        except Exception:
            pass
        wg.apply_per_pixel_glass(self._hwnd)
        wg.hide_from_taskbar_and_alttab(self._hwnd)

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
        left, top, right, bottom = wg.get_monitor_work_area_for_window(self._hwnd)
        self._form.MinimumSize = Size(
            min(round(min_w * scale), right - left),
            min(round(min_h * scale), bottom - top),
        )

    def _attach_navigation_guard(self):
        if self._nav_guard_attached or self._form is None:
            return
        try:
            wv = getattr(self._form, "webview", None)
            if wv is None:
                return
            try:
                wv.AllowExternalDrop = False
            except Exception:
                pass
            core = getattr(wv, "CoreWebView2", None)
            if core is None:
                return
            allowed_uri = UI_INDEX_URI.lower()

            def _on_nav_starting(sender, args):
                try:
                    uri = str(getattr(args, "Uri", "") or "")
                    base_uri = uri.split("#", 1)[0].split("?", 1)[0].lower()
                    if base_uri != allowed_uri:
                        args.Cancel = True
                except Exception:
                    pass

            def _on_new_window(sender, args):
                try:
                    args.Handled = True
                except Exception:
                    pass

            self._nav_handler = _on_nav_starting
            self._new_win_handler = _on_new_window
            core.NavigationStarting += self._nav_handler
            core.NewWindowRequested += self._new_win_handler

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

            self._nav_guard_attached = True
        except Exception as exc:
            _log_error(f"Navigation guard attach skipped: {exc}")

    def _setup_native_window_early(self):
        if self.window is None:
            return
        form = None
        for _ in range(600):
            if self._stop_event.is_set():
                return
            cand = getattr(self.window, "native", None)
            if cand is not None:
                try:
                    if cand.IsHandleCreated:
                        form = cand
                        break
                except Exception:
                    form = cand
                    break
            time.sleep(0.03)
        if form is None:
            _log_error("Timed out waiting for pywebview native form handle.")
            return
        self._form = form
        self._hwnd = int(form.Handle.ToInt64())

        def init_on_ui():
            import System.Windows.Forms as WinForms

            if self._stop_event.is_set():
                return
            try:
                self._bottom_hook = wg.attach_desktop_bottom_hook(form)
            except Exception as exc:
                _log_error(f"Bottom hook attach failed: {exc}")

            def on_sys_theme_change():
                self._apply_initial_glass()
                self._push_state()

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
                                if self._stop_event.is_set() or (self.host and not self.host.is_widget_visible(self.widget_id)):
                                    return
                                if not form.IsDisposed and form.WindowState == WinForms.FormWindowState.Minimized:
                                    form.WindowState = WinForms.FormWindowState.Normal
                                    wg.pin_to_desktop_bottom(self._hwnd)
                                    wg.align_webview_child_windows(self._hwnd)
                                    self._push_wallpaper_alignment()
                            except Exception:
                                pass

                        self._invoke_ui(_do_restore)

                    self._launch(_recover, "RestoreWindow")
                    return
                if not self._placing_window and self._drag_ctx is None:
                    self._push_wallpaper_alignment()

            def on_location_changed(sender, e):
                if self._placing_window or self._drag_ctx is not None:
                    return
                if form.WindowState == WinForms.FormWindowState.Minimized:
                    return
                self._push_wallpaper_alignment()

            def on_deactivate(sender, e):
                self._handle_deactivate()

            form.LocationChanged += on_location_changed
            form.SizeChanged += on_size_changed
            form.Deactivate += on_deactivate

        self._invoke_ui(init_on_ui, async_call=False)

    def _compact_rect(self, scale):
        w, h = self.config.get_mode_size("compact")
        pw, ph = round(w * scale), round(h * scale)
        x, y = self.config.get("x"), self.config.get("y")
        if x is None or y is None:
            if self.host:
                wa = wg.get_monitor_work_area_for_window(self._hwnd)
                sx, sy = self.host.default_position(self.widget_id, wa, scale)
            else:
                sx, sy = default_position_below_siblings()
            if sx is not None and sy is not None:
                px, py = round(sx * scale), round(sy * scale)
                wa = wg.get_monitor_work_area_for_point(px + pw // 2, py + ph // 2)
                px, py = wg.clamp_position_to_work_area(px, py, pw, ph, wa)
                self.config.update(x=round(px / scale), y=round(py / scale))
                return px, py, pw, ph
            left, top, right, _ = wg.get_monitor_work_area_for_window(self._hwnd)
            margin = round(24 * scale)
            return max(left, right - pw - margin), top + margin, pw, ph
        return round(x * scale), round(y * scale), pw, ph

    def _visible_compact_rect(self):
        px, py, pw, ph = self._compact_home or self._compact_rect(self._compact_scale)
        wa = wg.get_monitor_work_area_for_point(px + pw // 2, py + ph // 2)
        left, top, right, bottom = wa
        if px + pw <= left or px >= right or py + ph <= top or py >= bottom:
            px, py = wg.clamp_position_to_work_area(px, py, pw, ph, wa)
        return px, py, pw, ph

    def _expanded_rect(self, compact_rect, scale):
        size = tuple(round(v * scale) for v in self.config.get_mode_size("expanded"))
        wa = wg.get_monitor_work_area_for_window(self._hwnd)
        peers = self.host.peer_rects(self.widget_id, scale) if self.host else wg.get_peer_rects(scale)
        return wg.compute_expanded_rect(compact_rect, size, wa, peers, round(14 * scale))

    def _place_initial_window(self):
        if not self._hwnd:
            return
        self._compact_scale = self._get_scale()
        self._compact_home = self._compact_rect(self._compact_scale)
        self._placing_window = True
        try:
            rect = self._visible_compact_rect()
            if self.mode == "expanded":
                rect = self._expanded_rect(rect, self._compact_scale)
            wg.set_window_bounds(self._hwnd, *rect)
        finally:
            self._placing_window = False
        self._push_wallpaper_alignment()

    def begin_pointer_op(self, edge: str, seq=None):
        if not self._hwnd or edge not in wg.VALID_POINTER_EDGES:
            return False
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

        def apply_step():
            # A queued move can reach the STA after release, reset or a mode switch.
            if self._drag_ctx is ctx and self.mode == ctx["mode"] and (x, y, w, h) != wg.get_window_rect(self._hwnd):
                wg.set_window_bounds(self._hwnd, x, y, w, h)

        self._invoke_ui(apply_step, async_call=False)
        return self._get_wallpaper_alignment()

    def end_pointer_op(self, seq=None):
        with self._drag_lock:
            ctx = self._drag_ctx
            if ctx is None:
                return False
            if seq is not None and ctx.get("seq") is not None and ctx.get("seq") != seq:
                return False
            self._drag_ctx = None
        mode = ctx["mode"]
        if not self._hwnd or mode != self.mode:
            return False
        px, py, pw, ph = wg.get_window_rect(self._hwnd)
        if pw <= 0 or ph <= 0:
            return False
        scale = self._get_scale()
        if mode == "compact":
            updates = {"x": round(px / scale), "y": round(py / scale)}
            if ctx["edge"] != "move":
                updates["compact_width"] = round(pw / scale)
                updates["compact_height"] = round(ph / scale)
            self.config.update(**updates)
            self._compact_scale = scale
            self._compact_home = (px, py, pw, ph)
        elif ctx["edge"] != "move":
            self.config.update(
                expanded_width=round(pw / scale),
                expanded_height=round(ph / scale),
            )
        self._refresh_wallpaper()
        self._push_wallpaper_alignment()
        return True

    def _compose_payload(self, scan_result: dict | None = None) -> dict:
        scan = scan_result if scan_result is not None else self._last_scan
        if scan is None:
            scan = scan_projects(self.projects_root, muted_projects=self.ddl_store.muted_projects(),
                                 stop_event=self._stop_event)
            self._last_scan = scan
        ddls = self.ddl_store.build_merged_ddls(scan.get("auto_ddls", []))
        active_ddls = [d for d in ddls if not d["done"]]
        hidden_auto_count = len(self.ddl_store.data.get("hidden_auto_keys", []))
        self._data_seq += 1
        return {
            "data_seq": self._data_seq,
            "ddls": ddls,
            "active_ddl_count": len(active_ddls),
            "urgent_ddl_count": sum(1 for d in active_ddls if d["urgency"] in ("overdue", "urgent")),
            "soon_ddl_count": sum(1 for d in active_ddls if d["urgency"] == "soon"),
            "hidden_auto_count": hidden_auto_count,
            "health": {
                "scanned_at": scan["scanned_at"],
                "total_projects": scan["total_projects"],
                "attention_count": scan["attention_count"],
                "unsaved_count": scan["unsaved_count"],
                "unbacked_count": scan["unbacked_count"],
                "oversized_count": scan["oversized_count"],
                "tone": scan["tone"],
                "headline_zh": scan["headline_zh"],
                "headline_en": scan["headline_en"],
                "subline_zh": scan["subline_zh"],
                "subline_en": scan["subline_en"],
                "global_prompt_zh": scan["global_prompt_zh"],
                "global_prompt_en": scan["global_prompt_en"],
                "global_prompt": scan["global_prompt"],
                "projects": scan["projects"],
            },
        }

    def _rebuild_from_cached_scan(self) -> dict:
        with self._data_lock:
            self.latest_data = self._compose_payload(self._last_scan)
            self._push_data()
            data = self.latest_data
        if self.host is not None:
            self.host.schedule_rebalance("ddl")
        return data

    def get_ui_state(self):
        seq = next(self._state_seq)
        snap = self.config.snapshot()
        snap["state_seq"] = seq
        snap["mode"] = self.mode
        snap["unified"] = self.host is not None
        snap["effective_theme"] = self._effective_theme()
        snap["autostart"] = self.is_autostart_enabled()
        snap["refreshing"] = self._is_refreshing
        snap["wallpaper"] = self._get_wallpaper_alignment()
        return snap

    def _push_state(self):
        payload = json.dumps(self.get_ui_state(), ensure_ascii=False)
        self._push_js(f"window.onHostState && window.onHostState({payload})", coalesce_key="state")

    def _push_data(self):
        if self.latest_data is None:
            return
        payload = json.dumps(self.latest_data, ensure_ascii=False)
        self._push_js(f"window.onWidgetData && window.onWidgetData({payload})", coalesce_key="data")

    def _compute_target_geometry(self, target_mode: str):
        rect = wg.get_window_rect(self._hwnd)
        x0, y0, w0, h0 = rect
        if target_mode == "expanded":
            scale = self._get_scale()
            x1, y1, w1, h1 = self._expanded_rect(rect, scale)
        else:
            scale = self._compact_scale
            x1, y1, w1, h1 = self._visible_compact_rect()
        anchor_right = abs(x1 + w1 - x0 - w0) < abs(x1 - x0)
        anchor_bottom = abs(y1 + h1 - y0 - h0) < abs(y1 - y0)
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
        cur_mode = self.mode
        if target_mode == cur_mode:
            _, _, w, h = wg.get_window_rect(self._hwnd)
            scale = self._get_scale()
            return {
                "origin": self.preview_mode_origin(target_mode),
                "target_lw": int(round(w / scale)),
                "target_lh": int(round(h / scale)),
                "state": self.get_ui_state(),
                "wallpaper": self._get_wallpaper_alignment(),
            }

        with self._drag_lock:
            self._drag_ctx = None
        if target_mode == "expanded":
            self._compact_scale = self._get_scale()
            self._compact_home = self._compact_rect(self._compact_scale)
        geo = self._compute_target_geometry(target_mode)
        x1, y1, w1, h1 = geo["x1"], geo["y1"], geo["w1"], geo["h1"]

        def _apply_once():
            if self._form is None or self._form.IsDisposed:
                return
            self._placing_window = True
            try:
                self._clear_size_bounds()
                wg.set_window_bounds(self._hwnd, x1, y1, w1, h1)
                self.mode = target_mode
                self._apply_size_bounds(target_mode)
            finally:
                self._placing_window = False

        self._invoke_ui(_apply_once, async_call=False)
        self._refresh_wallpaper()
        if self.tray:
            self.tray.update_menu()
        if target_mode == "compact" and self.host is not None:
            self.host.schedule_rebalance("mode")

        return {
            "origin": geo["origin"],
            "target_lw": geo["target_lw"],
            "target_lh": geo["target_lh"],
            "state": self.get_ui_state(),
            "wallpaper": self._get_wallpaper_alignment(),
        }

    def toggle_mode(self):
        nxt = "compact" if self.mode == "expanded" else "expanded"
        self._push_js(f"window.triggerSmoothMode && window.triggerSmoothMode('{nxt}')")
        return self.get_ui_state()

    def copy_text(self, text: str) -> bool:
        return wg.set_clipboard_text(text)

    def copy_global_prompt(self) -> bool:
        lang = self.config.get("language", "en")
        if self.latest_data and "health" in self.latest_data:
            key = "global_prompt_en" if lang == "en" else "global_prompt_zh"
            prompt = self.latest_data["health"].get(key) or self.latest_data["health"].get("global_prompt", "")
        else:
            prompt = (
                "Audit all workspace projects for unsaved git changes and oversized handoff notes."
                if lang == "en"
                else "帮我检查一下所有项目的存档和交接笔记长度状态。"
            )
        return wg.set_clipboard_text(prompt)

    def open_projects_root(self):
        if self.projects_root.is_dir():
            os.startfile(str(self.projects_root))
        return True

    def open_project_folder(self, project_name: str) -> bool:
        clean = str(project_name or "").strip()
        if not clean or "/" in clean or "\\" in clean or ".." in clean:
            return False
        target = (self.projects_root / clean).resolve()
        if target.parent == self.projects_root and target.is_dir():
            os.startfile(str(target))
            return True
        return False

    def add_ddl(self, title: str, due_date: str, note: str = "", category: str = "general") -> dict:
        try:
            self.ddl_store.add_item(title, due_date, note, category=category)
            return {"ok": True, "data": self._rebuild_from_cached_scan()}
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

    def update_ddl(self, item_id: str, title: str, due_date: str, note: str = "", category: str | None = None) -> dict:
        try:
            ok = self.ddl_store.update_item(item_id, title, due_date, note, category=category)
            return {"ok": ok, "data": self._rebuild_from_cached_scan()}
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

    def toggle_ddl(self, item_id: str) -> dict:
        ok = self.ddl_store.toggle_done(item_id)
        return {"ok": ok, "data": self._rebuild_from_cached_scan()}

    def delete_ddl(self, item_id: str) -> dict:
        ok = self.ddl_store.delete_item(item_id)
        return {"ok": ok, "data": self._rebuild_from_cached_scan()}

    def restore_hidden_auto(self) -> dict:
        self.ddl_store.restore_hidden_auto()
        return {"ok": True, "data": self._rebuild_from_cached_scan()}

    def toggle_mute_project(self, project_name: str) -> dict:
        self.ddl_store.toggle_mute_project(project_name)
        data = self.refresh_sync(force_wallpaper=False)
        return {"ok": True, "data": data}

    def apply_compact_rect(self, px: int, py: int, pw: int, ph: int, scale: float):
        """Apply a managed compact window rect without triggering recursive geometry saves."""
        if not self._hwnd or self.mode != "compact":
            return
        with self._drag_lock:
            if self._drag_ctx is not None:
                return
        self._compact_scale = scale
        self._compact_home = (int(px), int(py), int(pw), int(ph))

        def _apply():
            if self._form is None or self._form.IsDisposed or self.mode != "compact":
                return
            self._placing_window = True
            try:
                self._clear_size_bounds()
                wg.set_window_bounds(self._hwnd, int(px), int(py), int(pw), int(ph))
                self._apply_size_bounds("compact")
            finally:
                self._placing_window = False
            self._push_wallpaper_alignment()

        self._invoke_ui(_apply, async_call=False)

    def reset_geometry(self):
        with self._drag_lock:
            self._drag_ctx = None
        self.config.reset_geometry(use_sibling_config=self.host is None)

        def _reset_ui():
            self._clear_size_bounds()
            self._place_initial_window()
            self._apply_size_bounds(self.mode)

        self._invoke_ui(_reset_ui, async_call=False)
        self._push_state()
        return self.get_ui_state()

    def refresh_sync(self, force_wallpaper=False):
        with self._refresh_lock:
            with self._refresh_flag_lock:
                self._is_refreshing = True
            self._push_state()
            try:
                if force_wallpaper:
                    self._refresh_wallpaper(force=True)
                self.ddl_store.reload_if_changed()
                scan = scan_projects(self.projects_root, muted_projects=self.ddl_store.muted_projects(),
                                     stop_event=self._stop_event)
                if self._stop_event.is_set():
                    return self.latest_data
                with self._data_lock:
                    self._last_scan = scan
                    self.latest_data = self._compose_payload(scan)
            except Exception as exc:
                _log_error(f"refresh_sync error: {exc}")
            finally:
                with self._refresh_flag_lock:
                    self._is_refreshing = False
            self._push_data()
            self._push_state()
            if self.host is not None:
                self.host.schedule_rebalance("ddl")
            return self.latest_data

    def _poll_external_ddl_changes(self) -> bool:
        before_muted = self.ddl_store.muted_projects()
        if not self.ddl_store.reload_if_changed():
            return False
        if self.ddl_store.muted_projects() != before_muted:
            self.refresh_sync(force_wallpaper=False)
        else:
            self._rebuild_from_cached_scan()
        return True

    def refresh_async(self, force_wallpaper=False):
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

        self._launch(_run, "DdlRefreshThread")
        return True

    def _background_loop(self):
        try:
            self.refresh_sync(force_wallpaper=False)
        except Exception as exc:
            _log_error(f"Initial background refresh error: {exc}")
        while not self._stop_event.is_set():
            interval = max(1, int(self.config.get("refresh_seconds", 120)))
            deadline = time.monotonic() + interval
            full_refreshed = False
            while not self._stop_event.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                if self._stop_event.wait(min(2.0, remaining)):
                    return
                try:
                    before_muted = self.ddl_store.muted_projects()
                    if self.ddl_store.reload_if_changed():
                        if self.ddl_store.muted_projects() != before_muted:
                            self.refresh_sync(force_wallpaper=False)
                            full_refreshed = True
                            break
                        self._rebuild_from_cached_scan()
                except Exception as exc:
                    _log_error(f"External DDL reload error: {exc}")
            if full_refreshed or self._stop_event.is_set():
                continue
            try:
                self.refresh_sync(force_wallpaper=False)
            except Exception as exc:
                _log_error(f"Periodic refresh error: {exc}")

    def start_background_services(self):
        self._setup_native_window_early()
        self._refresh_wallpaper()
        self._start_tray(WidgetTray)
        self._loaded_event.wait(timeout=8.0)
        if self._stop_event.is_set():
            return
        self._js.wake()
        self._invoke_ui(self._attach_navigation_guard, async_call=False)
        self._push_wallpaper_alignment()
        self._reveal()
        self._launch(self._background_loop, "DdlAutoRefreshLoop")


class JsBridgeApi:
    """Exposed to frontend via window.pywebview.api.*"""

    def __init__(self, controller: WidgetController):
        self._c = controller

    def get_wallpaper_data(self):
        return self._c.wp_cache.get_wallpaper_data()

    def get_initial_payload(self):
        # In managed mode the cancellable background loop already performs the first scan.
        if self._c.host is None and self._c.latest_data is None:
            try:
                with self._c._data_lock:
                    if self._c.latest_data is None:
                        self._c.latest_data = self._c._compose_payload()
            except Exception as exc:
                _log_error(f"get_initial_payload scan fallback: {exc}")
        return {
            "state": self._c.get_ui_state(),
            "data": self._c.latest_data,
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

    def set_glass_theme(self, theme):
        return self._c.set_glass_theme(theme)

    def cycle_glass_theme(self):
        return self._c.cycle_glass_theme()

    def cycle_language(self):
        return self._c.cycle_language()

    def toggle_autostart(self):
        return self._c.toggle_autostart()

    def copy_text(self, text):
        return self._c.copy_text(text)

    def open_projects_root(self):
        return self._c.open_projects_root()

    def open_project_folder(self, project_name):
        return self._c.open_project_folder(project_name)

    def add_ddl(self, title, due_date, note="", category="general"):
        return self._c.add_ddl(title, due_date, note, category=category)

    def update_ddl(self, item_id, title, due_date, note="", category=None):
        return self._c.update_ddl(item_id, title, due_date, note, category=category)

    def toggle_ddl(self, item_id):
        return self._c.toggle_ddl(item_id)

    def delete_ddl(self, item_id):
        return self._c.delete_ddl(item_id)

    def restore_hidden_auto(self):
        return self._c.restore_hidden_auto()

    def toggle_mute_project(self, project_name):
        return self._c.toggle_mute_project(project_name)

    def apply_compact_rect(self, px: int, py: int, pw: int, ph: int, scale: float):
        """Apply a managed compact window rect without triggering recursive geometry saves."""
        if not self._hwnd or self.mode != "compact":
            return
        with self._drag_lock:
            if self._drag_ctx is not None:
                return
        self._compact_scale = scale
        self._compact_home = (int(px), int(py), int(pw), int(ph))

        def _apply():
            if self._form is None or self._form.IsDisposed or self.mode != "compact":
                return
            self._placing_window = True
            try:
                self._clear_size_bounds()
                wg.set_window_bounds(self._hwnd, int(px), int(py), int(pw), int(ph))
                self._apply_size_bounds("compact")
            finally:
                self._placing_window = False
            self._push_wallpaper_alignment()

        self._invoke_ui(_apply, async_call=False)

    def reset_geometry(self):
        return self._c.reset_geometry()

    def quit_app(self):
        threading.Thread(target=self._c.quit_app, daemon=True).start()
        return True


def main():
    instance_lock = wg.SingleInstanceLock()
    if not instance_lock.acquire():
        return

    try:
        config = ConfigStore()
        controller = WidgetController(config)
        api = JsBridgeApi(controller)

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
            easy_drag=False,
            transparent=True,
            shadow=False,
            hidden=True,
            on_top=False,
            focus=False,
            background_color="#000000",
        )
        controller.window = window

        window.events.loaded += lambda: (controller._loaded_event.set(), controller._js.wake())
        window.events.closed += controller.cleanup_hooks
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
