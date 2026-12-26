"""Tray preferences and the shared glass theme. Card languages live in their stores."""
import json
import os
from pathlib import Path
import threading

WIDGETS = ("token", "health", "ddl")
OPTIONS = {"glass_theme": ("dark", "light", "clear", "auto")}
LANGUAGES = ("en", "zh")
TRAY_OPTIONS = {**OPTIONS, "language": LANGUAGES}
CONFIG_PATH = Path(__file__).resolve().parents[1] / "desk_widgets_config.json"


class UnifiedConfig:
    def __init__(self, path=CONFIG_PATH, defaults=None):
        self.path = Path(path)
        self._lock = threading.RLock()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        flags = raw.get("enabled_widgets")
        if not isinstance(flags, dict):
            flags = {}
        self._data = {"enabled_widgets": {name: flags.get(name) is not False for name in WIDGETS}}
        for key, choices in TRAY_OPTIONS.items():
            value = raw.get(key, (defaults or {}).get(key) if key in OPTIONS else None)
            self._data[key] = value if value in choices else choices[0]

    def get(self, key):
        with self._lock:
            value = self._data[key]
            return value.copy() if isinstance(value, dict) else value

    def save(self, **changes):
        with self._lock:
            for key, value in changes.items():
                if key not in TRAY_OPTIONS or value not in TRAY_OPTIONS[key]:
                    raise ValueError(key)
            self._write({**self._data, **changes})

    def set_visible(self, name, visible):
        if name not in WIDGETS or not isinstance(visible, bool):
            raise ValueError(name)
        with self._lock:
            flags = {**self._data["enabled_widgets"], name: visible}
            self._write({**self._data, "enabled_widgets": flags})

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(f".{os.getpid()}.tmp")
        try:
            temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(temp, self.path)
            self._data = data
        finally:
            temp.unlink(missing_ok=True)
