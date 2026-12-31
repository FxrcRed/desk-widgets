"""Single-process Windows host for the three Desk Widgets cards."""
import logging
from pathlib import Path
import threading
import time

import webview

from desk_core import win32_glass as wg
from desk_core.stack_layout import (
    DEFAULT_GAP,
    are_vertically_stacked,
    compute_stack_rects,
    ddl_layout_signature,
    estimate_ddl_compact_height,
    estimate_health_compact_heights,
    health_layout_signature,
)
from desk_core.unified_config import OPTIONS, UnifiedConfig
from desk_core.token import widget_app as token
from desk_core.health import widget_app as health
from desk_core.ddl import widget_app as ddl
from unified_tray import UnifiedTray

CARDS = {"token": token, "health": health, "ddl": ddl}
CACHE_DIR = Path(__file__).resolve().parent / ".webview2_cache"
LOG = logging.getLogger(__name__)


def _keep_hidden(window):
    # EdgeChrome registers an unconditional Show + Activate for transparent
    # navigations. The native surface already has alpha at before_show.
    form = window.native
    handler = getattr(form.browser, "on_navigation_start", None)
    if handler is not None:
        form.webview.NavigationStarting -= handler
    wg.hide_from_taskbar_and_alttab(int(form.Handle.ToInt64()))


class DeskWidgets:
    def __init__(self, config=None, stores=None):
        stores = stores or {name: module.ConfigStore() for name, module in CARDS.items()}
        self.config = config or UnifiedConfig(defaults=stores["token"].snapshot())
        self.config.save()
        self._settings_lock = threading.RLock()
        self._layout_lock = threading.RLock()
        self._layout_timer = None
        self._last_layout_sig = None
        self._lifecycle = threading.Lock()
        self._quitting = threading.Event()
        self._finished = threading.Event()
        self._started = False
        self.controllers = {}
        self.windows = []
        self.tray = UnifiedTray(self)
        try:
            common = {key: self.config.get(key) for key in OPTIONS}
            for name, module in CARDS.items():
                store = stores[name]
                if any(store.get(k) != v for k, v in common.items()) or not Path(store.path).exists():
                    store.update(**common)
                self.controllers[name] = module.WidgetController(
                    store, host=self, manage_tray=False, manage_autostart=False
                )
        except Exception:
            self.quit_all()
            raise

    def _window(self, title, url, api, size, loaded, *, minimum=None, popup=False):
        options = {"min_size": minimum} if minimum else {}
        if popup:
            # Anchor hidden popups at (0, 0) instead of Windows cascade offsets so
            # WebView2's GPU child HWND cannot inherit a negative SetParent offset.
            options.update(x=0, y=0)
        # pywebview's easy_drag listens to mouse events even on inputs and buttons.
        # Only card_ui.js may initiate a drag or resize.
        window = webview.create_window(
            title=title, url=url, js_api=api, width=size[0], height=size[1],
            resizable=not popup, frameless=True, easy_drag=False, transparent=True, shadow=False,
            hidden=True, on_top=popup, focus=False, background_color="#000000", **options
        )
        self.windows.append(window)
        window.events.before_show += _keep_hidden
        window.events.loaded += lambda: loaded.set()
        window.events.closing += self._on_closing
        return window

    def create_windows(self):
        for name, module in CARDS.items():
            card = self.controllers[name]
            card.window = self._window(
                module.WINDOW_TITLE, module.UI_INDEX_URI, module.JsBridgeApi(card),
                card.config.get_mode_size("compact"), card._loaded_event,
                minimum=module.MIN_SIZES["compact"],
            )
            if name == "health":
                card.reminder_window = self._window(
                    health.REMINDER_TITLE, health.REMINDER_INDEX_URI, health.ReminderBridgeApi(card),
                    (health.REMINDER_LOGICAL_W, health.REMINDER_LOGICAL_H),
                    card._reminder_loaded_event, popup=True,
                )

    def _on_closing(self):
        if not self._quitting.is_set():
            # The cancelable closing event runs on the UI thread.
            threading.Thread(target=self.quit_all, name="DeskWidgetsExit", daemon=True).start()
            return False
        return True

    def start_background_services(self):
        with self._lifecycle:
            if self._started or self._quitting.is_set():
                return
            self._started = True
            self.tray.start()
            for name, card in self.controllers.items():
                card._launch(card.start_background_services, f"{name}Init")

    def update_tray_menu(self):
        if not self._quitting.is_set():
            self.tray.update_menu()

    def is_widget_visible(self, name):
        return self.config.get("enabled_widgets")[name]

    def set_widget_visible(self, widget_id, visible):
        card = self.controllers[widget_id]
        self.config.set_visible(widget_id, visible)
        card._invoke_ui(card.apply_visibility, async_call=False)
        with self._layout_lock:
            self._last_layout_sig = None
        if visible:
            self.schedule_rebalance("visibility")
        self.update_tray_menu()

    def peer_rects(self, widget_id, scale):
        rects = []
        for name, card in self.controllers.items():
            if name == widget_id or not self.is_widget_visible(name):
                continue
            hwnd = card._hwnd
            if not hwnd:
                hwnd = wg.user32.FindWindowW(None, CARDS[name].WINDOW_TITLE)
            if hwnd and wg.user32.IsWindowVisible(hwnd):
                rect = wg.get_window_rect(hwnd)
                if min(rect[2:]) > 0:
                    rects.append(rect)
                    continue
            elif hwnd and card._ready:
                continue
            cfg = card.config.snapshot()
            if cfg["x"] is not None and cfg["y"] is not None:
                rects.append(tuple(round(cfg[k] * scale) for k in
                                   ("x", "y", "compact_width", "compact_height")))
        return rects

    def default_position(self, widget_id, work_area, scale):
        """Predict the stack from compact homes, independent of window load order."""
        left, top, right, limit = (v / scale for v in work_area)
        bottom = None
        leftmost = right
        for name, card in self.controllers.items():
            w, h = card.config.get_mode_size("compact")
            x, y = card.config.get("x"), card.config.get("y")
            if x is None or y is None or name == widget_id:
                if bottom is None:
                    x, y = max(left, right - w - 24), top + 24
                elif bottom + 14 + h > limit:
                    x, y = max(left, leftmost - w - 14), top + 24
                else:
                    x, y = anchor_x, bottom + 14
            if name == widget_id:
                return round(x), round(y)
            leftmost = min(leftmost, x)
            if bottom is None or y + h > bottom:
                anchor_x, bottom = x, y + h

    def set_preference(self, key, value):
        with self._settings_lock:
            self.config.save(**{key: value})
            if key not in OPTIONS:
                self.update_tray_menu()
                return
            for card in self.controllers.values():
                card.config.update(**{key: value})
        self._broadcast()

    def _broadcast(self):
        for card in self.controllers.values():
            card.publish_settings()
        self.update_tray_menu()

    def is_autostart_enabled(self):
        return wg.get_autostart_enabled()

    def toggle_autostart(self):
        with self._settings_lock:
            ok = wg.set_autostart_enabled(not self.is_autostart_enabled())
        self._broadcast()
        return ok

    def refresh_all(self):
        self.controllers["token"].refresh_async(write_html=True)
        for name in ("health", "ddl"):
            self.controllers[name].refresh_async(force_wallpaper=True)

    def schedule_rebalance(self, reason="data", delay=None):
        wait_sec = (0.35 if reason == "mode" else 0.25) if delay is None else delay
        with self._layout_lock:
            if self._quitting.is_set():
                return
            if self._layout_timer is not None:
                self._layout_timer.cancel()
            timer = threading.Timer(wait_sec, self.rebalance_stack, kwargs={"reason": reason})
            timer.daemon = True
            self._layout_timer = timer
            timer.start()

    def _collect_stack_candidates(self):
        candidates = []
        for name, module in CARDS.items():
            if not self.is_widget_visible(name):
                continue
            card = self.controllers[name]
            if not card._ready or not card._hwnd or card.mode != "compact" or card._drag_ctx is not None:
                return None, None, None
            if name in ("health", "ddl") and card.latest_data is None:
                return None, None, None
            cfg = card.config.snapshot()
            x, y = cfg.get("x"), cfg.get("y")
            if x is None or y is None:
                return None, None, None
            w, h = int(cfg["compact_width"]), int(cfg["compact_height"])
            min_h = module.MIN_SIZES["compact"][1]
            max_h = module.MAX_SIZES["compact"][1]
            if name == "ddl":
                ideal_h = estimate_ddl_compact_height(card.latest_data, w, min_h, max_h)
                comfort_h = ideal_h
            elif name == "health":
                ideal_h, comfort_h = estimate_health_compact_heights(card.latest_data, w, min_h, max_h)
            else:
                ideal_h = comfort_h = h
            candidates.append({
                "id": name, "x": int(x), "y": int(y), "w": w, "h": h,
                "min_h": min_h, "max_h": max_h, "ideal_h": ideal_h, "max_comfort_h": comfort_h,
            })
        if len(candidates) < 2:
            return None, None, None
        candidates.sort(key=lambda c: c["y"])
        if not are_vertically_stacked(candidates):
            return None, None, None
        anchor = self.controllers[candidates[0]["id"]]
        scale = float(anchor._get_scale() or 1.0)
        wa_phys = wg.get_monitor_work_area_for_window(anchor._hwnd)
        wa_logical = tuple(v / scale for v in wa_phys)
        return candidates, wa_logical, scale

    def rebalance_stack(self, reason="data", force=False):
        """Dynamically fit DDL compact height and give freed vertical space to Health."""
        with self._layout_lock:
            self._layout_timer = None
            if self._quitting.is_set():
                return False
            candidates, wa_logical, scale = self._collect_stack_candidates()
            if not candidates:
                return False
            ids = {c["id"] for c in candidates}
            sig = (
                tuple(c["id"] for c in candidates),
                tuple(round(v) for v in wa_logical),
                round(scale, 3),
                candidates[0]["x"],
                candidates[0]["w"],
                candidates[0]["y"],
                next((c["h"] for c in candidates if c["id"] == "token"), None),
                health_layout_signature(self.controllers["health"].latest_data) if "health" in ids else None,
                ddl_layout_signature(self.controllers["ddl"].latest_data) if "ddl" in ids else None,
            )
            if not force and sig == self._last_layout_sig:
                return False
            rects = compute_stack_rects(candidates, wa_logical, gap=DEFAULT_GAP)
            changes = []
            for c in candidates:
                cid = c["id"]
                nx, ny, nw, nh = rects[cid]
                if (nx, ny, nw, nh) != (c["x"], c["y"], c["w"], c["h"]):
                    changes.append((cid, c["y"], c["h"], (nx, ny, nw, nh)))
            # Phase 1: shrink in place to open space; Phase 2: shift downward bottom-first;
            # Phase 3: expand or shift upward top-first.
            shrinking = [it for it in changes if it[3][1] == it[1] and it[3][3] < it[2]]
            moving_down = sorted([it for it in changes if it[3][1] > it[1]], key=lambda it: it[3][1], reverse=True)
            rest = sorted(
                [it for it in changes if it not in shrinking and it not in moving_down],
                key=lambda it: it[3][1],
            )
            for cid, _old_y, _old_h, (nx, ny, nw, nh) in shrinking + moving_down + rest:
                card = self.controllers[cid]
                card.config.update(x=nx, y=ny, compact_width=nw, compact_height=nh)
                card.apply_compact_rect(
                    round(nx * scale), round(ny * scale), round(nw * scale), round(nh * scale), scale
                )
            self._last_layout_sig = sig
            return bool(changes)

    def reset_all(self):
        with self._layout_lock:
            self._last_layout_sig = None
            if self._layout_timer is not None:
                self._layout_timer.cancel()
                self._layout_timer = None
        for card in self.controllers.values():
            card.reset_geometry()

    def quit_all(self, destroy=True):
        with self._lifecycle:
            if self._quitting.is_set():
                return
            self._quitting.set()
        with self._layout_lock:
            if self._layout_timer is not None:
                self._layout_timer.cancel()
                self._layout_timer = None

        def attempt(fn, *args):
            try:
                fn(*args)
            except Exception:
                LOG.exception("Desk Widgets shutdown failed for %s", fn)

        for card in self.controllers.values():
            attempt(card.cleanup_hooks)
        attempt(self.tray.stop)
        # Let in-flight WebView2 callbacks finish while the STA is still pumping.
        deadline = time.monotonic() + 3
        for card in self.controllers.values():
            attempt(card.join_workers, deadline)
        if destroy:
            # Keep the master message loop alive until all children have closed.
            for window in reversed(self.windows):
                attempt(window.destroy)
        self._finished.set()


def main():
    lock = wg.SingleInstanceLock(name=r"Local\DeskWidgets_Unified_SingleInstance_v1")
    if not lock.acquire():
        return
    host = None
    try:
        host = DeskWidgets()
        host.create_windows()
        CACHE_DIR.mkdir(exist_ok=True)
        webview.start(func=host.start_background_services, gui="edgechromium",
                      private_mode=False, debug=False, storage_path=str(CACHE_DIR))
    except Exception:
        LOG.exception("Desk Widgets could not start")
        raise
    finally:
        if host:
            host.quit_all(destroy=False)
            host._finished.wait(timeout=5)
        lock.release()


if __name__ == "__main__":
    logging.basicConfig(filename=Path(__file__).with_name("widget.log"), encoding="utf-8")
    main()
