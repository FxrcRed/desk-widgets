from datetime import date
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
DDL_DIR = REPO_ROOT / "ddl-widget"


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cs = _load_mod("ddl_config_store_test", DDL_DIR / "config_store.py")
ds = _load_mod("ddl_store_test", DDL_DIR / "ddl_store.py")
ps = _load_mod("ddl_project_scanner_test", DDL_DIR / "project_scanner.py")
wg = _load_mod("ddl_win32_glass_test", DDL_DIR / "win32_glass.py")


def _rect_overlap(a, b) -> int:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    dx = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    dy = max(0, min(ay + ah, by + bh) - max(ay, by))
    return dx * dy


class TestDdlWidget(unittest.TestCase):
    def test_01_compile_and_hard_invariants(self):
        py_files = list(DDL_DIR.glob("*.py"))
        self.assertGreaterEqual(len(py_files), 6)
        for p in py_files:
            py_compile.compile(str(p), doraise=True)

        app_src = (DDL_DIR / "widget_app.py").read_text(encoding="utf-8")
        self.assertNotIn("ShowInTaskbar", app_src)

        js_src = (DDL_DIR / "ui" / "app.js").read_text(encoding="utf-8")
        html_src = (DDL_DIR / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("onclick=", html_src.lower())
        self.assertNotIn("onclick=", js_src.lower())
        for banned in ("window.alert(", "window.prompt(", "window.confirm("):
            self.assertNotIn(banned, js_src)

    def test_02_monorepo_stacking_and_config_sanitization(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "health-widget").mkdir()
            (root / "ddl-widget").mkdir()
            (root / "widget_config.json").write_text(
                json.dumps({"x": 1413, "y": 38, "compact_width": 252, "compact_height": 276}),
                encoding="utf-8",
            )
            (root / "health-widget" / "widget_config.json").write_text(
                json.dumps({"x": 1411, "y": 324, "compact_width": 252, "compact_height": 276}),
                encoding="utf-8",
            )

            sx, sy = cs.default_position_below_siblings(parent_dir=str(root))
            self.assertEqual((sx, sy), (1411, 610))

            cfg = cs.ConfigStore(path=str(root / "ddl-widget" / "widget_config.json"))
            self.assertEqual(cfg.get("language"), "en")
            cfg.update(x=True, compact_width=50, compact_height=566, expanded_height=99999, glass_theme="bad", refresh_seconds=5)
            snap = cfg.snapshot()
            self.assertIsNone(snap["x"])
            self.assertEqual(snap["compact_width"], cs.MIN_SIZES["compact"][0])
            self.assertEqual(snap["compact_height"], 566)
            self.assertEqual(snap["expanded_height"], cs.MAX_SIZES["expanded"][1])
            self.assertEqual(snap["glass_theme"], "dark")
            self.assertEqual(snap["refresh_seconds"], 30)

    def test_03_three_card_expansion_avoidance(self):
        wa = (0, 0, 2560, 1528)
        token_phys = (2120, 57, 378, 414)
        health_phys = (2116, 486, 378, 414)
        ddl_phys = (2116, 915, 378, 414)
        exp_size = (1050, 840)
        gap = 21

        ex, ey, ew, eh = wg.compute_expanded_rect(
            ddl_phys, exp_size, wa, peer_rects=[token_phys, health_phys], gap=gap
        )
        exp_rect = (ex, ey, ew, eh)
        self.assertEqual((ew, eh), exp_size)
        self.assertEqual(_rect_overlap(exp_rect, token_phys), 0)
        self.assertEqual(_rect_overlap(exp_rect, health_phys), 0)
        self.assertLessEqual(ex + ew, health_phys[0] - gap)

    def test_04_ddl_store_crud_and_auto_merge(self):
        ref = date(2026, 12, 25)
        with tempfile.TemporaryDirectory() as td:
            store_path = os.path.join(td, "ddl_data.json")
            store = ds.DdlStore(path=store_path)
            it1 = store.add_item("Design Review Deck", "2026-12-27", "Final PDF", category="project")
            it2 = store.add_item("Release v1.2", "2027-01-01", "", category="billing")
            auto_ddls = [
                {
                    "auto_key": "atlas-renderer:2027-01-06",
                    "project": "atlas-renderer",
                    "title": "Atlas Renderer Submission",
                    "due_date": "2027-01-06",
                    "note": "atlas-renderer/HANDOFF.md",
                }
            ]
            merged = store.build_merged_ddls(auto_ddls, today=ref)
            self.assertEqual(len(merged), 3)
            self.assertEqual(merged[0]["id"], it1["id"])
            self.assertEqual(merged[0]["category"], "project")
            self.assertEqual(merged[0]["urgency"], "urgent")
            self.assertEqual(merged[1]["id"], it2["id"])
            self.assertEqual(merged[1]["category"], "billing")
            self.assertEqual(merged[1]["urgency"], "soon")
            self.assertEqual(merged[2]["id"], "auto:atlas-renderer:2027-01-06")
            self.assertEqual(merged[2]["category"], "project")
            self.assertEqual(merged[2]["urgency"], "calm")

            store.toggle_done("auto:atlas-renderer:2027-01-06")
            store2 = ds.DdlStore(path=store_path)
            merged2 = store2.build_merged_ddls(auto_ddls, today=ref)
            self.assertTrue(merged2[-1]["done"])
            store2.delete_item("auto:atlas-renderer:2027-01-06")
            self.assertEqual(len(store2.build_merged_ddls(auto_ddls, today=ref)), 2)
            store2.restore_hidden_auto()
            self.assertEqual(len(store2.build_merged_ddls(auto_ddls, today=ref)), 3)

    def test_05_project_scanner_and_example_date_guard(self):
        ref = date(2026, 12, 25)
        self.assertIsNone(ps.DEADLINE_RE.search("Extracts deadline (e.g. `2027-01-06`)"))
        self.assertIsNone(ps.DEADLINE_RE.search("自动抓取截稿日（如 `2027-01-06`）"))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Static asset folder -> no false alarm
            (root / "reference-assets").mkdir()
            (root / "reference-assets" / "sheet.pdf").write_bytes(b"pdf")

            # Clean local-only git repo -> no cloud alert
            local_repo = root / "local-sketch"
            local_repo.mkdir()
            (local_repo / "HANDOFF.md").write_text("# Local Sketch\nShort note.\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(local_repo), "init"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(local_repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(local_repo), "config", "user.name", "Tester"], check=True)
            subprocess.run(["git", "-C", str(local_repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(local_repo), "commit", "-m", "init"], check=True, capture_output=True)

            # Uninitialized AI project with oversized note + deadline
            demo_proj = root / "atlas-renderer"
            demo_proj.mkdir()
            lines = ["# Atlas Renderer", "Deadline: 2026-12-28 18:00"] + [f"- log entry {i}" for i in range(85)]
            (demo_proj / "HANDOFF.md").write_text("\n".join(lines), encoding="utf-8")

            res = ps.scan_projects(root, today=ref, aliases={})
            self.assertEqual(res["total_projects"], 3)
            self.assertEqual(res["attention_count"], 1)
            self.assertEqual(res["unsaved_count"], 1)
            self.assertEqual(res["oversized_count"], 1)
            self.assertEqual(len(res["auto_ddls"]), 1)
            self.assertEqual(res["auto_ddls"][0]["due_date"], "2026-12-28")
            self.assertIn("atlas-renderer", res["global_prompt_en"])

            res_muted = ps.scan_projects(root, muted_projects={"atlas-renderer"}, today=ref, aliases={})
            self.assertEqual(res_muted["attention_count"], 0)
            self.assertEqual(res_muted["tone"], "ok")

            # Supplemental docs/ deadline scan (timezone qualifier + EN month date) without doc-bloat alarm
            docs_dir = local_repo / "docs"
            docs_dir.mkdir()
            (docs_dir / "Submission_Checklist.md").write_text(
                "- **截止时间**：美东时间 **2027-01-31 23:59 ET**\n"
                "- **Deadline**: Feb 14, 2027\n"
                "- 示例 DDL: 2027-02-20\n"
                + "\n".join(f"- item {i}" for i in range(130)),
                encoding="utf-8",
            )
            res2 = ps.scan_projects(root, today=ref, aliases={})
            local_ddls = [d for d in res2["auto_ddls"] if d["project"] == "local-sketch"]
            self.assertEqual([d["due_date"] for d in local_ddls], ["2027-01-31", "2027-02-14"])
            self.assertIn("23:59 ET", local_ddls[0]["note"])
            local_proj = next(p for p in res2["projects"] if p["project"] == "local-sketch")
            self.assertFalse(local_proj["needs_slim"])

    def test_06_external_ddl_reload_and_write_preservation(self):
        ref = date(2026, 12, 28)
        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "ddl_data.json"
            store = ds.DdlStore(path=str(store_path))
            it1 = store.add_item("Initial Task", "2027-01-10", "first")
            self.assertFalse(store.reload_if_changed())

            # External writer appends a new item directly to ddl_data.json
            payload = json.loads(store_path.read_text(encoding="utf-8"))
            payload["items"].append({
                "id": "m_ext_001",
                "title": "External AI Added Task",
                "due_date": "2027-01-24",
                "note": "added without restart",
                "done": False,
                "created_at": "2026-12-28T19:30:00",
            })
            store_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self.assertTrue(store.reload_if_changed())
            self.assertFalse(store.reload_if_changed())
            ids = [d["id"] for d in store.build_merged_ddls([], today=ref)]
            self.assertEqual(ids, [it1["id"], "m_ext_001"])

            # Partial / corrupted external write must keep existing valid data and retry once fixed
            store_path.write_text("{broken json", encoding="utf-8")
            self.assertFalse(store.reload_if_changed())
            self.assertEqual([d["id"] for d in store.build_merged_ddls([], today=ref)], [it1["id"], "m_ext_001"])

            payload["items"].append({
                "id": "m_ext_002",
                "title": "Second External Task",
                "due_date": "2027-01-25",
                "note": "",
                "done": False,
                "created_at": "2026-12-28T19:31:00",
            })
            store_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            # UI mutation before explicit poll must reload first and preserve external item
            it3 = store.add_item("UI Added Task", "2027-01-26", "")
            saved = json.loads(store_path.read_text(encoding="utf-8"))
            self.assertEqual([x["id"] for x in saved["items"]], [it1["id"], "m_ext_001", "m_ext_002", it3["id"]])


if __name__ == "__main__":
    unittest.main()
