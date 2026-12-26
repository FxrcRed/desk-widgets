import ctypes
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


WORK = (0, 0, 1707, 1019)
TOKEN = (1413, 38, 252, 276)
HEALTH = (1411, 324, 252, 276)


class WidgetTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        token = root / "token-glass-widget"
        token.mkdir()
        self.path = token / "widget_config.json"
        self.peer = root / "health-glass-widget" / "widget_config.json"
        self.peer.parent.mkdir()
        self.enterContext(patch.dict(sys.modules, {
            name: Mock() for name in ("webview", "tray", "wallpaper_blur", "winreg")
        }))
        self.enterContext(patch.object(ctypes, "WinDLL", create=True))
        import widget_app as app

        self.app = app
        wg = self.wg = app.wg
        self.real_autostart = wg.get_autostart_enabled
        self.enterContext(patch.object(wg, "__file__", str(token / "win32_glass.py")))
        self.enterContext(patch.object(app, "_load_collector_module"))
        self.enterContext(patch.object(app, "LOG_PATH", str(token / "test.log")))
        self.enterContext(patch.object(app.threading.Thread, "start"))
        app.WallpaperBlurCache.return_value.ensure_blurred.return_value = {"ok": True}
        self.rect = TOKEN
        self.cursor = (0, 0)
        self.scale = 1
        self.bounds = WORK
        self.user32 = Mock()
        self.user32.FindWindowW.return_value = 0
        self.enterContext(patch.multiple(
            wg, user32=self.user32,
            get_autostart_enabled=lambda: False,
            get_dpi_scale=lambda hwnd: self.scale,
            get_window_rect=lambda hwnd: self.rect,
            set_window_bounds=self.set_bounds,
            get_monitor_bounds_for_window=lambda hwnd, **kw: WORK if kw else self.bounds,
            get_monitor_work_area_for_point=lambda x, y: WORK,
            get_virtual_screen_bounds=lambda: WORK,
            get_cursor_pos=lambda: self.cursor,
        ))

    def set_bounds(self, hwnd, *rect):
        self.rect = rect
        return True

    def start(self, mode="expanded", x=1413, y=38):
        self.path.write_text(json.dumps(dict(mode=mode, x=x, y=y)), encoding="utf-8")
        c = self.app.WidgetController(self.app.ConfigStore(str(self.path)))
        c._hwnd = 1
        c._form = Mock(IsDisposed=False)
        c._invoke_ui = lambda fn, async_call: fn()
        c._clear_size_bounds = Mock()
        c._apply_size_bounds = Mock()
        c._place_initial_window()
        return c

    def drag(self, c, edge, dx, dy):
        self.assertTrue(c.begin_pointer_op(edge))
        self.cursor = self.cursor[0] + dx, self.cursor[1] + dy
        c.step_pointer_op()
        self.assertTrue(c.end_pointer_op())

    def test_start_always_compact(self):
        for mode in ("expanded", "compact", "invalid", None):
            with self.subTest(mode=mode):
                self.rect = (0, 0, 700, 560)
                c = self.start(mode)
                self.assertEqual(c.get_ui_state()["mode"], "compact")
                self.assertEqual(self.rect, TOKEN)

    def test_expand_drag_resize_and_restore(self):
        self.peer.write_text('{"x":1411,"y":324}', encoding="utf-8")
        c = self.start()
        original = self.path.read_bytes()
        info = c.switch_mode_window("expanded")
        self.assertEqual(info["state"]["mode"], "expanded")
        self.assertEqual(self.rect, (697, 38, 700, 560))
        self.drag(c, "move", -300, 100)
        self.assertEqual(self.rect[:2], (397, 138))
        self.assertEqual(self.path.read_bytes(), original)
        self.drag(c, "se", 30, 40)
        saved = json.loads(self.path.read_bytes())
        self.assertEqual((saved["x"], saved["y"]), TOKEN[:2])
        self.assertEqual(saved["mode"], "compact")
        self.assertEqual((saved["expanded_width"], saved["expanded_height"]), (730, 600))
        self.scale = 1.5
        c.switch_mode_window("compact")
        self.assertEqual(self.rect, TOKEN)

    def test_compact_move_resize_reset(self):
        c = self.start()
        self.drag(c, "move", -20, 20)
        self.drag(c, "nw", -10, -10)
        saved = json.loads(self.path.read_bytes())
        self.assertEqual((saved["x"], saved["y"]), (1383, 48))
        c.switch_mode_window("expanded")
        c.switch_mode_window("compact")
        self.assertEqual(self.rect, (1383, 48, 262, 286))
        c.reset_geometry()
        self.assertEqual(self.rect, (1431, 24, 252, 276))
        self.assertIsNone(c.config.get("x"))

    def test_partial_and_fully_outside(self):
        for x, expected in ((-251, -251), (-252, 0), (1707, 1455)):
            c = self.start(x=x)
            c.switch_mode_window("expanded")
            c.switch_mode_window("compact")
            self.assertEqual(self.rect, (expected, 38, 252, 276))
            self.assertEqual(c.config.get("x"), x)

    def test_peer_avoidance(self):
        for peer, expected in ((HEALTH, 697), ((963, 324, 700, 560), 249)):
            rect = self.wg.compute_expanded_rect(TOKEN, (700, 560), WORK, peer)
            self.assertEqual(rect, (expected, 38, 700, 560))
            self.assertEqual(rect[0] + rect[2] + 14, peer[0])

    def test_live_peer_at_150_percent(self):
        self.scale = 1.5
        self.user32.FindWindowW.return_value = 2
        self.user32.IsWindowVisible.return_value = True
        peer = (1444, 486, 1050, 840)
        with patch.object(self.wg, "get_window_rect", lambda hwnd: peer if hwnd == 2 else self.rect), \
             patch.object(self.wg, "get_monitor_work_area_for_window", return_value=(0, 0, 2560, 1528)), \
             patch.object(self.wg, "get_monitor_work_area_for_point", return_value=(0, 0, 2560, 1528)):
            c = self.start()
            c.switch_mode_window("expanded")
            self.assertEqual(self.rect, (373, 57, 1050, 840))
            c.switch_mode_window("compact")
            self.assertEqual(self.rect, (2120, 57, 378, 414))

    def test_narrow_and_negative_work_area(self):
        compute = self.wg.compute_expanded_rect
        self.assertEqual(compute(TOKEN, (700, 560), WORK), (965, 38, 700, 560))
        self.assertEqual(compute(TOKEN, (700, 560), (-500, 20, 0, 420), HEALTH),
                         (-500, 20, 500, 400))
        # Unavoidable overlap is smallest at the left edge (100 x 560).
        self.assertEqual(compute(TOKEN, (700, 560), (0, 0, 800, 560), (600, 0, 200, 560)),
                         (0, 0, 700, 560))

    def test_peer_fallback_and_dpi(self):
        self.peer.write_text('{"x":1411,"y":324}', encoding="utf-8")
        self.assertEqual(self.wg.get_health_rect(1), HEALTH)
        self.user32.FindWindowW.assert_called_once_with(None, "每日运动与健康 液态玻璃小组件")
        self.user32.FindWindowW.return_value = 2
        self.user32.IsWindowVisible.return_value = False
        self.peer.write_text('{"x":-400,"y":20,"compact_width":300,"compact_height":260}',
                             encoding="utf-8")
        self.assertEqual(self.wg.get_health_rect(1.5), (-600, 30, 450, 390))
        mono_peer = self.path.parent / "health-widget" / "widget_config.json"
        mono_peer.parent.mkdir(exist_ok=True)
        mono_peer.write_text('{"x":1411,"y":324}', encoding="utf-8")
        self.assertEqual(self.wg.get_health_rect(1), HEALTH)
        mono_peer.unlink()
        self.peer.write_text("{", encoding="utf-8")
        self.assertIsNone(self.wg.get_health_rect(1))
        self.user32.IsWindowVisible.return_value = True
        self.rect = (1444, 486, 1050, 840)
        self.assertEqual(self.wg.get_health_rect(1.5), self.rect)

    def test_theme_cycle_config_and_autostart(self):
        c = self.start()
        self.assertNotIn("always_on_top", self.app.ConfigStore.__module__ and c.config.snapshot())
        for expected in ("light", "clear", "dark", "light"):
            self.assertEqual(c.cycle_glass_theme()["glass_theme"], expected)
        c.set_glass_theme("auto")
        with patch.object(self.wg, "is_windows_dark_mode", return_value=False):
            self.assertEqual(c.get_ui_state()["effective_theme"], "light")
            self.assertEqual(c.cycle_glass_theme()["glass_theme"], "clear")
            self.assertEqual(c.cycle_glass_theme()["glass_theme"], "dark")
        with patch.object(self.wg, "set_autostart_enabled", return_value=False):
            self.assertFalse(c.toggle_autostart()["ok"])
        exe = self.path.parent / "pythonw.exe"
        exe.touch()
        expected_script = str(self.path.parent / "widget_app.py")
        with patch.object(self.wg, "winreg") as registry:
            registry.QueryValueEx.return_value = (f'"{exe}" "{expected_script}"', 1)
            self.assertTrue(self.real_autostart())
            registry.QueryValueEx.return_value = (f'"{exe}" "{self.path.parent / "other.py"}"', 1)
            self.assertFalse(self.real_autostart())
            exe.unlink()
            registry.QueryValueEx.return_value = (f'"{exe}" "{expected_script}"', 1)
            self.assertFalse(self.real_autostart())

    def test_secondary_wallpaper(self):
        c = self.start()
        self.scale = 1.5
        self.bounds = (-1920, -120, 0, 960)
        c._refresh_wallpaper()
        c.wp_cache.ensure_blurred.assert_called_with((1920, 1080))
        self.rect = (-1770, 30, 450, 450)
        wp = c._get_wallpaper_alignment()
        self.assertEqual((wp["screen_lw"], wp["screen_lh"]), (1280, 720))
        self.assertEqual((wp["win_lx"], wp["win_ly"]), (100, 100))
        self.rect = (-300, -220, 450, 450)
        wp = c._get_wallpaper_alignment()
        self.assertEqual((wp["win_lx"], wp["win_ly"]), (980, 0))
