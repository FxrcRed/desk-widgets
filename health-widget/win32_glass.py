import sys
from pathlib import Path

if not __package__:
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.append(root)

import os
import winreg
from desk_core import win32_glass as _core

# Preserve standalone imports and per-widget registry/mutex identity.
RUN_VALUE_NAME = "HealthGlassWidget"


def __getattr__(name):
    return getattr(_core, name)


class SingleInstanceLock(_core.SingleInstanceLock):
    def __init__(self, name="Local\\HealthGlassWidget_SingleInstance_v1"):
        super().__init__(name)


def get_autostart_enabled():
    script = os.path.join(os.path.dirname(__file__), "widget_app.py")
    return _core.get_autostart_enabled(script, RUN_VALUE_NAME, winreg)


def set_autostart_enabled(enabled, script_path):
    return _core.set_autostart_enabled(enabled, script_path, RUN_VALUE_NAME)
