from __future__ import annotations

from datetime import date, datetime
import json
import os
import threading
import uuid

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DDL_DATA_PATH = os.path.join(APP_DIR, "ddl_data.json")
VALID_CATEGORIES = ("project", "billing", "general")


def _normalize_category(raw: str | None, default: str = "general") -> str:
    s = str(raw or "").strip().lower()
    return s if s in VALID_CATEGORIES else default


def _parse_iso_date(raw: str) -> date | None:
    s = str(raw or "").strip()[:10]
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def classify_countdown(due_iso: str, done: bool, today: date | None = None) -> dict:
    ref = today or date.today()
    dl = _parse_iso_date(due_iso)
    if dl is None:
        return {
            "days_left": 9999,
            "urgency": "done" if done else "calm",
            "badge_zh": "已完成" if done else "待定",
            "badge_en": "Done" if done else "TBD",
        }
    left = (dl - ref).days
    if done:
        return {
            "days_left": left,
            "urgency": "done",
            "badge_zh": "已完成",
            "badge_en": "Done",
        }
    if left < 0:
        over = abs(left)
        return {
            "days_left": left,
            "urgency": "overdue",
            "badge_zh": f"逾期 {over} 天",
            "badge_en": f"{over}d overdue",
        }
    if left == 0:
        return {
            "days_left": 0,
            "urgency": "urgent",
            "badge_zh": "今天截止",
            "badge_en": "Due today",
        }
    if left == 1:
        return {
            "days_left": 1,
            "urgency": "urgent",
            "badge_zh": "明天截止",
            "badge_en": "Tomorrow",
        }
    if left <= 3:
        return {
            "days_left": left,
            "urgency": "urgent",
            "badge_zh": f"剩 {left} 天",
            "badge_en": f"{left}d left",
        }
    if left <= 7:
        return {
            "days_left": left,
            "urgency": "soon",
            "badge_zh": f"剩 {left} 天",
            "badge_en": f"{left}d left",
        }
    return {
        "days_left": left,
        "urgency": "calm",
        "badge_zh": f"剩 {left} 天",
        "badge_en": f"{left}d left",
    }


class DdlStore:
    """Thread-safe atomic JSON store for manual DDLs, auto-DDL overrides, and muted projects."""

    def __init__(self, path: str = DDL_DATA_PATH):
        self.path = path
        self._lock = threading.RLock()
        self._file_sig: tuple[int, int] | None = None
        self.data = {
            "version": 1,
            "items": [],
            "done_auto_keys": [],
            "hidden_auto_keys": [],
            "auto_overrides": {},
            "muted_projects": [],
        }
        self.load()

    def _stat_sig(self) -> tuple[int, int] | None:
        try:
            st = os.stat(self.path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def load(self) -> bool:
        with self._lock:
            sig = self._stat_sig()
            if sig is None:
                return False
            try:
                with open(self.path, "r", encoding="utf-8-sig") as f:
                    raw = json.load(f)
                if not isinstance(raw, dict):
                    return False
                self.data["items"] = self._sanitize_items(raw.get("items", []))
                self.data["done_auto_keys"] = self._sanitize_str_list(raw.get("done_auto_keys", []))
                self.data["hidden_auto_keys"] = self._sanitize_str_list(raw.get("hidden_auto_keys", []))
                self.data["muted_projects"] = self._sanitize_str_list(raw.get("muted_projects", []))
                ov = raw.get("auto_overrides", {})
                clean_ov = {}
                if isinstance(ov, dict):
                    for k, v in ov.items():
                        if isinstance(k, str) and isinstance(v, dict):
                            entry = {
                                "title": str(v.get("title", "")).strip()[:80],
                                "due_date": str(v.get("due_date", "")).strip()[:10],
                                "note": str(v.get("note", "")).strip()[:140],
                            }
                            if v.get("category") in VALID_CATEGORIES:
                                entry["category"] = v["category"]
                            clean_ov[k] = entry
                self.data["auto_overrides"] = clean_ov
                self._file_sig = sig
                return True
            except Exception:
                return False

    def reload_if_changed(self) -> bool:
        with self._lock:
            sig = self._stat_sig()
            if sig is None or sig == self._file_sig:
                return False
            return self.load()

    @staticmethod
    def _sanitize_str_list(vals) -> list[str]:
        if not isinstance(vals, list):
            return []
        seen = []
        for v in vals:
            s = str(v or "").strip()
            if s and s not in seen:
                seen.append(s)
        return seen

    @staticmethod
    def _sanitize_items(items) -> list[dict]:
        if not isinstance(items, list):
            return []
        out = []
        for it in items:
            if not isinstance(it, dict):
                continue
            title = str(it.get("title", "")).strip()[:80]
            due_raw = str(it.get("due_date", "")).strip()[:10]
            if not title or _parse_iso_date(due_raw) is None:
                continue
            item_id = str(it.get("id", "")).strip() or f"m_{uuid.uuid4().hex[:10]}"
            out.append({
                "id": item_id,
                "title": title,
                "due_date": due_raw,
                "note": str(it.get("note", "")).strip()[:140],
                "category": _normalize_category(it.get("category"), "general"),
                "done": bool(it.get("done", False)),
                "created_at": str(it.get("created_at", "")).strip() or datetime.now().isoformat(timespec="seconds"),
            })
        return out

    def save(self):
        with self._lock:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            tmp = f"{self.path}.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
                self._file_sig = self._stat_sig()
            except Exception:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
                raise

    def add_item(self, title: str, due_date: str, note: str = "", category: str = "general") -> dict:
        clean_title = str(title or "").strip()[:80]
        clean_due = str(due_date or "").strip()[:10]
        if not clean_title:
            raise ValueError("请输入事项名称")
        if _parse_iso_date(clean_due) is None:
            raise ValueError("请选择有效截止日期（YYYY-MM-DD）")
        item = {
            "id": f"m_{uuid.uuid4().hex[:10]}",
            "title": clean_title,
            "due_date": clean_due,
            "note": str(note or "").strip()[:140],
            "category": _normalize_category(category, "general"),
            "done": False,
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        with self._lock:
            self.reload_if_changed()
            self.data["items"].append(item)
            self.save()
        return dict(item)

    def update_item(self, item_id: str, title: str, due_date: str, note: str = "", category: str | None = None) -> bool:
        clean_id = str(item_id or "").strip()
        clean_title = str(title or "").strip()[:80]
        clean_due = str(due_date or "").strip()[:10]
        clean_note = str(note or "").strip()[:140]
        if not clean_title or _parse_iso_date(clean_due) is None:
            raise ValueError("事项名称或日期格式无效")

        with self._lock:
            self.reload_if_changed()
            if clean_id.startswith("auto:"):
                auto_key = clean_id[5:]
                prev_cat = self.data["auto_overrides"].get(auto_key, {}).get("category")
                entry = {
                    "title": clean_title,
                    "due_date": clean_due,
                    "note": clean_note,
                }
                if category is not None and str(category).strip():
                    entry["category"] = _normalize_category(category, "project")
                elif prev_cat in VALID_CATEGORIES:
                    entry["category"] = prev_cat
                self.data["auto_overrides"][auto_key] = entry
                self.save()
                return True
            for it in self.data["items"]:
                if it["id"] == clean_id:
                    it["title"] = clean_title
                    it["due_date"] = clean_due
                    it["note"] = clean_note
                    if category is not None and str(category).strip():
                        it["category"] = _normalize_category(category, it.get("category", "general"))
                    self.save()
                    return True
        return False

    def toggle_done(self, item_id: str) -> bool:
        clean_id = str(item_id or "").strip()
        with self._lock:
            self.reload_if_changed()
            if clean_id.startswith("auto:"):
                auto_key = clean_id[5:]
                done_list = self.data["done_auto_keys"]
                if auto_key in done_list:
                    done_list.remove(auto_key)
                else:
                    done_list.append(auto_key)
                self.save()
                return True
            for it in self.data["items"]:
                if it["id"] == clean_id:
                    it["done"] = not it["done"]
                    self.save()
                    return True
        return False

    def delete_item(self, item_id: str) -> bool:
        clean_id = str(item_id or "").strip()
        with self._lock:
            self.reload_if_changed()
            if clean_id.startswith("auto:"):
                auto_key = clean_id[5:]
                if auto_key not in self.data["hidden_auto_keys"]:
                    self.data["hidden_auto_keys"].append(auto_key)
                self.save()
                return True
            before = len(self.data["items"])
            self.data["items"] = [it for it in self.data["items"] if it["id"] != clean_id]
            if len(self.data["items"]) != before:
                self.save()
                return True
        return False

    def restore_hidden_auto(self) -> int:
        with self._lock:
            self.reload_if_changed()
            count = len(self.data["hidden_auto_keys"])
            if count:
                self.data["hidden_auto_keys"] = []
                self.save()
            return count

    def muted_projects(self) -> set[str]:
        with self._lock:
            return set(self.data["muted_projects"])

    def toggle_mute_project(self, project_name: str) -> bool:
        p = str(project_name or "").strip()
        if not p:
            return False
        with self._lock:
            self.reload_if_changed()
            lst = self.data["muted_projects"]
            if p in lst:
                lst.remove(p)
                muted = False
            else:
                lst.append(p)
                muted = True
            self.save()
            return muted

    def build_merged_ddls(self, auto_ddls: list[dict], today: date | None = None) -> list[dict]:
        """Combine auto-extracted HANDOFF deadlines with manual user DDLs, sorted by active urgency."""
        ref = today or date.today()
        with self._lock:
            manual_copy = [dict(x) for x in self.data["items"]]
            done_auto = set(self.data["done_auto_keys"])
            hidden_auto = set(self.data["hidden_auto_keys"])
            overrides = dict(self.data["auto_overrides"])

        merged: list[dict] = []
        for ad in auto_ddls or []:
            key = str(ad.get("auto_key", "")).strip()
            if not key or key in hidden_auto:
                continue
            ov = overrides.get(key, {})
            title = ov.get("title") or ad.get("title") or key
            due_date = ov.get("due_date") if _parse_iso_date(ov.get("due_date", "")) else ad.get("due_date", "")
            if _parse_iso_date(due_date) is None:
                continue
            note = ov.get("note") if "note" in ov and ov.get("note") else ad.get("note", "")
            done = key in done_auto
            meta = classify_countdown(due_date, done=done, today=ref)
            merged.append({
                "id": f"auto:{key}",
                "source": "auto",
                "project": ad.get("project", ""),
                "category": _normalize_category(ov.get("category") or ad.get("category"), "project"),
                "title": title,
                "due_date": due_date,
                "note": note,
                "done": done,
                **meta,
            })

        for it in manual_copy:
            meta = classify_countdown(it["due_date"], done=it["done"], today=ref)
            merged.append({
                "id": it["id"],
                "source": "manual",
                "project": "",
                "category": _normalize_category(it.get("category"), "general"),
                "title": it["title"],
                "due_date": it["due_date"],
                "note": it["note"],
                "done": it["done"],
                **meta,
            })

        merged.sort(
            key=lambda row: (
                1 if row["done"] else 0,
                row["days_left"],
                row["due_date"],
                0 if row["source"] == "auto" else 1,
                row["title"].lower(),
            )
        )
        return merged
