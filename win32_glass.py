import os
import winreg
from desk_core import win32_glass as _core
from desk_core.win32_glass import get_monitor_bounds_for_window, get_window_rect, user32

# Preserve standalone imports and per-widget registry/mutex identity.
RUN_VALUE_NAME = "TokenGlassWidget"


def __getattr__(name):
    return getattr(_core, name)


class SingleInstanceLock(_core.SingleInstanceLock):
    def __init__(self, name="Local\\TokenGlassWidget_SingleInstance_v1"):
        super().__init__(name)


def get_autostart_enabled():
    script = os.path.join(os.path.dirname(__file__), "widget_app.py")
    return _core.get_autostart_enabled(script, RUN_VALUE_NAME, winreg)


def set_autostart_enabled(enabled, script_path):
    return _core.set_autostart_enabled(enabled, script_path, RUN_VALUE_NAME)


def get_monitor_work_area_for_window(hwnd: int):
    return get_monitor_bounds_for_window(hwnd, work_only=True)


def get_health_rect(scale):
    return _core.get_health_rect(scale, os.path.dirname(__file__), user32, get_window_rect)
