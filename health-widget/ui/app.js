(() => {
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  const shell = document.getElementById("glass-shell");
  const wpLayer = document.getElementById("glass-wallpaper");
  const ctxMenu = document.getElementById("ctx-menu");
  const toastBar = document.getElementById("toast-bar");

  let loadedWpVer = -1;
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
    privacy_mask: true,
    reminder_enabled: true,
    work_minutes: 40,
    break_minutes: 5,
    snooze_minutes: 10,
    autostart: false,
    refreshing: false,
  };
  let healthData = null;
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
  let editingScheduleRow = null;
  let editingConditionRow = null;
  let editingBaseVersion = null;
  let exFilter = "today";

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
      (editingScheduleRow !== null || editingConditionRow !== null || activeTab === "settings")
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
    if (seq > 0 && seq < lastAppliedStateSeq) return { updated: false, relocked: false };
    const wasMasked = isEffectiveMasked();
    if (seq > 0) lastAppliedStateSeq = seq;
    hostState = Object.assign({}, hostState, incoming);
    if (hostState.mode !== "expanded") {
      hostState.privacy_mask = true;
    }
    const nowMasked = isEffectiveMasked();
    const relocked = !wasMasked && nowMasked;
    if (relocked) {
      editingScheduleRow = null;
      editingConditionRow = null;
      editingBaseVersion = null;
    }
    return { updated: true, relocked };
  }

  function applyWallpaperSync(wp) {
    if (!wp) return;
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

  // ---- Dynamic Specular Sheen ----
  shell.addEventListener("pointermove", (e) => {
    const rect = shell.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / Math.max(rect.width, 1)) * 100;
    const y = ((e.clientY - rect.top) / Math.max(rect.height, 1)) * 100;
    shell.style.setProperty("--mx", `${x.toFixed(1)}%`);
    shell.style.setProperty("--my", `${y.toFixed(1)}%`);
    shell.style.setProperty("--sheen-opacity", "1");
  });
  shell.addEventListener("pointerleave", () => {
    shell.style.setProperty("--sheen-opacity", "0");
  });

  // ---- Smooth Pointer-Capture Move & 8-Direction Resize ----
  let pointerOpSeq = 0;
  let activePointer = null;
  let stepInFlight = false;
  let stepQueued = false;

  async function pumpPointerStep() {
    if (stepInFlight || !activePointer || !activePointer.started) return;
    const mySeq = activePointer.seq;
    stepInFlight = true;
    try {
      const a = api();
      if (a) {
        const wp = await a.step_pointer_op();
        if (wp && typeof wp === "object" && activePointer && activePointer.seq === mySeq) {
          applyWallpaperSync(wp);
        }
      }
    } catch (_) {
    } finally {
      stepInFlight = false;
      if (stepQueued && activePointer && activePointer.seq === mySeq && activePointer.started) {
        stepQueued = false;
        requestAnimationFrame(pumpPointerStep);
      }
    }
  }

  async function engagePointerOp(op) {
    const a = api();
    if (!a || !activePointer || activePointer.seq !== op.seq || op.started) return;
    op.started = true;
    try {
      const ok = await a.begin_pointer_op(op.edge, op.seq);
      if (!activePointer || activePointer.seq !== op.seq) {
        if (ok) await a.end_pointer_op(op.seq);
        return;
      }
      if (!ok) { activePointer = null; return; }
      if (stepQueued) {
        stepQueued = false;
        requestAnimationFrame(pumpPointerStep);
      }
    } catch (_) {
      if (activePointer && activePointer.seq === op.seq) activePointer = null;
    }
  }

  async function finishPointerOp() {
    if (!activePointer) return;
    const op = activePointer;
    activePointer = null;
    stepQueued = false;
    try {
      if (op.el.hasPointerCapture(op.pointerId)) op.el.releasePointerCapture(op.pointerId);
    } catch (_) {}
    if (op.started) {
      const a = api();
      if (a) {
        try { await a.end_pointer_op(op.seq); } catch (_) {}
      }
    }
  }

  function onPointerDownOp(el, edge, e, requireThreshold) {
    if (e.button !== 0 || isModeMorphing) return;
    e.preventDefault();
    e.stopPropagation();
    closeContextMenu();
    if (!api()) return;
    try { el.setPointerCapture(e.pointerId); } catch (_) {}
    const op = {
      seq: ++pointerOpSeq,
      el,
      edge,
      pointerId: e.pointerId,
      started: false,
      requireThreshold: !!requireThreshold,
      startX: e.clientX,
      startY: e.clientY,
    };
    activePointer = op;
    if (!op.requireThreshold) engagePointerOp(op);
  }

  function onPointerMoveOp(el, e) {
    if (!activePointer || activePointer.el !== el) return;
    if (!activePointer.started) {
      const dx = e.clientX - activePointer.startX;
      const dy = e.clientY - activePointer.startY;
      if (dx * dx + dy * dy < 16) return;
      stepQueued = true;
      engagePointerOp(activePointer);
      return;
    }
    if (stepInFlight) stepQueued = true;
    else requestAnimationFrame(pumpPointerStep);
  }

  document.querySelectorAll("[data-resize]").forEach((el) => {
    el.addEventListener("pointerdown", (e) => onPointerDownOp(el, el.dataset.resize, e, false));
    el.addEventListener("pointermove", (e) => onPointerMoveOp(el, e));
    el.addEventListener("pointerup", () => { if (activePointer && activePointer.el === el) finishPointerOp(); });
    el.addEventListener("pointercancel", () => { if (activePointer && activePointer.el === el) finishPointerOp(); });
  });

  const dragBar = document.getElementById("drag-bar");
  dragBar.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button")) return;
    onPointerDownOp(dragBar, "move", e, true);
  });
  dragBar.addEventListener("pointermove", (e) => onPointerMoveOp(dragBar, e));
  dragBar.addEventListener("pointerup", () => { if (activePointer && activePointer.el === dragBar) finishPointerOp(); });
  dragBar.addEventListener("pointercancel", () => { if (activePointer && activePointer.el === dragBar) finishPointerOp(); });

  // ---- Pure GPU Mode Transition ----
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

  async function smoothSwitchMode(targetMode) {
    if (isModeMorphing) return;
    const a = api();
    if (!a) return;
    if (!targetMode) targetMode = hostState.mode === "expanded" ? "compact" : "expanded";
    if (targetMode === hostState.mode) return;

    await finishPointerOp();
    isModeMorphing = true;
    pendingHostState = null;
    closeContextMenu();
    editingScheduleRow = null;
    editingConditionRow = null;
    try {
      let origin = "right top";
      try {
        const predicted = await a.preview_mode_origin(targetMode);
        if (predicted) origin = predicted;
      } catch (_) {}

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

      if (info.wallpaper) applyWallpaperSync(info.wallpaper);
      if (info.state) mergeHostState(info.state);
      applyState(true);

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
        healthData = d;
        renderData(false);
      }
    }
  }

  window.triggerSmoothMode = (mode) => smoothSwitchMode(mode);

  dragBar.addEventListener("dblclick", (e) => {
    if (e.target.closest("button")) return;
    smoothSwitchMode();
  });
  document.querySelectorAll(".top-actions button").forEach((btn) => {
    btn.addEventListener("pointerdown", (e) => e.stopPropagation());
  });

  // ---- Top Bar & Compact Controls ----
  async function callStateAction(fn) {
    const a = api();
    if (!a) return null;
    try {
      const st = await fn(a);
      if (st && typeof st === "object" && "mode" in st) {
        window.onHostState(st);
        return st;
      }
      return null;
    } catch (_) {
      showToast("操作失败");
      return null;
    }
  }

  document.getElementById("btn-refresh").addEventListener("click", () => api()?.refresh());
  document.getElementById("btn-mode").addEventListener("click", () => smoothSwitchMode());
  document.getElementById("btn-close").addEventListener("click", () => api()?.quit_app());
  document.getElementById("btn-theme").addEventListener("click", () =>
    callStateAction((a) => a.cycle_glass_theme())
  );
  document.getElementById("btn-privacy").addEventListener("click", async () => {
    const st = await callStateAction((a) => a.toggle_privacy_mask());
    if (st && st.privacy_mask) {
      // Immediately close any sensitive editor when re-locking
      editingScheduleRow = null;
      editingConditionRow = null;
      renderExpandedTab();
    }
  });
  document.getElementById("btn-open-excel").addEventListener("click", async () => {
    const res = await api()?.open_excel();
    if (res && !res.ok) showToast(res.error || "无法打开表格");
  });

  document.getElementById("btn-compact-done").addEventListener("click", async () => {
    if (!healthData?.ok) { showToast("表格未就绪，请先刷新"); return; }
    const row = healthData.today_row;
    if (!row) return;
    const res = await api()?.toggle_day_done(row.row, !row.done, healthData.file_version, row.raw_date_key);
    if (res && !res.ok) showToast(res.error || "保存失败", 3500);
    else showToast(row.done ? "已取消今日完成" : "今日训练已打卡 ✓");
  });

  document.getElementById("compact-pelvic-row").addEventListener("click", async () => {
    if (!healthData?.ok) { showToast("表格未就绪，请先刷新"); return; }
    const row = healthData.today_row;
    if (!row) return;
    const res = await api()?.step_pelvic_count(row.row, row.iso_date, 1, healthData.file_version, row.raw_date_key);
    if (res && !res.ok) showToast(res.error || "保存失败", 3500);
  });

  document.getElementById("btn-compact-break").addEventListener("click", async () => {
    const t = await api()?.start_break_now();
    if (t) window.onTrackerUpdate(t);
  });
  document.getElementById("btn-compact-reset").addEventListener("click", async () => {
    const t = await api()?.reset_work_timer();
    if (t) window.onTrackerUpdate(t);
    showToast("连续用电脑计时已重置");
  });

  document.querySelectorAll("#exp-tab-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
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
    if (!btn) return;
    const act = btn.dataset.action;
    closeContextMenu();
    const a = api();
    if (!a) return;
    if (act === "refresh") a.refresh();
    else if (act === "toggle-mode") smoothSwitchMode();
    else if (act === "start-break") a.start_break_now();
    else if (act === "preview-popup") a.preview_reminder();
    else if (act === "reset-timer") { await a.reset_work_timer(); showToast("计时已重置"); }
    else if (act === "toggle-reminder") callStateAction((x) => x.toggle_reminder_enabled());
    else if (act === "toggle-privacy") {
      if (hostState.mode !== "expanded") return;
      const st = await callStateAction((x) => x.toggle_privacy_mask());
      if (st && st.privacy_mask) {
        editingScheduleRow = null;
        editingConditionRow = null;
        renderExpandedTab();
      }
    }
    else if (act === "cycle-theme") callStateAction((x) => x.cycle_glass_theme());
    else if (act === "open-excel") a.open_excel();
    else if (act === "reset-geo") callStateAction((x) => x.reset_geometry());
    else if (act === "toggle-autostart") callStateAction((x) => x.toggle_autostart());
    else if (act === "quit") a.quit_app();
  });

  function syncContextMenuLabels() {
    const breakMin = hostState.break_minutes || 5;
    document.getElementById("ctx-mode-text").textContent =
      hostState.mode === "expanded" ? "收起为紧凑模式" : "展开详细视图";
    document.getElementById("ctx-start-break-text").textContent =
      `立即站起来休息 ${breakMin} 分钟`;
    document.getElementById("ctx-chk-rem").textContent = hostState.reminder_enabled ? "✓" : "";
    document.getElementById("ctx-chk-priv").textContent = isEffectiveMasked() ? "✓" : "";
    document.getElementById("ctx-chk-auto").textContent = hostState.autostart ? "✓" : "";
    const names = { dark: "深色", light: "浅色", auto: "跟随系统" };
    document.getElementById("ctx-theme-val").textContent = names[hostState.glass_theme] || "深色";
  }

  // ---- Apply State ----
  function applyState(forceFullTab = false) {
    document.documentElement.dataset.theme = hostState.effective_theme || "dark";
    document.documentElement.dataset.mode = hostState.mode || "compact";
    if (hostState.wallpaper) applyWallpaperSync(hostState.wallpaper);

    const privBtn = document.getElementById("btn-privacy");
    const privLbl = document.getElementById("btn-privacy-label");
    const masked = isEffectiveMasked();
    privBtn.classList.toggle("unlocked", !masked);
    privLbl.textContent = masked ? "隐私遮罩" : "已显全部";

    const dot = document.getElementById("status-dot");
    const refIcon = document.getElementById("icon-refresh");
    dot.classList.toggle("syncing", !!hostState.refreshing);
    dot.classList.toggle("reminding", trackerState.phase === "reminding");
    refIcon.classList.toggle("spin", !!hostState.refreshing);

    const modeIcon = document.getElementById("icon-expand");
    if (hostState.mode === "expanded") {
      modeIcon.innerHTML =
        `<path d="M11 9H14.5V5.5M9 11H5.5V14.5M14.8 5.2L11 9M5.2 14.8L9 11" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>`;
    } else {
      modeIcon.innerHTML =
        `<path d="M12 4.5H15.5V8M8 15.5H4.5V12M15.3 4.7L11 9M4.7 15.3L9 11" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>`;
    }

    syncContextMenuLabels();
    renderData(forceFullTab);
  }

  // ---- Render Timer Everywhere ----
  function renderTrackerOnly() {
    const t = trackerState;
    const workMin = t.work_minutes || hostState.work_minutes || 40;
    const breakMin = t.break_minutes || hostState.break_minutes || 5;
    const dot = document.getElementById("status-dot");
    if (dot) dot.classList.toggle("reminding", t.phase === "reminding");

    const bigEl = document.getElementById("compact-timer-big");
    const capEl = document.getElementById("compact-timer-cap");
    const fill = document.getElementById("compact-timer-fill");
    const statusEl = document.getElementById("compact-timer-status");
    const timerCard = document.getElementById("compact-timer-card");
    if (timerCard) {
      timerCard.title = `今日已起身休息 ${t.today_breaks || 0} 次 · 悬停可快速休息或重置`;
    }

    if (bigEl && capEl && fill && statusEl) {
      if (!t.enabled || t.phase === "paused") {
        bigEl.textContent = "已暂停";
        capEl.textContent = "";
        fill.style.width = "0%";
        fill.className = "timer-fill";
        statusEl.textContent = "右键开启";
      } else if (t.phase === "resting") {
        bigEl.textContent = fmtMMSS(t.remaining_rest_sec);
        capEl.textContent = `/ ${fmtMMSS(t.break_sec)}`;
        fill.style.width = `${Math.max(4, t.rest_progress_pct)}%`;
        fill.className = "timer-fill rest";
        statusEl.textContent = "站立休息中";
      } else if (t.phase === "reminding") {
        bigEl.textContent = fmtMMSS(t.work_sec);
        capEl.textContent = "已到点";
        fill.style.width = "100%";
        fill.className = "timer-fill warn";
        statusEl.textContent = `站起来 ${breakMin} 分钟`;
      } else if (t.phase === "snoozed") {
        bigEl.textContent = fmtMMSS(t.remaining_snooze_sec);
        capEl.textContent = "延后中";
        fill.style.width = "100%";
        fill.className = "timer-fill warn";
        statusEl.textContent = "延后倒计时";
      } else if (t.phase === "done_flash") {
        bigEl.textContent = "已完成 ✓";
        capEl.textContent = "";
        fill.style.width = "100%";
        fill.className = "timer-fill rest";
        statusEl.textContent = `今日已休 ${t.today_breaks || 0} 次`;
      } else {
        bigEl.textContent = fmtMMSS(t.active_sec);
        capEl.textContent = `/ ${fmtMMSS(t.work_sec)}`;
        fill.style.width = `${Math.min(100, t.progress_pct)}%`;
        fill.className = t.progress_pct >= 85 ? "timer-fill warn" : "timer-fill";
        if (t.note) {
          statusEl.textContent = "已重新计时";
        } else if (t.is_idle_paused) {
          statusEl.textContent = "离座暂停";
        } else {
          const leftMin = Math.max(1, Math.ceil(t.remaining_work_sec / 60));
          statusEl.textContent = `${leftMin} 分钟后`;
        }
      }
    }

    const expVal = document.getElementById("exp-timer-val");
    const expSub = document.getElementById("exp-timer-sub");
    const expFill = document.getElementById("exp-timer-fill");
    const expBreakBtn = document.getElementById("exp-btn-break");
    if (expBreakBtn) expBreakBtn.textContent = "休息";
    if (expVal && expSub && expFill) {
      if (!t.enabled || t.phase === "paused") {
        expVal.innerHTML = `<span>已暂停</span>`;
        expSub.textContent = "可在提醒设置中开启";
        expFill.style.width = "0%";
        expFill.className = "timer-fill";
      } else if (t.phase === "resting") {
        expVal.innerHTML = `<span>${fmtMMSS(t.remaining_rest_sec)}</span><span class="exp-kpi-unit">/ ${fmtMMSS(t.break_sec)}</span>`;
        expSub.textContent = `站立休息中 · 已休 ${t.today_breaks || 0} 次`;
        expFill.style.width = `${Math.max(4, t.rest_progress_pct)}%`;
        expFill.className = "timer-fill rest";
      } else if (t.phase === "reminding") {
        expVal.innerHTML = `<span>${fmtMMSS(t.work_sec)}</span><span class="exp-kpi-unit">已到点</span>`;
        expSub.textContent = `请起身活动 ${breakMin} 分钟`;
        expFill.style.width = "100%";
        expFill.className = "timer-fill warn";
      } else if (t.phase === "snoozed") {
        expVal.innerHTML = `<span>${fmtMMSS(t.remaining_snooze_sec)}</span><span class="exp-kpi-unit">延后中</span>`;
        expSub.textContent = `今日已休 ${t.today_breaks || 0} 次`;
        expFill.style.width = "100%";
        expFill.className = "timer-fill warn";
      } else {
        expVal.innerHTML = `<span>${fmtMMSS(t.active_sec)}</span><span class="exp-kpi-unit">/ ${fmtMMSS(t.work_sec)}</span>`;
        expSub.textContent = t.is_idle_paused
          ? `离座暂停 · 休 ${t.today_breaks || 0} 次`
          : `${Math.max(1, Math.ceil(t.remaining_work_sec / 60))} 分钟后 · 休 ${t.today_breaks || 0} 次`;
        expFill.style.width = `${Math.min(100, t.progress_pct)}%`;
        expFill.className = t.progress_pct >= 85 ? "timer-fill warn" : "timer-fill";
      }
    }
  }

  function renderData(forceFullTab = true) {
    if (!healthData) return;
    const today = healthData.today_row;
    const datePill = document.getElementById("date-pill");
    if (hostState.mode === "expanded") {
      datePill.textContent = today ? `${today.date} ${today.weekday}` : (healthData.today_mmdd || "--");
      renderExpanded(forceFullTab);
    } else {
      const dur = today && today.duration_masked && today.duration_masked !== "—" ? today.duration_masked : "";
      const dateStr = today ? today.date : (healthData.today_mmdd || "");
      datePill.textContent = dur ? `${dateStr} · ${dur}` : dateStr;
      renderCompact();
    }
    renderTrackerOnly();
  }

  function shortCompactPlan(title) {
    if (!title) return "未安排";
    // Strip parenthetical subtitle in compact mode so hero stays clean and bold (full text in tooltip/expanded)
    const stripped = title.replace(/[（(][^）)]*[）)]/g, "").trim();
    return stripped || title;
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

    if (!healthData.ok) {
      titleEl.textContent = "读取失败";
      titleEl.title = healthData.error || "";
      doneBtn.disabled = true;
      doneBtn.classList.remove("done");
      doneIco.textContent = "!";
      doneTxt.textContent = "异常";
      pLabel.textContent = "日常放松";
      pVal.textContent = "--";
      pSegs.innerHTML = `<span class="p-seg"></span><span class="p-seg"></span><span class="p-seg"></span>`;
      alertsWrap.innerHTML = `
        <div class="note-row-left"><span class="dot" style="background:var(--c-red)"></span><span>表格异常</span></div>
        <div class="note-row-right">点右上角刷新重试</div>
      `;
      return;
    }

    doneBtn.disabled = false;
    const today = healthData.today_row;
    if (today) {
      const fullPlan = today.plan_masked || "未安排";
      titleEl.textContent = shortCompactPlan(fullPlan);
      const safeDetail = !today.detail_sensitive ? today.detail : "";
      titleEl.title = safeDetail ? `${fullPlan} · ${safeDetail}` : fullPlan;

      doneBtn.classList.toggle("done", !!today.done);
      doneIco.textContent = today.done ? "✓" : "○";
      doneTxt.textContent = today.done ? "已完成" : "打卡";
    } else {
      titleEl.textContent = "今日无课";
      titleEl.title = "展开可查看完整表格";
      doneBtn.classList.remove("done");
      doneIco.textContent = "○";
      doneTxt.textContent = "打卡";
    }

    const count = today ? today.pelvic_count : 0;
    const target = Math.max(1, Math.min(10, today ? today.pelvic_target : 3));
    pLabel.textContent = "日常放松";
    pVal.textContent = `${count}/${target}`;
    pSegs.innerHTML = Array.from({ length: target }, (_, i) =>
      `<span class="p-seg ${i < count ? "filled" : ""}"></span>`
    ).join("");

    // Single calm neutral bottom row (strict privacy: never pair body-part terms with clinic appointment)
    const clinic = healthData.upcoming_clinic;
    if (clinic) {
      alertsWrap.innerHTML = `
        <div class="note-row-left">
          <span class="dot" style="background:var(--c-blue)"></span>
          <span>下次预约</span>
        </div>
        <div class="note-row-right">${escapeHtml(clinic.date)}</div>
      `;
    } else {
      alertsWrap.innerHTML = `
        <div class="note-row-left">
          <span class="dot" style="background:var(--c-green)"></span>
          <span>活动提醒</span>
        </div>
        <div class="note-row-right">按计划推进</div>
      `;
    }
  }

  function renderExpanded(forceFullTab = true) {
    const masked = isEffectiveMasked();
    const kpiGrid = document.getElementById("expanded-kpis");
    const breakMin = hostState.break_minutes || 5;

    if (!healthData.ok) {
      kpiGrid.innerHTML = `
        <div class="glass-inset exp-kpi" style="grid-column: 1 / -1;">
          <div class="exp-kpi-lbl"><span class="dot" style="background:var(--c-red)"></span>Excel 数据读取失败</div>
          <div class="exp-kpi-val" style="font-size:15px;">${escapeHtml(healthData.error || "请检查表格文件")}</div>
          <div class="exp-kpi-sub">写回入口已自动锁定，请确认daily_plan.xlsx 存在且未损坏后点击右上角刷新。</div>
        </div>
      `;
      if (forceFullTab || masked || !isUserEditing()) {
        editingScheduleRow = null;
        editingConditionRow = null;
        editingBaseVersion = null;
        document.getElementById("exp-tab-tools").innerHTML = "";
        document.getElementById("exp-tab-body").innerHTML =
          `<div class="masked-card"><span>无法读取 ${escapeHtml(healthData.excel_path || "daily_plan.xlsx")}</span></div>`;
      }
      return;
    }

    const today = healthData.today_row;
    const stats = healthData.stats || {};
    const clinic = healthData.upcoming_clinic;
    const fullToday = today ? (masked ? today.plan_masked : today.plan) : "今日无安排";
    const shortToday = today ? shortCompactPlan(fullToday) : "今日无课";
    const rawDur = today ? (masked ? today.duration_masked : today.duration) : "—";
    const durMeta = rawDur && rawDur !== "—" ? ` · ${rawDur}` : "";
    const pCount = today ? today.pelvic_count : 0;
    const pTarget = today ? today.pelvic_target : 3;
    const pLbl = masked ? "日常放松" : "核心放松";
    const handAlert = (healthData.safe_alerts || [])[0];
    const focusTitle = clinic ? `预约 ${clinic.date}` : (handAlert ? handAlert.label : "状态平稳");
    const focusSub = clinic
      ? (masked ? "下次日程提醒" : clinic.plan)
      : (handAlert ? handAlert.short : "按计划循序渐进");

    kpiGrid.innerHTML = `
      <div class="glass-inset exp-kpi">
        <div class="exp-kpi-head">
          <span class="exp-kpi-lbl"><span class="dot" style="background:var(--c-green)"></span>今日计划${escapeHtml(durMeta)}</span>
          ${today ? `<button id="exp-btn-done" class="done-chip ${today.done ? "done" : ""}" style="padding:2px 9px;">${today.done ? "✓ 已完成" : "○ 打卡"}</button>` : ""}
        </div>
        <div class="exp-kpi-val" title="${escapeHtml(fullToday)}">
          <span>${escapeHtml(shortToday)}</span>
        </div>
        <div class="exp-kpi-actions">
          <button id="exp-btn-pelvic" class="exp-text-btn" style="padding-left:0;">${escapeHtml(pLbl)} ${pCount}/${pTarget}</button>
          <span class="exp-kpi-sub">已完成 ${stats.done_count || 0}/${stats.planned_workouts || 0}</span>
        </div>
      </div>

      <div class="glass-inset exp-kpi">
        <div class="exp-kpi-head">
          <span class="exp-kpi-lbl"><span class="dot" style="background:var(--c-blue)"></span>久坐起身</span>
          <button id="exp-btn-preview" class="exp-text-btn" title="预览置顶提醒条（不影响计时）">预览 ↗</button>
        </div>
        <div id="exp-timer-val" class="exp-kpi-val">--</div>
        <div class="timer-track" style="height:5px;">
          <div id="exp-timer-fill" class="timer-fill" style="width:0%"></div>
        </div>
        <div class="exp-kpi-actions">
          <span id="exp-timer-sub" class="exp-kpi-sub"></span>
          <div class="exp-timer-btns">
            <button id="exp-btn-break" class="micro-pill">休息</button>
            <button id="exp-btn-reset" class="micro-pill">重置</button>
          </div>
        </div>
      </div>

      <div class="glass-inset exp-kpi">
        <div class="exp-kpi-head">
          <span class="exp-kpi-lbl"><span class="dot" style="background:var(--c-orange)"></span>近期重点</span>
        </div>
        <div class="exp-kpi-val" title="${escapeHtml(focusTitle)}"><span>${escapeHtml(focusTitle)}</span></div>
        <div class="exp-kpi-sub" title="${escapeHtml(focusSub)}">${escapeHtml(focusSub)}</div>
      </div>
    `;

    document.getElementById("exp-btn-done")?.addEventListener("click", async () => {
      if (!today) return;
      const res = await api()?.toggle_day_done(today.row, !today.done, healthData.file_version, today.raw_date_key);
      if (res && !res.ok) showToast(res.error || "保存失败", 3500);
      else showToast(today.done ? "已取消完成" : "已写回表格 ✓");
    });
    document.getElementById("exp-btn-pelvic")?.addEventListener("click", async () => {
      if (!today) return;
      const res = await api()?.step_pelvic_count(today.row, today.iso_date, 1, healthData.file_version, today.raw_date_key);
      if (res && !res.ok) showToast(res.error || "保存失败", 3500);
    });
    document.getElementById("exp-btn-preview")?.addEventListener("click", () => api()?.preview_reminder());
    document.getElementById("exp-btn-break")?.addEventListener("click", () => api()?.start_break_now());
    document.getElementById("exp-btn-reset")?.addEventListener("click", async () => {
      await api()?.reset_work_timer();
      showToast("连续用电脑计时已重置");
    });

    // Preserve active inline editor / settings inputs on background refresh
    if (forceFullTab || !isUserEditing()) {
      renderExpandedTab();
    }
    renderTrackerOnly();
  }

  function renderExpandedTab() {
    const toolsWrap = document.getElementById("exp-tab-tools");
    const body = document.getElementById("exp-tab-body");
    if (!body || !healthData || !healthData.ok) return;
    const masked = isEffectiveMasked();

    if (activeTab === "schedule") {
      toolsWrap.innerHTML = "";
      const rows = healthData.schedule || [];
      body.innerHTML = rows
        .map((r) => {
          const title = masked ? r.plan_masked : r.plan;
          const durText = masked ? r.duration_masked : r.duration;
          const noteText =
            masked && r.note_sensitive
              ? "••••（隐私已遮罩）"
              : (r.note || (masked && r.detail_sensitive ? "••••（隐私已遮罩）" : r.detail));
          const canEdit = !masked || !r.any_sensitive;
          const isEditing = canEdit && editingScheduleRow === r.row;
          let html = `
            <div class="sched-row ${r.is_today ? "today" : ""} ${r.done ? "done" : ""}">
              <button class="chk-btn ${r.done ? "checked" : ""}" data-done-row="${r.row}" data-done-val="${r.done ? "1" : "0"}" data-date-key="${escapeHtml(r.raw_date_key)}" title="勾选完成">${r.done ? "✓" : ""}</button>
              <div class="sched-date">${escapeHtml(r.date)}<span class="wk">${escapeHtml(r.weekday)}</span></div>
              <div class="sched-plan" title="${escapeHtml(title)}">${escapeHtml(title)}</div>
              <div class="sched-dur">${escapeHtml(durText)}</div>
              <div class="sched-note" title="${escapeHtml(noteText)}">${escapeHtml(noteText)}</div>
              <button class="edit-icon-btn" data-edit-sched="${r.row}" data-sens="${r.any_sensitive ? "1" : "0"}" title="${canEdit ? "编辑此日安排并写回 Excel" : "私密行需先解锁隐私遮罩再编辑"}">${canEdit ? `<svg viewBox="0 0 16 16" width="12" height="12" fill="none"><path d="M11.2 2.8l2 2L5.5 12.5 3 13l.5-2.5 7.7-7.7z" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/></svg>` : `<svg viewBox="0 0 16 16" width="11" height="11" fill="none"><rect x="3.5" y="7" width="9" height="6.5" rx="1.6" stroke="currentColor" stroke-width="1.35"/><path d="M5.5 7V5.3a2.5 2.5 0 0 1 5 0V7" stroke="currentColor" stroke-width="1.35" stroke-linecap="round"/></svg>`}</button>
            </div>
          `;
          if (isEditing) {
            html += `
              <div class="inline-editor">
                <div class="editor-grid">
                  <div class="editor-field">
                    <label>训练内容（${escapeHtml(r.date)} ${escapeHtml(r.weekday)}）</label>
                    <input id="ed-plan" class="glass-input" value="${escapeHtml(r.plan)}" />
                  </div>
                  <div class="editor-field">
                    <label>时长</label>
                    <input id="ed-dur" class="glass-input" value="${escapeHtml(r.duration)}" />
                  </div>
                </div>
                <div class="editor-field">
                  <label>备注</label>
                  <input id="ed-note" class="glass-input" value="${escapeHtml(r.note)}" placeholder="记录实际状态、跳过原因等..." />
                </div>
                <div class="editor-actions">
                  <label class="editor-chk">
                    <input id="ed-done" type="checkbox" ${r.done ? "checked" : ""} />
                    <span>标记为已完成（✓）</span>
                  </label>
                  <div class="btn-group">
                    <button id="ed-cancel" class="micro-pill">取消</button>
                    <button id="ed-save" class="primary-pill" data-date-key="${escapeHtml(r.raw_date_key)}">保存写回 Excel</button>
                  </div>
                </div>
              </div>
            `;
          }
          return html;
        })
        .join("");

      body.querySelectorAll("[data-done-row]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const row = Number(btn.dataset.doneRow);
          const cur = btn.dataset.doneVal === "1";
          const dk = btn.dataset.dateKey;
          const res = await api()?.toggle_day_done(row, !cur, healthData.file_version, dk);
          if (res && !res.ok) showToast(res.error || "保存失败", 3500);
          else showToast(!cur ? "已写回完成状态 ✓" : "已取消完成");
        });
      });
      body.querySelectorAll("[data-edit-sched]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (masked && btn.dataset.sens === "1") {
            showToast("该行含隐私信息，请先点右上角“隐私遮罩”解锁后再编辑");
            return;
          }
          const row = Number(btn.dataset.editSched);
          editingScheduleRow = editingScheduleRow === row ? null : row;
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
          showToast("表格未就绪，请先刷新后再保存", 3200);
          return;
        }
        const dk = ev.currentTarget.dataset.dateKey;
        const plan = document.getElementById("ed-plan").value;
        const dur = document.getElementById("ed-dur").value;
        const note = document.getElementById("ed-note").value;
        const done = document.getElementById("ed-done").checked;
        const res = await api()?.update_schedule_row(
          editingScheduleRow, plan, dur, note, done, editingBaseVersion, dk
        );
        if (res && !res.ok) {
          showToast(res.error || "写回失败", 3500);
        } else {
          editingScheduleRow = null;
          editingBaseVersion = null;
          showToast("已安全写回 Excel ✓");
          renderExpandedTab();
        }
      });

      if (editingScheduleRow === null) {
        const todayEl = body.querySelector(".sched-row.today");
        if (todayEl) requestAnimationFrame(() => todayEl.scrollIntoView({ block: "center" }));
      }
      return;
    }

    if (activeTab === "exercises") {
      const todayGroup = healthData.today_row?.ex_group || "";
      const filters = [
        ["today", todayGroup ? `今日(${todayGroup})` : "全部"],
        ["all", "全部动作"],
        ["avoid", "现在避免"],
      ];
      toolsWrap.innerHTML = `
        <div class="segmented">
          ${filters.map(([k, lbl]) => `<button class="seg-btn ${exFilter === k ? "active" : ""}" data-exf="${k}">${escapeHtml(lbl)}</button>`).join("")}
        </div>
      `;
      toolsWrap.querySelectorAll("[data-exf]").forEach((b) => {
        b.addEventListener("click", () => { exFilter = b.dataset.exf; renderExpandedTab(); });
      });

      const parts = [];
      let hiddenExCount = 0;
      if (exFilter !== "avoid") {
        (healthData.exercises || []).forEach((g) => {
          if (masked && g.sensitive) { hiddenExCount += g.items.length; return; }
          if (exFilter === "today" && todayGroup && !g.title.includes(todayGroup)) return;
          const visibleItems = g.items.filter((it) => {
            if (masked && it.sensitive) { hiddenExCount += 1; return false; }
            return true;
          });
          if (!visibleItems.length) return;
          parts.push(`
            <div class="group-block">
              <div class="group-title"><span class="dot" style="background:var(--c-blue)"></span>${escapeHtml(g.title)}</div>
              ${visibleItems.map((it) => `
                <div class="ex-item">
                  <div class="ex-name">${escapeHtml(it.name)}</div>
                  <div class="ex-spec">${escapeHtml(it.spec)}</div>
                  <div class="ex-cue">${escapeHtml(it.cue)}</div>
                </div>
              `).join("")}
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
              <div class="group-title"><span class="dot" style="background:var(--c-orange)"></span>现在避免</div>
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
        parts.push(`<div class="masked-card"><span>另有 ${hiddenExCount} 项含隐私备注的动作已遮罩，解锁隐私遮罩可查看</span></div>`);
      }
      body.innerHTML = parts.join("") || `<div class="masked-card">暂无匹配动作</div>`;
      return;
    }

    if (activeTab === "conditions") {
      toolsWrap.innerHTML = masked
        ? `<button id="btn-unlock-cond" class="micro-pill">解锁私密项</button>`
        : `<button id="btn-lock-cond" class="micro-pill">重新遮罩</button>`;
      const togglePriv = async () => {
        const st = await callStateAction((a) => a.toggle_privacy_mask());
        if (st && st.privacy_mask) editingConditionRow = null;
        renderExpandedTab();
      };
      document.getElementById("btn-unlock-cond")?.addEventListener("click", togglePriv);
      document.getElementById("btn-lock-cond")?.addEventListener("click", togglePriv);

      const conds = healthData.conditions || [];
      const sections = new Map();
      let hiddenCount = 0;
      conds.forEach((c) => {
        if (masked && c.sensitive) { hiddenCount += 1; return; }
        if (!sections.has(c.section)) sections.set(c.section, []);
        sections.get(c.section).push(c);
      });

      const htmlParts = [];
      for (const [sec, list] of sections.entries()) {
        htmlParts.push(`<div class="group-block"><div class="group-title">${escapeHtml(sec)}</div>`);
        list.forEach((c) => {
          const isEd = editingConditionRow === c.row;
          htmlParts.push(`
            <div class="cond-card">
              <div class="cond-head">
                <span class="cond-name">${escapeHtml(c.name)}</span>
                <button class="edit-icon-btn" data-edit-cond="${c.row}" title="更新身体状况并写回 Excel">✎</button>
              </div>
              <div class="cond-status">${escapeHtml(c.status)}</div>
              <div class="cond-action">${escapeHtml(c.action)}</div>
            </div>
          `);
          if (isEd) {
            htmlParts.push(`
              <div class="inline-editor">
                <div class="editor-field">
                  <label>现在的情况（${escapeHtml(c.name)}）</label>
                  <input id="ed-c-status" class="glass-input" value="${escapeHtml(c.status)}" />
                </div>
                <div class="editor-field">
                  <label>训练处理 / 待办</label>
                  <input id="ed-c-action" class="glass-input" value="${escapeHtml(c.action)}" />
                </div>
                <div class="editor-actions">
                  <span></span>
                  <div class="btn-group">
                    <button id="ed-c-cancel" class="micro-pill">取消</button>
                    <button id="ed-c-save" class="primary-pill" data-cond-name="${escapeHtml(c.name)}">保存写回 Excel</button>
                  </div>
                </div>
              </div>
            `);
          }
        });
        htmlParts.push(`</div>`);
      }

      if (masked && hiddenCount > 0) {
        htmlParts.push(`
          <div class="masked-card">
            <span>另有 ${hiddenCount} 条个人私密健康记录已自动遮罩（收起或重启后自动重新遮罩）</span>
            <button id="btn-reveal-inline" class="micro-pill">显示全部</button>
          </div>
        `);
      } else if (!masked && healthData.condition_footer) {
        htmlParts.push(`<div class="cond-card"><div class="cond-action">${escapeHtml(healthData.condition_footer)}</div></div>`);
      }

      body.innerHTML = htmlParts.join("");
      document.getElementById("btn-reveal-inline")?.addEventListener("click", togglePriv);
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
          showToast("表格未就绪，请先刷新后再保存", 3200);
          return;
        }
        const cname = ev.currentTarget.dataset.condName;
        const st = document.getElementById("ed-c-status").value;
        const act = document.getElementById("ed-c-action").value;
        const res = await api()?.update_condition_row(
          editingConditionRow, st, act, editingBaseVersion, cname
        );
        if (res && !res.ok) showToast(res.error || "写回失败", 3500);
        else {
          editingConditionRow = null;
          editingBaseVersion = null;
          showToast("身体状况已写回 Excel ✓");
          renderExpandedTab();
        }
      });
      return;
    }

    if (activeTab === "settings") {
      toolsWrap.innerHTML = `<button id="btn-open-folder" class="micro-pill">打开数据文件夹</button>`;
      document.getElementById("btn-open-folder")?.addEventListener("click", () => api()?.open_data_folder());

      body.innerHTML = `
        <div class="setting-row">
          <div>
            <div class="cond-name">久坐起身提醒</div>
            <div class="cond-action">监测 Windows 键鼠活跃度与锁屏状态，离座或锁屏满休息时长自动清零</div>
          </div>
          <button id="set-toggle-rem" class="${hostState.reminder_enabled ? "green-pill" : "micro-pill"}">
            ${hostState.reminder_enabled ? "已开启" : "已暂停"}
          </button>
        </div>

        <div class="settings-grid">
          <div class="setting-card">
            <label for="set-work-min">连续用电脑（10–120 分钟）</label>
            <input id="set-work-min" class="glass-input" type="number" min="10" max="120" value="${hostState.work_minutes || 40}" />
          </div>
          <div class="setting-card">
            <label for="set-break-min">站立休息（1–30 分钟）</label>
            <input id="set-break-min" class="glass-input" type="number" min="1" max="30" value="${hostState.break_minutes || 5}" />
          </div>
          <div class="setting-card">
            <label for="set-snooze-min">延后提醒（1–30 分钟）</label>
            <input id="set-snooze-min" class="glass-input" type="number" min="1" max="30" value="${hostState.snooze_minutes || 10}" />
          </div>
        </div>

        <div class="setting-row">
          <div class="btn-group">
            <button id="set-save-intervals" class="primary-pill">保存时长设置</button>
            <button id="set-preview-popup" class="micro-pill">预览置顶提醒条</button>
          </div>
          <button id="set-toggle-auto" class="${hostState.autostart ? "green-pill" : "micro-pill"}">
            ${hostState.autostart ? "开机自启：开" : "开机自启：关"}
          </button>
        </div>
      `;

      document.getElementById("set-toggle-rem")?.addEventListener("click", async () => {
        const st = await callStateAction((a) => a.toggle_reminder_enabled());
        if (st) renderExpandedTab();
      });
      document.getElementById("set-toggle-auto")?.addEventListener("click", async () => {
        const st = await callStateAction((a) => a.toggle_autostart());
        if (st) renderExpandedTab();
      });
      document.getElementById("set-preview-popup")?.addEventListener("click", () =>
        api()?.preview_reminder()
      );
      document.getElementById("set-save-intervals")?.addEventListener("click", async () => {
        const w = Math.round(Number(document.getElementById("set-work-min").value));
        const b = Math.round(Number(document.getElementById("set-break-min").value));
        const s = Math.round(Number(document.getElementById("set-snooze-min").value));
        if (!Number.isFinite(w) || w < 10 || w > 120 || !Number.isFinite(b) || b < 1 || b > 30 || !Number.isFinite(s) || s < 1 || s > 30) {
          showToast("请输入有效范围：工作 10–120 分，休息/延后 1–30 分", 3200);
          return;
        }
        const st = await callStateAction((a) => a.update_reminder_intervals(w, b, s));
        if (st) {
          showToast(`已保存：每 ${st.work_minutes} 分钟提醒站立 ${st.break_minutes} 分钟`);
          renderExpandedTab();
        }
      });
    }
  }

  // ---- Host Callbacks ----
  window.onWallpaperSync = (wp) => applyWallpaperSync(wp);
  window.onWidgetBlur = () => closeContextMenu();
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
    if (!data) return;
    if (isModeMorphing) { pendingHealthData = data; return; }
    const changed = healthData && data.file_version && healthData.file_version && data.file_version !== healthData.file_version;
    healthData = data;
    if (changed && isUserEditing() && (editingScheduleRow !== null || editingConditionRow !== null)) {
      showToast("原表已更新，保存时如冲突请取消后重试", 3000);
    }
    renderData(false);
  };
  window.onTrackerUpdate = (t) => {
    if (!t) return;
    trackerState = Object.assign({}, trackerState, t);
    renderTrackerOnly();
  };

  async function bootstrap() {
    const a = api();
    if (!a) return;
    try {
      const payload = await a.get_initial_payload();
      if (payload?.state) mergeHostState(payload.state);
      if (payload?.data) healthData = payload.data;
      if (payload?.tracker) trackerState = Object.assign({}, trackerState, payload.tracker);
      applyState(true);
    } catch (err) {
      console.error("Bootstrap error:", err);
    }
  }

  if (window.pywebview && window.pywebview.api) bootstrap();
  else window.addEventListener("pywebviewready", bootstrap);
})();
