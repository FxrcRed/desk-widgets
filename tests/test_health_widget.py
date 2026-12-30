"""Offline regression suite for health-widget (isolated from root token modules)."""
import ast
import datetime
import importlib
import json
import os
from pathlib import Path
import py_compile
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import wave

import openpyxl


HEALTH_DIR = Path(__file__).resolve().parent.parent / "health-widget"
SHARED_NAMES = ("activity_tracker", "config_store", "health_store", "sound_engine",
                "tray", "wallpaper_blur", "widget_app", "win32_glass")


def _import_health_modules():
    saved_modules = {name: sys.modules.pop(name, None) for name in SHARED_NAMES}
    saved_path = list(sys.path)
    sys.path.insert(0, str(HEALTH_DIR))
    try:
        loaded = {name: importlib.import_module(name) for name in SHARED_NAMES}
    finally:
        sys.path[:] = saved_path
        for name in SHARED_NAMES:
            sys.modules.pop(name, None)
            if saved_modules[name] is not None:
                sys.modules[name] = saved_modules[name]
    return loaded


class PublicHealthWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mods = _import_health_modules()
        cls.config = cls.mods["config_store"]
        cls.hs = cls.mods["health_store"]
        cls.audio = cls.mods["sound_engine"]
        cls.app = cls.mods["widget_app"]
        cls.wg = cls.mods["win32_glass"]
        cls.real_autostart = cls.wg.get_autostart_enabled

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.root)))
        self.enterContext(patch.dict(os.environ, {
            "HEALTH_GLASS_WORK_SEC": "4", "HEALTH_GLASS_BREAK_SEC": "20",
            "HEALTH_GLASS_SNOOZE_SEC": "10", "HEALTH_GLASS_GRACE_SEC": "2",
        }))
        self.backups = self.root / "backups"
        self.backups.mkdir()
        self.enterContext(patch.object(self.hs, "BACKUPS_DIR", str(self.backups)))
        self.enterContext(patch.object(self.hs, "_check_replaceable"))
        self.enterContext(patch.object(self.app, "_log_error"))
        self.enterContext(patch.object(self.app, "_CoalescingJsWorker"))
        self.enterContext(patch.object(self.app, "WallpaperBlurCache"))
        self.enterContext(patch.object(self.app, "SoundEngine"))
        self.enterContext(patch.object(self.wg, "get_autostart_enabled", return_value=False))
        self.enterContext(patch.object(self.wg, "is_windows_dark_mode", return_value=True))
        self.enterContext(patch.object(self.wg, "get_idle_seconds", return_value=0))
        self.enterContext(patch.object(self.wg, "is_workstation_locked", return_value=False))
        self.wa = (0, 0, 1707, 1019)
        for name in ("get_primary_work_area", "get_monitor_work_area_for_point",
                     "get_monitor_work_area_for_window", "monitor_bounds"):
            self.enterContext(patch.object(self.wg, name, return_value=self.wa))
        self.enterContext(patch.object(self.wg, "get_dpi_scale", return_value=1.0))
        self.enterContext(patch.object(self.wg, "get_window_rect", return_value=(1411, 324, 252, 276)))
        self.enterContext(patch.object(self.wg, "token_window_rect", return_value=(1413, 38, 252, 276)))
        self.today = datetime.date.today().isoformat()
        self.path = self.root / "daily_plan.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "日程"
        ws["A3"] = "日期"
        ws.append([self.today, "周一", "医院秘密复查", "秘密门诊", "秘密细节", "放松", "秘密备注"])
        ws.append(["2030-05-20", "周一", "快走", "30", "", "放松 (4/4)"])
        conditions = wb.create_sheet("身体状况")
        conditions["A3"] = "名称"
        conditions.append(["私密秘密条目", "秘密状态", "秘密行动"])
        conditions.append(["肩颈", "轻微酸紧", "拉伸"])
        moves = wb.create_sheet("动作清单")
        moves["A2"] = "私密秘密分组"
        moves.append(["秘密动作", "慢", "少量"])
        moves.append(["避免"])
        moves.append(["医疗秘密", "少量", "秘密"])
        wb.save(self.path)
        wb.close()
        self.state = self.root / "health_state.json"
        self.state.write_text(json.dumps({"days": {self.today: {"pelvic_count": 2, "stand_breaks": 7}}}))
        self.store = self.hs.HealthDataStore(str(self.path), str(self.state))
        self.enterContext(patch.object(self.app, "HealthDataStore", return_value=self.store))
        self.cfg_path = self.root / "widget_config.json"
        self.cfg_path.write_text('{"mode":"expanded","x":1411,"y":324}')
        self.cfg = self.config.ConfigStore(str(self.cfg_path))
        self.c = self.app.WidgetController(self.cfg)
        self.addCleanup(self.c.cleanup_hooks)
        self.c.wp_meta = {"ok": True, "version": 1, "screen_w": 1707, "screen_h": 1019}
        self.t = self.c.tracker

    def advance(self, dt, idle=0, locked=False):
        self.t.tick(idle, locked, self.t._last_wall + dt, self.t._last_mono + dt)

    def test_config_geometry_and_monorepo_peer(self):
        self.assertEqual(self.c.mode, "compact")
        self.assertEqual(self.cfg.get("mode"), "compact")
        for key in ("sound_enabled", "bgm_enabled"):
            self.assertIs(self.cfg.get(key), True)
        self.assertFalse({"always_on_top", "refresh_seconds"} & self.config.DEFAULT_CONFIG.keys())
        self.c._hwnd = 1
        self.c._form = Mock(IsDisposed=False)
        self.c._clear_size_bounds = Mock()
        self.c._apply_size_bounds = Mock()
        self.c._invoke_ui = lambda fn, **kw: fn()
        with patch.object(self.wg, "set_window_bounds") as bounds:
            self.c._place_initial_window()
            self.c.switch_mode_window("expanded")
            bounds.assert_called_with(1, 963, 324, 700, 560)
            self.c._persist_current_geometry((100, 55, 750, 600))
            self.wg.get_window_rect.return_value = (100, 55, 750, 600)
            self.c.switch_mode_window("compact")
            bounds.assert_called_with(1, 1411, 324, 252, 276)
        parent = self.root / "desk"
        child = parent / "health-widget"
        child.mkdir(parents=True)
        (parent / "widget_config.json").write_text('{"x":1413,"y":38,"compact_width":252,"compact_height":276}')
        with patch.object(self.config, "APP_DIR", str(child)):
            self.assertEqual(self.config.token_compact_rect(), (1413, 38, 252, 276))

    def test_demo_workbook_loads(self):
        demo = HEALTH_DIR / "examples" / "daily_plan_demo.xlsx"
        self.assertTrue(demo.is_file())
        store = self.hs.HealthDataStore(str(demo), str(self.root / "demo_state.json"))
        data = store.load()
        self.assertTrue(data["ok"])
        self.assertGreater(len(data["schedule"]), 0)

    def test_atomic_backups_and_pelvic_excel_only(self):
        for i in range(20):
            (self.backups / f"daily_plan_auto_20000101_000000_000000_{i}.xlsx").write_bytes(bytes([i]))
        (self.backups / "original.xlsx").write_bytes(b"keep")
        before = {p.name: p.read_bytes() for p in self.backups.iterdir()}
        with patch.object(self.hs, "_check_replaceable", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.store.toggle_day_done(4)
        self.assertEqual({p.name: p.read_bytes() for p in self.backups.iterdir()}, before)
        with patch.object(self.hs.os, "replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.store.toggle_day_done(4)
        self.assertEqual({p.name: p.read_bytes() for p in self.backups.iterdir()}, before)
        with self.assertRaisesRegex(ValueError, "不能为空"):
            self.store.update_schedule_row(5, "  ✓ ", "", "", False)
        self.assertEqual(self.store.load()["today_row"]["pelvic_count"], 0)
        res = self.store.step_pelvic_count(5, "2030-05-20")
        self.assertEqual((res["schedule"][1]["pelvic_count"], res["schedule"][1]["pelvic_target"]), (0, 4))

    def test_privacy_and_categories(self):
        api = self.app.JsBridgeApi(self.c)
        self.c._push_main_js = Mock()
        for res in (api.get_initial_payload(), api.toggle_day_done(4),
                    api.update_schedule_row(5, "快走", "45", "", False),
                    api.update_condition_row(5, "正常", "拉伸")):
            self.assertTrue(res["data"]["ok"])
            self.assertNotIn("秘密", json.dumps(res, ensure_ascii=False))
        self.assertIn("解锁", api.update_schedule_row(4, "快走", "", "", True)["error"])
        self.assertIn("解锁", api.update_condition_row(4, "", "")["error"])
        self.c.mode = "expanded"
        api.toggle_privacy_mask()
        self.assertIn("秘密", self.c._push_main_js.call_args.args[0])
        for word in ("科学", "科技", "本科", "科目"):
            self.assertFalse(self.hs._has_clinic_dept(word))
            self.assertEqual(self.hs._classify_category(word), "other")
        self.assertTrue(self.hs._has_clinic_dept("神经内科"))
        self.assertEqual(self.hs._classify_category("休息（检查改期）"), "rest")

    def test_timer_preview_and_audio_engine(self):
        self.advance(4)
        self.assertEqual(self.t.phase, "reminding")
        self.c.sound.chime.assert_called_with("stand_up")
        self.t.snooze()
        self.assertEqual(self.t.snapshot()["remaining_snooze_sec"], 10)
        self.advance(1, idle=20)
        self.assertEqual(self.t.phase, "working")
        self.assertIn("Auto-reset", self.t.snapshot()["note"])
        self.t.start_break_now()
        self.c.sound.set_bgm.assert_called_with(True)
        self.t.skip_or_reset()
        self.c.sound.set_bgm.assert_called_with(False)

        self.assertEqual(self.audio.ctypes.sizeof(self.audio._WAVEFORMATEX), 18)
        self.assertEqual(self.audio.ctypes.sizeof(self.audio._WAVEHDR),
                         48 if struct.calcsize("P") == 8 else 32)
        ring_src = struct.pack("<6h", 10, 20, 30, 40, 50, 60)
        c1, p1 = self.audio._read_ring_pcm(ring_src, 0, 8)
        c2, p2 = self.audio._read_ring_pcm(ring_src, p1, 8)
        self.assertEqual(struct.unpack("<8h", c1 + c2), (10, 20, 30, 40, 50, 60, 10, 20))
        self.assertEqual(p2, 4)
        faded = self.audio._apply_fade_in_16(struct.pack("<4h", 1000, 1000, 1000, 1000), 1, 200, fade_ms=10)
        self.assertEqual(struct.unpack("<4h", faded), (0, 500, 1000, 1000))

        events, ids = [], set()
        pumped, stopped = threading.Event(), threading.Event()

        class FakeStream:
            stall_timeout = 1.0

            def __init__(self, path, wake):
                ids.add(threading.get_ident())
                events.append(("open", Path(path).name))
                self.wake = wake
                self.pumps = 0

            def wait(self, timeout):
                ids.add(threading.get_ident())
                self.wake.wait(0.01)

            def pump(self):
                ids.add(threading.get_ident())
                self.pumps += 1
                events.append(("pump", self.pumps))
                if self.pumps >= 2:
                    pumped.set()
                return 1

            def close(self):
                ids.add(threading.get_ident())
                events.append(("close", None))
                stopped.set()

        play = Mock()
        with patch.object(self.audio, "_render", return_value=struct.pack("<4h", 0, 100, -100, 0)):
            engine = self.audio.SoundEngine(FakeStream, play, self.root / "snd")
            try:
                engine.chime("stand_up")
                play.assert_called_once()
                engine.set_bgm(True)
                self.assertTrue(pumped.wait(2))
                engine.set_bgm(False)
                self.assertTrue(stopped.wait(1))
            finally:
                engine.close()
        self.assertFalse(engine._thread.is_alive())
        self.assertEqual(ids, {engine._thread.ident})
        self.assertIn(("open", "break_bgm.wav"), events)
        with wave.open(str(self.root / "snd" / "break_bgm.wav")) as wav:
            self.assertEqual(wav.getsampwidth(), 2)

        errors = []
        recovered = threading.Event()
        state = {"fail_pump": True, "opens": 0}

        class FlakyStream:
            stall_timeout = 1.0

            def __init__(self, path, wake):
                state["opens"] += 1
                self.wake = wake
                self.open_index = state["opens"]

            def wait(self, timeout):
                self.wake.wait(0.01)

            def pump(self):
                if state["fail_pump"]:
                    state["fail_pump"] = False
                    raise OSError(32, "waveOut write: device lost")
                if self.open_index >= 2:
                    recovered.set()
                return 1

            def close(self):
                pass

        with patch.object(self.audio, "_render", return_value=struct.pack("<4h", 0, 100, -100, 0)):
            engine2 = self.audio.SoundEngine(FlakyStream, Mock(), self.root / "snd", on_error=errors.append, retry_delay=0.03)
            try:
                engine2.set_bgm(True)
                self.assertTrue(recovered.wait(2))
                self.assertTrue(any("device lost" in e for e in errors))
                engine2.set_bgm(False)
            finally:
                engine2.close()

    def test_compile_and_imports(self):
        for source in HEALTH_DIR.rglob("*.py"):
            with self.subTest(file=source):
                py_compile.compile(str(source), cfile=str(self.root / "check.pyc"), doraise=True)
                tree = ast.parse(source.read_text(encoding="utf-8-sig"))
                used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
                imports = {a.asname or a.name.split(".")[0] for n in ast.walk(tree)
                           if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
                self.assertFalse(imports - used, imports - used)
