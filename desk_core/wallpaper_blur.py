import base64
import ctypes
from functools import lru_cache
from io import BytesIO
from ctypes import wintypes
import os
import threading
import time
import winreg
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


class _DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmPositionX", ctypes.c_long),
        ("dmPositionY", ctypes.c_long),
        ("dmDisplayOrientation", wintypes.DWORD),
        ("dmDisplayFixedOutput", wintypes.DWORD),
        ("dmColor", ctypes.c_short),
        ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", wintypes.WCHAR * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD),
        ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD),
        ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD),
        ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD),
        ("dmPanningHeight", wintypes.DWORD),
    ]


def get_primary_screen_physical_size():
    """Read true hardware physical resolution via EnumDisplaySettingsW (immune to process DPI virtualization)."""
    user32 = ctypes.windll.user32
    user32.EnumDisplaySettingsW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(_DEVMODEW)]
    user32.EnumDisplaySettingsW.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    dm = _DEVMODEW()
    dm.dmSize = ctypes.sizeof(_DEVMODEW)
    ENUM_CURRENT_SETTINGS = -1
    if user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
        if dm.dmPelsWidth > 0 and dm.dmPelsHeight > 0:
            return int(dm.dmPelsWidth), int(dm.dmPelsHeight)
    w = int(user32.GetSystemMetrics(0))
    h = int(user32.GetSystemMetrics(1))
    return max(w, 1), max(h, 1)


def get_current_wallpaper_source():
    """Return (path, style_code, tile_flag) for the active Windows static wallpaper."""
    style = "10"  # Fill
    tile = "0"
    reg_path = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_READ) as key:
            try:
                reg_path, _ = winreg.QueryValueEx(key, "WallPaper")
            except Exception:
                reg_path = None
            try:
                style, _ = winreg.QueryValueEx(key, "WallpaperStyle")
            except Exception:
                style = "10"
            try:
                tile, _ = winreg.QueryValueEx(key, "TileWallpaper")
            except Exception:
                tile = "0"
    except Exception:
        pass

    # Explicit empty string means Solid Color background — do NOT load stale TranscodedWallpaper
    if reg_path == "":
        return None, str(style), str(tile)

    if reg_path and os.path.isfile(reg_path):
        return reg_path, str(style), str(tile)

    transcoded = os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Themes\TranscodedWallpaper")
    if os.path.isfile(transcoded):
        return transcoded, "10", "0"
    return None, str(style), str(tile)


def _fit_wallpaper(img: Image.Image, target_w: int, target_h: int, screen_w: int, style: str, tile: str) -> Image.Image:
    """Match Windows desktop wallpaper placement accurately even on downsampled working canvas."""
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return Image.new("RGB", (target_w, target_h), (28, 32, 42))

    if style == "2":
        return img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    if style == "6":
        scale = min(target_w / iw, target_h / ih)
        nw, nh = max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))
        resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (target_w, target_h), (0, 0, 0))
        canvas.paste(resized, ((target_w - nw) // 2, (target_h - nh) // 2))
        return canvas

    if style == "0":
        # Respect downsampling ratio between real screen and work canvas
        down = target_w / max(screen_w, 1)
        sw_img = max(1, int(round(iw * down)))
        sh_img = max(1, int(round(ih * down)))
        scaled = img.resize((sw_img, sh_img), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (target_w, target_h), (0, 0, 0))
        if tile == "1":
            for y in range(0, target_h, sh_img):
                for x in range(0, target_w, sw_img):
                    canvas.paste(scaled, (x, y))
        else:
            canvas.paste(scaled, ((target_w - sw_img) // 2, (target_h - sh_img) // 2))
        return canvas

    # Default & style == "10" (Fill / cover centered) & "22" (Span)
    scale = max(target_w / iw, target_h / ih)
    nw, nh = max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = max(0, (nw - target_w) // 2)
    top = max(0, (nh - target_h) // 2)
    return resized.crop((left, top, left + target_w, top + target_h))


# Serialize cache misses too. Each origin keeps its own file and monitor size.
_render_lock = threading.Lock()


@lru_cache(maxsize=4)
def _render(signature):
    src_path, style, tile, _, _, sw, sh = signature
    work_w = min(sw, 1280)
    work_h = max(1, int(round(sh * (work_w / sw))))
    with Image.open(src_path) as raw:
        rgb = ImageOps.exif_transpose(raw).convert("RGB")
        width = min(sw, 1600)
        crisp = _fit_wallpaper(rgb, width, max(1, round(sh * width / sw)), sw, style, tile)
    stream = BytesIO()
    crisp.save(stream, format="JPEG", quality=90)
    uri = "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode("ascii")
    fitted = crisp.resize((work_w, work_h), Image.Resampling.LANCZOS)
    blurred = fitted.filter(ImageFilter.GaussianBlur(radius=18))
    blurred = ImageEnhance.Color(blurred).enhance(1.24)
    output = BytesIO()
    blurred.save(output, format="JPEG", quality=88, optimize=True)
    return output.getvalue(), uri


class WallpaperBlurCache:
    """Caches a high-quality frosted-glass blur of the current Windows desktop wallpaper."""

    def __init__(self, output_path: str):
        self.output_path = output_path
        self._last_sig = None
        self._data_uri = None
        self.version = 0
        self._lock = threading.Lock()

    def get_wallpaper_data(self):
        """Read the in-memory source corresponding to the last successful publication."""
        with self._lock:
            return self._data_uri

    def ensure_blurred(self, screen_size=None) -> dict:
        with self._lock:
            sw, sh = screen_size or get_primary_screen_physical_size()
            src_path, style, tile = get_current_wallpaper_source()
            if not src_path:
                self._last_sig = self._data_uri = None
                return {"ok": False, "screen_w": sw, "screen_h": sh, "version": self.version}

            try:
                st = os.stat(src_path)
                sig = (src_path, style, tile, st.st_mtime_ns, st.st_size, sw, sh)
            except OSError:
                return {"ok": False, "screen_w": sw, "screen_h": sh, "version": self.version}

            if sig == self._last_sig and os.path.isfile(self.output_path):
                return {"ok": True, "screen_w": sw, "screen_h": sh, "version": self.version}

            tmp = f"{self.output_path}.{os.getpid()}.{threading.get_ident()}.tmp.jpg"
            try:
                with _render_lock:
                    jpeg, uri = _render(sig)
                os.makedirs(os.path.dirname(self.output_path), exist_ok=True)
                with open(tmp, "wb") as output:
                    output.write(jpeg)
                os.replace(tmp, self.output_path)

                self._last_sig = sig
                self._data_uri = uri
                self.version = max(self.version + 1, time.time_ns() // 1_000_000)
                return {"ok": True, "screen_w": sw, "screen_h": sh, "version": self.version}
            except Exception:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
                return {"ok": False, "screen_w": sw, "screen_h": sh, "version": self.version}
