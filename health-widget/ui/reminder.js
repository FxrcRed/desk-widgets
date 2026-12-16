(() => {
  function api() {
    return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
  }

  function fmtMMSS(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }

  const shell = document.getElementById("rem-shell");
  const wpLayer = document.getElementById("rem-wallpaper");
  let loadedWpVer = -1;

  function applyWallpaperSync(wp) {
    if (!wp || !shell || !wpLayer) return;
    if (wp.screen_lw && wp.screen_lh) {
      shell.style.setProperty("--wp-w", `${wp.screen_lw}px`);
      shell.style.setProperty("--wp-h", `${wp.screen_lh}px`);
    }
    if (typeof wp.win_lx === "number" && typeof wp.win_ly === "number") {
      shell.style.setProperty("--wp-x", `${-wp.win_lx}px`);
      shell.style.setProperty("--wp-y", `${-wp.win_ly}px`);
    }
    if (!wp.ok) {
      loadedWpVer = -1;
      wpLayer.style.backgroundImage = "none";
    } else if (wp.version !== loadedWpVer) {
      loadedWpVer = wp.version;
      wpLayer.style.backgroundImage = `url("wallpaper_blur.jpg?v=${wp.version}")`;
    }
  }

  function render(t) {
    if (!t) return;
    document.documentElement.dataset.theme = t.effective_theme || "dark";
    if (t.wallpaper) applyWallpaperSync(t.wallpaper);

    const dot = document.getElementById("rem-dot");
    const title = document.getElementById("rem-title");
    const clock = document.getElementById("rem-clock");
    const tip = document.getElementById("rem-tip");
    const fill = document.getElementById("rem-fill");
    const btnStart = document.getElementById("btn-start-rest");
    const btnSnooze = document.getElementById("btn-snooze");
    const btnSkip = document.getElementById("btn-skip");

    const en = t.language === "en";
    const workMin = t.work_minutes || Math.max(1, Math.round((t.work_sec || 2400) / 60));
    const snoozeMin = t.snooze_minutes || 10;

    btnSnooze.textContent = en ? `Snooze ${snoozeMin}m` : `延后 ${snoozeMin} 分钟`;

    if (t.preview_active && t.phase !== "reminding" && t.phase !== "resting" && t.phase !== "done_flash") {
      dot.className = "rem-dot";
      title.textContent = en ? "Preview · Time to Stand Up" : "预览 · 该起来活动了";
      clock.textContent = fmtMMSS(t.break_sec || 300);
      tip.textContent = en
        ? `Preview mode (timer unchanged) · prompts every ${workMin}m`
        : `预览模式（不影响当前计时）· 满 ${workMin} 分钟提醒`;
      fill.className = "rem-fill";
      fill.style.width = "100%";
      btnStart.hidden = false;
      btnStart.textContent = en ? "Start Break" : "开始休息";
      btnSnooze.hidden = true;
      btnSkip.textContent = en ? "Close Preview" : "关闭预览";
      return;
    }

    if (t.phase === "resting") {
      dot.className = "rem-dot rest";
      title.textContent = en
        ? (t.rest_mode === "auto" ? "Away Break Detected" : "Standing Break")
        : (t.rest_mode === "auto" ? "已识别离座休息中" : "站立休息中");
      clock.textContent = fmtMMSS(t.remaining_rest_sec);
      tip.textContent = t.tip || (en ? "Stand up, relax shoulders & wrists" : "起身走动，放松肩颈与手腕");
      fill.className = "rem-fill rest";
      fill.style.width = `${Math.max(4, t.rest_progress_pct || 0)}%`;
      btnStart.hidden = true;
      btnSnooze.hidden = false;
      btnSkip.textContent = en ? "End Early" : "提前结束";
    } else if (t.phase === "done_flash") {
      dot.className = "rem-dot rest";
      title.textContent = en ? "Break Complete · Welcome Back" : "休息完成 · 欢迎回来";
      clock.textContent = "00:00";
      tip.textContent = en
        ? `${t.today_breaks || 0} breaks completed today — timer restarted`
        : `今日已完成 ${t.today_breaks || 0} 次起身休息，已重新计时`;
      fill.className = "rem-fill rest";
      fill.style.width = "100%";
      btnStart.hidden = true;
      btnSnooze.hidden = true;
      btnSkip.textContent = en ? "Close" : "关闭";
    } else {
      dot.className = "rem-dot";
      title.textContent = en ? "Time to Stand Up" : "该起来活动了";
      clock.textContent = fmtMMSS(t.break_sec || 300);
      tip.textContent = en
        ? `Active ${workMin}m · ${t.tip || "Stand up, relax shoulders & wrists"}`
        : `已连续使用 ${workMin} 分钟 · ${t.tip || "起身走动，放松肩颈与手腕"}`;
      fill.className = "rem-fill";
      fill.style.width = "100%";
      btnStart.hidden = false;
      btnStart.textContent = en ? "Start Break" : "开始休息";
      btnSnooze.hidden = false;
      btnSkip.textContent = en ? "Skip" : "跳过";
    }
  }

  document.getElementById("btn-start-rest").addEventListener("click", () => api()?.start_break());
  document.getElementById("btn-snooze").addEventListener("click", () => api()?.snooze());
  document.getElementById("btn-skip").addEventListener("click", () => api()?.skip_break());

  window.onReminderUpdate = render;

  async function init() {
    const a = api();
    if (!a) return;
    try {
      const t = await a.get_tracker_state();
      render(t);
    } catch (_) {}
  }

  if (window.pywebview && window.pywebview.api) init();
  else window.addEventListener("pywebviewready", init);
})();
