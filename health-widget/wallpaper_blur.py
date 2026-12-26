import sys
from pathlib import Path

if not __package__:
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.append(root)

from desk_core import wallpaper_blur as _core

WallpaperBlurCache = _core.WallpaperBlurCache
get_current_wallpaper_source = _core.get_current_wallpaper_source
get_primary_screen_physical_size = _core.get_primary_screen_physical_size
