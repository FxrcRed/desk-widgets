(() => {
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  const shell = document.getElementById("glass-shell");
  const wpLayer = document.getElementById("glass-wallpaper");
  const ctxMenu = document.getElementById("ctx-menu");

  let loadedWpVer = -1;
  let isModeMorphing = false;
  let pendingHostState = null;
  let pendingWidgetData = null;

  let hostState = {
    mode: "compact",
    glass_theme: "dark",
    effective_theme: "dark",
    language: "en",
    autostart: false,
    refreshing: false,
  };

  let widgetData = null;
  let ddlFilter = "active";
  let projFilter = "all";
  let editingDdlId = null;

  function isEn() {
    return hostState.language === "en";
  }

  function tr(zh, en) {
    return isEn() ? en : zh;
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

  function defaultDueDateIso(daysAhead = 7) {
    const d = new Date();
    d.setDate(d.getDate() + daysAhead);
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    const dd = String(d.getDate()).padStart(2, "0");
    return `${yyyy}-${mm}-${dd}`;
  }

  function getGlobalPrompt() {
    const h = widgetData && widgetData.health;
    if (h) {
      if (isEn()) return h.global_prompt_en || h.global_prompt || "";
      return h.global_prompt_zh || h.global_prompt || "";
    }
    return tr(
      "帮我检查一下所有项目的存档和交接笔记长度状态。",
      "Audit all workspace projects for unsaved git changes and oversized handoff notes."
    );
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

  // ---- Pointer-Capture Move & 8-Direction Resize ----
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
      if (!ok) {
        activePointer = null;
        return;
      }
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
        try {
          await a.end_pointer_op(op.seq);
        } catch (_) {}
      }
    }
  }

  function onPointerDownOp(el, edge, e, requireThreshold) {
    if (e.button !== 0 || isModeMorphing) return;
    e.preventDefault();
    e.stopPropagation();
    closeContextMenu();
    if (!api()) return;
    try {
      el.setPointerCapture(e.pointerId);
    } catch (_) {}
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
    if (!op.requireThreshold) {
      engagePointerOp(op);
    }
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
    el.addEventListener("pointerup", () => {
      if (activePointer && activePointer.el === el) finishPointerOp();
    });
    el.addEventListener("pointercancel", () => {
      if (activePointer && activePointer.el === el) finishPointerOp();
    });
  });

  const dragBar = document.getElementById("drag-bar");
  dragBar.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button")) return;
    onPointerDownOp(dragBar, "move", e, true);
  });
  dragBar.addEventListener("pointermove", (e) => onPointerMoveOp(dragBar, e));
  dragBar.addEventListener("pointerup", () => {
    if (activePointer && activePointer.el === dragBar) finishPointerOp();
  });
  dragBar.addEventListener("pointercancel", () => {
    if (activePointer && activePointer.el === dragBar) finishPointerOp();
  });

  // ---- Pure GPU Mode Transition ----
  function nextFrame() {
    return new Promise((r) => requestAnimationFrame(() => r()));
  }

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
      const check = () => {
        if (matches()) finish();
      };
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

  async function smoothSwitchMode(targetMode, afterExpandFn = null) {
    if (isModeMorphing) return;
    if (!targetMode) {
      targetMode = hostState.mode === "expanded" ? "compact" : "expanded";
    }
    const a = api();
    if (!a) {
      hostState.mode = targetMode;
      applyState();
      if (afterExpandFn) afterExpandFn();
      return;
    }
    if (targetMode === hostState.mode) {
      if (afterExpandFn) afterExpandFn();
      return;
    }

    await finishPointerOp();
    isModeMorphing = true;
    closeContextMenu();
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
      if (!info) {
        clearGpuClasses();
        return;
      }

      shell.classList.remove("gpu-out");
      shell.classList.add("gpu-in-prep");
      shell.style.transformOrigin = info.origin || origin;

      await waitForViewportSize(info.target_lw, info.target_lh, 180);

      if (info.wallpaper) applyWallpaperSync(info.wallpaper);
      if (info.state) hostState = Object.assign({}, hostState, info.state);
      applyState();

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
        hostState = Object.assign({}, hostState, s);
        applyState();
      }
      if (pendingWidgetData) {
        const d = pendingWidgetData;
        pendingWidgetData = null;
        widgetData = d;
        renderData();
      }
      if (afterExpandFn) afterExpandFn();
    }
  }

  window.triggerSmoothMode = (mode) => smoothSwitchMode(mode);
  window.onWidgetBlur = () => closeContextMenu();

  function focusNewDdlInput() {
    smoothSwitchMode("expanded", () => {
      resetDdlForm();
      const inp = document.getElementById("ddl-title-input");
      if (inp) inp.focus();
    });
  }

  dragBar.addEventListener("dblclick", (e) => {
    if (e.target.closest("button")) return;
    smoothSwitchMode();
  });

  document.querySelectorAll(".top-actions button").forEach((btn) => {
    btn.addEventListener("pointerdown", (e) => e.stopPropagation());
  });

  async function copyPromptWithFeedback(text, btnEl, defaultLabel) {
    let copied = false;
    const a = api();
    if (a && a.copy_text) {
      try {
        copied = !!(await a.copy_text(text));
      } catch (_) {}
    }
    if (!copied && navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        copied = true;
      } catch (_) {}
    }
    if (btnEl) {
      btnEl.classList.add("copied");
      btnEl.textContent = copied ? tr("已复制 ✓", "Copied ✓") : tr("复制失败", "Failed");
      clearTimeout(btnEl._copyTid);
      btnEl._copyTid = setTimeout(() => {
        btnEl.classList.remove("copied");
        btnEl.textContent = defaultLabel();
      }, 1600);
    }
  }

  async function callStateAction(fn) {
    const a = api();
    if (!a) return;
    try {
      const st = await fn(a);
      if (st && typeof st === "object" && "mode" in st) {
        window.onHostState(st);
      }
    } catch (err) {
      console.error("Action failed:", err);
    }
  }

  document.getElementById("btn-quick-add").addEventListener("click", focusNewDdlInput);
  document.getElementById("btn-compact-more").addEventListener("click", focusNewDdlInput);
  document.getElementById("compact-health-main").addEventListener("click", () => {
    if (widgetData && widgetData.health && widgetData.health.attention_count > 0) {
      setProjFilter("attention");
    }
    smoothSwitchMode("expanded");
  });

  document.getElementById("btn-compact-copy").addEventListener("click", (e) => {
    e.stopPropagation();
    copyPromptWithFeedback(getGlobalPrompt(), e.currentTarget, () => tr("复制指令", "Copy"));
  });

  document.getElementById("btn-exp-copy").addEventListener("click", (e) => {
    copyPromptWithFeedback(getGlobalPrompt(), e.currentTarget, () => tr("一键复制整理话术", "Copy Wrap-Up Prompt"));
  });

  document.getElementById("btn-refresh").addEventListener("click", () => {
    const a = api();
    if (a) a.refresh();
  });
  document.getElementById("btn-mode").addEventListener("click", () => smoothSwitchMode());
  document.getElementById("btn-close").addEventListener("click", () => {
    const a = api();
    if (a) a.quit_app();
  });
  document.getElementById("btn-autostart").addEventListener("click", () =>
    callStateAction((a) => a.toggle_autostart())
  );
  document.getElementById("btn-lang").addEventListener("click", () =>
    callStateAction((a) => a.cycle_language())
  );
  document.getElementById("btn-theme").addEventListener("click", () =>
    callStateAction((a) => a.cycle_glass_theme())
  );

  function setDdlFilter(val) {
    ddlFilter = val;
    document.querySelectorAll("#ddl-filter-group .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.ddlFilter === val);
    });
    renderExpandedDdls();
  }

  function setProjFilter(val) {
    projFilter = val;
    document.querySelectorAll("#proj-filter-group .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.projFilter === val);
    });
    renderExpandedProjects();
  }

  document.querySelectorAll("#ddl-filter-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setDdlFilter(btn.dataset.ddlFilter));
  });
  document.querySelectorAll("#proj-filter-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setProjFilter(btn.dataset.projFilter));
  });

  const ddlForm = document.getElementById("ddl-form");
  const titleInput = document.getElementById("ddl-title-input");
  const dateInput = document.getElementById("ddl-date-input");
  const noteInput = document.getElementById("ddl-note-input");
  const submitBtn = document.getElementById("ddl-submit-btn");
  const cancelBtn = document.getElementById("ddl-cancel-btn");
  const formErr = document.getElementById("ddl-form-err");

  dateInput.value = defaultDueDateIso(7);

  function showFormError(msg) {
    if (!msg) {
      formErr.hidden = true;
      formErr.textContent = "";
      return;
    }
    formErr.textContent = msg;
    formErr.hidden = false;
  }

  function resetDdlForm() {
    editingDdlId = null;
    titleInput.value = "";
    dateInput.value = defaultDueDateIso(7);
    noteInput.value = "";
    cancelBtn.hidden = true;
    submitBtn.textContent = tr("+ 添加", "+ Add");
    showFormError("");
  }

  function beginEditDdl(item) {
    editingDdlId = item.id;
    titleInput.value = item.title || "";
    dateInput.value = item.due_date || defaultDueDateIso(7);
    noteInput.value = item.note || "";
    cancelBtn.hidden = false;
    submitBtn.textContent = tr("保存", "Save");
    showFormError("");
    titleInput.focus();
  }

  cancelBtn.addEventListener("click", resetDdlForm);

  ddlForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = titleInput.value.trim();
    const due = dateInput.value.trim();
    const note = noteInput.value.trim();
    if (!title) {
      showFormError(tr("请先填写事项名称", "Please enter a title"));
      titleInput.focus();
      return;
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(due)) {
      showFormError(tr("请选择有效截止日期", "Please pick a valid date"));
      dateInput.focus();
      return;
    }
    showFormError("");
    const a = api();
    if (!a) return;
    try {
      const res = editingDdlId
        ? await a.update_ddl(editingDdlId, title, due, note)
        : await a.add_ddl(title, due, note);
      if (res && res.ok) {
        if (res.data) {
          widgetData = res.data;
          renderData();
        }
        resetDdlForm();
      } else {
        showFormError((res && res.error) || tr("保存失败", "Could not save"));
      }
    } catch (_) {
      showFormError(tr("保存时出现错误", "Save error"));
    }
  });

  document.getElementById("compact-ddl-list").addEventListener("click", (e) => {
    const addRow = e.target.closest("[data-compact-add]");
    if (addRow) {
      focusNewDdlInput();
      return;
    }
    const row = e.target.closest(".c-ddl-row");
    if (row) {
      smoothSwitchMode("expanded");
    }
  });

  document.getElementById("exp-ddl-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-ddl-action]");
    if (!btn) return;
    const act = btn.dataset.ddlAction;
    const id = btn.dataset.id;
    if (!id) return;

    if (act === "edit") {
      const found = ((widgetData && widgetData.ddls) || []).find((x) => x.id === id);
      if (found) beginEditDdl(found);
      return;
    }

    const a = api();
    if (!a) return;
    if (act === "toggle") {
      const res = await a.toggle_ddl(id);
      if (res && res.data) {
        widgetData = res.data;
        renderData();
      }
    } else if (act === "delete") {
      if (editingDdlId === id) resetDdlForm();
      const res = await a.delete_ddl(id);
      if (res && res.data) {
        widgetData = res.data;
        renderData();
      }
    }
  });

  document.getElementById("btn-restore-auto").addEventListener("click", async () => {
    const a = api();
    if (!a) return;
    const res = await a.restore_hidden_auto();
    if (res && res.data) {
      widgetData = res.data;
      renderData();
    }
  });

  document.getElementById("exp-proj-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-proj-action]");
    if (!btn) return;
    const act = btn.dataset.projAction;
    const projName = btn.dataset.proj;
    if (!projName) return;

    const projObj =
      ((widgetData && widgetData.health && widgetData.health.projects) || []).find(
        (p) => p.project === projName
      ) || null;

    if (act === "copy" && projObj) {
      const txt = isEn() ? projObj.prompt_en || projObj.prompt : projObj.prompt_zh || projObj.prompt;
      copyPromptWithFeedback(txt, btn, () => tr("复制话术", "Copy"));
      return;
    }
    const a = api();
    if (!a) return;
    if (act === "open") {
      a.open_project_folder(projName);
    } else if (act === "mute") {
      const res = await a.toggle_mute_project(projName);
      if (res && res.data) {
        widgetData = res.data;
        renderData();
      }
    }
  });

  // ---- Context Menu ----
  function closeContextMenu() {
    ctxMenu.hidden = true;
  }

  shell.addEventListener("contextmenu", (e) => {
    if (e.target.closest("input, textarea")) return;
    e.preventDefault();
    syncContextMenuLabels();
    ctxMenu.hidden = false;
    const mw = ctxMenu.offsetWidth || 184;
    const mh = ctxMenu.offsetHeight || 240;
    const x = Math.min(e.clientX, window.innerWidth - mw - 8);
    const y = Math.min(e.clientY, window.innerHeight - mh - 8);
    ctxMenu.style.left = `${Math.max(8, x)}px`;
    ctxMenu.style.top = `${Math.max(8, y)}px`;
  });

  document.addEventListener("mousedown", (e) => {
    if (!ctxMenu.hidden && !ctxMenu.contains(e.target)) {
      closeContextMenu();
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!ctxMenu.hidden) closeContextMenu();
      else if (editingDdlId) resetDdlForm();
    }
    if (e.key === "F5") {
      e.preventDefault();
      const a = api();
      if (a) a.refresh();
    }
  });

  ctxMenu.addEventListener("click", (e) => {
    const btn = e.target.closest(".ctx-item");
    if (!btn) return;
    const act = btn.dataset.action;
    closeContextMenu();
    const a = api();
    if (act === "copy-global") {
      copyPromptWithFeedback(getGlobalPrompt(), null, () => "");
      return;
    }
    if (!a) return;
    if (act === "refresh") a.refresh();
    else if (act === "toggle-mode") smoothSwitchMode();
    else if (act === "cycle-theme") callStateAction((x) => x.cycle_glass_theme());
    else if (act === "cycle-lang") callStateAction((x) => x.cycle_language());
    else if (act === "open-root") a.open_projects_root();
    else if (act === "reset-geo") callStateAction((x) => x.reset_geometry());
    else if (act === "toggle-autostart") callStateAction((x) => x.toggle_autostart());
    else if (act === "quit") a.quit_app();
  });

  function syncContextMenuLabels() {
    document.getElementById("ctx-lbl-refresh").textContent = tr("立即巡检项目", "Scan Projects Now");
    document.getElementById("ctx-lbl-copy").textContent = tr("复制整理话术", "Copy Wrap-Up Prompt");
    document.getElementById("ctx-mode-text").textContent =
      hostState.mode === "expanded"
        ? tr("收起为桌面小卡", "Collapse to Compact")
        : tr("展开管理面板", "Expand Panel");
    document.getElementById("ctx-lbl-theme").textContent = tr("切换玻璃主题", "Switch Glass Theme");
    document.getElementById("ctx-theme-val").textContent =
      hostState.effective_theme === "light" ? tr("浅色", "Light") : tr("深色", "Dark");
    document.getElementById("ctx-lbl-lang").textContent = "Language / 语言";
    document.getElementById("ctx-lang-val").textContent = isEn() ? "EN" : "中文";
    document.getElementById("ctx-lbl-root").textContent = tr("打开项目总文件夹", "Open Projects Folder");
    document.getElementById("ctx-lbl-reset").textContent = tr("重置位置与尺寸", "Reset Position & Size");
    document.getElementById("ctx-lbl-auto").textContent = tr("开机自动启动", "Launch at Startup");
    document.getElementById("ctx-lbl-quit").textContent = tr("退出小组件", "Quit Widget");
    document.getElementById("ctx-chk-auto").textContent = hostState.autostart ? "✓" : "";
  }

  function applyState() {
    const html = document.documentElement;
    html.dataset.mode = hostState.mode || "compact";
    html.dataset.theme = hostState.effective_theme || "dark";
    html.lang = isEn() ? "en" : "zh";

    if (hostState.wallpaper) {
      applyWallpaperSync(hostState.wallpaper);
    }

    const statusDot = document.getElementById("status-dot");
    const refreshIcon = document.getElementById("icon-refresh");
    statusDot.classList.toggle("syncing", !!hostState.refreshing);
    refreshIcon.classList.toggle("spin", !!hostState.refreshing);

    document.getElementById("brand-title").textContent =
      hostState.mode === "expanded"
        ? tr("DDL 与项目状态提醒", "DDL & Project Alerts")
        : tr("DDL · 提醒", "DDL & Alerts");

    document.getElementById("btn-autostart-label").textContent = tr("开机自启", "Autostart");
    document.getElementById("autostart-dot").classList.toggle("on", !!hostState.autostart);
    document.getElementById("btn-lang-label").textContent = isEn() ? "中文" : "EN";

    document.getElementById("compact-ddl-title").textContent = tr("近期截止", "Upcoming DDLs");
    const copyCompactBtn = document.getElementById("btn-compact-copy");
    if (!copyCompactBtn.classList.contains("copied")) {
      copyCompactBtn.textContent = tr("复制指令", "Copy");
    }
    const copyExpBtn = document.getElementById("btn-exp-copy");
    if (!copyExpBtn.classList.contains("copied")) {
      copyExpBtn.textContent = tr("一键复制整理话术", "Copy Wrap-Up Prompt");
    }

    document.getElementById("exp-ddl-heading").textContent = tr("DDL 倒计时", "DDL Countdown");
    document.getElementById("exp-proj-heading").textContent = tr("项目存档与笔记体检", "Project Health Check");

    const ddlSegBtns = document.querySelectorAll("#ddl-filter-group .seg-btn");
    if (ddlSegBtns[0]) ddlSegBtns[0].textContent = tr("进行中", "Active");
    if (ddlSegBtns[1]) ddlSegBtns[1].textContent = tr("全部", "All");

    const projSegBtns = document.querySelectorAll("#proj-filter-group .seg-btn");
    if (projSegBtns[0]) projSegBtns[0].textContent = tr("全部", "All");
    if (projSegBtns[1]) projSegBtns[1].textContent = tr("需关注", "Alerts");

    titleInput.placeholder = tr(
      "新增截止事项（如：投简历 / 打印展板）",
      "New deadline (e.g. Design Review / Release v1.2)"
    );
    noteInput.placeholder = tr("备注", "Note");
    submitBtn.textContent = editingDdlId ? tr("保存", "Save") : tr("+ 添加", "+ Add");
    cancelBtn.textContent = tr("取消", "Cancel");

    renderData();
  }

  function urgencyDotClass(urg) {
    if (urg === "overdue" || urg === "urgent") return "danger";
    if (urg === "soon") return "warn";
    if (urg === "done") return "ok";
    return "calm";
  }

  function renderCompact() {
    const ddlBox = document.getElementById("compact-ddl-list");
    const moreBtn = document.getElementById("btn-compact-more");
    const hDot = document.getElementById("compact-health-dot");
    const hHead = document.getElementById("compact-health-headline");
    const hSub = document.getElementById("compact-health-sub");
    const topDot = document.getElementById("status-dot");

    if (!widgetData) {
      ddlBox.innerHTML = `<div class="c-add-placeholder" data-compact-add="1">${escapeHtml(
        tr("+ 添加近期截止事项", "+ Add a deadline")
      )}</div>`;
      return;
    }

    const activeDdls = (widgetData.ddls || []).filter((d) => !d.done);
    const shown = activeDdls.slice(0, 3);
    const extraCount = Math.max(0, activeDdls.length - shown.length);
    moreBtn.textContent =
      extraCount > 0 ? tr(`还有 +${extraCount} 项 ↗`, `+${extraCount} more ↗`) : tr("+ 新建", "+ New");

    let html = shown
      .map((item) => {
        const badge = isEn() ? item.badge_en : item.badge_zh;
        const dotCls = urgencyDotClass(item.urgency);
        return `
          <div class="c-ddl-row" title="${escapeHtml(item.due_date)}${item.note ? " · " + escapeHtml(item.note) : ""}">
            <div class="c-ddl-left">
              <span class="dot ${dotCls}"></span>
              <span class="c-ddl-title">${escapeHtml(item.title)}</span>
            </div>
            <span class="ddl-pill tone-${escapeHtml(item.urgency)}">${escapeHtml(badge)}</span>
          </div>
        `;
      })
      .join("");

    if (shown.length < 3) {
      html += `
        <button class="c-add-placeholder" data-compact-add="1" type="button">
          ${escapeHtml(
            shown.length === 0
              ? tr("+ 点击添加第一个截止日期", "+ Add your first deadline")
              : tr("+ 添加截止日期", "+ Add deadline")
          )}
        </button>
      `;
    }
    ddlBox.innerHTML = html;

    const health = widgetData.health || {};
    const tone = health.tone || "ok";
    hDot.className = "dot" + (tone === "danger" ? " danger" : tone === "warn" ? " warn" : "");
    hHead.textContent = isEn()
      ? health.headline_en || "All projects saved"
      : health.headline_zh || "全部已存档 · 笔记长度正常";
    hSub.textContent = isEn() ? health.subline_en || "" : health.subline_zh || "";

    const hasRed = (widgetData.urgent_ddl_count || 0) > 0 || tone === "danger";
    const hasWarn = (widgetData.soon_ddl_count || 0) > 0 || tone === "warn";
    topDot.classList.toggle("danger", hasRed && !hostState.refreshing);
    topDot.classList.toggle("warn", !hasRed && hasWarn && !hostState.refreshing);
  }

  function renderExpandedDdls() {
    const listEl = document.getElementById("exp-ddl-list");
    const badgeEl = document.getElementById("exp-ddl-badge");
    const restoreBtn = document.getElementById("btn-restore-auto");

    if (!widgetData) {
      listEl.innerHTML = "";
      badgeEl.textContent = "0";
      restoreBtn.hidden = true;
      return;
    }

    const all = widgetData.ddls || [];
    const activeCount = all.filter((d) => !d.done).length;
    badgeEl.textContent = String(activeCount);

    const hiddenCount = widgetData.hidden_auto_count || 0;
    restoreBtn.hidden = hiddenCount <= 0;
    if (hiddenCount > 0) {
      restoreBtn.textContent = tr(
        `恢复已隐藏的自动同步截稿日 (${hiddenCount})`,
        `Restore hidden auto-deadlines (${hiddenCount})`
      );
    }

    const filtered = ddlFilter === "active" ? all.filter((d) => !d.done) : all;
    if (!filtered.length) {
      listEl.innerHTML = `<div class="empty-hint">${escapeHtml(
        ddlFilter === "active"
          ? tr("当前没有待办截止事项，在上方输入即可添加", "No active deadlines — add one above")
          : tr("暂无截止日期记录", "No deadlines yet")
      )}</div>`;
      return;
    }

    listEl.innerHTML = filtered
      .map((item) => {
        const badge = isEn() ? item.badge_en : item.badge_zh;
        const srcTag = item.source === "auto" ? tr("自动同步", "Auto") : "";
        const metaParts = [item.due_date];
        if (srcTag) metaParts.push(srcTag);
        if (item.note) metaParts.push(item.note);
        return `
          <div class="exp-ddl-item${item.done ? " is-done" : ""}">
            <button
              class="chk-btn${item.done ? " checked" : ""}"
              data-ddl-action="toggle"
              data-id="${escapeHtml(item.id)}"
              title="${escapeHtml(tr("标记完成 / 取消完成", "Mark done / undo"))}"
              type="button"
            >✓</button>
            <div class="exp-ddl-body">
              <div class="exp-ddl-title">${escapeHtml(item.title)}</div>
              <div class="exp-ddl-meta">${escapeHtml(metaParts.join(" · "))}</div>
            </div>
            <div class="exp-ddl-right">
              <span class="ddl-pill tone-${escapeHtml(item.urgency)}">${escapeHtml(badge)}</span>
              <button
                class="row-act-btn"
                data-ddl-action="edit"
                data-id="${escapeHtml(item.id)}"
                title="${escapeHtml(tr("修改", "Edit"))}"
                type="button"
              >${escapeHtml(tr("改", "Edit"))}</button>
              <button
                class="row-act-btn del"
                data-ddl-action="delete"
                data-id="${escapeHtml(item.id)}"
                title="${escapeHtml(
                  item.source === "auto" ? tr("隐藏此自动项", "Hide auto item") : tr("删除", "Delete")
                )}"
                type="button"
              >×</button>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderExpandedProjects() {
    const listEl = document.getElementById("exp-proj-list");
    const badgeEl = document.getElementById("exp-proj-badge");
    const scanPill = document.getElementById("scan-time-pill");
    const bDot = document.getElementById("exp-health-dot");
    const bHead = document.getElementById("exp-health-headline");
    const bSub = document.getElementById("exp-health-sub");

    if (!widgetData || !widgetData.health) {
      listEl.innerHTML = "";
      return;
    }

    const h = widgetData.health;
    scanPill.textContent = isEn() ? `Checked ${h.scanned_at || "--:--"}` : `${h.scanned_at || "--:--"} 已巡检`;
    badgeEl.textContent =
      h.attention_count > 0
        ? tr(`${h.attention_count} 项需关注`, `${h.attention_count} alerts`)
        : tr(`全部正常 (${h.total_projects})`, `Clean (${h.total_projects})`);

    const tone = h.tone || "ok";
    bDot.className = "dot" + (tone === "danger" ? " danger" : tone === "warn" ? " warn" : "");
    bHead.textContent = isEn() ? h.headline_en : h.headline_zh;
    bSub.textContent =
      h.attention_count > 0
        ? tr("点右侧按钮复制话术，直接粘贴给 AI 就能自动处理", "Copy the prompt and paste into AI chat to clean up")
        : tr("所有项目均已存档（仅本地项目不会误报云备份）", "All projects saved (local-only repos excluded from cloud alerts)");

    const allProjs = h.projects || [];
    const filtered =
      projFilter === "attention" ? allProjs.filter((p) => p.needs_attention && !p.muted) : allProjs;

    if (!filtered.length) {
      listEl.innerHTML = `<div class="empty-hint">${escapeHtml(
        tr("太棒了，当前没有需要处理的未存档或超长笔记项目", "All clear — no unsaved changes or oversized notes")
      )}</div>`;
      return;
    }

    listEl.innerHTML = filtered
      .map((p) => {
        const displayName = isEn() ? p.name_en : p.name_zh;
        const pDotCls = p.muted
          ? "muted"
          : p.needs_slim
          ? "danger"
          : p.needs_attention
          ? "warn"
          : "ok";
        const tags = (isEn() ? p.tags_en : p.tags_zh) || [];
        const tagsHtml = tags
          .map((t) => `<span class="tag-chip tone-${escapeHtml(t.tone)}">${escapeHtml(t.text)}</span>`)
          .join("");
        const muteLabel = p.muted ? tr("已静音", "Muted") : tr("免打扰", "Mute");

        return `
          <div class="proj-item${p.muted ? " is-muted" : ""}">
            <div class="proj-head">
              <div class="proj-title-group">
                <span class="proj-name">
                  <span class="dot ${pDotCls === "ok" ? "" : pDotCls}"></span>
                  ${escapeHtml(displayName)}
                </span>
                ${
                  displayName !== p.project
                    ? `<span class="proj-slug">${escapeHtml(p.project)}</span>`
                    : ""
                }
              </div>
              <div class="proj-actions">
                ${
                  p.needs_attention
                    ? `<button class="row-act-btn" data-proj-action="copy" data-proj="${escapeHtml(
                        p.project
                      )}" type="button">${escapeHtml(tr("复制话术", "Copy"))}</button>`
                    : ""
                }
                <button
                  class="row-act-btn"
                  data-proj-action="open"
                  data-proj="${escapeHtml(p.project)}"
                  title="${escapeHtml(tr("在资源管理器打开", "Open folder"))}"
                  type="button"
                >${escapeHtml(tr("打开", "Open"))}</button>
                <button
                  class="row-act-btn"
                  data-proj-action="mute"
                  data-proj="${escapeHtml(p.project)}"
                  title="${escapeHtml(tr("暂停或恢复小卡提醒", "Mute or unmute compact alert"))}"
                  type="button"
                >${escapeHtml(muteLabel)}</button>
              </div>
            </div>
            <div class="proj-tags">${tagsHtml}</div>
          </div>
        `;
      })
      .join("");
  }

  function renderData() {
    renderCompact();
    renderExpandedDdls();
    renderExpandedProjects();
  }

  window.onWallpaperSync = (wp) => applyWallpaperSync(wp);

  window.onHostState = (st) => {
    if (!st) return;
    if (isModeMorphing) {
      pendingHostState = st;
      return;
    }
    hostState = Object.assign({}, hostState, st);
    applyState();
  };

  window.onWidgetData = (data) => {
    if (!data) return;
    if (isModeMorphing) {
      pendingWidgetData = data;
      return;
    }
    widgetData = data;
    renderData();
  };

  async function bootstrap() {
    const params = new URLSearchParams(window.location.search);
    if (params.get("mode")) hostState.mode = params.get("mode");
    if (params.get("theme")) {
      hostState.glass_theme = params.get("theme");
      hostState.effective_theme = params.get("theme");
    }
    if (params.get("lang")) hostState.language = params.get("lang");

    if (window.__PREVIEW_PAYLOAD__) {
      if (window.__PREVIEW_PAYLOAD__.state) {
        hostState = Object.assign({}, hostState, window.__PREVIEW_PAYLOAD__.state);
      }
      if (window.__PREVIEW_PAYLOAD__.data) {
        widgetData = window.__PREVIEW_PAYLOAD__.data;
      }
      applyState();
      return;
    }

    const a = api();
    if (!a) {
      applyState();
      return;
    }
    try {
      const init = await a.get_initial_payload();
      if (init) {
        if (init.state) hostState = Object.assign({}, hostState, init.state);
        if (init.data) widgetData = init.data;
      }
    } catch (_) {}
    applyState();
  }

  if (window.__PREVIEW_PAYLOAD__ || (window.pywebview && window.pywebview.api)) {
    bootstrap();
  } else {
    applyState();
    window.addEventListener("pywebviewready", bootstrap, { once: true });
  }
})();
