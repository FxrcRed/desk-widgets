import json
import math
import os
import threading

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "widget_config.json")


def _read_first_compact_rect(candidates: tuple[str, ...]):
    for cfg_path in candidates:
        if not os.path.isfile(cfg_path):
            continue
        try:
            with open(cfg_path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            sx = data.get("x")
            sy = data.get("y")
            sw = int(data.get("compact_width", 252))
            sh = int(data.get("compact_height", 276))
            if (
                isinstance(sx, (int, float))
                and not isinstance(sx, bool)
                and isinstance(sy, (int, float))
                and not isinstance(sy, bool)
            ):
                return int(round(sx)), int(round(sy)), sw, sh
        except Exception:
            continue
    return None


def default_position_below_siblings(parent_dir: str | None = None):
    """Stack cleanly below companion Token / Health cards (supports monorepo and sibling folder layouts)."""
    parent = parent_dir or os.path.dirname(APP_DIR)
    token_rect = _read_first_compact_rect(
        (
            os.path.join(parent, "widget_config.json"),
            os.path.join(parent, "token-glass-widget", "widget_config.json"),
        )
    )
    health_rect = _read_first_compact_rect(
        (
            os.path.join(parent, "health-widget", "widget_config.json"),
            os.path.join(parent, "health-glass-widget", "widget_config.json"),
        )
    )

    if token_rect and health_rect:
        upper, lower = (token_rect, health_rect) if token_rect[1] <= health_rect[1] else (health_rect, token_rect)
        inferred_gap = lower[1] - (upper[1] + upper[3])
        gap = inferred_gap if 6 <= inferred_gap <= 32 else 10
        return lower[0], lower[1] + lower[3] + gap

    anchor = health_rect or token_rect
    if anchor:
        return anchor[0], anchor[1] + anchor[3] + 10
    return None, None


DEFAULT_CONFIG = {
    "mode": "compact",
    "x": None,
    "y": None,
    "compact_width": 252,
    "compact_height": 276,
    "expanded_width": 700,
    "expanded_height": 560,
    "glass_theme": "dark",        # "dark" | "light" | "clear" | "auto"
    "language": "en",             # "en" | "zh" (English by default, live switchable)
    "refresh_seconds": 120,
    "projects_root": "",          # Optional local projects folder override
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
                    with open(self.path, "r", encoding="utf-8-sig") as f:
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
        if not isinstance(self.data.get("projects_root"), str):
            self.data["projects_root"] = ""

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

        raw_ref = self.data.get("refresh_seconds", DEFAULT_CONFIG["refresh_seconds"])
        try:
            ref_val = DEFAULT_CONFIG["refresh_seconds"] if isinstance(raw_ref, bool) else int(raw_ref)
            self.data["refresh_seconds"] = max(30, min(900, ref_val))
        except Exception:
            self.data["refresh_seconds"] = DEFAULT_CONFIG["refresh_seconds"]

    def save(self):
        with self._lock:
            self._sanitize_locked()
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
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

    def get_mode_size(self, mode: str) -> tuple[int, int]:
        m = "expanded" if mode == "expanded" else "compact"
        with self._lock:
            return int(self.data[f"{m}_width"]), int(self.data[f"{m}_height"])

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

    def reset_geometry(self, *, use_sibling_config=True):
        sx, sy = default_position_below_siblings() if use_sibling_config else (None, None)
        self.update(
            x=sx,
            y=sy,
            compact_width=DEFAULT_CONFIG["compact_width"],
            compact_height=DEFAULT_CONFIG["compact_height"],
            expanded_width=DEFAULT_CONFIG["expanded_width"],
            expanded_height=DEFAULT_CONFIG["expanded_height"],
        )
