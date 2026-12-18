<div align="center">

# Desk Widgets

**Pure-local Windows 11 desktop widgets — AI Token analytics & Daily Workout / Stand-Up Break companion.**

[![Platform](https://img.shields.io/badge/Platform-Windows%2011-0A84FF?style=flat-square&logo=windows11&logoColor=white)](https://www.microsoft.com/windows)
[![Python](https://img.shields.io/badge/Python-3.10%2B-30D158?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Languages](https://img.shields.io/badge/UI-English%20%7C%20%E4%B8%AD%E6%96%87-AF52DE?style=flat-square)](#controls)
[![Privacy](https://img.shields.io/badge/Network-Zero%20Requests-5E5CE6?style=flat-square)](#privacy)
[![License](https://img.shields.io/badge/License-MIT-FF9F0A?style=flat-square)](./LICENSE)

<br />

<img src="assets/preview-showcase.png" alt="Desk Widgets — Stacked Compact Cards & AI Token Expanded Analytics" width="100%" />

<sub>Compact 252×276 desktop stack & AI Token expanded view rendered with simulated demo data on a synthetic background.</sub>

</div>

---

## Included Widgets

Both widgets share the same native Win11 Per-Pixel Alpha engine (`22px` anti-aliased corners, pixel-aligned desktop wallpaper blur, zero drop shadow, permanently pinned to `HWND_BOTTOM`, hidden from Taskbar & `Alt+Tab`, Dark / Light / Auto themes, **English by default** with live **EN / 中文** switching, and silent auto-start).

### 1. AI Token Widget (Root Directory)
- **4-in-1 Local Log Analytics** — Aggregates **Codex** (`~/.codex/`), **Antigravity** (`~/.gemini/antigravity/brain/`), **DeepSeek Harness** (`~/.dsh/`), and **Claude Code** (`~/.claude/projects/`, toggleable).
- **True Net Usage & Cache Breakdown** — Separates Prompt Cache reads from net new tokens (`cache_write + new_in + out`), with sub-second incremental refresh, persistent local history, and a one-click offline HTML dashboard.

### 2. Daily Health & Stand-Up Reminder Widget (`health-widget/`)

<div align="center">
  <img src="assets/preview-health.png" alt="Daily Health & Stand-Up Reminder Widget — Expanded Planner, Compact Card & Break Popup" width="100%" />
</div>

- **Excel-Backed Workout & Habit Tracker** — Reads and safely writes back to a local `.xlsx` workbook (`examples/daily_plan_demo.xlsx` included out of the box), with automatic rolling backups, optimistic version checks, formula protection, and a gentle **plan-ending reminder** when 2 or fewer scheduled days remain.
- **Smart 40m → 5m Stand-Up Break Reminder** — Monitors real active computer usage via Win32 `GetLastInputInfo` + lock-screen & sleep detection. Resets automatically if you step away for 5+ minutes before the limit; once 40 active minutes are reached, displays a **topmost non-activating Liquid Glass reminder bar** (`WS_EX_TOPMOST | WS_EX_NOACTIVATE`) and waits for explicit two-step confirmation: click **Stand Up** to start the 5-minute break, and click **Resume Timer** when back at your desk to begin the next cycle.
- **Session-Only Privacy Mask** — Automatically masks sensitive schedule notes, appointments, and health entries in desktop compact mode and on startup; unlock temporarily inside expanded view (auto-relocks on collapse).

---

## Quick Start

Requires **Windows 11** (pre-installed Edge WebView2) and **Python 3.10+** (3.14+ recommended).

```powershell
git clone https://github.com/FxrcRed/desk-widgets.git
cd desk-widgets
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

- **Launch AI Token Widget**: Double-click `launch_widget.vbs` or `start_widget.bat` (debug: `python widget_app.py`)
- **Launch Daily Health & Stand-Up Widget**: Double-click `health-widget\launch_widget.vbs` or `health-widget\start_widget.bat` (debug: `python health-widget\widget_app.py`)

> Optional env overrides: `TOKEN_GLASS_ARCHIVE_PATH`, `TOKEN_GLASS_DASHBOARD_HTML`, `HEALTH_GLASS_EXCEL_PATH`, `HEALTH_GLASS_PRIVACY_KEYWORDS`.

## Controls

- **Drag top bar** to move · **Double-click top bar** to expand / collapse
- **Drag edges or corners** to resize smoothly in 8 directions (compact min `228×240`)
- **Right-click**, use the **system tray**, or click **`中文 / EN`** in expanded view to switch language (defaults to **English**), glass theme, privacy mask, break preview, reset, and Windows auto-start · **`F5`** to refresh

## Privacy

Zero outbound HTTP requests, strict `connect-src 'none'` WebView2 CSP, read-only SQLite access (`?mode=ro`), and all local state, backups, personal workbooks, and caches ignored via `.gitignore`.

## License

MIT License — see [LICENSE](./LICENSE).

---

<div align="center">
  If you find these widgets helpful, please consider giving this repo a ⭐ on GitHub!
</div>
