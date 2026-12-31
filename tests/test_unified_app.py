"""Offline suite. No live windows, registry writes, user workbooks or project scans."""
import ast
import base64
import ctypes
from io import BytesIO
import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch

import openpyxl
from PIL import Image

import desk_widgets as app
from desk_core import wallpaper_blur as wp
from desk_core.ddl import project_scanner
from desk_core.health import health_store
from unified_tray import create_tray_icon

ROOT = Path(__file__).resolve().parents[1]


def item(menu, name):
    return next(i for i in menu if i.text == name)


class UnifiedTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"DDL_GLASS_PROJECTS_ROOT": ""}))
        self.enterContext(patch.object(app.token, "_load_collector_module"))
        self.enterContext(patch.object(app.health, "SoundEngine"))
        store = self.enterContext(patch.object(app.health, "HealthDataStore"))
        store.return_value.get_today_stand_breaks.return_value = 0
        self.enterContext(patch.object(app.ddl, "DdlStore"))
        self.enterContext(patch.object(wp.WallpaperBlurCache, "ensure_blurred", return_value={"ok": False}))
        self.enterContext(patch.object(app.wg, "winreg", MagicMock()))
        self.enterContext(patch.object(app.wg, "user32", MagicMock()))
        self.enterContext(patch.object(app.wg, "get_primary_work_area", return_value=(0, 0, 1800, 1000)))
        self.enterContext(patch.object(app.wg, "get_monitor_work_area_for_window", return_value=(0, 0, 1800, 1000)))
        self.enterContext(patch.object(app.wg, "get_monitor_bounds_for_window", return_value=(0, 0, 1800, 1000)))
        self.enterContext(patch.object(app.wg, "monitor_bounds", return_value=(0, 0, 1800, 1000)))
        self.enterContext(patch.object(app.wg, "get_dpi_scale", return_value=1))
        self.rect = self.enterContext(patch.object(app.wg, "get_window_rect", return_value=(1500, 0, 252, 276)))
        stores = {name: mod.ConfigStore(str(self.root / name / "widget_config.json"))
                  for name, mod in app.CARDS.items()}
        stores["ddl"].update(projects_root=str(self.root))
        self.path = self.root / "desk_widgets_config.json"
        cfg = app.UnifiedConfig(self.path)
        cfg.set_visible("token", False)
        self.host = app.DeskWidgets(cfg, stores)
        self.addCleanup(self.host.quit_all)
        self.cards = self.host.controllers
        self.health = self.cards["health"]
        self.windows = []
        self.enterContext(patch.object(app.webview, "windows", self.windows))
        self.host.create_windows()
        for win in self.windows:
            win.destroy = Mock()
            win.evaluate_js = Mock()
        for i, card in enumerate(self.cards.values(), 1):
            card._hwnd = i
            card._invoke_ui = lambda fn, **kw: fn()
        self.health._rem_hwnd = 4
        self.health._rem_form = Mock(IsDisposed=False)

    def test_disjoint_packages_shared_runtime_and_windows(self):
        self.assertEqual(len(self.windows), 4)
        self.assertEqual([w.on_top for w in self.windows], [False, False, True, False])
        self.assertTrue(all(w.hidden and w.transparent and not w.focus for w in self.windows))
        self.assertTrue(all(not w.easy_drag for w in self.windows))
        self.assertEqual((self.health.reminder_window.initial_x, self.health.reminder_window.initial_y), (0, 0))
        self.assertEqual(len({w.original_url for w in self.windows}), 4)
        self.assertEqual(len({w._thread for c in self.cards.values() for w in c._js_workers}), 4)
        for name, module in app.CARDS.items():
            self.assertIs(module.wg, app.wg)
            self.assertEqual(module.ConfigStore.__module__, f"desk_core.{name}.config_store")
            self.assertEqual(module.WidgetTray.__module__, f"desk_core.{name}.tray")
            self.assertIsNot(module, sys.modules.get("widget_app"))
            self.assertFalse(self.cards[name].manage_tray or self.cards[name].manage_autostart)
        self.assertEqual(self.cards["ddl"].projects_root, self.root.resolve())
        self.assertIs(self.health.store, app.health.HealthDataStore.return_value)
        with patch.object(self.host, "update_tray_menu") as update:
            self.cards["ddl"].tray.update_menu()
            update.assert_called_once_with()

    def test_one_instance_and_one_cache(self):
        with patch.object(app.wg, "SingleInstanceLock") as lock, patch.object(app, "DeskWidgets") as host, \
                patch.object(app, "CACHE_DIR", self.root / "cache"), patch.object(app.webview, "start") as start:
            app.main()
            lock.assert_called_once_with(name=r"Local\DeskWidgets_Unified_SingleInstance_v1")
            host.return_value.create_windows.assert_called_once_with()
            start.assert_called_once_with(func=host.return_value.start_background_services,
                                          gui="edgechromium", private_mode=False, debug=False,
                                          storage_path=str(self.root / "cache"))
            lock.return_value.release.assert_called_once()
            lock.return_value.acquire.return_value = False
            app.main()
            self.assertEqual(start.call_count, 1)

    def test_parallel_initialization_and_cancel_slow_load(self):
        ready = threading.Barrier(4, timeout=3)
        started = threading.Event()

        def slow():
            started.set()
            ready.wait()
            self.health._loaded_event.wait(timeout=5)

        for card in self.cards.values():
            card.start_background_services = slow if card is self.health else ready.wait
        with patch.object(self.host.tray, "start") as start:
            self.host.start_background_services()
            ready.wait()
            self.assertTrue(started.is_set())
            start.assert_called_once()
            self.host.quit_all()
            self.assertFalse(self.health._workers)

    def test_all_js_dispatches_run_off_ui_thread(self):
        threads = {}
        delivered = threading.Event()
        lock = threading.Lock()

        def record(script):
            with lock:
                threads[script] = threading.get_ident()
                if len(threads) == 4:
                    delivered.set()

        for window in self.windows:
            window.evaluate_js.side_effect = record
        self.health._reminder_loaded_event.set()
        for name, card in self.cards.items():
            card._loaded_event.set()
            for index, worker in enumerate(card._js_workers):
                worker.push(f"{name}{index}")
        self.assertTrue(delivered.wait(2))
        self.assertNotIn(threading.get_ident(), threads.values())
        self.assertEqual(len(set(threads.values())), 4)

    def test_tray_and_card_settings_persist(self):
        self.assertEqual(create_tray_icon().size, (64, 64))
        token = self.cards["token"]
        with patch.object(token, "refresh_async") as refresh, \
                patch.object(self.health, "refresh_async") as plan, \
                patch.object(self.cards["ddl"], "refresh_async") as projects:
            menu = self.host.tray._build_menu()
            default = item(menu, "Refresh All & Wallpaper")
            self.assertTrue(default.default)
            default(None)
            refresh.assert_called_once_with(write_html=True)
            plan.assert_called_once_with(force_wallpaper=True)
            projects.assert_called_once_with(force_wallpaper=True)
        visible = item(menu, "Visible Widgets").submenu
        item(visible, "AI Token")(None)
        self.assertTrue(item(visible, "AI Token").checked)
        item(item(menu, "AI Token").submenu, "Include Claude Archive")(None)
        self.assertTrue(token.config.get("include_history"))
        sub = item(item(menu, "Daily Health").submenu, "Stand-Up Reminder").submenu
        with patch.object(self.health.tracker, "start_break_now") as begin:
            item(sub, "Start Break")(None)
            begin.assert_called_once_with()
        theme = item(item(menu, "Glass Theme").submenu, "Light")
        theme(None)
        self.assertTrue(theme.radio and theme.checked)
        self.assertTrue(all(c.config.get("glass_theme") == "light" for c in self.cards.values()))
        item(item(menu, "托盘语言 / Tray Language").submenu, "中文")(None)
        self.assertTrue(item(menu, "退出 Desk Widgets"))
        self.assertTrue(all(c.config.get("language") == "en" for c in self.cards.values()))
        self.assertEqual(self.health.cycle_glass_theme()["glass_theme"], "clear")
        self.assertTrue(item(item(menu, "玻璃主题").submenu, "清透水滴").checked)
        self.health.cycle_glass_theme()
        self.cards["ddl"].cycle_language()
        for path in [self.path, *(Path(c.config.path) for c in self.cards.values())]:
            saved = json.loads(path.read_text(encoding="utf-8"))
            expected = "zh" if path in (self.path, Path(self.cards["ddl"].config.path)) else "en"
            self.assertEqual((saved["glass_theme"], saved["language"]), ("dark", expected))
        self.assertTrue(all(c.get_ui_state()["unified"] for c in self.cards.values()))

    def test_independent_languages_across_startup_menu_and_bridges(self):
        self.cards["ddl"].set_language("zh")
        self.host.set_preference("language", "zh")
        self.host.quit_all()
        stores = {name: mod.ConfigStore(self.cards[name].config.path) for name, mod in app.CARDS.items()}
        stores["token"].update(glass_theme="light")
        host = app.DeskWidgets(app.UnifiedConfig(self.path), stores)
        self.addCleanup(host.quit_all)
        cards = host.controllers
        self.assertEqual([c.config.get("language") for c in cards.values()], ["en", "en", "zh"])
        self.assertTrue(all(c.config.get("glass_theme") == "dark" for c in cards.values()))
        self.assertEqual(host.config.get("language"), "zh")
        self.assertEqual(app.UnifiedConfig(self.root / "fresh.json", {"language": "zh"}).get("language"), "en")
        menu = host.tray._build_menu()
        tray = item(menu, "托盘语言 / Tray Language").submenu
        self.assertTrue(item(tray, "中文").checked)
        for c in cards.values():
            c.publish_settings = Mock(wraps=c.publish_settings)
        item(tray, "English")(None)
        self.assertTrue(item(tray, "English").checked)
        for c in cards.values():
            c.publish_settings.assert_not_called()
        suite = self.path.read_bytes()
        for (key, card), title in zip(cards.items(), ["AI Token", "Daily Health", "DDL & Projects"]):
            with self.subTest(card=key), patch.object(host, "update_tray_menu") as update:
                group = item(item(menu, title).submenu, "语言 / Language").submenu
                before = {k: Path(c.config.path).read_bytes() for k, c in cards.items()}
                current = card.config.get("language")
                target, label = ("zh", "中文") if current == "en" else ("en", "English")
                radio = item(group, label)
                self.assertTrue(radio.radio and not radio.checked)
                radio(None)
                update.assert_called_once_with()
                self.assertTrue(radio.checked)
                self.assertEqual(app.CARDS[key].ConfigStore(card.config.path).get("language"), target)
                self.assertEqual(self.path.read_bytes(), suite)
                for k, other in cards.items():
                    if k != key:
                        self.assertEqual(Path(other.config.path).read_bytes(), before[k])
                        other.publish_settings.assert_not_called()
                card.publish_settings.assert_called_once_with()
                state = app.CARDS[key].JsBridgeApi(card).cycle_language()
                self.assertEqual(state["language"], current)
                self.assertFalse(radio.checked)
                self.assertEqual(update.call_count, 2)
                self.assertEqual(self.path.read_bytes(), suite)
                card.publish_settings.reset_mock()

    def test_popup_language_ignores_tray_and_stale_tick(self):
        popup = app.health.ReminderBridgeApi(self.health)
        old = self.health.tracker.snapshot()
        self.health._popup_rect = (0, 0, 388, 122)
        self.health._reminder_should_show = True
        with patch.object(self.health, "_push_rem_js") as push:
            self.health.set_language("zh")
            self.assertIn('"language": "zh"', push.call_args.args[0])
            self.health._on_tracker_tick(old)
            current = popup.get_tracker_state()
            self.assertEqual(current["language"], "zh")
            self.assertNotEqual(current["tip"], old["tip"])
            self.assertIn(current["tip"], push.call_args.args[0])
            push.reset_mock()
            self.cards["token"].cycle_language()
            self.host.set_preference("language", "zh")
            self.host.set_preference("language", "en")
            push.assert_not_called()
            self.assertEqual(popup.get_tracker_state()["language"], "zh")

    def test_sequences_and_stationary_or_cancelled_moves(self):
        with patch.object(app.wg, "get_cursor_pos", return_value=(100, 100)) as cursor, \
                patch.object(app.wg, "get_virtual_screen_bounds", return_value=(0, 0, 1800, 1000)), \
                patch.object(app.wg, "set_window_bounds") as bounds:
            for card in self.cards.values():
                seq = card.get_ui_state()["state_seq"]
                self.assertGreater(card.cycle_language()["state_seq"], seq)
                cursor.return_value = (100, 100)
                self.assertTrue(card.begin_pointer_op("move", seq=1))
                card.step_pointer_op()
                bounds.assert_not_called()
                cursor.return_value = (80, 120)
                queued = []
                card._invoke_ui = lambda fn, **kw: queued.append(fn)
                card.step_pointer_op()
                card._drag_ctx = None
                queued.pop()()
                bounds.assert_not_called()
                card._invoke_ui = lambda fn, **kw: fn()

    def test_refresh_single_flight_and_no_card_action_moves(self):
        with patch.object(app.wg, "set_window_bounds") as move:
            for card in self.cards.values():
                with patch.object(card, "_launch") as launch:
                    self.assertTrue(card.refresh_async())
                    self.assertFalse(card.refresh_async())
                    launch.assert_called_once()
                card.cycle_language()
                card.cycle_glass_theme()
                self.assertIsNone(card._drag_ctx)
            move.assert_not_called()
            app.wg.user32.SetWindowPos.assert_not_called()

    def test_ddl_cached_updates_are_versioned(self):
        card = self.cards["ddl"]
        card.ddl_store.build_merged_ddls.return_value = []
        card.ddl_store.data = {}
        card._last_scan = project_scanner.scan_projects(self.root, aliases={})
        with patch.object(card, "_push_js") as push:
            first = card.toggle_ddl("example")["data"]
            second = card.toggle_ddl("example")["data"]
        self.assertGreater(second["data_seq"], first["data_seq"])
        self.assertIn(json.dumps(second, ensure_ascii=False), push.call_args.args[0])

    def test_ddl_external_file_change_hot_reloads_without_restart(self):
        from desk_core.ddl.ddl_store import DdlStore

        card = self.cards["ddl"]
        store_path = self.root / "ddl_data.json"
        card.ddl_store = DdlStore(path=str(store_path))
        card._last_scan = project_scanner.scan_projects(self.root, aliases={})
        card._rebuild_from_cached_scan()
        seq0 = card.latest_data["data_seq"]
        self.assertEqual(card.latest_data["ddls"], [])

        store_path.write_text(json.dumps({
            "version": 1,
            "items": [{
                "id": "m_hot_001",
                "title": "Hot Reloaded DDL",
                "due_date": "2027-01-24",
                "note": "live",
                "done": False,
                "created_at": "2026-12-28T19:30:00",
            }],
            "done_auto_keys": [],
            "hidden_auto_keys": [],
            "auto_overrides": {},
            "muted_projects": [],
        }, ensure_ascii=False), encoding="utf-8")

        with patch.object(card, "refresh_sync") as full_refresh, patch.object(card, "_push_js") as push:
            self.assertTrue(card._poll_external_ddl_changes())
            full_refresh.assert_not_called()
            push.assert_called_once()
        self.assertGreater(card.latest_data["data_seq"], seq0)
        self.assertEqual([d["id"] for d in card.latest_data["ddls"]], ["m_hot_001"])
        self.assertFalse(card._poll_external_ddl_changes())

        # External mute change must trigger a full project rescan
        raw = json.loads(store_path.read_text(encoding="utf-8"))
        raw["muted_projects"] = ["demo-proj"]
        store_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        with patch.object(card, "refresh_sync") as full_refresh:
            self.assertTrue(card._poll_external_ddl_changes())
            full_refresh.assert_called_once_with(force_wallpaper=False)

    def test_launchers_use_detached_task_scheduler_with_fallback(self):
        vbs_files = [
            ROOT / "launch_desk_widgets.vbs",
            ROOT / "launch_widget.vbs",
            ROOT / "ddl-widget" / "launch_widget.vbs",
            ROOT / "health-widget" / "launch_widget.vbs",
        ]
        bat_files = [
            ROOT / "start_desk_widgets.bat",
            ROOT / "start_widget.bat",
            ROOT / "ddl-widget" / "start_widget.bat",
            ROOT / "health-widget" / "start_widget.bat",
        ]
        for path in vbs_files:
            text = path.read_text(encoding="utf-8")
            for token in ('CreateObject("Schedule.Service")', 'ExecutionTimeLimit = "PT0S"',
                          "Priority = 4", "DeleteTask", "shell.Run"):
                self.assertIn(token, text, str(path))
        for path in bat_files:
            text = path.read_text(encoding="utf-8")
            for token in ("Schedule.Service", "ExecutionTimeLimit='PT0S'",
                          "Priority=4", "DeleteTask", "if errorlevel 1 start"):
                self.assertIn(token, text, str(path))

    def test_glass_themes_on_all_bridges(self):
        theme = item(self.host.tray._build_menu(), "Glass Theme").submenu
        self.assertEqual([i.text for i in theme], ["Dark", "Light", "Clear", "Auto"])
        clear = item(theme, "Clear")
        clear(None)
        self.assertTrue(clear.radio and clear.checked)
        self.assertEqual(app.UnifiedConfig(self.path).get("glass_theme"), "clear")
        popup = app.health.ReminderBridgeApi(self.health)
        bridges = [module.JsBridgeApi(self.cards[k]) for k, module in app.CARDS.items()]
        for name, card in self.cards.items():
            self.assertEqual(app.CARDS[name].ConfigStore(card.config.path).get("glass_theme"), "clear")
            state = card.get_ui_state()
            self.assertEqual((state["glass_theme"], state["effective_theme"]), ("clear", "clear"))
            self.assertEqual(set(state["wallpaper"]),
                             {"ok", "version", "dpr", "screen_lw", "screen_lh", "win_lx", "win_ly"})
        self.assertEqual(popup.get_tracker_state()["effective_theme"], "clear")
        self.assertEqual(popup.get_tracker_state()["wallpaper"]["dpr"], 1)
        with patch.object(wp.WallpaperBlurCache, "get_wallpaper_data", return_value="fixture") as get:
            for card in self.cards.values():
                card._push_wallpaper_alignment()
            get.assert_not_called()
            for bridge in [popup, *bridges]:
                self.assertEqual(bridge.get_wallpaper_data(), "fixture")
        for bridge in bridges:
            for value in ("dark", "light", "clear"):
                self.assertEqual(bridge.cycle_glass_theme()["effective_theme"], value)
                self.assertEqual(popup.get_tracker_state()["effective_theme"], value)
        for dark, value in [(True, "dark"), (False, "light")]:
            with patch.object(app.wg, "is_windows_dark_mode", return_value=dark):
                bridges[1].set_glass_theme("auto")
                for card in self.cards.values():
                    self.assertEqual(card.get_ui_state()["effective_theme"], value)
                self.assertEqual(popup.get_tracker_state()["effective_theme"], value)

    def test_single_click_cycle_glass_theme_always_changes_effective_theme(self):
        popup = app.health.ReminderBridgeApi(self.health)
        bridges = [module.JsBridgeApi(self.cards[k]) for k, module in app.CARDS.items()]
        cases = [
            ("dark", True, "dark", "light"),
            ("light", False, "light", "clear"),
            ("clear", True, "clear", "dark"),
            ("auto", True, "dark", "light"),
            ("auto", False, "light", "clear"),
        ]
        for start_pref, win_dark, expected_before, expected_after in cases:
            for idx, bridge in enumerate(bridges):
                with self.subTest(start=start_pref, win_dark=win_dark, bridge=idx), \
                        patch.object(app.wg, "is_windows_dark_mode", return_value=win_dark):
                    bridge.set_glass_theme(start_pref)
                    before = self.cards["token"].get_ui_state()["effective_theme"]
                    self.assertEqual(before, expected_before)
                    after = bridge.cycle_glass_theme()
                    self.assertNotEqual(after["effective_theme"], before)
                    self.assertEqual(after["effective_theme"], expected_after)
                    self.assertEqual(popup.get_tracker_state()["effective_theme"], expected_after)
                    for card in self.cards.values():
                        self.assertEqual(card.get_ui_state()["effective_theme"], expected_after)

    def test_hidden_start_show_popup_and_live_avoidance(self):
        token = self.cards["token"]
        user32 = app.wg.user32
        token._reveal()
        self.assertEqual(user32.ShowWindow.call_args.args[1], app.wg.SW_HIDE)
        with patch.object(token, "_push_wallpaper_alignment") as align:
            self.host.set_widget_visible("token", True)
            self.assertEqual(user32.ShowWindow.call_args.args[1], app.wg.SW_SHOWNOACTIVATE)
            self.assertTrue(user32.SetWindowPos.called)
            align.assert_called_once()
        self.health._reveal()
        self.health._on_popup_visibility(True)
        self.assertTrue(self.health._reminder_should_show)
        self.host.set_widget_visible("health", False)
        self.assertFalse(self.health._reminder_should_show)
        self.assertFalse(self.health._rem_form.Visible)
        self.health._on_popup_visibility(True)
        self.assertFalse(self.health._reminder_should_show)
        self.assertEqual(app.UnifiedConfig(self.path).get("enabled_widgets"),
                         {"token": True, "health": False, "ddl": True})
        self.health.config.update(x=40, y=80)
        peer = (1400, 300, 300, 350)
        self.rect.reset_mock()  # exclude wallpaper alignment during reveal
        self.rect.return_value = peer
        self.assertEqual(self.host.peer_rects("token", 1), [peer])
        self.rect.assert_called_once_with(3)
        user32.FindWindowW.assert_not_called()
        compact = (1400, 10, 252, 276)
        self.assertLessEqual(token._expanded_rect(compact, 1)[0] + 700, 1400 - 14)
        self.host.set_widget_visible("ddl", False)
        self.assertEqual(self.host.peer_rects("token", 1), [])
        self.assertEqual(token._expanded_rect(compact, 1)[0], 952)
        self.host.set_widget_visible("health", True)
        self.health._hwnd = 0
        self.health._ready = False
        user32.FindWindowW.return_value = 0
        self.assertEqual(self.host.peer_rects("token", 1.5), [(60, 120, 378, 414)])
        for w in self.windows:
            w.destroy.assert_not_called()

    def test_reset_expanded_card_uses_managed_stack_even_with_hidden_health(self):
        token = self.cards["token"]
        token._form = Mock(IsDisposed=False)
        token._reveal()
        self.host.set_widget_visible("token", True)
        self.health._reveal()
        token.mode = "expanded"
        self.host.set_widget_visible("health", False)
        for card in self.cards.values():
            card._clear_size_bounds = Mock()
            card._apply_size_bounds = Mock()
            card.config.update(x=100, y=100, compact_height=330)
        placements = {}

        def place(hwnd, *rect):
            placements[hwnd] = rect

        with patch.object(app.wg, "get_monitor_work_area_for_point", return_value=(0, 0, 1800, 1000)), \
                patch.object(app.wg, "set_window_bounds", side_effect=place), \
                patch("desk_core.health.config_store.token_compact_rect", side_effect=AssertionError), \
                patch("desk_core.ddl.config_store.default_position_below_siblings", side_effect=AssertionError):
            self.host.reset_all()
            self.assertEqual(token.mode, "expanded")
            token.switch_mode_window("compact")
            self.host.set_widget_visible("health", True)
        self.assertEqual(placements, {1: (1524, 24, 252, 276), 2: (1524, 314, 252, 276),
                                      3: (1524, 604, 252, 276)})
        self.assertEqual(self.host.default_position("ddl", (0, 0, 1800, 720), 1), (1258, 24))

    def test_registry_cleanup_and_toggle_from_card_and_tray(self):
        reg = app.wg.winreg
        reg.QueryValueEx.side_effect = FileNotFoundError
        reg.DeleteValue.side_effect = [None, FileNotFoundError, None, None]
        self.health.toggle_autostart()
        _, name, _, _, command = reg.SetValueEx.call_args.args
        self.assertEqual(name, "DeskWidgets")
        self.assertTrue(command.endswith(f'"{ROOT / "desk_widgets.py"}"'))
        self.assertEqual([c.args[1] for c in reg.DeleteValue.call_args_list],
                         ["TokenGlassWidget", "HealthGlassWidget", "DdlGlassWidget"])
        reg.QueryValueEx.side_effect = None
        reg.QueryValueEx.return_value = command, 1
        toggle = item(self.host.tray._build_menu(), "Launch at Startup")
        self.assertTrue(toggle.checked)
        toggle(None)
        self.assertEqual(reg.DeleteValue.call_args.args[1], "DeskWidgets")
        self.assertEqual(reg.SetValueEx.call_count, 1)

    def test_quit_from_card_stops_all_windows_once(self):
        hooks = []
        for card in self.cards.values():
            card._bottom_hook = Mock()
            hooks.append(card._bottom_hook)
        timer = self.health._geo_timer = Mock()
        preview = self.health._preview_timer = Mock()
        with patch.object(self.host.tray, "stop") as stop, patch.object(self.health.tracker, "stop") as tracker:
            self.cards["ddl"].quit_app()
            self.host.quit_all()
            stop.assert_called_once()
            tracker.assert_called_once()
        self.health.sound.close.assert_called_once()
        timer.cancel.assert_called_once()
        preview.cancel.assert_called_once()
        for hook in hooks:
            hook.ReleaseHandle.assert_called_once()
        for win in self.windows:
            win.destroy.assert_called_once()
        for card in self.cards.values():
            self.assertTrue(card._stop_event.is_set())
            self.assertTrue(all(not w._thread.is_alive() for w in card._js_workers))


class LocalFilesTests(unittest.TestCase):
    def test_local_overrides_dynamic_rotation_and_mask(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        book = root / "fixture.[1].xlsx"
        wb = openpyxl.Workbook()
        wb.save(book)
        wb.close()
        path = root / "overrides" / "local_overrides.json"
        path.parent.mkdir()
        path.write_text(json.dumps({
            "excel_path": str(book), "state_path": "data/state.json", "backups_dir": "snapshots",
            "privacy_keywords": ["fixture-marker", "", None], "clinic_exclusions": ["眼科"],
        }), encoding="utf-8")
        hs = health_store
        self.enterContext(patch.object(hs, "LOCAL_OVERRIDES_PATH", path))
        self.enterContext(patch.dict(os.environ, {hs.EXCEL_PATH_ENV: "", hs.PRIVACY_KEYWORDS_ENV: "other-marker"}))
        store = hs.HealthDataStore()
        self.assertEqual(Path(store.excel_path), book)
        self.assertTrue(hs._is_sensitive_text("FIXTURE-MARKER"))
        self.assertTrue(hs._is_sensitive_text("other-marker"))
        self.assertFalse(hs._is_sensitive_text("ordinary"))
        self.assertFalse(hs._has_clinic_dept("眼科"))
        self.assertTrue(hs._has_clinic_dept("眼科 门诊"))
        self.assertNotEqual(hs._mask_schedule_title("fixture-marker"), "fixture-marker")
        store.record_stand_break()
        self.assertTrue((path.parent / "data/state.json").exists())
        folder = path.parent / "snapshots"
        folder.mkdir()
        unrelated = folder / "fixtureX1_auto_20000101_000000_000000_0.xlsx"
        unrelated.touch()
        for i in range(22):
            store._backup_excel_locked()
        store._prune_backups_locked()
        self.assertEqual(len(list(folder.iterdir())), 21)
        self.assertTrue(unrelated.exists())
        self.assertEqual(sum(p.name.startswith(book.stem + "_auto_") for p in folder.iterdir()), 20)
        with patch.dict(os.environ, {hs.EXCEL_PATH_ENV: str(root / "override.xlsx")}):
            self.assertEqual(Path(hs.resolve_excel_path()), root / "override.xlsx")

    def test_crisp_wallpaper_and_fallback(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = root / "pattern.png"
        pattern = Image.new("RGB", (1600, 900), "white")
        pattern.paste("black", (0, 0, 800, 900))
        pattern.save(source)
        fallback = root / "wallpaper_blur.jpg"
        cache = wp.WallpaperBlurCache(str(fallback))
        with patch.object(wp, "get_current_wallpaper_source", return_value=(str(source), "10", "0")):
            meta = cache.ensure_blurred((1920, 1080))
            self.assertTrue(meta["ok"])
            uri = cache.get_wallpaper_data()
            self.assertEqual(cache.ensure_blurred((1920, 1080)), meta)
            self.assertIs(cache.get_wallpaper_data(), uri)
            prefix, data = uri.split(",")
            self.assertEqual(prefix, "data:image/jpeg;base64")
            with Image.open(BytesIO(base64.b64decode(data, validate=True))) as sharp, Image.open(fallback) as soft:
                self.assertEqual((sharp.format, soft.format), ("JPEG", "JPEG"))
                self.assertEqual((sharp.size, soft.size), ((1600, 900), (1280, 720)))
                self.assertLess(sharp.getpixel((799, 450))[0], 10)
                self.assertGreater(soft.getpixel((639, 360))[0], 80)
            self.assertGreater(cache.ensure_blurred((800, 600))["version"], meta["version"])
            self.assertNotEqual(cache.get_wallpaper_data(), uri)
        with patch.object(wp, "get_current_wallpaper_source", return_value=(None, "10", "0")):
            self.assertFalse(cache.ensure_blurred((800, 600))["ok"])
            self.assertIsNone(cache.get_wallpaper_data())

    def test_shared_render_three_origins(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = root / "fixture.png"
        Image.new("RGB", (160, 90), "#678abc").save(source)
        files = [root / name / "wallpaper_blur.jpg" for name in app.CARDS]
        with patch.object(wp, "get_current_wallpaper_source", return_value=(str(source), "10", "0")), \
                patch.object(wp.ImageFilter, "GaussianBlur", wraps=wp.ImageFilter.GaussianBlur) as blur:
            for file in files:
                self.assertTrue(wp.WallpaperBlurCache(str(file)).ensure_blurred((160, 90))["ok"])
            self.assertEqual(blur.call_count, 1)
        self.assertEqual(len({p.read_bytes() for p in files}), 1)

    def test_aliases_and_index_skip(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "project_aliases.json"
        path.write_text('{"fixture": ["A", "B"]}')
        aliases = project_scanner.load_local_aliases(path)
        self.assertEqual(project_scanner.friendly_project_label("fixture", aliases=aliases), ("A", "B"))
        (root / "fixture").mkdir()
        (root / "_索引").mkdir()
        result = project_scanner.scan_projects(root, aliases=aliases)
        self.assertEqual([p["name_en"] for p in result["projects"]], ["B"])

    def test_cancelled_scans_never_publish_partial_token_archive(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "USERPROFILE": str(root), "TOKEN_GLASS_ARCHIVE_PATH": str(root / "archive.json"),
            "TOKEN_GLASS_DASHBOARD_HTML": str(root / "dashboard.html"),
        }))
        from desk_core.token import collect_token_usage as collector
        stopped = threading.Event()
        engine = collector.IncrementalTokenCollector(stop_event=stopped)

        def last_source(*args):
            stopped.set()
            return {}, {}, {}

        with patch.object(collector, "collect_deepseek", last_source), patch.object(collector, "merge_archive") as merge:
            with self.assertRaises(InterruptedError):
                engine.collect()
            merge.assert_not_called()
        (root / "fixture").mkdir()
        with patch.object(project_scanner, "discover_project_repos") as inspect:
            project_scanner.scan_projects(root, aliases={}, stop_event=stopped)
            inspect.assert_not_called()

    def test_host_drag_and_z_order(self):
        for module in app.CARDS.values():
            tree = ast.parse(Path(module.__file__).read_text(encoding="utf8"))
            windows = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                       and getattr(node.func, "attr", None) == "create_window"]
            self.assertEqual(len(windows), 2 if module is app.health else 1)
            for window in windows:
                self.assertIs(next(kw.value.value for kw in window.keywords if kw.arg == "easy_drag"), False)

        class NativeWindow:
            def AssignHandle(self, handle):
                pass

            def WndProc(self, message):
                pass

        system = MagicMock()
        system.Windows.Forms.NativeWindow = NativeWindow
        with patch.dict(sys.modules, {"System": system, "System.Windows": system.Windows,
                                       "System.Windows.Forms": system.Windows.Forms}):
            hook = app.wg.attach_desktop_bottom_hook(Mock())
        for flags, after in [(app.wg.SWP_NOZORDER, 42), (app.wg.SWP_NOACTIVATE, app.wg.HWND_BOTTOM)]:
            wp = app.wg.WINDOWPOS(hwndInsertAfter=42, flags=flags)
            message = Mock(Msg=app.wg.WM_WINDOWPOSCHANGING)
            message.LParam.ToInt64.return_value = ctypes.addressof(wp)
            hook.WndProc(message)
            self.assertEqual((wp.flags, wp.hwndInsertAfter), (flags, after))

    def test_align_webview_child_windows_resets_drifted_d3d_surface(self):
        fake = MagicMock()
        # 101: Chrome_WidgetWin_1 (ignored), 102: aligned D3D (ignored), 103: drifted D3D (-76, -76)
        classes = {101: "Chrome_WidgetWin_1", 102: "Intermediate D3D Window", 103: "Intermediate D3D Window"}
        rects = {102: (989, 24, 1571, 207), 103: (913, -52, 1495, 131)}

        def enum_children(_hwnd, cb, _lparam):
            for ch in (101, 102, 103):
                cb(ch, 0)
            return True

        def get_class(hwnd, buf, _size):
            name = classes[hwnd.value]
            buf.value = name
            return len(name)

        def client_to_screen(_parent, pt_ptr):
            pt = ctypes.cast(pt_ptr, ctypes.POINTER(app.wg.POINT)).contents
            pt.x, pt.y = 989, 24
            return True

        def get_rect(hwnd, rect_ptr):
            r = ctypes.cast(rect_ptr, ctypes.POINTER(app.wg.RECT)).contents
            r.left, r.top, r.right, r.bottom = rects[hwnd.value]
            return True

        fake.EnumChildWindows.side_effect = enum_children
        fake.GetClassNameW.side_effect = get_class
        fake.GetParent.return_value = 101
        fake.ClientToScreen.side_effect = client_to_screen
        fake.GetWindowRect.side_effect = get_rect
        with patch.object(app.wg, "user32", fake):
            self.assertEqual(app.wg.align_webview_child_windows(100), 1)
            fake.SetWindowPos.assert_called_once()
            args = fake.SetWindowPos.call_args.args
            self.assertEqual((args[0].value, args[2], args[3], args[6]), (
                103, 0, 0,
                app.wg.SWP_NOSIZE | app.wg.SWP_NOZORDER | app.wg.SWP_NOACTIVATE | app.wg.SWP_ASYNCWINDOWPOS,
            ))
            fake.SetWindowPos.reset_mock()
            with patch.object(app.wg, "align_webview_child_windows", return_value=0) as align:
                app.wg.show_topmost_noactivate(100, 989, 24, 582, 183)
                app.wg.show_window_at_bottom(100)
                self.assertEqual(align.call_count, 2)

    def test_pointer_lifecycle_and_action_order(self):
        subprocess.run(["node", "--preserve-symlinks", "--preserve-symlinks-main",
                        str(ROOT / "tests" / "card_interactions.js")], check=True, cwd=ROOT)

    def test_no_press_transform_or_selection_reflow(self):
        for folder in ("ui", "health-widget/ui", "ddl-widget/ui"):
            html = (ROOT / folder / "index.html").read_text(encoding="utf8")
            self.assertLess(html.index("card_ui.js"), html.index('src="app.js"'))
            for source in (ROOT / folder).glob("*.css"):
                for rule in source.read_text(encoding="utf8").split("}"):
                    selector, _, props = rule.partition("{")
                    if ":active" in selector or ":hover" in selector or ".seg-btn.active" in selector:
                        self.assertNotRegex(props, r"(?m)^\s*(transform|padding|border-width|font-weight|margin)\s*:",
                                            f"{source}: {selector}")

    def test_compile_all_sources(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        excluded = {".git", ".venv", "venv", ".webview2_cache", "__pycache__"}
        for folder, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in excluded]
            for name in files:
                if name.endswith(".js"):
                    with self.subTest(source=Path(folder, name)):
                        subprocess.run(["node", "--check"], input=Path(folder, name).read_bytes(), check=True)
                if name.endswith(".py"):
                    with self.subTest(source=Path(folder, name)):
                        py_compile.compile(str(Path(folder, name)), cfile=str(root / "check.pyc"), doraise=True)


class DynamicStackLayoutTests(unittest.TestCase):
    def _ddl_data(self, spec):
        ddls = []
        for cat, count in spec:
            for i in range(count):
                ddls.append({"id": f"{cat}-{i}", "category": cat, "done": False})
        return {"ddls": ddls}

    def _health_data(self, *, plan_sens=False, ex_group="力量 A", moves=5, detail=""):
        ex = []
        if ex_group:
            ex.append({
                "title": f"{ex_group}（下肢为主）",
                "sensitive": False,
                "items": [{"name": f"m{i}", "spec": "3×12", "cue": "slow", "sensitive": False} for i in range(moves)],
            })
        return {
            "ok": True,
            "today_row": {
                "iso_date": "2026-12-31",
                "plan_sensitive": plan_sens,
                "detail_sensitive": False,
                "detail": detail,
                "ex_group": ex_group,
                "any_sensitive": plan_sens,
            },
            "exercises": ex,
        }

    def test_ddl_and_health_height_estimates_across_counts(self):
        from desk_core import stack_layout as sl

        h0 = sl.estimate_ddl_compact_height(self._ddl_data([]), 356, 148, 920)
        h2 = sl.estimate_ddl_compact_height(self._ddl_data([("project", 2)]), 356, 148, 920)
        h6 = sl.estimate_ddl_compact_height(self._ddl_data([("billing", 5), ("project", 1)]), 356, 148, 920)
        h12 = sl.estimate_ddl_compact_height(self._ddl_data([("billing", 8), ("project", 4)]), 356, 148, 920)
        h2_narrow = sl.estimate_ddl_compact_height(self._ddl_data([("project", 2)]), 252, 148, 920)
        self.assertLess(h0, 180)
        self.assertLess(h0, h2)
        self.assertLess(h2, h6)
        self.assertLess(h6, 390)
        self.assertLess(h6, h12)
        self.assertGreater(h2_narrow, h2)

        masked_h = sl.estimate_health_compact_heights(self._health_data(plan_sens=True), 356, 164, 560)
        rest_h = sl.estimate_health_compact_heights(self._health_data(ex_group="", moves=0), 356, 164, 560)
        detail_h = sl.estimate_health_compact_heights(self._health_data(ex_group="", moves=0, detail="快走 30 分钟"), 356, 164, 560)
        str_h = sl.estimate_health_compact_heights(self._health_data(ex_group="力量 A", moves=5), 356, 164, 560)
        self.assertEqual(masked_h, (186, 186))
        self.assertEqual(rest_h, (186, 186))
        self.assertGreater(detail_h[0], 186)
        self.assertGreater(str_h[0], 360)
        self.assertGreater(str_h[1], str_h[0])

    def test_stack_rects_balance_prevent_overlap_and_respect_bounds(self):
        from desk_core import stack_layout as sl

        wa = (0, 0, 1707, 1019)

        def make_cards(ddl_spec, health_data):
            d_h = sl.estimate_ddl_compact_height(self._ddl_data(ddl_spec), 356, 148, 920)
            hi, hc = sl.estimate_health_compact_heights(health_data, 356, 164, 560)
            return [
                {"id": "token", "x": 1308, "y": 26, "w": 356, "h": 190, "min_h": 164, "max_h": 560, "ideal_h": 190, "max_comfort_h": 190},
                {"id": "health", "x": 1308, "y": 228, "w": 356, "h": 186, "min_h": 164, "max_h": 560, "ideal_h": hi, "max_comfort_h": hc},
                {"id": "ddl", "x": 1308, "y": 426, "w": 356, "h": 570, "min_h": 148, "max_h": 920, "ideal_h": d_h, "max_comfort_h": d_h},
            ]

        # Baseline: 6 active DDLs (5 billing + 1 project) + Strength A (5 moves)
        rects = sl.compute_stack_rects(make_cards([("billing", 5), ("project", 1)], self._health_data()), wa)
        self.assertEqual(rects["token"], (1308, 26, 356, 190))
        self.assertGreater(rects["health"][3], 360)
        self.assertLess(rects["ddl"][3], 400)
        self.assertEqual(rects["health"][1], rects["token"][1] + rects["token"][3] + 12)
        self.assertEqual(rects["ddl"][1], rects["health"][1] + rects["health"][3] + 12)
        self.assertLessEqual(rects["ddl"][1] + rects["ddl"][3], wa[3])

        # Few DDLs (1 item): Health caps at comfortable height; DDL shrinks flat
        few = sl.compute_stack_rects(make_cards([("project", 1)], self._health_data()), wa)
        self.assertLess(few["ddl"][3], 220)
        self.assertLessEqual(few["health"][3], 560)
        self.assertLessEqual(few["ddl"][1] + few["ddl"][3], wa[3])

        # Many DDLs (18 items): Health stays readable dock height, DDL scrolls within work area
        many = sl.compute_stack_rects(make_cards([("billing", 10), ("project", 8)], self._health_data()), wa)
        self.assertEqual(many["health"][3], 186)
        self.assertEqual(many["ddl"][1], many["health"][1] + many["health"][3] + 12)
        self.assertLessEqual(many["ddl"][1] + many["ddl"][3], wa[3])

        # Rest day + 6 DDLs: neither card stretches empty space
        rest = sl.compute_stack_rects(make_cards([("billing", 5), ("project", 1)], self._health_data(ex_group="", moves=0)), wa)
        self.assertEqual(rest["health"][3], 186)
        self.assertLess(rest["ddl"][3], 400)

        # Short monitor (1280x720)
        short = sl.compute_stack_rects(make_cards([("billing", 6), ("project", 4)], self._health_data()), (0, 0, 1280, 720))
        self.assertLessEqual(short["ddl"][1] + short["ddl"][3], 720)
        self.assertEqual(short["health"][1], short["token"][1] + short["token"][3] + 12)
        self.assertEqual(short["ddl"][1], short["health"][1] + short["health"][3] + 12)

        # Horizontally separated column must not be treated as a single vertical stack
        separated = make_cards([("project", 1)], self._health_data())
        separated[2]["x"] = 600
        self.assertFalse(sl.are_vertically_stacked(separated))

    def test_host_rebalance_ordering_signature_and_guards(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"DDL_GLASS_PROJECTS_ROOT": ""}))
        self.enterContext(patch.object(app.token, "_load_collector_module"))
        self.enterContext(patch.object(app.health, "SoundEngine"))
        self.enterContext(patch.object(app.health, "HealthDataStore"))
        self.enterContext(patch.object(app.ddl, "DdlStore"))
        self.enterContext(patch.object(wp.WallpaperBlurCache, "ensure_blurred", return_value={"ok": False}))
        self.enterContext(patch.object(app.wg, "winreg", MagicMock()))
        self.enterContext(patch.object(app.wg, "user32", MagicMock()))
        self.enterContext(patch.object(app.wg, "get_monitor_work_area_for_window", return_value=(0, 0, 1707, 1019)))
        self.enterContext(patch.object(app.wg, "get_dpi_scale", return_value=1.0))

        stores = {name: mod.ConfigStore(str(root / name / "widget_config.json"))
                  for name, mod in app.CARDS.items()}
        stores["token"].update(x=1308, y=26, compact_width=356, compact_height=190)
        stores["health"].update(x=1308, y=228, compact_width=356, compact_height=186)
        stores["ddl"].update(x=1308, y=426, compact_width=356, compact_height=570, projects_root=str(root))
        cfg = app.UnifiedConfig(root / "desk_widgets_config.json")
        host = app.DeskWidgets(cfg, stores)
        self.addCleanup(host.quit_all)

        order = []
        for idx, (name, card) in enumerate(host.controllers.items(), 1):
            card._hwnd = idx
            card._ready = True
            card._invoke_ui = lambda fn, **kw: fn()
            card._form = Mock(IsDisposed=False)
            card._clear_size_bounds = Mock()
            card._apply_size_bounds = Mock()
            card._push_wallpaper_alignment = Mock()
            card.apply_compact_rect = Mock(side_effect=lambda *args, n=name: order.append((n, args[:4])))

        host.controllers["health"].latest_data = self._health_data(ex_group="力量 A", moves=5)
        host.controllers["ddl"].latest_data = self._ddl_data([("billing", 5), ("project", 1)])

        self.assertTrue(host.rebalance_stack())
        # DDL must move downward before Health expands downward to avoid transient overlap.
        self.assertEqual([o[0] for o in order], ["ddl", "health"])
        ddl_rect = order[0][1]
        health_rect = order[1][1]
        self.assertGreater(health_rect[3], 360)
        self.assertLess(ddl_rect[3], 400)
        self.assertEqual(ddl_rect[1], health_rect[1] + health_rect[3] + 12)

        # Unchanged content signature must not override a subsequent manual height resize.
        order.clear()
        host.controllers["ddl"].config.update(compact_height=430)
        self.assertFalse(host.rebalance_stack())
        self.assertEqual(order, [])

        # Expanded mode pauses rebalancing.
        host.controllers["ddl"].mode = "expanded"
        host.controllers["ddl"].latest_data = self._ddl_data([("billing", 1)])
        self.assertFalse(host.rebalance_stack())
        host.controllers["ddl"].mode = "compact"
        self.assertTrue(host.rebalance_stack())
        self.assertEqual(order[0][0], "ddl")

    def test_deactivate_collapses_expanded_only_on_desktop_focus(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"DDL_GLASS_PROJECTS_ROOT": ""}))
        self.enterContext(patch.object(app.token, "_load_collector_module"))
        self.enterContext(patch.object(app.health, "SoundEngine"))
        self.enterContext(patch.object(app.health, "HealthDataStore"))
        self.enterContext(patch.object(app.ddl, "DdlStore"))
        self.enterContext(patch.object(wp.WallpaperBlurCache, "ensure_blurred", return_value={"ok": False}))
        self.enterContext(patch.object(app.wg, "winreg", MagicMock()))
        self.enterContext(patch.object(app.wg, "user32", MagicMock()))

        stores = {name: mod.ConfigStore(str(root / name / "widget_config.json"))
                  for name, mod in app.CARDS.items()}
        stores["ddl"].update(projects_root=str(root))
        host = app.DeskWidgets(app.UnifiedConfig(root / "desk_widgets_config.json"), stores)
        self.addCleanup(host.quit_all)

        card = host.controllers["health"]
        card._hwnd = 1
        card._bottom_hook = Mock()
        pushed = []
        card._push_main_js = pushed.append

        # Compact mode: regular blur only, never collapseDesktop
        card.mode = "compact"
        with patch.object(app.wg, "is_desktop_foreground", return_value=True):
            card._handle_deactivate()
        self.assertEqual(pushed, ["window.onWidgetBlur && window.onWidgetBlur()"])

        # Expanded mode + desktop foreground: triggers collapseDesktop
        pushed.clear()
        card.mode = "expanded"
        with patch.object(app.wg, "is_desktop_foreground", return_value=True):
            card._handle_deactivate()
        self.assertIn("window.onWidgetBlur && window.onWidgetBlur({collapseDesktop:true})", pushed)

        # Expanded mode + another app foreground: must NOT collapse
        pushed.clear()
        with patch.object(app.wg, "is_desktop_foreground", return_value=False), \
                patch.object(card, "_launch") as launch:
            card._handle_deactivate()
            self.assertEqual(pushed, ["window.onWidgetBlur && window.onWidgetBlur()"])
            launch.assert_called_once()
