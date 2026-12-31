(() => {
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  const shell = document.getElementById("glass-shell");
  const ctxMenu = document.getElementById("ctx-menu");
  const toastBar = document.getElementById("toast-bar");

  let isModeMorphing = false;
  let pendingHostState = null;
  let pendingHealthData = null;
  let toastTimer = null;
  let lastAppliedStateSeq = 0;

  let hostState = {
    state_seq: 0,
    mode: "compact",
    glass_theme: "dark",
    effective_theme: "dark",
    language: "en",
    privacy_mask: true,
    reminder_enabled: true,
    work_minutes: 40,
    break_minutes: 5,
    snooze_minutes: 10,
    autostart: false,
    refreshing: false,
  };

  function isEn() {
    return hostState.language === "en";
  }
  function tr(zh, en) {
    return isEn() ? en : zh;
  }
  function fmtDur(raw) {
    if (!raw || raw === "—") return "";
    if (!isEn()) return raw;
    if (raw === "全天") return "All day";
    const m = String(raw).match(/^(\d+(?:\.\d+)?)\s*分钟$/);
    if (m) return `${m[1]} min`;
    return raw;
  }
  function fmtWeekday(wk) {
    if (!isEn()) return wk || "";
    const map = { 周一: "Mon", 周二: "Tue", 周三: "Wed", 周四: "Thu", 周五: "Fri", 周六: "Sat", 周日: "Sun" };
    return map[wk] || wk || "";
  }
  function localizePlanShort(title) {
    const clean = shortCompactPlan(title);
    if (!isEn()) return clean;
    if (/^力量\s*A/i.test(clean)) return "Strength A";
    if (/^力量\s*B/i.test(clean)) return "Strength B";
    if (clean.includes("有氧") && clean.includes("拉伸")) return "Cardio & Stretch";
    if (clean.includes("有氧") && clean.includes("核心")) return "Cardio & Core";
    if (clean.includes("有氧")) return "Cardio";
    if (clean.includes("快走")) return "Brisk Walk";
    if (clean.includes("慢跑")) return "Easy Run";
    if (clean.includes("门诊") || clean.includes("预约")) return "Appointment";
    if (clean.includes("日常调整")) return "Routine Plan";
    if (clean.includes("休息")) return "Rest Day";
    return clean;
  }
  function localizeMaskedTitle(title) {
    if (!isEn() || !title) return title || "";
    if (title === "日常调整") return "Routine Adjustment";
    if (title === "上午 医院门诊" || title === "上午 预约安排") return "AM Appointment";
    if (title === "下午 医院门诊" || title === "下午 预约安排") return "PM Appointment";
    if (title === "医院门诊" || title === "预约安排") return "Appointment";
    if (title === "休息（身体恢复）" || title === "休息（恢复日）") return "Rest (Recovery)";
    return title;
  }
  function localizeAlert(alert) {
    if (!alert) return null;
    if (!isEn()) return { label: alert.label, short: alert.short };
    let label = alert.label || "";
    let short = alert.short || "";
    if (label.includes("手腕")) label = "Wrist Care";
    else if (label.includes("肩颈")) label = "Neck & Shoulders";
    else if (label.includes("腰")) label = "Lower Back Care";
    else if (label.includes("膝")) label = "Knee Care";
    if (short.includes("护手腕")) short = "Avoid heavy grip · protect wrist";
    else if (short.includes("酸") || short.includes("紧") || short.includes("疼") || short.includes("不适")) {
      short = "Go light · stretch & protect area";
    }
    return { label, short };
  }
  function localizeSection(sec) {
    if (!isEn()) return sec;
    if (sec === "一般") return "General";
    if (sec === "私密记录" || sec === "与目标相关") return "Private Notes";
    return sec;
  }
  let healthData = null;
  let lastDataSeq = 0;
  let schedulePositioned = false;
  const intervalDraft = {};
  const audioOptions = () => [
    ["sound", tr("提醒音效", "Reminder Sounds")],
    ["bgm", tr("休息音乐", "Break Music")],
  ];
  let trackerState = {
    enabled: true,
    phase: "working",
    preview_active: false,
    active_sec: 0,
    work_sec: 2400,
    work_minutes: 40,
    break_minutes: 5,
    remaining_work_sec: 2400,
    progress_pct: 0,
    rest_elapsed_sec: 0,
    break_sec: 300,
    remaining_rest_sec: 300,
    rest_progress_pct: 0,
    snooze_minutes: 10,
    remaining_snooze_sec: 0,
    is_idle_paused: false,
    today_breaks: 0,
    note: "",
  };

  let activeTab = "schedule";
  let expandedScheduleRow = null;
  let selectedBodyRegion = null;
  let editingScheduleRow = null;
  let editingConditionRow = null;
  let editingBaseVersion = null;
  let exFilter = "today";
  let diagramObserver = null;

  function syncDiagramAnimations() {
    if (diagramObserver) {
      diagramObserver.disconnect();
      diagramObserver = null;
    }
    const paused = hostState.mode !== "expanded" || document.hidden;
    document.documentElement.classList.toggle("anim-paused", paused);
    if (window.ExerciseDiagrams && window.ExerciseDiagrams.syncAnimator) {
      const root = document.getElementById("exp-tab-body");
      window.ExerciseDiagrams.syncAnimator(
        root,
        () => hostState.mode === "expanded" && !document.hidden
      );
    }
  }

  document.addEventListener("visibilitychange", syncDiagramAnimations);

  function renderExerciseVisualCard(it) {
    const svg = window.ExerciseDiagrams ? window.ExerciseDiagrams.renderSvg(it.name) : "";
    return `
      <div class="ex-visual-card" data-move-name="${escapeHtml(it.name)}">
        <div class="ex-diag-box">${svg}</div>
        <div class="ex-visual-info">
          <div class="ex-visual-head">
            <span class="ex-name">${escapeHtml(it.name)}</span>
            ${it.spec ? `<span class="ex-spec">${escapeHtml(it.spec)}</span>` : ""}
          </div>
          ${it.cue ? `<div class="ex-cue">${escapeHtml(it.cue)}</div>` : ""}
        </div>
      </div>
    `;
  }

  function api() {
    return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtMMSS(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function isEffectiveMasked() {
    // Compact mode ALWAYS masks unconditionally
    if (hostState.mode !== "expanded") return true;
    return hostState.privacy_mask !== false;
  }

  function isUserEditing() {
    return (
      hostState.mode === "expanded" &&
      (editingScheduleRow !== null || editingConditionRow !== null)
    );
  }

  function showToast(msg, ms = 2500) {
    if (!msg) return;
    toastBar.textContent = msg;
    toastBar.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastBar.hidden = true;
    }, ms);
  }

  function mergeHostState(incoming) {
    if (!incoming || typeof incoming !== "object") return { updated: false, relocked: false };
    const seq = Number(incoming.state_seq || 0);
    if (seq > 0 && seq <= lastAppliedStateSeq) return { updated: false, relocked: false };
    const wasMasked = isEffectiveMasked();
    if (seq > 0) lastAppliedStateSeq = seq;
    hostState = Object.assign({}, hostState, incoming);
    if (hostState.mode !== "expanded") {
      hostState.privacy_mask = true;
    }
    const nowMasked = isEffectiveMasked();
    const relocked = !wasMasked && nowMasked;
    if (relocked) {
      if (!healthData?.privacy_mask) healthData = null;
      if (!pendingHealthData?.privacy_mask) pendingHealthData = null;
      document.getElementById("expanded-kpis").replaceChildren();
      if (activeTab !== "settings") {
        document.getElementById("exp-tab-body").replaceChildren();
        document.getElementById("exp-tab-tools").replaceChildren();
      }
      expandedScheduleRow = null;
      selectedBodyRegion = null;
      editingScheduleRow = null;
      editingConditionRow = null;
      editingBaseVersion = null;
    }
    return { updated: true, relocked };
  }

  function applyWallpaperSync(wp) {
    if (!wp || wp.version < hostState.wallpaper?.version) return;
    hostState.wallpaper = wp;
    window.LiquidGlass.sync(wp);
  }

  const finishPointerOp = CardUI.bindPointer({
    api, busy: () => isModeMorphing, closeMenu: closeContextMenu,
    sync: applyWallpaperSync, toggle: smoothSwitchMode,
    onDesktopBlur: () => {
      if (hostState.mode !== "expanded" || isUserEditing()) return;
      if (Object.keys(intervalDraft).length > 0) return;
      smoothSwitchMode("compact");
    },
  });

  function nextFrame() { return new Promise((r) => requestAnimationFrame(() => r())); }
  function waitForTransition(el, propName, fallbackMs) {
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(tid);
        el.removeEventListener("transitionend", onEnd);
        resolve();
      };
      const onEnd = (ev) => {
        if (ev.target === el && (!propName || ev.propertyName === propName)) finish();
      };
      const tid = setTimeout(finish, fallbackMs);
      el.addEventListener("transitionend", onEnd);
    });
  }
  function waitForViewportSize(targetW, targetH, timeoutMs = 180) {
    if (!targetW || !targetH) return nextFrame();
    const matches = () =>
      Math.abs(window.innerWidth - targetW) <= 3 && Math.abs(window.innerHeight - targetH) <= 3;
    if (matches()) return Promise.resolve();
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        clearTimeout(tid);
        window.removeEventListener("resize", check);
        resolve();
      };
      const check = () => { if (matches()) finish(); };
      const tick = () => {
        if (done) return;
        if (matches()) finish();
        else requestAnimationFrame(tick);
      };
      const tid = setTimeout(finish, timeoutMs);
      window.addEventListener("resize", check);
      requestAnimationFrame(tick);
    });
  }
  function clearGpuClasses() {
    shell.classList.remove("gpu-out", "gpu-in-prep", "gpu-in");
    shell.style.transformOrigin = "";
  }

  async function smoothSwitchMode(targetMode, afterSwitchFn = null) {
    if (isModeMorphing) return;
    const a = api();
    if (!a) {
      if (targetMode && targetMode !== hostState.mode) {
        hostState.mode = targetMode;
        applyState(true);
      }
      if (afterSwitchFn) afterSwitchFn();
      return;
    }
    if (!targetMode) targetMode = hostState.mode === "expanded" ? "compact" : "expanded";
    if (targetMode === hostState.mode) {
      if (afterSwitchFn) afterSwitchFn();
      return;
    }

    isModeMorphing = true;
    await finishPointerOp();
    pendingHostState = null;
    closeContextMenu();
    expandedScheduleRow = null;
    selectedBodyRegion = null;
    editingScheduleRow = null;
    editingConditionRow = null;
    let switched = false;
    try {
      let origin;
      try {
        origin = await a.preview_mode_origin(targetMode);
      } catch (_) {}

      origin ||= "right top";
      shell.style.transformOrigin = origin;
      shell.classList.remove("gpu-in-prep", "gpu-in");
      shell.classList.add("gpu-out");
      await waitForTransition(shell, "opacity", 130);

      const info = await a.switch_mode_window(targetMode);
      if (!info) { clearGpuClasses(); return; }

      shell.classList.remove("gpu-out");
      shell.classList.add("gpu-in-prep");
      shell.style.transformOrigin = info.origin || origin;

      await waitForViewportSize(info.target_lw, info.target_lh, 180);

      if (info.state) mergeHostState(info.state);
      applyState(true);
      switched = true;

      await nextFrame();
      void shell.offsetWidth;

      shell.classList.remove("gpu-in-prep");
      shell.classList.add("gpu-in");
      await waitForTransition(shell, "transform", 270);
    } finally {
      clearGpuClasses();
      isModeMorphing = false;
      if (pendingHostState) {
        const s = pendingHostState;
        pendingHostState = null;
        const m = mergeHostState(s);
        if (m.updated) applyState(m.relocked);
      }
      if (pendingHealthData) {
        const d = pendingHealthData;
        pendingHealthData = null;
        window.onHealthData(d);
      }
      if (switched && afterSwitchFn) afterSwitchFn();
    }
  }

  function setExpandedTab(tab) {
    if (!tab) return;
    if (activeTab === "settings" && tab !== "settings") api()?.stop_preview();
    activeTab = tab;
    editingScheduleRow = null;
    editingConditionRow = null;
    editingBaseVersion = null;
    document.querySelectorAll("#exp-tab-group .seg-btn").forEach((b) =>
      b.classList.toggle("active", b.dataset.tab === tab)
    );
  }

  function expandToTab(tab, afterFn = null) {
    setExpandedTab(tab);
    smoothSwitchMode("expanded", () => {
      if (afterFn) afterFn();
    });
  }

  function openTodayScheduleDrawer() {
    const today = healthData?.today_row;
    if (!today) return;
    expandedScheduleRow = today.row;
    renderExpandedTab();
    requestAnimationFrame(() => {
      const target = document.querySelector(`[data-sched-row="${today.row}"]`) || document.querySelector(".sched-drawer");
      if (target) target.scrollIntoView({ block: "start" });
    });
  }

  function focusExerciseMove(moveName) {
    exFilter = "today";
    renderExpandedTab();
    const findCard = () => Array.from(document.querySelectorAll(".ex-visual-card")).find(
      (el) => el.dataset.moveName === moveName
    );
    let card = findCard();
    if (!card) {
      exFilter = "all";
      renderExpandedTab();
      card = findCard();
    }
    if (card) {
      card.classList.add("is-focus");
      requestAnimationFrame(() => card.scrollIntoView({ block: "center" }));
      setTimeout(() => card.classList.remove("is-focus"), 1400);
    }
  }

  window.triggerSmoothMode = (mode) => smoothSwitchMode(mode);

  const callStateAction = CardUI.stateActions(api, err => showToast(err.message || tr("操作失败", "Action failed")));

  document.getElementById("btn-refresh").addEventListener("click", () => api()?.refresh());
  document.getElementById("btn-mode").addEventListener("click", () => smoothSwitchMode());
  document.getElementById("btn-close").addEventListener("click", () => api()?.quit_app());
  document.getElementById("btn-theme").addEventListener("click", () =>
    callStateAction((a) => a.cycle_glass_theme())
  );
  document.getElementById("btn-lang").addEventListener("click", () =>
    callStateAction((a) => a.cycle_language())
  );
  const togglePrivacy = () => callStateAction(a => a.toggle_privacy_mask());
  document.getElementById("btn-privacy").addEventListener("click", togglePrivacy);
  document.getElementById("btn-open-excel").addEventListener("click", async () => {
    const res = await api()?.open_excel();
    if (res && !res.ok) showToast(res.error || tr("无法打开表格", "Failed to open workbook"));
  });

  document.getElementById("btn-compact-done").addEventListener("click", async () => {
    if (!healthData?.ok) { showToast(tr("表格未就绪，请先刷新", "Workbook not ready, refresh first")); return; }
    const row = healthData.today_row;
    if (!row) return;
    const res = await api()?.toggle_day_done(row.row, !row.done, healthData.file_version, row.raw_date_key);
    if (res && !res.ok) showToast(res.error || tr("保存失败", "Save failed"), 3500);
    else showToast(row.done ? tr("已取消今日完成", "Marked incomplete") : tr("今日训练已打卡 ✓", "Workout checked ✓"));
  });

  document.getElementById("compact-pelvic-row").addEventListener("click", async () => {
    if (!healthData?.ok) { showToast(tr("表格未就绪，请先刷新", "Workbook not ready, refresh first")); return; }
    const row = healthData.today_row;
    if (!row) return;
    const res = await api()?.step_pelvic_count(row.row, row.iso_date, 1, healthData.file_version, row.raw_date_key);
    if (res && !res.ok) showToast(res.error || tr("保存失败", "Save failed"), 3500);
  });

  document.querySelector(".compact-hero .hero-main")?.addEventListener("click", () => {
    expandToTab("schedule", openTodayScheduleDrawer);
  });
  document.getElementById("compact-plan-card")?.addEventListener("click", (e) => {
    const moveRow = e.target.closest(".c-move-row");
    if (moveRow?.dataset.moveName) {
      expandToTab("exercises", () => focusExerciseMove(moveRow.dataset.moveName));
    } else {
      expandToTab("schedule", openTodayScheduleDrawer);
    }
  });
  document.getElementById("compact-timer-card")?.addEventListener("click", (e) => {
    if (e.target.closest("button")) return;
    expandToTab("settings");
  });
  document.getElementById("compact-alerts-row")?.addEventListener("click", () => {
    const stats = healthData?.stats || {};
    const toSchedule = !!(stats.schedule_expiring || healthData?.upcoming_clinic);
    expandToTab(toSchedule ? "schedule" : "conditions");
  });

  document.getElementById("btn-compact-break").addEventListener("click", async () => {
    const t = trackerState.phase === "break_done"
      ? await api()?.start_next_session()
      : await api()?.start_break_now();
    if (t) window.onTrackerUpdate(t);
  });
  document.getElementById("btn-compact-reset").addEventListener("click", async () => {
    const skipping = ["reminding", "resting", "snoozed"].includes(trackerState.phase);
    const t = await api()?.reset_work_timer();
    if (t) window.onTrackerUpdate(t);
    showToast(
      skipping
        ? tr("已跳过休息，开始下一轮计时", "Break skipped · next cycle started")
        : tr("连续用电脑计时已重置", "Work timer reset")
    );
  });

  document.querySelectorAll("#exp-tab-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (activeTab === btn.dataset.tab) return;
      if (activeTab === "settings") api()?.stop_preview();
      editingBaseVersion = null;
      activeTab = btn.dataset.tab;
      editingScheduleRow = null;
      editingConditionRow = null;
      document.querySelectorAll("#exp-tab-group .seg-btn").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      renderExpandedTab();
    });
  });

  // ---- Context Menu ----
  function closeContextMenu() { ctxMenu.hidden = true; }
  shell.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    syncContextMenuLabels();
    ctxMenu.hidden = false;
    const mw = ctxMenu.offsetWidth || 192;
    const mh = ctxMenu.offsetHeight || 280;
    ctxMenu.style.left = `${Math.max(8, Math.min(e.clientX, window.innerWidth - mw - 8))}px`;
    ctxMenu.style.top = `${Math.max(8, Math.min(e.clientY, window.innerHeight - mh - 8))}px`;
  });
  document.addEventListener("mousedown", (e) => {
    if (!ctxMenu.hidden && !ctxMenu.contains(e.target)) closeContextMenu();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeContextMenu();
    if (e.key === "F5") { e.preventDefault(); api()?.refresh(); }
  });
  ctxMenu.addEventListener("click", async (e) => {
    const btn = e.target.closest(".ctx-item");
    if (!btn?.dataset.action) return;
    const act = btn.dataset.action;
    closeContextMenu();
    const a = api();
    if (!a) return;
    if (act === "refresh") a.refresh();
    else if (act === "toggle-mode") smoothSwitchMode();
    else if (act === "start-break") {
      const t = trackerState.phase === "break_done"
        ? await a.start_next_session()
        : await a.start_break_now();
      if (t) window.onTrackerUpdate(t);
    }
    else if (act === "preview-popup") a.preview_reminder();
    else if (act === "reset-timer") {
      const skipping = ["reminding", "resting", "snoozed"].includes(trackerState.phase);
      const t = await a.reset_work_timer();
      if (t) window.onTrackerUpdate(t);
      showToast(skipping ? tr("已跳过休息，开始下一轮计时", "Break skipped · next cycle started") : tr("计时已重置", "Timer reset"));
    }
    else if (act === "toggle-reminder") callStateAction((x) => x.toggle_reminder_enabled());
    else if (act === "toggle-privacy" && hostState.mode === "expanded") togglePrivacy();
    else if (act === "cycle-lang") callStateAction((x) => x.cycle_language());
    else if (act === "open-excel") {
      const result = await a.open_excel();
      if (!result?.ok) showToast(result?.error || tr("无法打开 Excel", "Cannot open Excel"));
    }
    else if (act === "toggle-sound" || act === "toggle-bgm") {
      callStateAction(x => x.toggle_audio(act.slice(7) + "_enabled"));
    }
    else if (act === "reset-geo") callStateAction((x) => x.reset_geometry());
    else if (act === "toggle-autostart") callStateAction((x) => x.toggle_autostart());
    else if (act === "quit") a.quit_app();
  });

  const themePicker = document.getElementById("ctx-theme-val");
  themePicker.addEventListener("change", () => {
    closeContextMenu();
    const theme = themePicker.value;
    callStateAction(a => a.set_glass_theme(theme));
  });

  function syncContextMenuLabels() {
    const breakMin = hostState.break_minutes || 5;
    for (const [key, label] of audioOptions()) {
      document.getElementById("ctx-lbl-" + key).textContent = label;
      document.getElementById("ctx-chk-" + key).textContent = hostState[key + "_enabled"] ? "✓" : "";
    }
    const start = ctxMenu.querySelector('[data-action="start-break"]');
    start.disabled = !hostState.reminder_enabled || trackerState.phase === "resting";
    document.getElementById("ctx-lbl-refresh").textContent = tr("刷新表格与壁纸", "Refresh Plan & Wallpaper");
    document.getElementById("ctx-mode-text").textContent =
      hostState.mode === "expanded" ? tr("收起为紧凑模式", "Collapse to Compact") : tr("展开详细视图", "Expand Detailed View");
    document.getElementById("ctx-start-break-text").textContent =
      !hostState.reminder_enabled ? tr("提醒已暂停", "Reminders Paused")
        : trackerState.phase === "resting" ? tr("休息中", "Break in progress")
        : trackerState.phase === "break_done"
        ? tr("坐回来 · 开始下一轮计时", "Back at Desk · Resume Timer")
        : tr(`立即站起来休息 ${breakMin} 分钟`, `Start ${breakMin}m Stand-Up Break`);
    document.getElementById("ctx-lbl-preview").textContent = tr("预览置顶提醒条", "Preview Break Popup");
    document.getElementById("ctx-lbl-reset-timer").textContent =
      ["reminding", "resting", "snoozed"].includes(trackerState.phase)
        ? tr("跳过休息 · 直接下一轮", "Skip Break · Start Next")
        : tr("重置连续用电脑计时", "Reset Work Timer");
    document.getElementById("ctx-lbl-rem").textContent = tr("开启久坐起身提醒", "Stand-Up Reminder");
    document.getElementById("ctx-lbl-priv").textContent = tr("隐私遮罩", "Privacy Mask");
    document.getElementById("ctx-lbl-theme").textContent = tr("玻璃主题", "Glass Theme");
    document.getElementById("ctx-lbl-lang").textContent = tr("语言 / Language", "Language / 语言");
    document.getElementById("ctx-lang-val").textContent = isEn() ? "EN" : "中文";
    document.getElementById("ctx-lbl-excel").textContent = tr("打开 Excel 原表", "Open Excel Workbook");
    document.getElementById("ctx-lbl-geo").textContent = tr("重置位置与尺寸", "Reset Position & Size");
    document.getElementById("ctx-lbl-auto").textContent = tr("开机自动启动", "Launch at Startup");
    const quitLabel = hostState.unified ? tr("退出 Desk Widgets", "Quit Desk Widgets") : tr("退出小组件", "Quit Widget");
    document.getElementById("ctx-lbl-quit").textContent = quitLabel;
    document.getElementById("btn-close").title = quitLabel;
    document.getElementById("ctx-chk-rem").textContent = hostState.reminder_enabled ? "✓" : "";
    document.getElementById("ctx-chk-priv").textContent = isEffectiveMasked() ? "✓" : "";
    document.getElementById("ctx-chk-auto").textContent = hostState.autostart ? "✓" : "";
    const themes = isEn()
      ? { dark: "Dark", light: "Light", clear: "Clear", auto: "Auto" }
      : { dark: "深色", light: "浅色", clear: "清透水滴", auto: "跟随系统" };
    for (const option of themePicker.options) {
      if (option.text !== themes[option.value]) option.text = themes[option.value];
    }
    themePicker.value = hostState.glass_theme;
  }

  function applyStaticI18n() {
    document.getElementById("brand-title").textContent = tr("每日运动", "Daily Health");
    document.getElementById("compact-timer-title").textContent = tr("久坐起身", "Stand-Up Timer");
    document.getElementById("btn-open-excel-label").textContent = tr("表格 ↗", "Excel ↗");
    document.getElementById("btn-lang-label").textContent = isEn() ? "中文" : "EN";
    const setTitle = (id, zh, en) => { const el = document.getElementById(id); if (el) el.title = tr(zh, en); };
    setTitle("btn-privacy", "展开态隐私遮罩开关（收起或重启自动重新遮罩）", "Toggle privacy mask (auto-relocks on collapse or restart)");
    setTitle("btn-open-excel", "用 Excel 打开原表", "Open Excel workbook");
    setTitle("btn-lang", "切换界面语言 (中文 / English)", "Switch language (EN / 中文)");
    setTitle("btn-theme", "切换深色 / 浅色 / 清透水滴", "Switch Dark / Light / Clear");
    setTitle("btn-refresh", "刷新表格与壁纸 (F5)", "Refresh workbook & wallpaper (F5)");
    setTitle("btn-mode", "展开 / 收起详细视图", "Expand / collapse view");
    setTitle("btn-compact-done", "点击打卡 / 取消完成", "Toggle workout completion");
    setTitle("compact-pelvic-row", "点击 +1（满目标自动清零）", "Click to increment (+1)");
    const tabMap = isEn()
      ? { schedule: "Schedule", exercises: "Exercises", conditions: "Body Notes", settings: "Settings" }
      : { schedule: "近期日程", exercises: "动作清单", conditions: "身体状况", settings: "提醒设置" };
    document.querySelectorAll("#exp-tab-group .seg-btn").forEach((b) => {
      b.textContent = tabMap[b.dataset.tab] || b.textContent;
    });
  }

  // ---- Apply State ----
  function applyState(forceFullTab = false) {
    syncContextMenuLabels();
    if (!CardUI.applyShell(hostState, isEffectiveMasked()) && !forceFullTab) {
      if (activeTab === "settings" && hostState.mode === "expanded") renderExpandedTab();
      renderTrackerOnly();
      return;
    }
    const privBtn = document.getElementById("btn-privacy");
    const privLbl = document.getElementById("btn-privacy-label");
    const masked = isEffectiveMasked();
    privBtn.classList.toggle("unlocked", !masked);
    privLbl.textContent = masked ? tr("隐私遮罩", "Privacy On") : tr("已显全部", "Unlocked");

    applyStaticI18n();
    renderData(forceFullTab);
  }

  // ---- Render Timer Everywhere ----
  function setText(el, val) { if (el && el.textContent !== val) el.textContent = val; }
  function setTitleAttr(el, val) { if (el && el.title !== val) el.title = val; }
  function setWidth(el, val) { if (el && el.style.width !== val) el.style.width = val; }
  function setClass(el, val) { if (el && el.className !== val) el.className = val; }

  function renderTrackerOnly() {
    const t = trackerState;
    const breakMin = t.break_minutes || hostState.break_minutes || 5;
    const dot = document.getElementById("status-dot");
    if (dot) dot.classList.toggle("reminding", t.phase === "reminding");

    const isPaused = !hostState.reminder_enabled || !t.enabled || t.phase === "paused";
    const isSkipPhase = t.phase === "reminding" || t.phase === "resting" || t.phase === "snoozed";
    const actionNeeded = !isPaused && (t.phase === "reminding" || t.phase === "resting" || t.phase === "break_done");

    if (hostState.mode !== "expanded") {
      const bigEl = document.getElementById("compact-timer-big");
      const capEl = document.getElementById("compact-timer-cap");
      const fill = document.getElementById("compact-timer-fill");
      const statusEl = document.getElementById("compact-timer-status");
      const timerCard = document.getElementById("compact-timer-card");
      const compactBreakBtn = document.getElementById("btn-compact-break");
      const compactResetBtn = document.getElementById("btn-compact-reset");
      if (timerCard) {
        timerCard.classList.toggle("action-needed", actionNeeded);
        setTitleAttr(timerCard, tr(
          `今日已起身休息 ${t.today_breaks || 0} 次 · 悬停可快速休息或跳过/重置`,
          `${t.today_breaks || 0} breaks today · hover for Break / Skip / Reset`
        ));
      }
      if (compactBreakBtn) {
        compactBreakBtn.disabled = isPaused || t.phase === "resting";
        compactBreakBtn.hidden = t.phase === "resting";
        if (t.phase === "break_done") {
          setText(compactBreakBtn, tr("继续", "Resume"));
          setTitleAttr(compactBreakBtn, tr("坐回来后点击开始下一轮计时", "Start next work session"));
        } else if (t.phase === "reminding") {
          setText(compactBreakBtn, tr("站起来", "Stand Up"));
          setTitleAttr(compactBreakBtn, tr("点击开始起身休息倒计时", "Start stand-up break"));
        } else {
          setText(compactBreakBtn, tr("休息", "Break"));
          setTitleAttr(compactBreakBtn, isPaused ? tr("请先开启提醒", "Enable reminders first") : tr("立即开始起身休息", "Start stand-up break now"));
        }
        compactBreakBtn.classList.toggle("accent", !isPaused && (t.phase === "reminding" || t.phase === "break_done"));
      }
      if (compactResetBtn) {
        compactResetBtn.hidden = isPaused || t.phase === "break_done";
        setText(compactResetBtn, isSkipPhase ? tr("跳过", "Skip") : tr("重置", "Reset"));
        setTitleAttr(compactResetBtn, isSkipPhase
          ? tr("跳过本次休息，直接开始下一轮计时", "Skip break and start next cycle")
          : tr("重置连续用电脑计时", "Reset active work timer"));
      }

      if (bigEl && capEl && fill && statusEl) {
        if (!t.enabled || t.phase === "paused") {
          setText(bigEl, tr("已暂停", "Paused"));
          setText(capEl, "");
          setWidth(fill, "0%");
          setClass(fill, "timer-fill");
          setText(statusEl, tr("右键开启", "Off"));
        } else if (t.phase === "resting") {
          setText(bigEl, fmtMMSS(t.remaining_rest_sec));
          setText(capEl, `/ ${fmtMMSS(t.break_sec)}`);
          setWidth(fill, `${Math.max(4, t.rest_progress_pct)}%`);
          setClass(fill, "timer-fill rest");
          setText(statusEl, tr("站立休息中", "Standing"));
        } else if (t.phase === "reminding") {
          setText(bigEl, fmtMMSS(t.work_sec));
          setText(capEl, tr("已到点", "Due"));
          setWidth(fill, "100%");
          setClass(fill, "timer-fill warn");
          setText(statusEl, tr(`站起来 ${breakMin} 分钟`, `Stand ${breakMin}m`));
        } else if (t.phase === "snoozed") {
          setText(bigEl, fmtMMSS(t.remaining_snooze_sec));
          setText(capEl, tr("延后中", "Snoozed"));
          setWidth(fill, "100%");
          setClass(fill, "timer-fill warn");
          setText(statusEl, tr("延后倒计时", "Snoozed"));
        } else if (t.phase === "break_done") {
          setText(bigEl, tr("已歇满 ✓", "Rested ✓"));
          setText(capEl, "");
          setWidth(fill, "100%");
          setClass(fill, "timer-fill rest");
          setText(statusEl, tr("点继续重计", "Click Resume"));
        } else {
          setText(bigEl, fmtMMSS(t.active_sec));
          setText(capEl, `/ ${fmtMMSS(t.work_sec)}`);
          setWidth(fill, `${Math.min(100, t.progress_pct)}%`);
          setClass(fill, t.progress_pct >= 85 ? "timer-fill warn" : "timer-fill");
          if (t.note) {
            setText(statusEl, tr("已重新计时", "Reset"));
          } else if (t.is_idle_paused) {
            setText(statusEl, tr("离座暂停", "Away"));
          } else {
            const leftMin = Math.max(1, Math.ceil(t.remaining_work_sec / 60));
            setText(statusEl, tr(`${leftMin} 分钟后`, `in ${leftMin}m`));
          }
        }
      }
      return;
    }

    const expMain = document.getElementById("exp-timer-main");
    const expUnit = document.getElementById("exp-timer-unit");
    const expSub = document.getElementById("exp-timer-sub");
    const expFill = document.getElementById("exp-timer-fill");
    const expBreakBtn = document.getElementById("exp-btn-break");
    const expResetBtn = document.getElementById("exp-btn-reset");
    if (expBreakBtn) {
      expBreakBtn.closest(".exp-kpi").classList.toggle("action-needed", actionNeeded);
      expBreakBtn.disabled = isPaused || t.phase === "resting";
      setTitleAttr(expBreakBtn, isPaused ? tr("请先开启提醒", "Enable reminders first") : "");
      expBreakBtn.hidden = t.phase === "resting";
      if (t.phase === "break_done") setText(expBreakBtn, tr("继续", "Resume"));
      else if (t.phase === "reminding") setText(expBreakBtn, tr("站起来", "Stand Up"));
      else setText(expBreakBtn, tr("休息", "Break"));
      expBreakBtn.classList.toggle("accent", !isPaused && (t.phase === "reminding" || t.phase === "break_done"));
    }
    if (expResetBtn) {
      setText(expResetBtn, isSkipPhase ? tr("跳过休息", "Skip Break") : tr("重置", "Reset"));
      expResetBtn.hidden = isPaused || t.phase === "break_done";
    }
    if (expMain && expUnit && expSub && expFill) {
      if (!t.enabled || t.phase === "paused") {
        setText(expMain, tr("已暂停", "Paused"));
        setText(expUnit, "");
        setText(expSub, tr("可在提醒设置中开启", "Enable in Settings"));
        setWidth(expFill, "0%");
        setClass(expFill, "timer-fill");
      } else if (t.phase === "resting") {
        setText(expMain, fmtMMSS(t.remaining_rest_sec));
        setText(expUnit, `/ ${fmtMMSS(t.break_sec)}`);
        setText(expSub, tr(`站立休息中 · 已休 ${t.today_breaks || 0} 次`, `Standing · ${t.today_breaks || 0} done`));
        setWidth(expFill, `${Math.max(4, t.rest_progress_pct)}%`);
        setClass(expFill, "timer-fill rest");
      } else if (t.phase === "reminding") {
        setText(expMain, fmtMMSS(t.work_sec));
        setText(expUnit, tr("已到点", "Due"));
        setText(expSub, tr(`点「站起来」休息 ${breakMin} 分钟`, `Click Stand Up (${breakMin}m)`));
        setWidth(expFill, "100%");
        setClass(expFill, "timer-fill warn");
      } else if (t.phase === "snoozed") {
        setText(expMain, fmtMMSS(t.remaining_snooze_sec));
        setText(expUnit, tr("延后中", "Snoozed"));
        setText(expSub, tr(`今日已休 ${t.today_breaks || 0} 次`, `${t.today_breaks || 0} breaks today`));
        setWidth(expFill, "100%");
        setClass(expFill, "timer-fill warn");
      } else if (t.phase === "break_done") {
        setText(expMain, tr("已歇满 ✓", "Rested ✓"));
        setText(expUnit, "");
        setText(expSub, tr(
          `今日已休 ${t.today_breaks || 0} 次 · 坐回来点继续`,
          `${t.today_breaks || 0} breaks · click Resume`
        ));
        setWidth(expFill, "100%");
        setClass(expFill, "timer-fill rest");
      } else {
        setText(expMain, fmtMMSS(t.active_sec));
        setText(expUnit, `/ ${fmtMMSS(t.work_sec)}`);
        setText(expSub, t.is_idle_paused
          ? tr(`离座暂停 · 休 ${t.today_breaks || 0} 次`, `Away · ${t.today_breaks || 0} breaks`)
          : tr(
              `${Math.max(1, Math.ceil(t.remaining_work_sec / 60))} 分钟后 · 休 ${t.today_breaks || 0} 次`,
              `in ${Math.max(1, Math.ceil(t.remaining_work_sec / 60))}m · ${t.today_breaks || 0} breaks`
            ));
        setWidth(expFill, `${Math.min(100, t.progress_pct)}%`);
        setClass(expFill, t.progress_pct >= 85 ? "timer-fill warn" : "timer-fill");
      }
    }
  }

  function renderData(forceFullTab = true) {
    if (!healthData) {
      if (hostState.mode === "expanded") renderExpandedTab();
      return;
    }
    const today = healthData.today_row;
    const datePill = document.getElementById("date-pill");
    if (hostState.mode === "expanded") {
      datePill.textContent = today
        ? `${today.date} ${fmtWeekday(today.weekday)}`
        : (healthData.today_mmdd || "--");
      renderExpanded(forceFullTab);
    } else {
      datePill.textContent = "";
      renderCompact();
      syncDiagramAnimations();
    }
    renderTrackerOnly();
  }

  function shortCompactPlan(title) {
    if (!title) return tr("未安排", "Unplanned");
    // Strip parenthetical subtitle in compact mode so hero stays clean and bold (full text in tooltip/expanded)
    const stripped = title.replace(/[（(][^）)]*[）)]/g, "").trim();
    return stripped || title;
  }

  function renderCompactPlanCard(today) {
    const planCard = document.getElementById("compact-plan-card");
    const planSub = document.getElementById("compact-plan-sub");
    const planDur = document.getElementById("compact-plan-dur");
    const planBody = document.getElementById("compact-plan-body");
    if (!planCard || !planSub || !planDur || !planBody) return;

    const planSens = today ? (today.plan_sensitive ?? today.any_sensitive) : true;
    if (!today || planSens) {
      planCard.hidden = true;
      planCard.title = "";
      planBody.replaceChildren();
      return;
    }

    const exGroup = (today.ex_group || "").trim();
    let groupObj = null;
    let moves = [];
    if (exGroup) {
      for (const grp of healthData.exercises || []) {
        if (grp.sensitive) continue;
        if ((grp.title || "").includes(exGroup)) {
          const safeItems = (grp.items || []).filter((it) => !it.sensitive);
          if (safeItems.length) {
            groupObj = grp;
            moves = safeItems;
            break;
          }
        }
      }
    }

    const safeDetail = !today.detail_sensitive ? String(today.detail || "").trim() : "";
    const durText = fmtDur(today.duration_masked || "");
    planDur.textContent = durText;
    planCard.title = safeDetail;

    if (moves.length) {
      const m = String(groupObj.title || "").match(/[（(]([^）)]+)[）)]/);
      const focus = !isEn() && m ? m[1] : "";
      planSub.textContent = focus
        ? `${focus} · ${moves.length} 项`
        : tr(`今日动作 · ${moves.length} 项`, `Today · ${moves.length} moves`);
      planBody.innerHTML = moves
        .map((it) => {
          const cue = String(it.cue || "").trim();
          return `
            <div class="c-move-row" data-move-name="${escapeHtml(it.name)}" title="${escapeHtml(cue || it.name)}">
              <div class="c-move-top">
                <span class="c-move-name">${escapeHtml(it.name)}</span>
                <span class="c-move-spec">${escapeHtml(it.spec || "")}</span>
              </div>
              ${cue ? `<div class="c-move-cue">${escapeHtml(cue)}</div>` : ""}
            </div>
          `;
        })
        .join("");
      planCard.hidden = false;
      return;
    }

    if (safeDetail) {
      planSub.textContent = tr("今日安排", "Today's Plan");
      planBody.innerHTML = `<div class="c-plan-detail">${escapeHtml(safeDetail)}</div>`;
      planCard.hidden = false;
      return;
    }

    planCard.hidden = true;
    planBody.replaceChildren();
  }

  function renderCompact() {
    // Compact mode ALWAYS enforces strict masking and calm minimalist density
    const titleEl = document.getElementById("compact-plan-title");
    const doneBtn = document.getElementById("btn-compact-done");
    const doneIco = document.getElementById("compact-done-icon");
    const doneTxt = document.getElementById("compact-done-text");
    const pLabel = document.getElementById("compact-pelvic-label");
    const pVal = document.getElementById("compact-pelvic-val");
    const pSegs = document.getElementById("compact-pelvic-segs");
    const alertsWrap = document.getElementById("compact-alerts-row");

    document.getElementById("compact-pelvic-row").setAttribute("aria-disabled", String(!healthData.today_row));
    if (!healthData.ok) {
      renderCompactPlanCard(null);
      titleEl.textContent = tr("读取失败", "Load Error");
      titleEl.title = healthData.error || "";
      doneBtn.disabled = true;
      doneBtn.classList.remove("done");
      doneIco.textContent = "!";
      doneTxt.textContent = tr("异常", "Error");
      pLabel.textContent = tr("日常放松", "Stretch");
      pSegs.style.gridTemplateColumns = "";
      pVal.textContent = "--";
      pSegs.innerHTML = `<span class="p-seg"></span><span class="p-seg"></span><span class="p-seg"></span>`;
      alertsWrap.innerHTML = `
        <div class="note-row-left"><span class="dot" style="background:var(--c-red)"></span><span>${tr("表格异常", "Workbook Error")}</span></div>
        <div class="note-row-right">${tr("点右上角刷新重试", "Click refresh")}</div>
      `;
      return;
    }

    doneBtn.disabled = !healthData.today_row;
    const today = healthData.today_row;
    if (today) {
      const fullPlan = today.plan_masked || tr("未安排", "Unplanned");
      titleEl.textContent = localizePlanShort(fullPlan);
      const safeDetail = !today.detail_sensitive ? today.detail : "";
      titleEl.title = safeDetail ? `${fullPlan} · ${safeDetail}` : fullPlan;

      doneBtn.classList.toggle("done", !!today.done);
      doneIco.textContent = today.done ? "✓" : "○";
      doneTxt.textContent = today.done ? tr("已完成", "Done") : tr("打卡", "Check");
    } else {
      titleEl.textContent = tr("今日无课", "No Plan");
      titleEl.title = tr("展开可查看完整表格或续排下一周期", "Expand to review or plan next cycle");
      doneBtn.classList.remove("done");
      doneIco.textContent = "○";
      doneTxt.textContent = tr("打卡", "Check");
    }
    renderCompactPlanCard(today);

    const count = today ? today.pelvic_count : 0;
    const target = Math.max(1, Math.min(10, today ? today.pelvic_target : 3));
    pLabel.textContent = tr("日常放松", "Stretch");
    pVal.textContent = `${count}/${target}`;
    pSegs.style.gridTemplateColumns = "repeat(" + target + ", 1fr)";
    pSegs.innerHTML = Array.from({ length: target }, (_, i) =>
      `<span class="p-seg ${i < count ? "filled" : ""}"></span>`
    ).join("");

    // Mode A schedule-expiry hint + privacy-safe appointment row
    const stats = healthData.stats || {};
    const clinic = healthData.upcoming_clinic;
    if (stats.schedule_expiring) {
      const dRem = Number(stats.days_remaining || 0);
      const label = dRem <= 0 ? tr("课表已到期", "Plan Ended") : tr("课表将到期", "Plan Ending");
      const right = dRem <= 0 ? tr("请排下一期", "Plan next") : tr(`剩 ${dRem} 天`, `${dRem}d left`);
      alertsWrap.innerHTML = `
        <div class="note-row-left" title="${tr("当前周期课表即将结束，建议复盘并规划下一周期", "Current schedule cycle is ending soon")}">
          <span class="dot" style="background:var(--c-orange)"></span>
          <span>${label}</span>
        </div>
        <div class="note-row-right">${right}</div>
      `;
    } else if (clinic) {
      alertsWrap.innerHTML = `
        <div class="note-row-left">
          <span class="dot" style="background:var(--c-blue)"></span>
          <span>${tr("下次预约", "Next Appt")}</span>
        </div>
        <div class="note-row-right">${escapeHtml(clinic.date)}</div>
      `;
    } else {
      alertsWrap.innerHTML = `
        <div class="note-row-left">
          <span class="dot" style="background:var(--c-green)"></span>
          <span>${tr("活动提醒", "On Track")}</span>
        </div>
        <div class="note-row-right">${tr("按计划推进", "Follow plan")}</div>
      `;
    }
  }

  function renderExpanded(forceFullTab = true) {
    const masked = isEffectiveMasked();
    const kpiGrid = document.getElementById("expanded-kpis");
    if (!healthData?.ok) {
      kpiGrid.innerHTML = `
        <div class="glass-inset exp-kpi" style="grid-column: 1 / -1;">
          <div class="exp-kpi-lbl"><span class="dot" style="background:var(--c-red)"></span>${tr("Excel 数据读取失败", "Workbook Load Failed")}</div>
          <div class="exp-kpi-val" style="font-size:15px;">${escapeHtml(healthData.error || tr("请检查表格文件", "Check workbook file"))}</div>
          <div class="exp-kpi-sub">${tr("写回入口已自动锁定，请确认 daily_plan.xlsx 存在且未损坏后点击右上角刷新。", "Write-back is locked. Check that the Excel workbook exists and click Refresh.")}</div>
        </div>
      `;
      if (activeTab === "settings") renderExpandedTab();
      else if (forceFullTab || masked || !isUserEditing()) {
        editingScheduleRow = null;
        editingConditionRow = null;
        editingBaseVersion = null;
        document.getElementById("exp-tab-tools").innerHTML = "";
        document.getElementById("exp-tab-body").innerHTML =
          `<div class="masked-card"><span>${tr("无法读取", "Cannot read")} ${escapeHtml(healthData.excel_path || "daily_plan.xlsx")}</span></div>`;
      }
      return;
    }

    const today = healthData.today_row;
    const stats = healthData.stats || {};
    const clinic = healthData.upcoming_clinic;
    const fullToday = today ? (masked ? today.plan_masked : today.plan) : tr("今日无安排", "No workout planned");
    const shortToday = today ? localizePlanShort(fullToday) : tr("今日无课", "No Plan");
    const rawDur = today ? fmtDur(masked ? today.duration_masked : today.duration) : "";
    const durMeta = rawDur ? ` · ${rawDur}` : "";
    const pCount = today ? today.pelvic_count : 0;
    const pTarget = today ? today.pelvic_target : 3;
    const pLbl = masked ? tr("日常放松", "Stretch") : tr("核心放松", "Core Reset");
    const handAlert = localizeAlert((healthData.safe_alerts || [])[0]);
    let focusTitle, focusSub;
    if (stats.schedule_expiring) {
      const dRem = Number(stats.days_remaining || 0);
      focusTitle = dRem <= 0 ? tr("课表已到期", "Plan Ended") : tr(`课表剩 ${dRem} 天`, `${dRem}d Left`);
      focusSub = tr("建议复盘并续排下一周期", "Review & schedule next cycle");
    } else if (clinic) {
      focusTitle = tr(`预约 ${clinic.date}`, `Appt ${clinic.date}`);
      focusSub = masked ? tr("下次日程提醒", "Upcoming appointment") : clinic.plan;
    } else {
      focusTitle = handAlert ? handAlert.label : tr("状态平稳", "On Track");
      focusSub = handAlert ? handAlert.short : tr("按计划循序渐进", "Progress steadily");
    }

    kpiGrid.innerHTML = `
      <div class="glass-inset exp-kpi">
        <div class="exp-kpi-head">
          <span class="exp-kpi-lbl"><span class="dot" style="background:var(--c-green)"></span>${tr("今日计划", "Today")}${escapeHtml(durMeta)}</span>
          ${today ? `<button id="exp-btn-done" class="done-chip ${today.done ? "done" : ""}" style="padding:2px 9px;">${today.done ? tr("✓ 已完成", "✓ Done") : tr("○ 打卡", "○ Check")}</button>` : ""}
        </div>
        <div class="exp-kpi-val" title="${escapeHtml(fullToday)}">
          <span>${escapeHtml(shortToday)}</span>
        </div>
        <div class="exp-kpi-actions">
          <button id="exp-btn-pelvic" ${today ? "" : "disabled"} class="exp-text-btn" style="padding-left:0;">${escapeHtml(pLbl)} ${pCount}/${pTarget}</button>
          <span class="exp-kpi-sub">${tr("已完成", "Done")} ${stats.done_count || 0}/${stats.planned_workouts || 0}</span>
        </div>
      </div>

      <div class="glass-inset exp-kpi">
        <div class="exp-kpi-head">
          <span class="exp-kpi-lbl"><span class="dot" style="background:var(--c-blue)"></span>${tr("久坐起身", "Stand-Up")}</span>
          <button id="exp-btn-preview" class="exp-text-btn" title="${tr("预览置顶提醒条（不影响计时）", "Preview popup without changing timer")}">${tr("预览 ↗", "Preview ↗")}</button>
        </div>
        <div id="exp-timer-val" class="exp-kpi-val"><span id="exp-timer-main">--</span><span id="exp-timer-unit" class="exp-kpi-unit"></span></div>
        <div class="timer-track" style="height:5px;">
          <div id="exp-timer-fill" class="timer-fill" style="width:0%"></div>
        </div>
        <div class="exp-kpi-actions">
          <span id="exp-timer-sub" class="exp-kpi-sub"></span>
          <div class="exp-timer-btns">
            <button id="exp-btn-break" class="micro-pill">${tr("休息", "Break")}</button>
            <button id="exp-btn-reset" class="micro-pill">${tr("重置", "Reset")}</button>
          </div>
        </div>
      </div>

      <div class="glass-inset exp-kpi">
        <div class="exp-kpi-head">
          <span class="exp-kpi-lbl"><span class="dot" style="background:var(--c-orange)"></span>${tr("近期重点", "Focus")}</span>
        </div>
        <div class="exp-kpi-val" title="${escapeHtml(focusTitle)}"><span>${escapeHtml(focusTitle)}</span></div>
        <div class="exp-kpi-sub" title="${escapeHtml(focusSub)}">${escapeHtml(focusSub)}</div>
      </div>
    `;

    document.getElementById("exp-btn-done")?.addEventListener("click", async () => {
      if (!today) return;
      const res = await api()?.toggle_day_done(today.row, !today.done, healthData.file_version, today.raw_date_key);
      if (res && !res.ok) showToast(res.error || tr("保存失败", "Save failed"), 3500);
      else showToast(today.done ? tr("已取消完成", "Marked incomplete") : tr("已写回表格 ✓", "Saved to Excel ✓"));
    });
    document.getElementById("exp-btn-pelvic")?.addEventListener("click", async () => {
      if (!today) return;
      const res = await api()?.step_pelvic_count(today.row, today.iso_date, 1, healthData.file_version, today.raw_date_key);
      if (res && !res.ok) showToast(res.error || tr("保存失败", "Save failed"), 3500);
    });
    document.getElementById("exp-btn-preview")?.addEventListener("click", () => api()?.preview_reminder());
    document.getElementById("exp-btn-break")?.addEventListener("click", async () => {
      const t = trackerState.phase === "break_done"
        ? await api()?.start_next_session()
        : await api()?.start_break_now();
      if (t) window.onTrackerUpdate(t);
    });
    document.getElementById("exp-btn-reset")?.addEventListener("click", async () => {
      const skipping = ["reminding", "resting", "snoozed"].includes(trackerState.phase);
      const t = await api()?.reset_work_timer();
      if (t) window.onTrackerUpdate(t);
      showToast(
        skipping
          ? tr("已跳过休息，开始下一轮计时", "Break skipped · next cycle started")
          : tr("连续用电脑计时已重置", "Work timer reset")
      );
    });

    // Preserve active inline editor / settings inputs on background refresh
    if (forceFullTab || !isUserEditing()) {
      renderExpandedTab();
    }
  }

  const tabScroll = new Map();
  function renderExpandedTab() {
    const body = document.getElementById("exp-tab-body");
    const key = activeTab === "exercises" ? activeTab + exFilter : activeTab;
    if (body.dataset.tab) tabScroll.set(body.dataset.tab, body.scrollTop);
    body.dataset.tab = key;
    fillTab();
    body.scrollTop = tabScroll.get(key) || 0;
    syncDiagramAnimations();
  }

  // A delayed write must not close a different row opened in the meantime.
  async function saveEditor(button, save, success) {
    if (button.disabled) return;
    button.disabled = true;
    try {
      const result = await save();
      if (!result?.ok) {
        showToast(result?.error || tr("写回失败", "Write-back failed"), 3500);
        return;
      }
      if (button.isConnected) {
        editingScheduleRow = editingConditionRow = editingBaseVersion = null;
        // If the worker already delivered the result, only the editor needs closing.
        if (!result.data || result.data.data_seq <= lastDataSeq) renderExpandedTab();
      }
      if (result.data) window.onHealthData(result.data);
      showToast(success);
    } catch {
      showToast(tr("写回失败", "Write-back failed"), 3500);
    } finally {
      button.disabled = false;
    }
  }

  function fillTab() {
    const toolsWrap = document.getElementById("exp-tab-tools");
    const body = document.getElementById("exp-tab-body");
    if (!body) return;
    if (!healthData?.ok && activeTab !== "settings") {
      toolsWrap.replaceChildren();
      body.textContent = tr("表格未就绪，请先刷新", "Workbook not ready, refresh first");
      return;
    }
    const masked = isEffectiveMasked();

    if (activeTab === "schedule") {
      toolsWrap.innerHTML = "";
      const rows = healthData.schedule || [];
      body.innerHTML = rows
        .map((r) => {
          const title = masked ? localizeMaskedTitle(r.plan_masked) : r.plan;
          const durText = fmtDur(masked ? r.duration_masked : r.duration) || "—";
          const noteText =
            masked && r.note_sensitive
              ? tr("••••（隐私已遮罩）", "•••• (masked)")
              : (r.note || (masked && r.detail_sensitive ? tr("••••（隐私已遮罩）", "•••• (masked)") : r.detail));
          const canEdit = !masked || !r.any_sensitive;
          const isEditing = canEdit && editingScheduleRow === r.row;
          const isOpen = !isEditing && expandedScheduleRow === r.row;
          let html = `
            <div class="sched-row ${r.is_today ? "today" : ""} ${r.done ? "done" : ""} ${isOpen ? "is-open" : ""}" data-sched-row="${r.row}" title="${tr("点击展开当日运动清单与动作简图", "Click to view workout details & diagrams")}">
              <button class="chk-btn ${r.done ? "checked" : ""}" data-file-ver="${escapeHtml(healthData.file_version)}" data-done-row="${r.row}" data-done-val="${r.done ? "1" : "0"}" data-date-key="${escapeHtml(r.raw_date_key)}" title="${tr("勾选完成", "Toggle done")}">${r.done ? "✓" : ""}</button>
              <div class="sched-date">${escapeHtml(r.date)}<span class="wk">${escapeHtml(fmtWeekday(r.weekday))}</span></div>
              <div class="sched-plan" title="${escapeHtml(title)}">${escapeHtml(title)}</div>
              <div class="sched-dur">${escapeHtml(durText)}</div>
              <div class="sched-note" title="${escapeHtml(noteText)}">${escapeHtml(noteText)}</div>
              <div class="sched-row-end">
                <span class="sched-chevron" aria-hidden="true">▾</span>
                <button class="edit-icon-btn" data-edit-sched="${r.row}" data-sens="${r.any_sensitive ? "1" : "0"}" title="${canEdit ? tr("编辑此日安排并写回 Excel", "Edit row & save to Excel") : tr("私密行需先解锁隐私遮罩再编辑", "Unlock privacy mask to edit")}">${canEdit ? `<svg viewBox="0 0 16 16" width="12" height="12" fill="none"><path d="M11.2 2.8l2 2L5.5 12.5 3 13l.5-2.5 7.7-7.7z" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/></svg>` : `<svg viewBox="0 0 16 16" width="11" height="11" fill="none"><rect x="3.5" y="7" width="9" height="6.5" rx="1.6" stroke="currentColor" stroke-width="1.35"/><path d="M5.5 7V5.3a2.5 2.5 0 0 1 5 0V7" stroke="currentColor" stroke-width="1.35" stroke-linecap="round"/></svg>`}</button>
              </div>
            </div>
          `;
          if (isOpen) {
            const planSens = r.plan_sensitive ?? r.any_sensitive;
            if (masked && planSens) {
              html += `
                <div class="sched-drawer">
                  <div class="sched-drawer-muted">${tr("该日安排含隐私信息，点右上角“隐私遮罩”解锁后可查看完整内容", "Private schedule item — unlock Privacy above to view full details")}</div>
                </div>
              `;
            } else {
              const safeDetail = (!masked || !r.detail_sensitive) ? String(r.detail || "").trim() : "";
              const safeNote = (!masked || !r.note_sensitive) ? String(r.note || "").trim() : "";
              const moves = window.ExerciseDiagrams
                ? window.ExerciseDiagrams.resolveScheduleMoves(r, healthData.exercises, masked)
                : [];
              const metaParts = [title];
              if (durText && durText !== "—") metaParts.push(durText);
              metaParts.push(`${masked ? tr("日常放松", "Stretch") : tr("核心放松", "Core Reset")} ${r.pelvic_count}/${r.pelvic_target}`);
              const extraNote = safeNote && safeNote !== safeDetail
                ? `<div class="sched-drawer-note">${tr("备注：", "Note: ")}${escapeHtml(safeNote)}</div>`
                : (masked && r.note_sensitive
                  ? `<div class="sched-drawer-note muted">${tr("备注已隐私遮罩", "Note hidden by Privacy Mask")}</div>`
                  : "");
              const detailBlock = safeDetail
                ? `<div class="sched-drawer-detail">${escapeHtml(safeDetail)}</div>`
                : (!moves.length && !extraNote
                  ? `<div class="sched-drawer-muted">${tr("当日无附加训练要点", "No additional workout notes for this day")}</div>`
                  : "");
              const movesBlock = moves.length
                ? `<div class="ex-visual-grid">${moves.map(renderExerciseVisualCard).join("")}</div>`
                : "";
              html += `
                <div class="sched-drawer">
                  <div class="sched-drawer-meta">${escapeHtml(metaParts.join(" · "))}</div>
                  ${detailBlock}
                  ${extraNote}
                  ${movesBlock}
                </div>
              `;
            }
          }
          if (isEditing) {
            html += `
              <div class="inline-editor">
                <div class="editor-grid">
                  <div class="editor-field">
                    <label>${tr("训练内容", "Workout")} (${escapeHtml(r.date)} ${escapeHtml(fmtWeekday(r.weekday))})</label>
                    <input id="ed-plan" class="glass-input" value="${escapeHtml(r.plan)}" />
                  </div>
                  <div class="editor-field">
                    <label>${tr("时长", "Duration")}</label>
                    <input id="ed-dur" class="glass-input" value="${escapeHtml(r.duration)}" />
                  </div>
                </div>
                <div class="editor-field">
                  <label>${tr("备注", "Notes")}</label>
                  <input id="ed-note" class="glass-input" value="${escapeHtml(r.note)}" placeholder="${tr("记录实际状态、跳过原因等...", "Actual status, skip reason, notes...")}" />
                </div>
                <div class="editor-actions">
                  <label class="editor-chk">
                    <input id="ed-done" type="checkbox" ${r.done ? "checked" : ""} />
                    <span>${tr("标记为已完成（✓）", "Mark as completed (✓)")}</span>
                  </label>
                  <div class="btn-group">
                    <button id="ed-cancel" class="micro-pill">${tr("取消", "Cancel")}</button>
                    <button id="ed-save" class="primary-pill" data-date-key="${escapeHtml(r.raw_date_key)}">${tr("保存写回 Excel", "Save to Excel")}</button>
                  </div>
                </div>
              </div>
            `;
          }
          return html;
        })
        .join("");

      body.querySelectorAll("[data-sched-row]").forEach((rowEl) => {
        rowEl.addEventListener("click", (ev) => {
          if (ev.target.closest("button, input, textarea, select, label, a")) return;
          const row = Number(rowEl.dataset.schedRow);
          if (editingScheduleRow === row) return;
          const opening = expandedScheduleRow !== row;
          expandedScheduleRow = opening ? row : null;
          renderExpandedTab();
          if (opening) {
            requestAnimationFrame(() => {
              const drawer = body.querySelector(".sched-drawer");
              if (drawer) drawer.scrollIntoView({ block: "nearest" });
            });
          }
        });
      });
      body.querySelectorAll("[data-done-row]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const row = Number(btn.dataset.doneRow);
          const cur = btn.dataset.doneVal === "1";
          const dk = btn.dataset.dateKey;
          const res = await api()?.toggle_day_done(row, !cur, btn.dataset.fileVer, dk);
          if (res && !res.ok) showToast(res.error || tr("保存失败", "Save failed"), 3500);
          else showToast(!cur ? tr("已写回完成状态 ✓", "Saved as completed ✓") : tr("已取消完成", "Marked incomplete"));
        });
      });
      body.querySelectorAll("[data-edit-sched]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (masked && btn.dataset.sens === "1") {
            showToast(tr("该行含隐私信息，请先点右上角“隐私遮罩”解锁后再编辑", "Row contains masked notes — unlock Privacy first"));
            return;
          }
          const row = Number(btn.dataset.editSched);
          editingScheduleRow = editingScheduleRow === row ? null : row;
          if (editingScheduleRow !== null) expandedScheduleRow = null;
          editingBaseVersion = editingScheduleRow !== null ? healthData.file_version : null;
          renderExpandedTab();
        });
      });
      document.getElementById("ed-cancel")?.addEventListener("click", () => {
        editingScheduleRow = null;
        editingBaseVersion = null;
        renderExpandedTab();
      });
      document.getElementById("ed-save")?.addEventListener("click", async (ev) => {
        if (!healthData?.ok || !editingBaseVersion) {
          showToast(tr("表格未就绪，请先刷新后再保存", "Workbook not ready, refresh first"), 3200);
          return;
        }
        const dk = ev.currentTarget.dataset.dateKey;
        const plan = document.getElementById("ed-plan").value;
        if (!plan.trim().replace(/^✓+/, "").trim()) {
          showToast(tr("训练内容不能为空", "Workout is required"));
          return;
        }
        const dur = document.getElementById("ed-dur").value;
        const note = document.getElementById("ed-note").value;
        const done = document.getElementById("ed-done").checked;
        await saveEditor(ev.currentTarget, () => api()?.update_schedule_row(
          editingScheduleRow, plan, dur, note, done, editingBaseVersion, dk
        ), tr("已安全写回 Excel ✓", "Saved safely to Excel ✓"));
      });

      if (!schedulePositioned && editingScheduleRow === null) {
        const todayEl = body.querySelector(".sched-row.today");
        if (todayEl) schedulePositioned = true;
        if (todayEl) requestAnimationFrame(() => { if (todayEl.isConnected) todayEl.scrollIntoView({ block: "center" }); });
      }
      return;
    }

    if (activeTab === "exercises") {
      const todayGroup = healthData.today_row?.ex_group || "";
      const todayGroupLabel = todayGroup ? localizePlanShort(todayGroup) : "";
      const filters = [
        ["today", todayGroup ? tr(`今日(${todayGroup})`, `Today (${todayGroupLabel})`) : tr("全部", "All")],
        ["all", tr("全部动作", "All Moves")],
        ["avoid", tr("现在避免", "Avoid")],
      ];
      if (!toolsWrap.querySelector("[data-exf]")) {
        toolsWrap.innerHTML = `
          <div class="segmented">
            ${filters.map(([k]) => `<button class="seg-btn" data-exf="${k}"></button>`).join("")}
          </div>`;
        toolsWrap.querySelectorAll("[data-exf]").forEach(b => {
          b.addEventListener("click", () => {
            if (exFilter === b.dataset.exf) return;
            exFilter = b.dataset.exf;
            renderExpandedTab();
          });
        });
      }
      for (const [key, label] of filters) {
        const btn = toolsWrap.querySelector(`[data-exf="${key}"]`);
        setText(btn, label);
        btn.title = label;
        btn.classList.toggle("active", key === exFilter);
      }

      const parts = [];
      let hiddenExCount = 0;
      if (exFilter !== "avoid") {
        const todayMentionedNames = new Set(
          exFilter === "today" && window.ExerciseDiagrams && healthData.today_row
            ? window.ExerciseDiagrams.resolveScheduleMoves(healthData.today_row, healthData.exercises, masked).map((m) => m.name)
            : []
        );
        (healthData.exercises || []).forEach((g) => {
          if (masked && g.sensitive) { hiddenExCount += g.items.length; return; }
          const inTodayGroup = !todayGroup || g.title.includes(todayGroup);
          const visibleItems = g.items.filter((it) => {
            if (masked && it.sensitive) { hiddenExCount += 1; return false; }
            if (exFilter === "today" && todayGroup && !inTodayGroup) {
              return todayMentionedNames.has(it.name);
            }
            return true;
          });
          if (!visibleItems.length) return;
          parts.push(`
            <div class="group-block">
              <div class="group-title"><span class="dot" style="background:var(--c-blue)"></span>${escapeHtml(g.title)}</div>
              <div class="ex-visual-grid">
                ${visibleItems.map(renderExerciseVisualCard).join("")}
              </div>
            </div>
          `);
        });
      }
      if (exFilter === "all" || exFilter === "avoid" || exFilter === "today") {
        const avoids = (healthData.avoid_list || []).filter((it) => {
          if (masked && it.sensitive) { hiddenExCount += 1; return false; }
          return true;
        });
        if (avoids.length) {
          parts.push(`
            <div class="group-block">
              <div class="group-title"><span class="dot" style="background:var(--c-orange)"></span>${tr("现在避免", "Avoid For Now")}</div>
              ${avoids.map((it) => `
                <div class="ex-item avoid">
                  <div class="ex-name">${escapeHtml(it.name)}</div>
                  <div class="ex-spec">${escapeHtml(it.spec)}</div>
                  <div class="ex-cue">${escapeHtml(it.cue)}</div>
                </div>
              `).join("")}
            </div>
          `);
        }
      }
      if (masked && hiddenExCount > 0) {
        parts.push(`<div class="masked-card"><span>${tr(`另有 ${hiddenExCount} 项含隐私备注的动作已遮罩，解锁隐私遮罩可查看`, `${hiddenExCount} masked items hidden — unlock Privacy to view`)}</span></div>`);
      }
      body.innerHTML = parts.join("") || `<div class="masked-card">${tr("暂无匹配动作", "No matching exercises")}</div>`;
      return;
    }

    if (activeTab === "conditions") {
      toolsWrap.innerHTML = masked
        ? `<button id="btn-unlock-cond" class="micro-pill">${tr("解锁私密项", "Unlock Masked")}</button>`
        : `<button id="btn-lock-cond" class="micro-pill">${tr("重新遮罩", "Relock Mask")}</button>`;
      document.getElementById("btn-unlock-cond")?.addEventListener("click", togglePrivacy);
      document.getElementById("btn-lock-cond")?.addEventListener("click", togglePrivacy);

      const conds = healthData.conditions || [];
      const model = window.BodyMap
        ? window.BodyMap.buildBodyMapModel(conds, masked)
        : { regionMap: new Map(), rowMeta: new Map() };
      if (selectedBodyRegion && !model.regionMap.has(selectedBodyRegion)) {
        selectedBodyRegion = null;
      }

      const sections = new Map();
      let hiddenCount = 0;
      const selectedRows = selectedBodyRegion ? new Set(model.regionMap.get(selectedBodyRegion)?.rows || []) : null;
      conds.forEach((c) => {
        if (masked && c.sensitive) { hiddenCount += 1; return; }
        if (selectedRows && !selectedRows.has(c.row)) return;
        if (!sections.has(c.section)) sections.set(c.section, []);
        sections.get(c.section).push(c);
      });

      const listParts = [];
      for (const [sec, list] of sections.entries()) {
        listParts.push(`<div class="group-block"><div class="group-title">${escapeHtml(localizeSection(sec))}</div>`);
        list.forEach((c) => {
          const isEd = editingConditionRow === c.row;
          const meta = model.rowMeta.get(c.row) || { keys: [], severity: "info" };
          const regionText = window.BodyMap ? window.BodyMap.summarizeRegions(meta.keys, isEn()) : "";
          const keysAttr = meta.keys.join(",");
          const dotColor = meta.severity === "danger"
            ? "var(--c-red)"
            : (meta.severity === "warn" ? "var(--c-orange)" : "var(--c-blue)");
          listParts.push(`
            <div class="cond-card${meta.keys.length ? " has-regions" : ""}${selectedRows?.has(c.row) ? " is-linked" : ""}" data-cond-row="${c.row}" data-cond-regions="${escapeHtml(keysAttr)}">
              <div class="cond-head">
                <span class="cond-name-wrap">
                  ${meta.keys.length ? `<span class="dot" style="background:${dotColor}"></span>` : ""}
                  <span class="cond-name">${escapeHtml(c.name)}</span>
                </span>
                <div class="cond-head-right">
                  ${regionText ? `<span class="cond-region-tag tone-${meta.severity}">${escapeHtml(regionText)}</span>` : ""}
                  <button class="edit-icon-btn" data-edit-cond="${c.row}" title="${tr("更新身体状况并写回 Excel", "Edit note & save to Excel")}">✎</button>
                </div>
              </div>
              <div class="cond-status">${escapeHtml(c.status)}</div>
              <div class="cond-action">${escapeHtml(c.action)}</div>
            </div>
          `);
          if (isEd) {
            listParts.push(`
              <div class="inline-editor">
                <div class="editor-field">
                  <label>${tr("现在的情况", "Current Status")} (${escapeHtml(c.name)})</label>
                  <input id="ed-c-status" class="glass-input" value="${escapeHtml(c.status)}" />
                </div>
                <div class="editor-field">
                  <label>${tr("训练处理 / 待办", "Training Action / Next Step")}</label>
                  <input id="ed-c-action" class="glass-input" value="${escapeHtml(c.action)}" />
                </div>
                <div class="editor-actions">
                  <span></span>
                  <div class="btn-group">
                    <button id="ed-c-cancel" class="micro-pill">${tr("取消", "Cancel")}</button>
                    <button id="ed-c-save" class="primary-pill" data-cond-name="${escapeHtml(c.name)}">${tr("保存写回 Excel", "Save to Excel")}</button>
                  </div>
                </div>
              </div>
            `);
          }
        });
        listParts.push(`</div>`);
      }

      if (masked && hiddenCount > 0) {
        listParts.push(`
          <div class="masked-card">
            <span>${tr(`另有 ${hiddenCount} 条个人私密健康记录已自动遮罩（收起或重启后自动重新遮罩）`, `${hiddenCount} private health notes masked (auto-relocks on collapse or restart)`)}</span>
            <button id="btn-reveal-inline" class="micro-pill">${tr("显示全部", "Show All")}</button>
          </div>
        `);
      } else if (!masked && healthData.condition_footer) {
        listParts.push(`<div class="cond-card"><div class="cond-action">${escapeHtml(healthData.condition_footer)}</div></div>`);
      }

      const mapSvg = window.BodyMap
        ? window.BodyMap.renderBodyMapSvg(model, { isEn: isEn(), selectedRegion: selectedBodyRegion })
        : "";
      const selInfo = selectedBodyRegion && window.BodyMap?.REGIONS[selectedBodyRegion];
      const selLabel = selInfo ? (isEn() ? selInfo.en : selInfo.zh) : "";
      const markedCount = model.regionMap.size;
      const footerLeft = selLabel
        ? `<span class="bm-sel-chip">${escapeHtml(selLabel)}</span><button id="btn-bm-clear" class="micro-pill">${tr("查看全部", "Show All")}</button>`
        : `<span class="bm-leg"><span class="dot" style="background:var(--c-red)"></span>${tr("疼痛/发作", "Pain")}</span>
           <span class="bm-leg"><span class="dot" style="background:var(--c-orange)"></span>${tr("酸紧/体态", "Strain")}</span>`;
      const footerRight = selLabel
        ? ""
        : `<span class="bm-count">${markedCount ? tr(`已圈出 ${markedCount} 处`, `${markedCount} marked`) : tr("暂无标红部位", "All clear")}</span>`;

      body.innerHTML = `
        <div class="cond-layout">
          <div class="body-map-panel">
            <div id="body-map-stage" class="body-map-stage">${mapSvg}</div>
            <div class="bm-legend">
              <div class="bm-legend-left">${footerLeft}</div>
              ${footerRight}
            </div>
          </div>
          <div class="cond-list-pane">${listParts.join("")}</div>
        </div>
      `;

      const applyRegionHighlight = (keys) => {
        const hi = new Set(keys || []);
        if (selectedBodyRegion) hi.add(selectedBodyRegion);
        body.querySelectorAll(".bm-hotspot").forEach((el) => {
          const k = el.dataset.regionKey;
          el.classList.toggle("is-active", hi.has(k));
          el.classList.toggle("is-dim", hi.size > 0 && !hi.has(k));
        });
      };

      body.querySelectorAll(".bm-hotspot").forEach((el) => {
        const toggle = () => {
          const k = el.dataset.regionKey;
          selectedBodyRegion = selectedBodyRegion === k ? null : k;
          renderExpandedTab();
        };
        el.addEventListener("click", toggle);
        el.addEventListener("keydown", (ev) => {
          if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); toggle(); }
        });
      });
      document.getElementById("btn-bm-clear")?.addEventListener("click", () => {
        selectedBodyRegion = null;
        renderExpandedTab();
      });
      body.querySelectorAll(".cond-card[data-cond-regions]").forEach((card) => {
        const keys = (card.dataset.condRegions || "").split(",").filter(Boolean);
        if (!keys.length) return;
        card.addEventListener("mouseenter", () => applyRegionHighlight(keys));
        card.addEventListener("mouseleave", () => applyRegionHighlight([]));
      });

      document.getElementById("btn-reveal-inline")?.addEventListener("click", togglePrivacy);
      body.querySelectorAll("[data-edit-cond]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const row = Number(btn.dataset.editCond);
          editingConditionRow = editingConditionRow === row ? null : row;
          editingBaseVersion = editingConditionRow !== null ? healthData.file_version : null;
          renderExpandedTab();
        });
      });
      document.getElementById("ed-c-cancel")?.addEventListener("click", () => {
        editingConditionRow = null;
        editingBaseVersion = null;
        renderExpandedTab();
      });
      document.getElementById("ed-c-save")?.addEventListener("click", async (ev) => {
        if (!healthData?.ok || !editingBaseVersion) {
          showToast(tr("表格未就绪，请先刷新后再保存", "Workbook not ready, refresh first"), 3200);
          return;
        }
        const cname = ev.currentTarget.dataset.condName;
        const st = document.getElementById("ed-c-status").value;
        const act = document.getElementById("ed-c-action").value;
        await saveEditor(ev.currentTarget, () => api()?.update_condition_row(
          editingConditionRow, st, act, editingBaseVersion, cname
        ), tr("身体状况已写回 Excel ✓", "Body note saved to Excel ✓"));
      });
      return;
    }

    if (activeTab === "settings") {
      const focusId = document.activeElement?.id;
      const updateControls = () => {
        const setToggle = (id, enabled, on, off) => {
          const button = document.getElementById(id);
          setClass(button, enabled ? "green-pill" : "micro-pill");
          setText(button, enabled ? on : off);
        };
        setToggle("set-toggle-rem", hostState.reminder_enabled, tr("已开启", "Enabled"), tr("已暂停", "Paused"));
        setToggle("set-toggle-auto", hostState.autostart, tr("开机自启：开", "Autostart: On"), tr("开机自启：关", "Autostart: Off"));
        for (const [key] of audioOptions()) {
          setToggle("set-" + key, hostState[key + "_enabled"], tr("已开启", "On"), tr("已关闭", "Off"));
        }
        setText(document.getElementById("preview-bgm"),
          hostState.bgm_preview ? tr("停止 BGM", "Stop BGM") : tr("试听 BGM", "Test BGM"));
        const picker = document.getElementById("set-theme");
        if (picker.value !== hostState.glass_theme) picker.value = hostState.glass_theme;
        for (const key of ["work", "break", "snooze"]) {
          const input = document.getElementById("set-" + key + "-min");
          const value = intervalDraft[input.id] ?? hostState[key + "_minutes"];
          if (input.value !== String(value)) input.value = value;
        }
      };
      const current = document.getElementById("set-work-min");
      if (current?.dataset.language === hostState.language) return updateControls();
      toolsWrap.innerHTML = `<button id="btn-open-folder" class="micro-pill">${tr("打开数据文件夹", "Open Data Folder")}</button>`;
      document.getElementById("btn-open-folder")?.addEventListener("click", () => api()?.open_data_folder());

      body.innerHTML = `
        <div class="setting-row">
          <div>
            <div class="cond-name">${tr("久坐起身提醒", "Stand-Up Break Reminder")}</div>
            <div class="cond-action">${tr("监测 Windows 键鼠活跃度与锁屏状态，离座或锁屏满休息时长自动清零", "Tracks keyboard/mouse activity & lock screen; auto-resets when away for a full break")}</div>
          </div>
          <button id="set-toggle-rem"></button>
        </div>

        ${audioOptions().map(([key, label]) => `
          <div class="setting-row">
            <span class="cond-name">${label}</span>
            <div class="btn-group">
              <button class="micro-pill" id="preview-${key}">${key === "sound" ? tr("试听提示音", "Test Sound") : ""}</button>
              <button id="set-${key}"></button>
            </div>
          </div>`).join("")}

        <div class="setting-row">
          <label class="cond-name" for="set-theme">${tr("玻璃主题", "Glass Theme")}</label>
          <select class="theme-picker" id="set-theme"></select>
        </div>
        <div class="settings-grid">
          <div class="setting-card">
            <label for="set-work-min">${tr("连续用电脑（10–120 分钟）", "Active work (10–120 min)")}</label>
            <input id="set-work-min" class="glass-input" type="number" min="10" max="120" value="${hostState.work_minutes || 40}" />
          </div>
          <div class="setting-card">
            <label for="set-break-min">${tr("站立休息（1–30 分钟）", "Stand break (1–30 min)")}</label>
            <input id="set-break-min" class="glass-input" type="number" min="1" max="30" value="${hostState.break_minutes || 5}" />
          </div>
          <div class="setting-card">
            <label for="set-snooze-min">${tr("延后提醒（1–30 分钟）", "Snooze (1–30 min)")}</label>
            <input id="set-snooze-min" class="glass-input" type="number" min="1" max="30" value="${hostState.snooze_minutes || 10}" />
          </div>
        </div>

        <div class="setting-row">
          <div class="btn-group">
            <button id="set-save-intervals" class="primary-pill">${tr("保存时长设置", "Save Intervals")}</button>
            <button id="set-preview-popup" class="micro-pill">${tr("预览置顶提醒条", "Preview Popup")}</button>
          </div>
          <div class="btn-group">
            <button id="set-toggle-lang" class="micro-pill">${isEn() ? "Language: EN" : "语言：中文"}</button>
            <button id="set-toggle-auto"></button>
          </div>
        </div>
      `;

      const picker = document.getElementById("set-theme");
      for (const option of themePicker.options) picker.add(option.cloneNode(true));
      picker.addEventListener("change", () => {
        const theme = picker.value;
        callStateAction(a => a.set_glass_theme(theme));
      });
      document.getElementById("set-work-min").dataset.language = hostState.language;
      updateControls();
      for (const input of body.querySelectorAll('input[type="number"]')) {
        input.addEventListener("input", () => { intervalDraft[input.id] = input.value; });
        if (input.id === focusId) input.focus({ preventScroll: true });
      }
      for (const [key] of audioOptions()) {
        document.getElementById("set-" + key).onclick = () =>
          callStateAction(a => a.toggle_audio(key + "_enabled"));
      }
      document.getElementById("preview-sound").onclick = () => api()?.preview_sound();
      const preview = document.getElementById("preview-bgm");
      preview.disabled = trackerState.phase === "resting";
      preview.onclick = () => callStateAction(a => a.preview_bgm());
      document.getElementById("set-toggle-rem")?.addEventListener("click", async () => {
        await callStateAction((a) => a.toggle_reminder_enabled());
      });
      document.getElementById("set-toggle-lang")?.addEventListener("click", async () => {
        await callStateAction((a) => a.cycle_language());
      });
      document.getElementById("set-toggle-auto")?.addEventListener("click", async () => {
        await callStateAction((a) => a.toggle_autostart());
      });
      document.getElementById("set-preview-popup")?.addEventListener("click", () =>
        api()?.preview_reminder()
      );
      document.getElementById("set-save-intervals")?.addEventListener("click", async () => {
        const w = Math.round(Number(document.getElementById("set-work-min").value));
        const b = Math.round(Number(document.getElementById("set-break-min").value));
        const s = Math.round(Number(document.getElementById("set-snooze-min").value));
        if (!Number.isFinite(w) || w < 10 || w > 120 || !Number.isFinite(b) || b < 1 || b > 30 || !Number.isFinite(s) || s < 1 || s > 30) {
          showToast(tr("请输入有效范围：工作 10–120 分，休息/延后 1–30 分", "Valid range: work 10–120m, break/snooze 1–30m"), 3200);
          return;
        }
        const submitted = { ...intervalDraft };
        const st = await callStateAction((a) => a.update_reminder_intervals(w, b, s));
        if (st) {
          for (const [key, value] of Object.entries(submitted)) {
            if (intervalDraft[key] === value) delete intervalDraft[key];
          }
          showToast(tr(`已保存：每 ${st.work_minutes} 分钟提醒站立 ${st.break_minutes} 分钟`, `Saved: ${st.work_minutes}m work -> ${st.break_minutes}m break`));
          if (activeTab === "settings") renderExpandedTab();
        }
      });
    }
  }

  // ---- Host Callbacks ----
  window.onHostError = showToast;
  window.onWallpaperSync = (wp) => applyWallpaperSync(wp);
  window.onHostState = (state) => {
    if (!state) return;
    if (isModeMorphing) {
      if (!pendingHostState || Number(state.state_seq || 0) >= Number(pendingHostState.state_seq || 0)) {
        pendingHostState = state;
      }
      return;
    }
    const m = mergeHostState(state);
    if (m.updated) applyState(m.relocked);
  };
  window.onHealthData = (data) => {
    if (!data || (data.data_seq && data.data_seq <= Math.max(lastDataSeq, pendingHealthData?.data_seq || 0))) return;
    if (isModeMorphing) { pendingHealthData = data; return; }
    if (isEffectiveMasked() && data.privacy_mask === false) return;
    lastDataSeq = data.data_seq || lastDataSeq;
    const changed = healthData && data.file_version && healthData.file_version && data.file_version !== healthData.file_version;
    healthData = data;
    if (changed && isUserEditing() && (editingScheduleRow !== null || editingConditionRow !== null)) {
      showToast(tr("原表已更新，保存时如冲突请取消后重试", "Workbook changed externally; cancel and reopen if save conflicts"), 3000);
    }
    renderData(false);
  };
  window.onTrackerUpdate = (t) => {
    if (!t || (t.tracker_seq && t.tracker_seq <= trackerState.tracker_seq)) return;
    trackerState = Object.assign({}, trackerState, t);
    if (!ctxMenu.hidden) syncContextMenuLabels();
    const preview = document.getElementById("preview-bgm");
    if (preview) preview.disabled = trackerState.phase === "resting";
    renderTrackerOnly();
  };

  async function bootstrap() {
    const a = api();
    if (!a) return;
    try {
      const payload = await a.get_initial_payload();
      if (payload?.state) mergeHostState(payload.state);
      if (payload?.data) window.onHealthData(payload.data);
      if (payload?.tracker) window.onTrackerUpdate(payload.tracker);
      applyState(true);
    } catch (err) {
      console.error("Bootstrap error:", err);
    }
  }

  if (window.pywebview && window.pywebview.api) bootstrap();
  else window.addEventListener("pywebviewready", bootstrap);
})();
