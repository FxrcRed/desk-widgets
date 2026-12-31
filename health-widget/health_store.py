import datetime
from functools import lru_cache
from pathlib import Path
import json
import os
import re
import shutil
import threading
import time
import openpyxl

if __package__:
    from .config_store import APP_DIR
else:
    from config_store import APP_DIR

EXCEL_PATH_ENV = "HEALTH_GLASS_EXCEL_PATH"
PRIVACY_KEYWORDS_ENV = "HEALTH_GLASS_PRIVACY_KEYWORDS"
DEFAULT_EXCEL_PATH = os.path.join(APP_DIR, "daily_plan.xlsx")
DEMO_EXCEL_PATH = os.path.join(APP_DIR, "examples", "daily_plan_demo.xlsx")
BACKUPS_DIR = os.path.join(APP_DIR, "backups")
STATE_PATH = os.path.join(APP_DIR, "health_state.json")
MAX_BACKUPS = 20
LOCAL_OVERRIDES_PATH = Path(APP_DIR) / "local_overrides.json"


@lru_cache(maxsize=1)
def _overrides(path):
    """Read once at launch, never during each workbook cell check."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _local_path(key, default=None):
    value = _overrides(LOCAL_OVERRIDES_PATH).get(key)
    if not isinstance(value, str) or not value.strip():
        return default
    path = Path(os.path.expandvars(value.strip())).expanduser()
    return str((Path(LOCAL_OVERRIDES_PATH).parent / path).resolve())


def _local_strings(key):
    values = _overrides(LOCAL_OVERRIDES_PATH).get(key, [])
    if not isinstance(values, list):
        return ()
    return tuple(s.strip() for s in values if isinstance(s, str) and s.strip())


DEFAULT_SENSITIVE_KEYWORDS = (
    "私密", "隐私", "病历", "症状", "处方", "复查", "体检", "抽血",
    "门诊", "医院", "诊疗", "挂号", "医疗", "康复",
    "private", "medical", "clinic", "hospital", "doctor", "symptom",
)

CLINIC_KEYWORDS = ("门诊", "医院", "检查", "挂号", "复查", "体检", "牙科", "clinic", "hospital", "dentist")


def _get_sensitive_keywords():
    extra = os.environ.get(PRIVACY_KEYWORDS_ENV, "").strip()
    custom = tuple(k.strip() for k in extra.split(",") if k.strip())
    return DEFAULT_SENSITIVE_KEYWORDS + custom + _local_strings("privacy_keywords")


def resolve_excel_path() -> str:
    override = os.environ.get(EXCEL_PATH_ENV, "").strip()
    if override:
        return os.path.abspath(os.path.expanduser(override))
    local = _local_path("excel_path")
    if local:
        return local
    if not os.path.isfile(DEFAULT_EXCEL_PATH) and os.path.isfile(DEMO_EXCEL_PATH):
        try:
            shutil.copyfile(DEMO_EXCEL_PATH, DEFAULT_EXCEL_PATH)
        except Exception:
            return DEMO_EXCEL_PATH
    return DEFAULT_EXCEL_PATH


def _clean_str(val) -> str:
    if val is None:
        return ""
    return str(val).strip()


def _is_sensitive_text(text: str) -> bool:
    if not text:
        return False
    low = text.lower()
    return any(kw.lower() in low for kw in _get_sensitive_keywords())


def _has_clinic_dept(text: str) -> bool:
    if not text:
        return False
    matches = re.finditer(
        r"医院|门诊|诊疗|clinic|hospital|(?:内|外|儿|妇产?|产|眼|口腔|耳鼻喉|耳鼻咽喉|皮肤|"
        r"精神|心理|康复|麻醉|心血管|内分泌|呼吸|消化|神经|肿瘤|"
        r"急诊|全|检验|放射|中医|疼痛|风湿免疫|感染|针灸|正畸|牙)科", text, re.I)
    exclusions = _local_strings("clinic_exclusions")
    return any(match.group() not in exclusions for match in matches)


def _mask_schedule_title(title: str) -> str:
    """Return a strictly desktop-safe neutral title when privacy mask is enabled."""
    if not title:
        return ""
    if _has_clinic_dept(title):
        prefix = "上午 " if title.startswith("上午") else ("下午 " if title.startswith("下午") else "")
        return f"{prefix}预约安排"
    if _is_sensitive_text(title):
        if "休息" in title:
            return "休息（恢复日）"
        return "日常调整"
    return title


def _classify_category(title: str) -> str:
    t = title.replace("✓", "").strip()
    if any(k in t for k in ("力量", "下肢", "后链")):
        return "strength"
    if any(k in t for k in ("有氧", "快走", "单车")):
        return "cardio"
    if any(k in t for k in ("休息", "出发", "未运动")):
        return "rest"
    if _has_clinic_dept(t) or any(k in t for k in CLINIC_KEYWORDS):
        return "clinic"
    return "other"


def _parse_pelvic_cell(raw: str):
    """Parse col F like '3×5 分钟 (2/3)' or '✓ 3×5 分钟' or '只做反向放松'."""
    s = _clean_str(raw)
    done_flag = s.startswith("✓")
    body = s.lstrip("✓").strip()
    m = re.search(r"\((\d+)\s*/\s*(\d+)\)", body)
    count = None
    target = 3
    if m:
        raw_cnt = int(m.group(1))
        raw_tgt = int(m.group(2))
        if 1 <= raw_tgt <= 10:
            target = raw_tgt
            count = max(0, min(target, raw_cnt))
            body = (body[: m.start()] + body[m.end() :]).strip()
    elif done_flag:
        count = 3
    return {
        "base": body or "3×5 分钟",
        "count": count,
        "target": target,
    }


def _format_pelvic_cell(base: str, count: int, target: int = 3) -> str:
    base = _clean_str(base) or "3×5 分钟"
    target = max(1, min(10, int(target)))
    count = max(0, min(target, int(count)))
    if count <= 0 and target == 3:
        return base
    if count >= target:
        return f"✓ {base} ({target}/{target})"
    return f"{base} ({count}/{target})"


def _extract_start_year(title_text: str) -> int:
    m = re.search(r"(20\d{2})[-/.]\d{1,2}[-/.]\d{1,2}", title_text or "")
    if m:
        return int(m.group(1))
    return datetime.date.today().year


def _parse_schedule_date(raw, cur_year: int, prev_month: int | None):
    """Return (iso_date, mmdd, new_year, month) preserving full year & rollover."""
    if isinstance(raw, datetime.datetime):
        d = raw.date()
        return d.isoformat(), d.strftime("%m-%d"), d.year, d.month
    if isinstance(raw, datetime.date):
        return raw.isoformat(), raw.strftime("%m-%d"), raw.year, raw.month

    s = _clean_str(raw)
    m_full = re.match(r"^(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m_full:
        y, mo, da = int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))
        try:
            d = datetime.date(y, mo, da)
            return d.isoformat(), d.strftime("%m-%d"), d.year, d.month
        except ValueError:
            return s, f"{mo:02d}-{da:02d}", cur_year, prev_month

    m_short = re.match(r"^(\d{1,2})[-/.](\d{1,2})$", s)
    if m_short:
        mo, da = int(m_short.group(1)), int(m_short.group(2))
        y = cur_year
        if prev_month is not None and mo < prev_month and (prev_month - mo) >= 6:
            y += 1
        try:
            d = datetime.date(y, mo, da)
            return d.isoformat(), d.strftime("%m-%d"), d.year, d.month
        except ValueError:
            return s, f"{mo:02d}-{da:02d}", y, mo

    return s, s, cur_year, prev_month


def _row_is_merged_banner(ws, row: int, min_span: int = 3) -> bool:
    for rng in ws.merged_cells.ranges:
        if rng.min_row == row and rng.max_row == row and rng.min_col == 1 and (rng.max_col - rng.min_col + 1) >= min_span:
            return True
    return False


def _set_literal_string(cell, text: str | None):
    """Write text strictly as string cell (never accidentally parsed as Excel formula)."""
    if getattr(cell, "data_type", None) == "f":
        raise ValueError("该单元格包含 Excel 公式，已拒绝覆盖以保护公式")
    if text is None or text == "":
        cell.value = None
    else:
        cell.value = str(text)
        cell.data_type = "s"


def _check_replaceable(path):
    # Windows replacement requires DELETE access with compatible sharing.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    handle = create(path, 0x10000, 7, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.CloseHandle(handle)


def frontend_data(data, masked):
    if not masked:
        return dict(data, privacy_mask=False)

    def schedule(row):
        if not row or not row.get("any_sensitive"):
            return row
        # Legacy rows without per-field flags fail closed.
        plan_sens = row.get("plan_sensitive", True)
        if plan_sens:
            # A sensitive/clinic title makes the whole row's details private.
            title = row["plan_masked"]
            if title == row["plan"]:
                title = "日常调整"
            return dict(
                row,
                plan=title,
                plan_masked=title,
                duration="—",
                duration_masked="—",
                detail="",
                note="",
                ex_group="",
            )
        dur_sens = row.get("duration_sensitive", True)
        detail_sens = row.get("detail_sensitive", True)
        note_sens = row.get("note_sensitive", True)
        dur = "—" if dur_sens else row["duration"]
        dur_masked = "—" if dur_sens else row.get("duration_masked", dur)
        return dict(
            row,
            duration=dur,
            duration_masked=dur_masked,
            detail="" if detail_sens else row.get("detail", ""),
            note="" if note_sens else row.get("note", ""),
        )

    def safe(items):
        return [item for item in items if not item["sensitive"]]

    result = dict(data, privacy_mask=True)
    for key in ("today_row", "upcoming_clinic"):
        result[key] = schedule(data.get(key))
    result["schedule"] = [schedule(row) for row in data.get("schedule", [])]
    result["conditions"] = [
        dict(row, section="", name="••••", status="", action="") if row["sensitive"] else row
        for row in data.get("conditions", [])]
    result["exercises"] = [dict(group, items=safe(group["items"]))
                           for group in safe(data.get("exercises", []))]
    result["avoid_list"] = safe(data.get("avoid_list", []))
    result["condition_footer"] = ""
    result["title"] = "每日运动计划"
    return result


class HealthDataStore:
    """Loads & safely writes back daily_plan.xlsx with optimistic concurrency and rolling backups."""

    def __init__(self, excel_path=None, state_path=None, backups_dir=None):
        self.excel_path = os.fspath(excel_path or resolve_excel_path())
        self.state_path = os.fspath(state_path or _local_path("state_path", STATE_PATH))
        self.backups_dir = os.fspath(backups_dir or _local_path("backups_dir", BACKUPS_DIR))
        self.stem = Path(self.excel_path).stem
        self.AUTO_BACKUP_RE = re.compile(
            rf"^{re.escape(self.stem)}_auto_\d{{8}}_\d{{6}}_\d{{6}}_\d+\.xlsx$"
        )
        self._lock = threading.Lock()
        self._last_sig = None  # (exists, mtime_ns, size, last_load_ok)
        self._backup_seq = 0
        self._state = {"days": {}}
        self._load_state()

    def _load_state(self):
        if os.path.isfile(self.state_path):
            try:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                if isinstance(obj, dict) and isinstance(obj.get("days"), dict):
                    for record in obj["days"].values():
                        if isinstance(record, dict):
                            record.pop("pelvic_count", None)
                    self._state = obj
                    return
            except Exception:
                pass
        self._state = {"days": {}}

    def _save_state_locked(self):
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        tmp = f"{self.state_path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.state_path)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            raise

    def _ensure_day_state_locked(self, iso_date: str) -> dict:
        days = self._state.setdefault("days", {})
        rec = days.setdefault(iso_date, {})
        rec.setdefault("stand_breaks", 0)
        return rec

    def _file_version_tuple(self):
        try:
            st = os.stat(self.excel_path)
            return (True, int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            return (False, 0, 0)

    def get_file_version_str(self) -> str:
        ex, mt, sz = self._file_version_tuple()
        return f"{mt}:{sz}" if ex else ""

    def has_external_change(self) -> bool:
        cur = self._file_version_tuple()
        if self._last_sig is None:
            return True
        prev_ex, prev_mt, prev_sz, prev_ok = self._last_sig
        if (cur[0], cur[1], cur[2]) != (prev_ex, prev_mt, prev_sz):
            return True
        # Retry automatically if previous load failed while file exists
        if not prev_ok and cur[0]:
            return True
        return False

    def record_stand_break(self, iso_date=None):
        with self._lock:
            key = iso_date or datetime.date.today().isoformat()
            rec = self._ensure_day_state_locked(key)
            rec["stand_breaks"] = int(rec.get("stand_breaks", 0)) + 1
            self._save_state_locked()
            return rec["stand_breaks"]

    def get_today_stand_breaks(self, iso_date=None) -> int:
        with self._lock:
            key = iso_date or datetime.date.today().isoformat()
            rec = self._state.get("days", {}).get(key, {})
            return int(rec.get("stand_breaks", 0))

    def _backup_excel_locked(self):
        """Create a unique, non-colliding backup before write-back; abort on any failure."""
        if not os.path.isfile(self.excel_path):
            raise FileNotFoundError(f"找不到表格文件：{self.excel_path}")
        os.makedirs(self.backups_dir, exist_ok=True)
        now = datetime.datetime.now()
        self._backup_seq += 1
        while True:
            name = f"{self.stem}_auto_{now.strftime('%Y%m%d_%H%M%S_%f')}_{self._backup_seq}.xlsx"
            dst = os.path.join(self.backups_dir, name)
            if not os.path.exists(dst):
                break
            self._backup_seq += 1
        # Copy without copying stale mtime so backup creation time is accurate
        try:
            shutil.copyfile(self.excel_path, dst)
            if os.path.getsize(dst) <= 0:
                raise OSError("创建备份失败，已中止写回")
        except Exception:
            if os.path.isfile(dst):
                os.remove(dst)
            raise
        return dst

    def _prune_backups_locked(self):
        try:
            auto_files = sorted(
                [f for f in os.listdir(self.backups_dir) if self.AUTO_BACKUP_RE.fullmatch(f)]
            )
            while len(auto_files) > MAX_BACKUPS:
                oldest = auto_files.pop(0)
                try:
                    os.remove(os.path.join(self.backups_dir, oldest))
                except OSError:
                    pass
        except Exception:
            pass

    def _verify_expected_version_locked(self, expected_version: str | None):
        cur = self.get_file_version_str()
        if expected_version and cur != expected_version:
            raise RuntimeError("表格已被外部修改，请先刷新后再保存")
        return cur

    def _save_workbook_safely_locked(self, wb, pre_save_version: str):
        # Verify no external modification raced between load and save
        if self.get_file_version_str() != pre_save_version:
            raise RuntimeError("表格在保存前被外部修改，请先刷新后再重试")
        # Backup MUST succeed before modifying the original file
        tmp = f"{self.excel_path}.{os.getpid()}.{threading.get_ident()}.tmp.xlsx"
        try:
            wb.save(tmp)
            # Final version check right before atomic replace so external edits during save are never overwritten
            if self.get_file_version_str() != pre_save_version:
                raise RuntimeError("表格在写入期间被外部修改，已中止覆盖，请刷新后重试")
            _check_replaceable(self.excel_path)
            backup = self._backup_excel_locked()
            try:
                self._verify_expected_version_locked(pre_save_version)
                os.replace(tmp, self.excel_path)
            except Exception:
                os.remove(backup)
                raise
            self._prune_backups_locked()
            ex, mt, sz = self._file_version_tuple()
            self._last_sig = (ex, mt, sz, True)
        except PermissionError:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            raise PermissionError("Excel 文件正被其他程序占用，请先关闭 Excel 窗口后再保存")
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            raise

    def load(self) -> dict:
        with self._lock:
            today_dt = datetime.date.today()
            today_iso = today_dt.isoformat()
            today_mmdd = today_dt.strftime("%m-%d")
            ex, mt, sz = self._file_version_tuple()
            file_ver = f"{mt}:{sz}" if ex else ""

            result = {
                "ok": False,
                "error": "",
                "file_version": file_ver,
                "excel_path": self.excel_path,
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "today_mmdd": today_mmdd,
                "today_iso": today_iso,
                "title": "每日运动计划",
                "schedule": [],
                "today_row": None,
                "upcoming_clinic": None,
                "safe_alerts": [],
                "conditions": [],
                "condition_footer": "",
                "exercises": [],
                "avoid_list": [],
                "stats": {
                    "done_count": 0,
                    "planned_workouts": 0,
                    "days_remaining": 0,
                    "schedule_expiring": False,
                },
            }

            if not ex:
                result["error"] = f"找不到表格文件：{self.excel_path}"
                self._last_sig = (False, 0, 0, False)
                return result

            try:
                wb = openpyxl.load_workbook(self.excel_path, data_only=True)
            except Exception as exc:
                result["error"] = f"读取表格失败：{exc}"
                self._last_sig = (ex, mt, sz, False)
                return result

            # ---- Sheet 1: 日程 ----
            if "日程" in wb.sheetnames:
                ws = wb["日程"]
                result["title"] = _clean_str(ws["A1"].value) or "每日运动计划"

                cur_year = _extract_start_year(result["title"])
                prev_month = None
                schedule = []
                done_count = 0
                planned_workouts = 0

                for r in range(4, ws.max_row + 1):
                    raw_date_val = ws.cell(r, 1).value
                    raw_date_str = _clean_str(raw_date_val)
                    if not raw_date_str:
                        continue
                    iso_date, mmdd, cur_year, prev_month = _parse_schedule_date(raw_date_val, cur_year, prev_month)
                    weekday = _clean_str(ws.cell(r, 2).value)
                    raw_plan = _clean_str(ws.cell(r, 3).value)
                    duration = _clean_str(ws.cell(r, 4).value) or "—"
                    detail = _clean_str(ws.cell(r, 5).value)
                    pelvic_raw = _clean_str(ws.cell(r, 6).value)
                    note = _clean_str(ws.cell(r, 7).value)

                    is_done = raw_plan.startswith("✓")
                    clean_plan = raw_plan.lstrip("✓").strip()
                    category = _classify_category(clean_plan)
                    pelvic_info = _parse_pelvic_cell(pelvic_raw)

                    pelvic_count = pelvic_info["count"] or 0
                    is_today = iso_date == today_iso

                    if category in ("strength", "cardio"):
                        planned_workouts += 1
                        if is_done:
                            done_count += 1

                    ex_group = ""
                    if "力量 A" in clean_plan:
                        ex_group = "力量 A"
                    elif "力量 B" in clean_plan:
                        ex_group = "力量 B"
                    elif category == "cardio":
                        ex_group = "有氧"

                    plan_sens = _is_sensitive_text(clean_plan) or _has_clinic_dept(clean_plan)
                    dur_sens = _is_sensitive_text(duration) or _has_clinic_dept(duration)
                    detail_sens = _is_sensitive_text(detail) or _has_clinic_dept(detail)
                    note_sens = _is_sensitive_text(note) or _has_clinic_dept(note)

                    item = {
                        "row": r,
                        "raw_date_key": raw_date_str,
                        "iso_date": iso_date,
                        "date": mmdd,
                        "weekday": weekday,
                        "plan": clean_plan,
                        "plan_masked": _mask_schedule_title(clean_plan),
                        "plan_sensitive": plan_sens,
                        "done": is_done,
                        "category": category,
                        "duration": duration,
                        "duration_masked": "—" if dur_sens else duration,
                        "duration_sensitive": dur_sens,
                        "detail": detail,
                        "detail_sensitive": detail_sens,
                        "pelvic_count": max(0, min(pelvic_info["target"], pelvic_count)),
                        "pelvic_target": pelvic_info["target"],
                        "note": note,
                        "note_sensitive": note_sens,
                        "any_sensitive": plan_sens or dur_sens or detail_sens or note_sens,
                        "is_today": is_today,
                        "ex_group": ex_group,
                    }
                    schedule.append(item)

                    if is_today:
                        result["today_row"] = item
                    if (
                        result["upcoming_clinic"] is None
                        and category == "clinic"
                        and iso_date >= today_iso
                    ):
                        result["upcoming_clinic"] = item

                result["schedule"] = schedule
                result["stats"]["done_count"] = done_count
                result["stats"]["planned_workouts"] = planned_workouts
                future_rows = [it for it in schedule if it["iso_date"] >= today_iso]
                days_rem = len(future_rows)
                result["stats"]["days_remaining"] = days_rem
                result["stats"]["schedule_expiring"] = days_rem <= 2

            # ---- Sheet 2: 身体状况 ----
            if "身体状况" in wb.sheetnames:
                ws = wb["身体状况"]
                cur_section = "一般"
                conditions = []
                safe_alerts = []
                for r in range(4, ws.max_row + 1):
                    c1 = _clean_str(ws.cell(r, 1).value)
                    c2 = _clean_str(ws.cell(r, 2).value)
                    c3 = _clean_str(ws.cell(r, 3).value)
                    if not c1 and not c2 and not c3:
                        continue
                    # Identify section/footer banners strictly via merged cells
                    if _row_is_merged_banner(ws, r, min_span=3):
                        if c1.startswith("备注") or c1.startswith("建议"):
                            result["condition_footer"] = c1
                        else:
                            cur_section = c1
                        continue
                    sec_sensitive = (
                        cur_section in ("私密记录", "与目标相关")
                        or _is_sensitive_text(cur_section)
                        or _has_clinic_dept(cur_section)
                    )
                    sensitive = (
                        sec_sensitive
                        or _is_sensitive_text(c1)
                        or _is_sensitive_text(c2)
                        or _is_sensitive_text(c3)
                        or _has_clinic_dept(c1)
                        or _has_clinic_dept(c2)
                        or _has_clinic_dept(c3)
                    )
                    entry = {
                        "row": r,
                        "section": cur_section,
                        "name": c1,
                        "status": c2,
                        "action": c3,
                        "sensitive": sensitive,
                    }
                    conditions.append(entry)
                    if not sensitive and any(k in c2 for k in ("酸", "疼", "紧", "不适")):
                        safe_alerts.append({
                            "label": c1,
                            "short": c2[:18],
                        })

                result["conditions"] = conditions
                result["safe_alerts"] = safe_alerts

            # ---- Sheet 3: 动作清单 ----
            if "动作清单" in wb.sheetnames:
                ws = wb["动作清单"]
                groups = []
                avoid_list = []
                cur_group = None
                for r in range(2, ws.max_row + 1):
                    c1 = _clean_str(ws.cell(r, 1).value)
                    c2 = _clean_str(ws.cell(r, 2).value)
                    c3 = _clean_str(ws.cell(r, 3).value)
                    if not c1 and not c2 and not c3:
                        continue
                    if _row_is_merged_banner(ws, r, min_span=3) or (c1 and not c2 and not c3):
                        cur_group = {
                            "title": c1,
                            "sensitive": _is_sensitive_text(c1) or _has_clinic_dept(c1),
                            "is_avoid": "避免" in c1,
                            "items": [],
                        }
                        if not cur_group["is_avoid"]:
                            groups.append(cur_group)
                        continue
                    grp_sens = bool(cur_group and cur_group.get("sensitive"))
                    row_sens = (
                        grp_sens
                        or _is_sensitive_text(c1) or _has_clinic_dept(c1)
                        or _is_sensitive_text(c2) or _has_clinic_dept(c2)
                        or _is_sensitive_text(c3) or _has_clinic_dept(c3)
                    )
                    row_item = {
                        "name": c1,
                        "spec": c2,
                        "cue": c3,
                        "sensitive": row_sens,
                    }
                    if cur_group is not None:
                        if cur_group["is_avoid"]:
                            avoid_list.append(row_item)
                        else:
                            cur_group["items"].append(row_item)

                result["exercises"] = groups
                result["avoid_list"] = avoid_list

            wb.close()
            result["ok"] = True
            self._last_sig = (ex, mt, sz, True)
            return result

    def _verify_schedule_row_identity_locked(self, ws, row: int, expected_date_key: str | None):
        if not expected_date_key:
            return
        actual = _clean_str(ws.cell(row, 1).value)
        if actual != expected_date_key:
            raise RuntimeError(f"日程行号已变化（期望 {expected_date_key}，实际 {actual or '空'}），请先刷新再保存")

    def _verify_condition_row_identity_locked(self, ws, row: int, expected_name: str | None):
        if not expected_name:
            return
        actual = _clean_str(ws.cell(row, 1).value)
        if actual != expected_name:
            raise RuntimeError("身体状况行已变化，请先刷新再保存")

    def toggle_day_done(self, row: int, done=None, expected_version=None, expected_date_key=None) -> dict:
        with self._lock:
            pre_ver = self._verify_expected_version_locked(expected_version)
            wb = openpyxl.load_workbook(self.excel_path)
            try:
                ws = wb["日程"]
                self._verify_schedule_row_identity_locked(ws, row, expected_date_key)
                raw = _clean_str(ws.cell(row, 3).value)
                currently_done = raw.startswith("✓")
                target_done = (not currently_done) if done is None else bool(done)
                clean = raw.lstrip("✓").strip()
                _set_literal_string(ws.cell(row, 3), f"✓ {clean}" if target_done else clean)
                self._save_workbook_safely_locked(wb, pre_ver)
            finally:
                wb.close()
        return self.load()

    def step_pelvic_count(self, row: int, iso_date: str, delta: int = 1, expected_version=None, expected_date_key=None) -> dict:
        with self._lock:
            pre_ver = self._verify_expected_version_locked(expected_version)
            wb = openpyxl.load_workbook(self.excel_path)
            try:
                ws = wb["日程"]
                self._verify_schedule_row_identity_locked(ws, row, expected_date_key)
                raw = _clean_str(ws.cell(row, 6).value)
                info = _parse_pelvic_cell(raw)
                cur = info["count"] or 0
                target = info["target"]
                nxt = (cur + delta) % (target + 1)
                _set_literal_string(ws.cell(row, 6), _format_pelvic_cell(info["base"], nxt, target))
                self._save_workbook_safely_locked(wb, pre_ver)
            finally:
                wb.close()
        return self.load()

    def update_schedule_row(
        self, row: int, plan: str, duration: str, note: str, done: bool,
        expected_version=None, expected_date_key=None
    ) -> dict:
        with self._lock:
            pre_ver = self._verify_expected_version_locked(expected_version)
            wb = openpyxl.load_workbook(self.excel_path)
            try:
                ws = wb["日程"]
                self._verify_schedule_row_identity_locked(ws, row, expected_date_key)
                clean_plan = _clean_str(plan).lstrip("✓").strip()
                if not clean_plan:
                    raise ValueError("训练内容不能为空")
                _set_literal_string(ws.cell(row, 3), f"✓ {clean_plan}" if done else clean_plan)
                _set_literal_string(ws.cell(row, 4), _clean_str(duration) or "—")
                _set_literal_string(ws.cell(row, 7), _clean_str(note) or None)
                self._save_workbook_safely_locked(wb, pre_ver)
            finally:
                wb.close()
        return self.load()

    def update_condition_row(
        self, row: int, status: str, action: str,
        expected_version=None, expected_name=None
    ) -> dict:
        with self._lock:
            pre_ver = self._verify_expected_version_locked(expected_version)
            wb = openpyxl.load_workbook(self.excel_path)
            try:
                ws = wb["身体状况"]
                self._verify_condition_row_identity_locked(ws, row, expected_name)
                _set_literal_string(ws.cell(row, 2), _clean_str(status))
                _set_literal_string(ws.cell(row, 3), _clean_str(action))
                self._save_workbook_safely_locked(wb, pre_ver)
            finally:
                wb.close()
        return self.load()
