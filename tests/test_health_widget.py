"""Offline regression suite for health-widget (isolated from root token modules)."""
import ast
import datetime
import importlib
import json
import os
from pathlib import Path
import py_compile
import struct
import subprocess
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

    def test_per_field_privacy_mask_preserves_safe_workout_and_blocks_edit(self):
        wb = openpyxl.load_workbook(self.path)
        ws = wb["日程"]
        ws.append(["2031-01-01", "周三", "力量 A（下肢）", "35 分钟", "徒手深蹲 3×12", "3×5 分钟", "复查私密备注"])
        wb.save(self.path)
        wb.close()
        raw = self.store.load()
        row = next(r for r in raw["schedule"] if r["iso_date"] == "2031-01-01")
        self.assertFalse(row["plan_sensitive"])
        self.assertFalse(row["duration_sensitive"])
        self.assertFalse(row["detail_sensitive"])
        self.assertTrue(row["note_sensitive"])
        self.assertTrue(row["any_sensitive"])
        masked = self.hs.frontend_data(raw, True)
        mrow = next(r for r in masked["schedule"] if r["iso_date"] == "2031-01-01")
        self.assertEqual(mrow["plan"], "力量 A（下肢）")
        self.assertEqual(mrow["plan_masked"], "力量 A（下肢）")
        self.assertEqual(mrow["duration"], "35 分钟")
        self.assertEqual(mrow["duration_masked"], "35 分钟")
        self.assertEqual(mrow["detail"], "徒手深蹲 3×12")
        self.assertEqual(mrow["note"], "")
        self.assertEqual(mrow["ex_group"], "力量 A")
        # Legacy rows lacking per-field flags must still fail closed.
        legacy = {k: v for k, v in row.items() if k not in ("plan_sensitive", "duration_sensitive", "detail_sensitive", "note_sensitive")}
        lm = self.hs.frontend_data({"schedule": [legacy], "today_row": legacy, "upcoming_clinic": None, "conditions": [], "exercises": [], "avoid_list": []}, True)
        self.assertEqual(lm["today_row"]["plan"], "日常调整")
        self.assertEqual(lm["today_row"]["duration"], "—")
        self.assertEqual(lm["today_row"]["detail"], "")
        self.assertEqual(lm["today_row"]["note"], "")
        self.assertEqual(lm["today_row"]["ex_group"], "")
        # Masked edit must remain blocked whenever any_sensitive is True so hidden note cannot be clobbered.
        api = self.app.JsBridgeApi(self.c)
        self.assertIn("解锁", api.update_schedule_row(row["row"], "力量 A", "35 分钟", "", False)["error"])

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

    def test_exercise_diagrams_coverage_schedule_resolution_and_anim_gate(self):
        script = r"""
        const assert = require("assert");
        const D = require(process.argv[1]);
        const expected = [
          ["徒手深蹲", "squat"],
          ["箭步蹲", "lunge"],
          ["臀桥", "glute_bridge"],
          ["提踵", "calf_raise"],
          ["前臂平板支撑", "plank"],
          ["单腿臀桥", "single_leg_bridge"],
          ["保加利亚分腿蹲", "bulgarian_split"],
          ["靠墙静蹲", "wall_sit"],
          ["山羊挺身", "back_extension"],
          ["死虫", "dead_bug"],
          ["跑步机坡度快走", "treadmill_incline"],
          ["椭圆机（酒店 E3）", "elliptical"],
          ["户外快走", "outdoor_walk"],
          ["单车（可选）", "cycling"],
          ["跪姿髋屈肌拉伸", "hip_flexor_stretch"],
          ["墙角/门框开胸拉伸", "chest_stretch"],
          ["靠墙收下巴", "chin_tuck"],
          ["靠墙天使 / 俯卧 Y-W", "wall_angels"],
          ["俯卧撑", "push_up"],
          ["弹力带划船", "band_row"],
        ];
        assert.ok(D.KEYS.length >= 18);
        for (const [name, key] of expected) {
          assert.strictEqual(D.matchKey(name), key, name);
          for (const phase of [0, 0.25, 0.5, 0.75]) {
            const svg = D.renderSvg(name, phase);
            assert.ok(svg.startsWith("<svg ") && svg.includes(`ex-k-${key}`), name);
            assert.ok(!svg.includes("NaN") && !svg.includes("undefined"), `${name}@${phase}`);
            assert.ok(!/https?:\/\//i.test(svg), "must stay 100% local");
          }
        }
        assert.strictEqual(D.matchKey("未知自定义动作"), "default");
        assert.deepStrictEqual(D.getAnimatorStats(), { running: false, visibleCount: 0 });

        const exercises = [
          { title: "力量 A（下肢为主）", sensitive: false, items: [
            { name: "臀桥", spec: "3×15", cue: "", sensitive: false },
            { name: "前臂平板支撑", spec: "3×25 秒", cue: "", sensitive: false },
          ]},
          { title: "力量 B（后链与核心）", sensitive: false, items: [
            { name: "单腿臀桥", spec: "3×10/腿", cue: "", sensitive: false },
            { name: "保加利亚分腿蹲", spec: "3×8/腿", cue: "", sensitive: false },
            { name: "靠墙静蹲", spec: "3×30 秒", cue: "", sensitive: false },
            { name: "山羊挺身", spec: "3×12", cue: "", sensitive: false },
            { name: "死虫", spec: "3×10/侧", cue: "", sensitive: false },
          ]},
          { title: "体态矫正（零握力）", sensitive: false, items: [
            { name: "跪姿髋屈肌拉伸", spec: "2×30 秒/侧", cue: "", sensitive: false },
            { name: "墙角/门框开胸拉伸", spec: "2×30 秒/侧", cue: "", sensitive: false },
            { name: "靠墙收下巴", spec: "3×10 次", cue: "", sensitive: false },
            { name: "靠墙天使 / 俯卧 Y-W", spec: "2×10 次", cue: "", sensitive: false },
          ]},
          { title: "私密分组", sensitive: true, items: [
            { name: "私密训练", spec: "3×5", cue: "", sensitive: true },
          ]},
        ];

        const strB = D.resolveScheduleMoves({
          ex_group: "力量 B", plan_sensitive: false, detail_sensitive: false,
          detail: "酒店零握力版：单腿臀桥、保加利亚分腿蹲、靠墙静蹲、垫上死虫＋开胸与靠墙收下巴；臀桥/死虫全程收肋不塌腰",
        }, exercises, true);
        assert.deepStrictEqual(strB.map(x => x.name), [
          "单腿臀桥", "保加利亚分腿蹲", "靠墙静蹲", "死虫", "墙角/门框开胸拉伸", "靠墙收下巴",
        ]);

        const restPosture = D.resolveScheduleMoves({
          ex_group: "", plan_sensitive: false, detail_sensitive: false,
          detail: "完全不练；做 5 分钟墙角开胸＋靠墙收下巴＋髋屈肌拉伸",
        }, exercises, true);
        assert.deepStrictEqual(restPosture.map(x => x.name), [
          "跪姿髋屈肌拉伸", "墙角/门框开胸拉伸", "靠墙收下巴",
        ]);

        const maskedClinic = D.resolveScheduleMoves({
          ex_group: "力量 B", plan_sensitive: true, detail_sensitive: false,
          detail: "单腿臀桥",
        }, exercises, true);
        assert.deepStrictEqual(maskedClinic, []);
        """
        subprocess.run(
            ["node", "-e", script, str(HEALTH_DIR / "ui" / "exercise_diagrams.js")],
            check=True,
        )
        js_src = (HEALTH_DIR / "ui" / "exercise_diagrams.js").read_text(encoding="utf-8")
        self.assertIn("IntersectionObserver", js_src)
        self.assertIn("prefers-reduced-motion", js_src)

    def test_body_map_three_view_regions_privacy_and_action_isolation(self):
        script = r"""
        const assert = require("assert");
        const BM = require(process.argv[1]);
        const sample = [
          { row: 5, name: "大腿酸胀", status: "双侧，跟练腿臀几天后出现", action: "力量课隔天一次", sensitive: false },
          { row: 6, name: "右手腱鞘炎", status: "发作中，握力动作疼", action: "减少鼠标点按", sensitive: false },
          { row: 8, name: "体态（骨盆前倾/头前倾/驼背）", status: "久坐伴随骨盆前倾、脖子前倾与圆肩驼背", action: "右手好转后再加面拉", sensitive: false },
          { row: 9, name: "私密条目", status: "腹部不适", action: "", sensitive: true },
          { row: 10, name: "吸烟与饮酒", status: "未知", action: "有就减", sensitive: false },
        ];
        // Action column mentioning "右手" on row 8 must NOT falsely circle wrist_r.
        assert.deepStrictEqual(BM.resolveConditionRegions(sample[2]).sort(), ["neck", "pelvis", "upper_back"]);
        assert.deepStrictEqual(BM.resolveConditionRegions(sample[1]), ["wrist_r"]);
        assert.deepStrictEqual(BM.resolveConditionRegions(sample[0]).sort(), ["thigh_l", "thigh_r"]);
        assert.deepStrictEqual(BM.resolveConditionRegions(sample[4]), []);

        const maskedModel = BM.buildBodyMapModel(sample, true);
        assert.strictEqual(maskedModel.regionMap.has("abdomen"), false);
        assert.strictEqual(maskedModel.regionMap.get("wrist_r").severity, "danger");
        assert.strictEqual(maskedModel.regionMap.get("thigh_l").severity, "warn");
        assert.strictEqual(maskedModel.regionMap.get("pelvis").severity, "warn");

        const unlockedModel = BM.buildBodyMapModel(sample, false);
        assert.strictEqual(unlockedModel.regionMap.has("abdomen"), true);

        const svg = BM.renderBodyMapSvg(maskedModel, { isEn: false });
        assert.ok(svg.includes("正面") && svg.includes("侧面") && svg.includes("背面"));
        assert.ok(svg.includes('data-region-key="wrist_r"') && svg.includes('data-region-key="pelvis"'));
        assert.ok(!svg.includes('data-region-key="abdomen"'));
        assert.ok(!/https?:\/\//i.test(svg));
        """
        subprocess.run(
            ["node", "-e", script, str(HEALTH_DIR / "ui" / "body_map.js")],
            check=True,
        )

    def test_compile_and_imports(self):
        for source in HEALTH_DIR.rglob("*.py"):
            with self.subTest(file=source):
                py_compile.compile(str(source), cfile=str(self.root / "check.pyc"), doraise=True)
                tree = ast.parse(source.read_text(encoding="utf-8-sig"))
                used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
                imports = {a.asname or a.name.split(".")[0] for n in ast.walk(tree)
                           if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
                self.assertFalse(imports - used, imports - used)
