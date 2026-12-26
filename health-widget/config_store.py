import json
import math
import os
import threading

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "widget_config.json")


def token_compact_rect():
    parent = os.path.dirname(APP_DIR)
    candidates = (
        os.path.join(parent, "widget_config.json"),
        os.path.join(parent, "token-glass-widget", "widget_config.json"),
    )
    for token_cfg in candidates:
        if not os.path.isfile(token_cfg):
            continue
        try:
            with open(token_cfg, "r", encoding="utf-8") as f:
                data = json.load(f)
            tx = data.get("x")
            ty = data.get("y")
            th = int(data.get("compact_height", 276))
            if (
                isinstance(tx, (int, float))
                and isinstance(ty, (int, float))
                and not isinstance(tx, bool)
                and not isinstance(ty, bool)
            ):
                return int(round(tx)), int(round(ty)), int(data.get("compact_width", 252)), th
        except Exception:
            continue
    return None


def _default_position_below_token_widget():
    peer = token_compact_rect()
    return (peer[0], peer[1] + peer[3] + 14) if peer else (None, None)


# Note: privacy_mask is intentionally session-only (never persisted as unlocked across restarts)
DEFAULT_CONFIG = {
    "mode": "compact",            # Startup only
    "x": None,                  # logical saved pos; None => top-right corner
    "y": None,
    "compact_width": 252,
    "compact_height": 276,
    "expanded_width": 700,
    "expanded_height": 560,
    "glass_theme": "dark",        # "dark" | "light" | "clear" | "auto"
    "language": "en",             # "en" | "zh"
    "work_minutes": 40,           # Continuous active computer usage before stand-up prompt
    "break_minutes": 5,           # Stand-up break duration
    "snooze_minutes": 10,         # Snooze duration
    "sound_enabled": True,
    "bgm_enabled": True,
    "reminder_enabled": True,     # Enable/disable stand-up reminder
}

MIN_SIZES = {
    "compact": (228, 240),
    "expanded": (640, 500),
}
MAX_SIZES = {
    "compact": (620, 560),
    "expanded": (1180, 920),
}


class ConfigStore:
    def __init__(self, path=CONFIG_PATH):
        self.path = path
        self._lock = threading.Lock()
        self.data = dict(DEFAULT_CONFIG)
        self.load()

    def load(self):
        with self._lock:
            if os.path.isfile(self.path):
                try:
                    with open(self.path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        for k, v in loaded.items():
                            if k in DEFAULT_CONFIG:
                                self.data[k] = v
                except Exception:
                    pass
            self._sanitize_locked()

    def _sanitize_locked(self):
        self.data["mode"] = "compact"
        if self.data.get("glass_theme") not in ("dark", "light", "clear", "auto"):
            self.data["glass_theme"] = "dark"
        if self.data.get("language") not in ("zh", "en"):
            self.data["language"] = "en"
        self.data["reminder_enabled"] = bool(self.data.get("reminder_enabled", True))

        for coord_k in ("x", "y"):
            val = self.data.get(coord_k)
            if val is None or isinstance(val, bool):
                self.data[coord_k] = None
                continue
            try:
                fval = float(val)
                self.data[coord_k] = int(round(fval)) if math.isfinite(fval) else None
            except Exception:
                self.data[coord_k] = None

        for mode in ("compact", "expanded"):
            wk, hk = f"{mode}_width", f"{mode}_height"
            min_w, min_h = MIN_SIZES[mode]
            max_w, max_h = MAX_SIZES[mode]
            w = self.data.get(wk, DEFAULT_CONFIG[wk])
            h = self.data.get(hk, DEFAULT_CONFIG[hk])
            if isinstance(w, bool) or isinstance(h, bool):
                w, h = DEFAULT_CONFIG[wk], DEFAULT_CONFIG[hk]
            else:
                try:
                    w, h = int(w), int(h)
                except Exception:
                    w, h = DEFAULT_CONFIG[wk], DEFAULT_CONFIG[hk]
            self.data[wk] = max(min_w, min(max_w, w))
            self.data[hk] = max(min_h, min(max_h, h))

        for key, lo, hi, default in (
            ("work_minutes", 10, 120, 40),
            ("break_minutes", 1, 30, 5),
            ("snooze_minutes", 1, 30, 10),
        ):
            raw = self.data.get(key, default)
            try:
                val = default if isinstance(raw, bool) else int(raw)
                self.data[key] = max(lo, min(hi, val))
            except Exception:
                self.data[key] = default

    def save(self):
        with self._lock:
            self._sanitize_locked()
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = f"{self.path}.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
            except Exception:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
                raise

    def get(self, key, default=None):
        with self._lock:
            return self.data.get(key, default)

    def snapshot(self):
        with self._lock:
            return dict(self.data)

    def update(self, **kwargs):
        with self._lock:
            for k, v in kwargs.items():
                if k in DEFAULT_CONFIG:
                    self.data[k] = v
            self._sanitize_locked()
        self.save()

    def get_mode_size(self, mode=None):
        with self._lock:
            m = mode or self.data["mode"]
            return self.data[f"{m}_width"], self.data[f"{m}_height"]

    def reset_geometry(self, *, use_sibling_config=True):
        dx, dy = _default_position_below_token_widget() if use_sibling_config else (None, None)
        self.update(
            x=dx,
            y=dy,
            compact_width=DEFAULT_CONFIG["compact_width"],
            compact_height=DEFAULT_CONFIG["compact_height"],
            expanded_width=DEFAULT_CONFIG["expanded_width"],
            expanded_height=DEFAULT_CONFIG["expanded_height"],
        )
