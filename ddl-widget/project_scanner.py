"""Zero-token, silent local project health & deadline scanner.

Never spawns visible console windows under pythonw.exe (uses CREATE_NO_WINDOW).
Supports optional user-local project_aliases.json (gitignored) and DDL_GLASS_PROJECTS_ROOT env override.
"""
from __future__ import annotations

from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import subprocess

PROJECTS_ROOT_ENV = "DDL_GLASS_PROJECTS_ROOT"
APP_DIR = Path(__file__).resolve().parent
DEFAULT_PROJECTS_ROOT = APP_DIR.parents[1]
ALIASES_PATH = APP_DIR / "project_aliases.json"

SKIP_DIRS = {"_archive", "_index", "_索引", ".git", ".obsidian", "__pycache__", ".claude", ".agents", "node_modules", ".pydeps"}

HANDOFF_MAX_LINES = 80
HANDOFF_MAX_KB = 8.0
RULE_MAX_LINES = 120
RULE_MAX_KB = 12.0

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0

DEADLINE_DOC_KEYWORDS = ("submission", "checklist", "brief", "rules", "deadline", "todo", "readme")
_EN_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_DEADLINE_PREFIX = (
    r"(?:(?:征集|提交|投稿|报名)?截止(?:时间|日期)?|截稿(?:时间|日期)?|DDL|Deadline|Due(?:\s+date)?)"
    r"(?![^\n]{0,24}(?:如|例如|示例|e\.g\.|example))"
    r"[^\n0-9A-Za-z]{0,16}(?:(?:美东|北京|当地|国际|官方)?时间[\s：:\*`\(（]{0,6})?"
)
DEADLINE_RE = re.compile(
    _DEADLINE_PREFIX + r"(202[6-9]-\d{2}-\d{2})(?:\s+(\d{1,2}:\d{2})(?:\s*(ET|EST|EDT|UTC|CST|PST|PDT|GMT))?)?",
    re.IGNORECASE,
)
DEADLINE_ZH_RE = re.compile(
    _DEADLINE_PREFIX + r"(202[6-9])\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号](?:\s+(\d{1,2}:\d{2}))?",
    re.IGNORECASE,
)
DEADLINE_EN_RE = re.compile(
    _DEADLINE_PREFIX
    + r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|"
    + r"Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{1,2}),?\s*(202[6-9])"
    + r"(?:,?\s*(\d{1,2}:\d{2}\s*(?:AM|PM)?(?:\s*(?:ET|EST|EDT|UTC|CST|PST|PDT|GMT))?))?",
    re.IGNORECASE,
)


_EXAMPLE_BEFORE_RE = re.compile(r"(?:如|例如|示例|e\.g\.|example)\s*$", re.IGNORECASE)


def _is_example_match(text: str, start: int) -> bool:
    line_start = text.rfind("\n", 0, start) + 1
    prefix = text[max(line_start, start - 20):start]
    return bool(_EXAMPLE_BEFORE_RE.search(prefix))


def _extract_deadlines(text: str) -> list[tuple[str, str]]:
    """Extract (iso_date, time_label) pairs across ISO, Chinese, and English deadline phrases."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for m in DEADLINE_RE.finditer(text):
        if _is_example_match(text, m.start()):
            continue
        due_iso = m.group(1)
        if due_iso in seen:
            continue
        t = " ".join(p for p in (m.group(2), m.group(3)) if p).strip()
        seen.add(due_iso)
        found.append((due_iso, t))
    for m in DEADLINE_ZH_RE.finditer(text):
        if _is_example_match(text, m.start()):
            continue
        try:
            due_iso = date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            continue
        if due_iso in seen:
            continue
        seen.add(due_iso)
        found.append((due_iso, (m.group(4) or "").strip()))
    for m in DEADLINE_EN_RE.finditer(text):
        if _is_example_match(text, m.start()):
            continue
        try:
            mo = _EN_MONTHS.get(m.group(1).lower())
            if not mo:
                continue
            due_iso = date(int(m.group(3)), mo, int(m.group(2))).isoformat()
        except ValueError:
            continue
        if due_iso in seen:
            continue
        seen.add(due_iso)
        found.append((due_iso, (m.group(4) or "").strip()))
    return found


def _deadline_doc_candidates(proj: Path) -> list[Path]:
    """Return supplemental docs (e.g. docs/*checklist*, *brief*, *rules*) to scan for deadlines only."""
    found: list[Path] = []
    dirs = [proj]
    docs_dir = proj / "docs"
    if docs_dir.is_dir():
        dirs.append(docs_dir)
    for folder in dirs:
        try:
            entries = sorted(folder.glob("*.md"))
        except OSError:
            continue
        for p in entries:
            name_low = p.name.lower()
            if p.name in ("HANDOFF.md", "AGENTS.md", "CLAUDE.md"):
                continue
            if any(kw in name_low for kw in DEADLINE_DOC_KEYWORDS):
                found.append(p)
    # Prioritize submission/checklist docs over general brief/todo notes
    found.sort(key=lambda p: (
        0 if ("submission" in p.name.lower() or "checklist" in p.name.lower()) else 1,
        p.as_posix().lower(),
    ))
    return found


def resolve_projects_root(config_override: str = "") -> Path:
    env_val = os.environ.get(PROJECTS_ROOT_ENV, "").strip()
    for raw in (env_val, str(config_override or "").strip()):
        if raw:
            cand = Path(os.path.expanduser(raw)).resolve()
            if cand.is_dir():
                return cand
    return DEFAULT_PROJECTS_ROOT


def load_local_aliases(path: Path = ALIASES_PATH) -> dict[str, tuple[str, str]]:
    """Optionally load user-local folder display aliases from gitignored project_aliases.json."""
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, tuple[str, str]] = {}
    for k, v in raw.items():
        if not isinstance(k, str):
            continue
        if isinstance(v, str) and v.strip():
            out[k] = (v.strip(), v.strip())
        elif isinstance(v, list) and len(v) >= 2:
            zh, en = str(v[0]).strip(), str(v[1]).strip()
            if zh or en:
                out[k] = (zh or k, en or k)
    return out


def friendly_project_label(folder_name: str, h1_hint: str = "", aliases: dict | None = None) -> tuple[str, str]:
    if aliases and folder_name in aliases:
        return aliases[folder_name]
    if h1_hint:
        cleaned = re.sub(r"\s*[—\-·|]\s*(?:HANDOFF|CLAUDE|AGENTS).*$", "", h1_hint, flags=re.IGNORECASE).strip()
        if cleaned:
            return cleaned[:26], cleaned[:26]
    return folder_name, folder_name


def _run_git(repo: Path, *args: str) -> str | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode != 0:
            return None
        return res.stdout
    except (OSError, subprocess.SubprocessError):
        return None


def inspect_git_repo(repo: Path, root: Path, stop_event=None) -> dict | None:
    if (stop_event and stop_event.is_set()) or not (repo / ".git").exists():
        return None
    st_out = _run_git(repo, "status", "--porcelain", "-b")
    if st_out is None:
        return None

    lines = [ln for ln in st_out.splitlines() if ln.strip()]
    branch_line = lines[0] if lines and lines[0].startswith("##") else ""
    dirty = sum(1 for ln in lines if not ln.startswith("##"))
    ahead = 0
    m = re.search(r"ahead (\d+)", branch_line)
    if m:
        ahead = int(m.group(1))

    if stop_event and stop_event.is_set():
        return None
    ts_out = (_run_git(repo, "log", "-1", "--format=%ct") or "").strip()
    days_ago = None
    if ts_out.isdigit():
        days_ago = max(0, (datetime.now() - datetime.fromtimestamp(int(ts_out))).days)

    if stop_event and stop_event.is_set():
        return None
    rm_out = (_run_git(repo, "remote", "-v") or "").strip()
    has_remote = bool(rm_out)
    has_archive = "-archive" in rm_out

    return {
        "repo": repo.relative_to(root).as_posix(),
        "dirty": dirty,
        "ahead": ahead,
        "days_ago": days_ago,
        "has_remote": has_remote,
        "has_archive": has_archive,
    }


def discover_project_repos(proj: Path, root: Path, stop_event=None) -> list[dict]:
    repos = []
    top = inspect_git_repo(proj, root, stop_event)
    if top:
        repos.append(top)
    try:
        children = sorted(proj.iterdir())
    except OSError:
        children = []
    for child in children:
        if child.is_dir() and child.name not in SKIP_DIRS and not child.name.startswith("."):
            sub = inspect_git_repo(child, root, stop_event)
            if sub:
                repos.append(sub)
    return repos


def inspect_project_docs(
    proj: Path, today: date | None = None, aliases: dict | None = None
) -> tuple[bool, str, list[dict], list[dict]]:
    """Return (has_ai_docs, h1_hint, oversized_docs, auto_ddls)."""
    ref = today or date.today()
    has_ai_docs = False
    h1_hint = ""
    oversized: list[dict] = []
    auto_ddls: list[dict] = []

    candidates = [proj / "HANDOFF.md", proj / "AGENTS.md", proj / "CLAUDE.md"]
    try:
        for child in sorted(proj.iterdir()):
            if child.is_dir() and child.name not in SKIP_DIRS and not child.name.startswith("."):
                candidates.extend((child / "HANDOFF.md", child / "AGENTS.md", child / "CLAUDE.md"))
    except OSError:
        pass

    seen_ddl_dates: set[str] = set()
    for path in candidates:
        if not path.is_file():
            continue
        has_ai_docs = True
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        kb = len(raw) / 1024.0
        text = raw.decode("utf-8-sig", errors="replace")
        lines = text.splitlines()
        n_lines = len(lines)
        rel = path.relative_to(proj).as_posix()

        if not h1_hint and path.name == "HANDOFF.md":
            for ln in lines[:8]:
                s = ln.strip()
                if s.startswith("# "):
                    h1_hint = s[2:].strip()
                    break

        is_handoff = path.name == "HANDOFF.md"
        max_l = HANDOFF_MAX_LINES if is_handoff else RULE_MAX_LINES
        max_kb = HANDOFF_MAX_KB if is_handoff else RULE_MAX_KB
        if n_lines > max_l or kb > max_kb:
            oversized.append({
                "file": rel,
                "lines": n_lines,
                "kb": round(kb, 1),
                "max_lines": max_l,
                "max_kb": max_kb,
            })

        if is_handoff:
            for due_iso, time_part in _extract_deadlines(text):
                if due_iso in seen_ddl_dates:
                    continue
                try:
                    dl = date.fromisoformat(due_iso)
                except ValueError:
                    continue
                left = (dl - ref).days
                if -7 <= left <= 180:
                    seen_ddl_dates.add(due_iso)
                    zh_name, en_name = friendly_project_label(proj.name, h1_hint, aliases=aliases)
                    note_parts = [f"{proj.name}/{rel}"]
                    if time_part:
                        note_parts.insert(0, time_part)
                    auto_ddls.append({
                        "auto_key": f"{proj.name}:{due_iso}",
                        "project": proj.name,
                        "title": en_name if en_name else zh_name,
                        "due_date": due_iso,
                        "note": " · ".join(note_parts),
                    })

    # Supplemental deadline scan (e.g. docs/*Submission_Checklist*.md, *Brief*.md) — never triggers doc bloat
    for path in _deadline_doc_candidates(proj):
        if not path.is_file():
            continue
        try:
            text = path.read_bytes().decode("utf-8-sig", errors="replace")
        except OSError:
            continue
        rel = path.relative_to(proj).as_posix()
        for due_iso, time_part in _extract_deadlines(text):
            if due_iso in seen_ddl_dates:
                continue
            try:
                dl = date.fromisoformat(due_iso)
            except ValueError:
                continue
            left = (dl - ref).days
            if -7 <= left <= 180:
                seen_ddl_dates.add(due_iso)
                zh_name, en_name = friendly_project_label(proj.name, h1_hint, aliases=aliases)
                note_parts = [f"{proj.name}/{rel}"]
                if time_part:
                    note_parts.insert(0, time_part)
                auto_ddls.append({
                    "auto_key": f"{proj.name}:{due_iso}",
                    "project": proj.name,
                    "title": en_name if en_name else zh_name,
                    "due_date": due_iso,
                    "note": " · ".join(note_parts),
                })

    return has_ai_docs, h1_hint, oversized, auto_ddls


def _build_project_prompts(proj_name: str, needs_save: bool, needs_upload: bool, needs_slim: bool) -> tuple[str, str]:
    tasks_zh = []
    tasks_en = []
    if needs_save:
        tasks_zh.append("未存档的改动保存归档")
        tasks_en.append("commit unsaved changes")
    if needs_upload:
        tasks_zh.append("已存档但未同步的提交上传到对应备份仓库")
        tasks_en.append("push unbacked commits to the remote backup")
    if needs_slim:
        tasks_zh.append("超长的 HANDOFF/规则笔记按无损外迁规则精简到标准以内")
        tasks_en.append("slim oversized HANDOFF/rule notes losslessly into HISTORY.md")
    if not tasks_zh:
        return (
            f"帮我检查一下 {proj_name} 当前的存档与交接笔记状态。",
            f"Check the git archive and handoff note status for {proj_name}.",
        )
    return (
        f"帮我把 {proj_name} 做一下收尾整理：{'、'.join(tasks_zh)}。",
        f"Wrap up {proj_name}: {', '.join(tasks_en)}.",
    )


def build_global_wrapup_prompts(projects: list[dict]) -> tuple[str, str]:
    active = [p for p in projects if p["needs_attention"] and not p.get("muted")]
    if not active:
        return (
            "帮我巡检一下所有项目的存档和交接笔记长度状态，确认都已妥善保存。",
            "Audit all workspace projects to verify clean git status and concise handoff notes.",
        )

    save_names = [p["project"] for p in active if p["needs_save"]]
    up_names = [p["project"] for p in active if p["needs_upload"]]
    slim_names = [p["project"] for p in active if p["needs_slim"]]

    clauses_zh = []
    clauses_en = []
    if save_names:
        clauses_zh.append(f"把 {', '.join(save_names)} 里还没存档的改动提交保存")
        clauses_en.append(f"commit unsaved changes in {', '.join(save_names)}")
    if up_names:
        clauses_zh.append(f"把 {', '.join(up_names)} 未同步到云端的备份推上去")
        clauses_en.append(f"push unbacked commits in {', '.join(up_names)}")
    if slim_names:
        clauses_zh.append(f"把 {', '.join(slim_names)} 过长的交接笔记无损精简一下（旧记录迁入 HISTORY.md）")
        clauses_en.append(f"losslessly slim oversized handoff notes in {', '.join(slim_names)}")
    return (
        "帮我收尾整理一下项目：" + "；".join(clauses_zh) + "。",
        "Please wrap up these projects: " + "; ".join(clauses_en) + ".",
    )


def scan_projects(
    root: Path | str | None = None,
    muted_projects: set[str] | None = None,
    today: date | None = None,
    aliases: dict | None = None,
    stop_event=None,
) -> dict:
    root_path = Path(root).resolve() if root is not None else resolve_projects_root()
    muted = set(muted_projects or ())
    ref = today or date.today()
    alias_map = aliases if aliases is not None else load_local_aliases()

    projects: list[dict] = []
    all_auto_ddls: list[dict] = []

    if root_path.is_dir():
        try:
            entries = sorted(root_path.iterdir())
        except OSError:
            entries = []
    else:
        entries = []

    for proj in entries:
        if stop_event and stop_event.is_set():
            break
        if not proj.is_dir() or proj.name in SKIP_DIRS or proj.name.startswith("."):
            continue
        repos = discover_project_repos(proj, root_path, stop_event)
        has_ai_docs, h1_hint, oversized, auto_ddls = inspect_project_docs(proj, today=ref, aliases=alias_map)
        all_auto_ddls.extend(auto_ddls)

        zh_name, en_name = friendly_project_label(proj.name, h1_hint, aliases=alias_map)
        dirty_total = sum(r["dirty"] for r in repos)
        ahead_total = sum(r["ahead"] for r in repos)
        has_remote = any(r["has_remote"] for r in repos)
        has_archive = any(r["has_archive"] for r in repos)
        days_list = [r["days_ago"] for r in repos if r["days_ago"] is not None]
        min_days = min(days_list) if days_list else None

        uninitialized_ai_proj = (len(repos) == 0) and has_ai_docs
        needs_save = (dirty_total > 0) or uninitialized_ai_proj
        needs_upload = ahead_total > 0
        needs_slim = len(oversized) > 0
        needs_attention = needs_save or needs_upload or needs_slim
        is_muted = proj.name in muted

        tags_zh: list[dict] = []
        tags_en: list[dict] = []

        if len(repos) == 0 and not has_ai_docs:
            tags_zh.append({"text": "静态素材夹", "tone": "muted"})
            tags_en.append({"text": "Static Folder", "tone": "muted"})
        else:
            if uninitialized_ai_proj:
                tags_zh.append({"text": "尚未建立存档", "tone": "warn"})
                tags_en.append({"text": "Not archived yet", "tone": "warn"})
            elif dirty_total > 0:
                tags_zh.append({"text": f"{dirty_total} 处改动未存档", "tone": "warn"})
                tags_en.append({"text": f"{dirty_total} unsaved changes", "tone": "warn"})
            else:
                tags_zh.append({"text": "本地已存档", "tone": "ok"})
                tags_en.append({"text": "Saved locally", "tone": "ok"})

            if ahead_total > 0:
                tags_zh.append({"text": f"{ahead_total} 次存档未传云端", "tone": "warn"})
                tags_en.append({"text": f"{ahead_total} unbacked commits", "tone": "warn"})
            elif has_remote or has_archive:
                tags_zh.append({"text": "云端已同步", "tone": "ok"})
                tags_en.append({"text": "Cloud synced", "tone": "ok"})
            elif len(repos) > 0:
                tags_zh.append({"text": "仅本地存档", "tone": "muted"})
                tags_en.append({"text": "Local only", "tone": "muted"})

        if needs_slim:
            first_doc = oversized[0]
            tags_zh.append({"text": f"笔记过长 ({first_doc['lines']}行/{first_doc['kb']}KB)", "tone": "danger"})
            tags_en.append({"text": f"Note too long ({first_doc['lines']}L/{first_doc['kb']}KB)", "tone": "danger"})
        elif has_ai_docs:
            tags_zh.append({"text": "笔记正常", "tone": "ok"})
            tags_en.append({"text": "Notes clean", "tone": "ok"})

        prompt_zh, prompt_en = _build_project_prompts(proj.name, needs_save, needs_upload, needs_slim)
        projects.append({
            "project": proj.name,
            "path": str(proj),
            "name_zh": zh_name,
            "name_en": en_name,
            "repos": len(repos),
            "has_ai_docs": has_ai_docs,
            "dirty": dirty_total,
            "ahead": ahead_total,
            "has_remote": has_remote or has_archive,
            "last_commit_days": min_days,
            "doc_alerts": oversized,
            "needs_save": needs_save,
            "needs_upload": needs_upload,
            "needs_slim": needs_slim,
            "needs_attention": needs_attention,
            "muted": is_muted,
            "tags_zh": tags_zh,
            "tags_en": tags_en,
            "prompt_zh": prompt_zh,
            "prompt_en": prompt_en,
            "prompt": prompt_en,
        })

    projects.sort(
        key=lambda r: (
            1 if r["muted"] else 0,
            0 if r["needs_attention"] else 1,
            0 if r["needs_slim"] else 1,
            -r["dirty"],
            -r["ahead"],
            0 if r["has_ai_docs"] else 1,
            r["project"],
        )
    )

    active_unmuted = [p for p in projects if p["needs_attention"] and not p["muted"]]
    unsaved_count = sum(1 for p in active_unmuted if p["needs_save"])
    unbacked_count = sum(1 for p in active_unmuted if p["needs_upload"])
    oversized_count = sum(1 for p in active_unmuted if p["needs_slim"])

    parts_zh = []
    parts_en = []
    if unsaved_count:
        parts_zh.append(f"{unsaved_count} 个项目未存档")
        parts_en.append(f"{unsaved_count} unsaved")
    if unbacked_count:
        parts_zh.append(f"{unbacked_count} 个未传云端")
        parts_en.append(f"{unbacked_count} unbacked")
    if oversized_count:
        parts_zh.append(f"{oversized_count} 篇笔记过长")
        parts_en.append(f"{oversized_count} oversized note")

    if parts_zh:
        headline_zh = " · ".join(parts_zh)
        headline_en = " · ".join(parts_en)
        top_proj = active_unmuted[0]
        detail_bits_zh = [top_proj["name_zh"]]
        detail_bits_en = [top_proj["name_en"]]
        if top_proj["dirty"] > 0:
            detail_bits_zh.append(f"{top_proj['dirty']} 处改动")
            detail_bits_en.append(f"{top_proj['dirty']} files")
        elif top_proj["needs_slim"]:
            detail_bits_zh.append("交接笔记建议瘦身")
            detail_bits_en.append("slim handoff note")
        elif top_proj["ahead"] > 0:
            detail_bits_zh.append(f"{top_proj['ahead']} 次未同步")
            detail_bits_en.append(f"{top_proj['ahead']} commits")
        if len(active_unmuted) > 1:
            detail_bits_zh.append(f"等 {len(active_unmuted)} 项")
            detail_bits_en.append(f"+{len(active_unmuted) - 1} more")
        subline_zh = " · ".join(detail_bits_zh)
        subline_en = " · ".join(detail_bits_en)
        tone = "danger" if oversized_count else "warn"
    else:
        headline_zh = "全部已存档 · 笔记长度正常"
        headline_en = "All projects saved · Notes clean"
        subline_zh = f"共巡检 {len(projects)} 个项目文件夹"
        subline_en = f"{len(projects)} project folders checked"
        tone = "ok"

    gp_zh, gp_en = build_global_wrapup_prompts(projects)
    return {
        "scanned_at": datetime.now().strftime("%H:%M"),
        "projects_root": str(root_path),
        "total_projects": len(projects),
        "attention_count": len(active_unmuted),
        "unsaved_count": unsaved_count,
        "unbacked_count": unbacked_count,
        "oversized_count": oversized_count,
        "tone": tone,
        "headline_zh": headline_zh,
        "headline_en": headline_en,
        "subline_zh": subline_zh,
        "subline_en": subline_en,
        "global_prompt_zh": gp_zh,
        "global_prompt_en": gp_en,
        "global_prompt": gp_en,
        "projects": projects,
        "auto_ddls": all_auto_ddls,
    }
