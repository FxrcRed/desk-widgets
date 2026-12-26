<div align="center">

# Desk Widgets

**Pure-local Windows 11 desktop widgets — AI Token analytics, Daily Workout / Stand-Up Break companion, and DDL Countdown / Project Health Alerts.**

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

All three widgets share the same native Win11 Per-Pixel Alpha engine: `22px` anti-aliased corners, event-driven WebGL2 wallpaper refraction with a local CSS blur fallback, zero drop shadow, permanently pinned to `HWND_BOTTOM`, hidden from Taskbar & `Alt+Tab`, **Dark / Light / Clear / Auto** themes, **English by default** with live **EN / 中文** switching, and shared Windows auto-start.

- **Fixed Compact Startup & Non-Overlapping Expansion** — Every widget always starts compact at its saved desktop coordinates (auto-stacking below existing cards). Expanding never overwrites compact positions, detects companion widgets' live windows (or saved config fallbacks) to minimize overlap inside the active monitor work area, and collapses strictly back to the original compact anchor.

### 1. AI Token Widget (Root Directory)
- **4-in-1 Local Log Analytics** — Aggregates **Codex** (`~/.codex/`), **Antigravity** (`~/.gemini/antigravity/brain/`), **DeepSeek Harness** (`~/.dsh/`), and **Claude Code** (`~/.claude/projects/`, toggleable).
- **True Net Usage & Cache Breakdown** — Separates Prompt Cache reads from net new tokens (`cache_write + new_in + out`), with sub-second incremental refresh, persistent local history, and a one-click offline HTML dashboard.

### 2. Daily Health & Stand-Up Reminder Widget (`health-widget/`)

<div align="center">
  <img src="assets/preview-health.png" alt="Daily Health & Stand-Up Reminder Widget — Expanded Planner, Compact Card & Break Popup" width="100%" />
</div>

- **Excel-Backed Workout & Habit Tracker** — Reads and safely writes back to a local `.xlsx` workbook (`examples/daily_plan_demo.xlsx` copied on first run), with pre-write lock checks, atomic file replacement, 20-file rolling auto-backups (never pruned on failed writes), optimistic version checks, formula protection, and a gentle **plan-ending reminder** when 2 or fewer scheduled days remain.
- **Smart 40m → 5m Stand-Up Break Reminder** — Monitors active computer usage via Win32 `GetLastInputInfo` + lock-screen & sleep detection (including auto-reset if you step away during a snooze). Once 40 active minutes are reached, displays a **top-center topmost non-activating Liquid Glass reminder bar** (`WS_EX_TOPMOST | WS_EX_NOACTIVATE`) with explicit two-step confirmation: click **Stand Up** to start the break, and **Resume Timer** when back at your desk.
- **Built-In Chime Alerts & Seamless Break BGM (Zero Extra Dependencies)** — Uses native Windows `winsound` for soft reminder chimes (`stand_up`, `break_done`, `resume_work`) and a dedicated single-thread `winmm` MCI `waveaudio` engine for a gentle 24-second seamless-looping standing-break ambient pad (`sounds/*.wav`, auto-generated on first launch and freely replaceable with your own `.wav` files). Includes independent **Reminder Sounds** and **Break Music** toggles across Settings, right-click menu, and system tray, plus Settings audition buttons.
- **Backend-Enforced Session Privacy Mask** — Automatically redacts sensitive schedule notes, appointments, and body-status items on the backend before pushing data to the UI while locked (and blocks edits to sensitive rows until unlocked in expanded view; auto-relocks and clears frontend memory on collapse).

### 3. DDL Countdown & Project Health Alert Widget (`ddl-widget/`)

<div align="center">
  <img src="assets/preview-ddl.png" alt="DDL Countdown & Project Health Alert Widget — Expanded Control Center & Compact Cards" width="100%" />
</div>

- **Dual-Source Deadline Countdown** — Automatically extracts upcoming deadlines from project `HANDOFF.md` files (with guardrails against example dates) and merges them with manually added personal deadlines (`ddl_data.json`, atomic save). Supports inline add/edit/check-off/delete, color-coded urgency pills (`≤3d` / overdue red, `4–7d` orange, `>7d` blue), and one-click restore for hidden auto-synced items.
- **Silent Zero-Token Project Health Scanner** — Periodically audits your local workspace folders (`CREATE_NO_WINDOW`, zero console flashes, zero network calls) and translates Git & doc bloat metrics into plain everyday alerts: **unsaved changes**, **unbacked remote commits**, and **oversized `HANDOFF.md` (`>80L / 8KB`) or `CLAUDE.md`/`AGENTS.md` (`>120L / 12KB`) notes**. Static asset folders and local-only Git repositories are automatically recognized so they never trigger false alarms, and individual projects can be muted on demand.
- **One-Click AI Wrap-Up Prompt Copy** — Uses native Win32 `CF_UNICODETEXT` clipboard writing (reliable even from unfocused frameless WebView2 windows) to copy a ready-to-paste bilingual cleanup prompt listing affected projects so you can paste straight into your AI coding assistant.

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

Double-click **`launch_desk_widgets.vbs`** or **`start_desk_widgets.bat`**, or run `python desk_widgets.py`. The original root launchers open the same app. Close any standalone copies before switching.

All three cards and the reminder share one Python process, one WebView2 cache and one **Desk Widgets** tray icon. Use **Visible Widgets** to hide or restore individual cards. Hiding Health also hides its popup. Quitting from any card exits the suite. Enabling **Launch at Startup** replaces the three legacy Run entries with `DeskWidgets`.

- Run offline regression tests with Node.js available for JS syntax checks using `python -B -m unittest discover -s tests -v`.
- Run `python tests/glass_smoke.py` for the isolated four-window WebView2 check. It uses a synthetic wallpaper and its own temporary profile.

> Optional env overrides: `TOKEN_GLASS_ARCHIVE_PATH`, `TOKEN_GLASS_DASHBOARD_HTML`, `HEALTH_GLASS_EXCEL_PATH`, `HEALTH_GLASS_PRIVACY_KEYWORDS`, `HEALTH_GLASS_WORK_SEC`, `HEALTH_GLASS_BREAK_SEC`, `HEALTH_GLASS_SNOOZE_SEC`, `DDL_GLASS_PROJECTS_ROOT`.

The app saves visibility, the shared glass theme and the tray language in `desk_widgets_config.json`. The initial theme comes from AI Token. Each card saves its own language in `widget_config.json`. Use **Tray Language** for the tray or **Language** under a card for that card. The reminder follows Daily Health. Set `projects_root` in the DDL config and use `ddl-widget/project_aliases.json` for local labels.

Optional `health-widget/local_overrides.json` accepts `excel_path`, `backups_dir`, `state_path` and a `privacy_keywords` list. Relative paths resolve beside that file. The Excel environment variable takes precedence and environment keywords are additive. The optional `clinic_exclusions` list skips exact department matches without disabling keyword masking. Restart to reload overrides. Keep custom state files outside the repository or in ignored locations.

## Controls

- **Glass Theme** in the tray, card menus and Health settings offers Dark, Light, Clear and Auto. Auto follows the Windows app theme. The top-bar button cycles Dark → Light → Clear.
- **Drag top bar** to move · **Double-click top bar** to expand / collapse
- **Drag edges or corners** to resize smoothly in 8 directions (compact min `228×240`)
- **Right-click**, use the **system tray**, or open **Settings** / **`中文 / EN`** in expanded view to toggle language (defaults to **English**), **Dark / Light / Clear / Auto** glass theme, reminder sounds & break music (with audition), privacy mask, isolated popup preview, geometry reset, and Windows auto-start · **`F5`** to refresh

## Privacy

Zero outbound HTTP requests, strict `connect-src 'none'` WebView2 CSP, read-only SQLite access (`?mode=ro`), backend-filtered privacy masking while locked, and all local configs, backups, generated WAVs, personal workbooks, and caches ignored via `.gitignore`.

## License

MIT License — see [LICENSE](./LICENSE). The single-surface optics are adapted from [unzoid/liquid-glass](https://github.com/unzoid/liquid-glass/tree/34a4e2a8af3003874159ad4a80c8674e771f8ef0) under its [MIT license](./desk_core/liquid_glass.LICENSE).

---

<div align="center">
  If you find these widgets helpful, please consider giving this repo a ⭐ on GitHub!
</div>
