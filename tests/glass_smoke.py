"""Run with python tests/glass_smoke.py on Windows. Uses only fixture files and an isolated WebView2 profile."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

from PIL import Image, ImageDraw
import webview

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desk_core import wallpaper_blur as wallpaper

PAGES = ("ui/index.html", "health-widget/ui/index.html", "health-widget/ui/reminder.html",
         "ddl-widget/ui/index.html")


class Fixture:
    def __init__(self, folder, source):
        self.calls = 0
        self.theme = "dark"
        self.cache = wallpaper.WallpaperBlurCache(str(folder / "wallpaper_blur.jpg"))
        with patch.object(wallpaper, "get_current_wallpaper_source", return_value=(str(source), "10", "0")):
            result = self.cache.ensure_blurred((1920, 1080))
        assert result["ok"]
        self.wp = dict(ok=True, version=result["version"], win_lx=340, win_ly=218,
                       screen_lw=1280, screen_lh=720, dpr=1.5)

    def get_wallpaper_data(self):
        self.calls += 1
        return self.cache.get_wallpaper_data()

    def get_initial_payload(self):
        return {"state": {"wallpaper": self.wp, "effective_theme": "dark", "language": "en"}}

    def set_glass_theme(self, theme):
        self.theme = theme
        return {"mode": "expanded", "glass_theme": theme, "effective_theme": theme, "wallpaper": self.wp}

    def cycle_glass_theme(self):
        return self.set_glass_theme({"dark": "light", "light": "clear", "clear": "dark"}[self.theme])

    def stop_preview(self):
        pass

    def copy_text(self, text):
        return bool(text)

    def get_tracker_state(self):
        return {"wallpaper": self.wp, "effective_theme": "dark", "phase": "reminding"}


def create_fixture(base):
    source = base / "demo.png"
    im = Image.new("RGB", (1280, 720), "#27467d")
    draw = ImageDraw.Draw(im)
    for x in range(1280):
        draw.line((x, 0, x, 720), (35 + x // 8, 45 + x // 10, 122 + x // 12))
    draw.ellipse((255, 223, 570, 529), "#46a2ab")
    draw.ellipse((522, 155, 890, 400), "#de875c")
    im.save(source)
    (base / "desk_core").mkdir()
    for file in ("liquid_glass.css", "liquid_glass.js", "card_ui.js"):
        shutil.copyfile(ROOT / "desk_core" / file, base / "desk_core" / file)
    windows = []
    for page in PAGES:
        path = base / page
        path.parent.mkdir(parents=True, exist_ok=True)
        for pattern in ("*.js", "*.css"):
            for src in (ROOT / page).parent.glob(pattern):
                shutil.copyfile(src, path.parent / src.name)
        shutil.copyfile(ROOT / "tests/glass_probe.js", path.parent / "glass_probe.js")
        html = (ROOT / page).read_text(encoding="utf8")
        assert "connect-src 'none'" in html and "img-src 'self' data:" in html
        path.write_text(html.replace("<title>", '<script src="glass_probe.js"></script><title>'), encoding="utf8")
        api = Fixture(path.parent, source)
        w, h = (388, 122) if "reminder" in page else (252, 276)
        win = webview.create_window("Glass smoke", path.as_uri(), js_api=api, width=w, height=h,
                                    x=-12000, y=-12000, focus=False, frameless=True, easy_drag=False, transparent=True,
                                    hidden=True, min_size=(100, 100))
        windows.append((page, win, api))
    return windows


def capture(win, name):
    output = os.environ.get("GLASS_SMOKE_OUTPUT")
    if not output:
        return
    from System import Action
    from System.IO import MemoryStream
    from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat

    stream = MemoryStream()
    tasks = []

    def start():
        core = win.native.webview.CoreWebView2
        tasks.append(core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, stream))

    time.sleep(0.15)
    win.native.Invoke(Action(start))
    assert tasks[0].Wait(4000)
    (Path(output) / (name + ".png")).write_bytes(bytes(stream.ToArray()))
    stream.Dispose()


def verify(page, win, api):
    js = win.evaluate_js
    name = page.split("/")[0] if "reminder" not in page else "reminder"
    w, h = (388, 122) if name == "reminder" else (252, 276)

    def wait_until(condition):
        deadline = time.monotonic() + 6
        while True:
            r = js("report()")
            assert not r["errors"], (page, r)
            if condition(r):
                return r
            assert time.monotonic() < deadline, (page, r)
            time.sleep(0.08)

    initial = wait_until(lambda r: r["active"])
    assert initial["glError"] == 0 and initial["links"] == 2 and initial["blur"] == 3, initial
    assert initial["center"][3] == 255 and initial["corner"] == [0]*4, initial
    assert initial["fallback"] == "hidden" and initial["uploads"] == api.calls == 1
    win.resize(w, h)
    js("requestAnimationFrame(() => requestAnimationFrame(() => { probe.resized = true; })); void 0")
    initial = wait_until(lambda r: r.get("resized") and r["size"] == [w, h] and not r["pending"]
                         and js("document.querySelector('canvas.liquid-glass').width") == round(w * api.wp["dpr"]))
    assert initial["blur"] == 3 and api.calls == 1, initial
    capture(win, name + "-dark")
    js("window.fixtureWP=" + json.dumps(api.wp) + "; exercise()")
    settled = wait_until(lambda r: r["pending"] == 0 and r["draws"] > r["afterTheme"][1])
    assert initial["draws"] == settled["beforeDrag"], settled
    assert settled["afterDrag"] == [3, initial["draws"] + 60, 1], settled
    assert settled["afterTheme"] == [9, initial["draws"] + 62, 1], settled
    assert settled["glError"] == 0 and settled["theme"] == "clear", settled
    time.sleep(0.25)
    idle = js("report()")
    assert idle["draws"] == settled["draws"] and not idle["pending"] and idle["blur"] == 9, idle
    capture(win, name + "-clear")
    js("loseGlass()")
    wait_until(lambda r: not r["active"] and r["fallback"] == "visible")
    js("restoreGlass()")
    final = wait_until(lambda r: r["active"])
    assert final["links"] == 4 and final["glError"] == 0 and final["blur"] == 12, final
    assert api.calls == 1 and final["uploads"] == 2 and not final["errors"], final
    if name != "reminder":
        assert js("Array.from(document.querySelector('#ctx-theme-val').options, o => o.value)") == [
            "dark", "light", "clear", "auto"]
        win.resize(700, 560)
        wait_until(lambda r: r["size"] == [700, 560])
        js("window.onHostState({mode:'expanded', language:'zh', effective_theme:'light', glass_theme:'light'})")
        if name == "health-widget":
            js("document.querySelector('[data-tab=settings]').click()")
            assert js("document.querySelector('#set-theme option[value=clear]').text") == "清透水滴"
    else:
        js("onReminderUpdate({effective_theme:'light', wallpaper:fixtureWP})")
    light = wait_until(lambda r: r["theme"] == "light" and not r["pending"])
    assert light["blur"] == 15 and api.calls == 1, light
    capture(win, name + "-light")
    if name != "reminder":
        picker = "set-theme" if name == "health-widget" else "ctx-theme-val"
        js(f"var menu = document.getElementById('{picker}'); menu.value='clear';"
           "menu.dispatchEvent(new Event('change'))")
        wait_until(lambda r: r["theme"] == "clear")
        js("document.getElementById('btn-theme').click()")
        wait_until(lambda r: r["theme"] == "dark")
        assert api.calls == 1
    js("checkInteractions()")
    checked = wait_until(lambda r: r["controlsChecked"] and not r["pending"])
    capture(win, name + "-controls")
    assert js("report().draws") == checked["draws"], checked
    if name != "reminder":
        js("checkRapidActions(); void 0")
        wait_until(lambda r: r.get("rapidChecked") and not r["pending"])
    assert js("LiquidGlass.sync({...fixtureWP,version:fixtureWP.version+1}); report().active"), page
    refreshed = wait_until(lambda r: r["active"] and r["uploads"] == 3)
    assert refreshed["blur"] == (18 if name == "reminder" else 24), refreshed
    assert api.calls == 2 and refreshed["glError"] == 0 and not refreshed["pending"], refreshed
    print(page, json.dumps(refreshed), flush=True)


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        windows = create_fixture(base)
        errors = []

        def check():
            try:
                for page, win, api in windows:
                    verify(page, win, api)
            except Exception as exc:
                errors.append(exc)
            finally:
                for _, win, _ in reversed(windows):
                    win.destroy()

        webview.start(check, gui="edgechromium", debug=False, private_mode=False,
                      storage_path=str(base / "profile"))
        if errors:
            raise errors[0]


if __name__ == "__main__":
    main()
