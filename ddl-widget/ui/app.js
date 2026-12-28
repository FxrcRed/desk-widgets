(() => {
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  const shell = document.getElementById("glass-shell");
  const ctxMenu = document.getElementById("ctx-menu");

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
    if (!wp || wp.version < hostState.wallpaper?.version) return;
    hostState.wallpaper = wp;
    window.LiquidGlass.sync(wp);
  }

  const finishPointerOp = CardUI.bindPointer({
    api, busy: () => isModeMorphing, closeMenu: closeContextMenu,
    sync: applyWallpaperSync, toggle: smoothSwitchMode,
  });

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

    isModeMorphing = true;
    await finishPointerOp();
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

      if (info.state && !CardUI.stale(info.state, hostState)) Object.assign(hostState, info.state);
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
        window.onHostState(s);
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

  function focusNewDdlInput() {
    smoothSwitchMode("expanded", () => {
      resetDdlForm();
      const inp = document.getElementById("ddl-title-input");
      if (inp) inp.focus();
    });
  }

  const callStateAction = CardUI.stateActions(api, err => console.error("Action failed:", err));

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

  document.getElementById("btn-quick-add").addEventListener("click", focusNewDdlInput);
  document.getElementById("btn-compact-more").addEventListener("click", focusNewDdlInput);
  document.getElementById("compact-health-main").addEventListener("click", () => {
    if (widgetData && widgetData.health && widgetData.health.attention_count > 0) {
      setProjFilter("attention");
    } else setProjFilter("all");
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
    if (ddlFilter === val) return;
    ddlFilter = val;
    document.querySelectorAll("#ddl-filter-group .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.ddlFilter === val);
    });
    renderExpandedDdls();
  }

  function setProjFilter(val) {
    if (projFilter === val) return;
    projFilter = val;
    document.querySelectorAll("#proj-filter-group .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.projFilter === val);
    });
    if (hostState.mode === "expanded") renderExpandedProjects();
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
  const catInput = document.getElementById("ddl-category-input");
  const noteInput = document.getElementById("ddl-note-input");
  const submitBtn = document.getElementById("ddl-submit-btn");
  const cancelBtn = document.getElementById("ddl-cancel-btn");
  const formErr = document.getElementById("ddl-form-err");

  const CATEGORY_META = {
    billing: { zh: "套餐 · 赠金", en: "Plans & Credits" },
    project: { zh: "项目 · 竞赛", en: "Projects & Contests" },
    general: { zh: "其他事项", en: "General" },
  };

  function categoryLabel(cat) {
    const meta = CATEGORY_META[cat] || CATEGORY_META.general;
    return isEn() ? meta.en : meta.zh;
  }

  function syncCategorySelectLabels() {
    if (!catInput) return;
    for (const opt of catInput.options) {
      const lbl = categoryLabel(opt.value);
      if (opt.text !== lbl) opt.text = lbl;
    }
  }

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
    if (catInput) catInput.value = "project";
    noteInput.value = "";
    cancelBtn.hidden = true;
    submitBtn.textContent = tr("+ 添加", "+ Add");
    showFormError("");
  }

  function beginEditDdl(item) {
    editingDdlId = item.id;
    titleInput.value = item.title || "";
    dateInput.value = item.due_date || defaultDueDateIso(7);
    if (catInput) catInput.value = CATEGORY_META[item.category] ? item.category : "general";
    noteInput.value = item.note || "";
    cancelBtn.hidden = false;
    submitBtn.textContent = tr("保存", "Save");
    showFormError("");
    titleInput.focus();
  }

  cancelBtn.addEventListener("click", resetDdlForm);

  ddlForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (submitBtn.disabled) return;
    const title = titleInput.value.trim();
    const due = dateInput.value.trim();
    const category = catInput ? catInput.value : "general";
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
    const submittedId = editingDdlId;
    submitBtn.disabled = true;
    try {
      const res = editingDdlId
        ? await a.update_ddl(editingDdlId, title, due, note, category)
        : await a.add_ddl(title, due, note, category);
      if (res && res.ok) {
        if (res?.data) window.onWidgetData(res.data);
        if (editingDdlId === submittedId && title === titleInput.value.trim() &&
            due === dateInput.value && note === noteInput.value.trim() &&
            (!catInput || category === catInput.value)) resetDdlForm();
      } else {
        showFormError((res && res.error) || tr("保存失败", "Could not save"));
      }
    } catch (_) {
      showFormError(tr("保存时出现错误", "Save error"));
    } finally {
      submitBtn.disabled = false;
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
    if (act !== "toggle" && act !== "delete") return;
    const res = act === "toggle" ? await a.toggle_ddl(id) : await a.delete_ddl(id);
    if (res?.ok && act === "delete" && editingDdlId === id) resetDdlForm();
    if (res?.data) window.onWidgetData(res.data);
  });

  document.getElementById("btn-restore-auto").addEventListener("click", async () => {
    const a = api();
    if (!a) return;
    const res = await a.restore_hidden_auto();
    if (res?.data) window.onWidgetData(res.data);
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
      if (res?.data) window.onWidgetData(res.data);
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
    if (!btn?.dataset.action) return;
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
    else if (act === "cycle-lang") callStateAction((x) => x.cycle_language());
    else if (act === "open-root") a.open_projects_root();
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
    document.getElementById("ctx-lbl-refresh").textContent = tr("立即巡检项目", "Scan Projects Now");
    document.getElementById("ctx-lbl-copy").textContent = tr("复制整理话术", "Copy Wrap-Up Prompt");
    document.getElementById("ctx-mode-text").textContent =
      hostState.mode === "expanded"
        ? tr("收起为桌面小卡", "Collapse to Compact")
        : tr("展开管理面板", "Expand Panel");
    document.getElementById("ctx-lbl-theme").textContent = tr("玻璃主题", "Glass Theme");
    const themes = isEn()
      ? { dark: "Dark", light: "Light", clear: "Clear", auto: "Auto" }
      : { dark: "深色", light: "浅色", clear: "清透水滴", auto: "跟随系统" };
    for (const option of themePicker.options) {
      if (option.text !== themes[option.value]) option.text = themes[option.value];
    }
    themePicker.value = hostState.glass_theme;
    document.getElementById("ctx-lbl-lang").textContent = "Language / 语言";
    document.getElementById("ctx-lang-val").textContent = isEn() ? "EN" : "中文";
    document.getElementById("ctx-lbl-root").textContent = tr("打开项目总文件夹", "Open Projects Folder");
    document.getElementById("ctx-lbl-reset").textContent = tr("重置位置与尺寸", "Reset Position & Size");
    document.getElementById("ctx-lbl-auto").textContent = tr("开机自动启动", "Launch at Startup");
    const quitLabel = hostState.unified ? tr("退出 Desk Widgets", "Quit Desk Widgets") : tr("退出小组件", "Quit Widget");
    document.getElementById("ctx-lbl-quit").textContent = quitLabel;
    document.getElementById("btn-close").title = quitLabel;
    document.getElementById("ctx-chk-auto").textContent = hostState.autostart ? "✓" : "";
  }

  function applyState() {
    syncContextMenuLabels();
    document.getElementById("autostart-dot").classList.toggle("on", !!hostState.autostart);
    updateStatus();
    if (!CardUI.applyShell(hostState)) return;
    document.getElementById("btn-theme").title = tr("切换深色 / 浅色 / 清透水滴", "Switch Dark / Light / Clear");
    document.getElementById("btn-mode").title = tr("展开 / 收起", "Expand / collapse");
    document.getElementById("btn-quick-add").title = tr("新增截止事项", "Add deadline");
    document.getElementById("btn-refresh").title = tr("刷新项目与壁纸", "Scan projects & wallpaper");
    document.getElementById("btn-autostart").title = tr("切换开机自启", "Toggle autostart");
    document.getElementById("btn-compact-copy").title = tr("复制整理话术", "Copy wrap-up prompt");

    document.getElementById("brand-title").textContent =
      hostState.mode === "expanded"
        ? tr("DDL 与项目状态提醒", "DDL & Project Alerts")
        : tr("DDL · 提醒", "DDL & Alerts");

    document.getElementById("btn-autostart-label").textContent = tr("开机自启", "Autostart");
    document.getElementById("btn-lang-label").textContent = isEn() ? "中文" : "EN";

    document.getElementById("compact-health-main").title = tr("查看项目体检详情", "View project health details");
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
    syncCategorySelectLabels();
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

  function formatCompactSub(item) {
    return String(item.due_date || "").slice(5, 10);
  }

  function groupDdlsByCategory(items) {
    const buckets = new Map();
    for (const item of items) {
      const cat = CATEGORY_META[item.category] ? item.category : "general";
      if (!buckets.has(cat)) buckets.set(cat, []);
      buckets.get(cat).push(item);
    }
    const groups = Array.from(buckets.entries()).map(([cat, list]) => ({
      cat,
      items: list,
      minDays: Math.min(...list.map((x) => (typeof x.days_left === "number" ? x.days_left : 9999))),
    }));
    const order = { project: 0, billing: 1, general: 2 };
    groups.sort((a, b) => a.minDays - b.minDays || (order[a.cat] ?? 9) - (order[b.cat] ?? 9));
    return groups;
  }

  function renderCompact() {
    const ddlBox = document.getElementById("compact-ddl-list");
    const moreBtn = document.getElementById("btn-compact-more");
    const hDot = document.getElementById("compact-health-dot");
    const hHead = document.getElementById("compact-health-headline");
    const hSub = document.getElementById("compact-health-sub");

    if (!widgetData) {
      hHead.textContent = tr("正在巡检项目…", "Scanning projects…");
      hSub.textContent = "";
      moreBtn.textContent = tr("+ 新建", "+ New");
      ddlBox.innerHTML = `<div class="c-add-placeholder" data-compact-add="1">${escapeHtml(
        tr("+ 添加近期截止事项", "+ Add a deadline")
      )}</div>`;
      return;
    }

    const activeDdls = (widgetData.ddls || []).filter((d) => !d.done);
    moreBtn.textContent =
      activeDdls.length > 0 ? tr(`共 ${activeDdls.length} 项 · + 新建`, `${activeDdls.length} · + New`) : tr("+ 新建", "+ New");

    if (!activeDdls.length) {
      ddlBox.innerHTML = `
        <button class="c-add-placeholder" data-compact-add="1" type="button">
          ${escapeHtml(tr("+ 点击添加第一个截止日期", "+ Add your first deadline"))}
        </button>
      `;
    } else {
      const groups = groupDdlsByCategory(activeDdls);
      const showGroupHeaders = groups.length > 1 || groups[0].cat !== "general";
      ddlBox.innerHTML = groups
        .map((grp) => {
          const rowsHtml = grp.items
            .map((item) => {
              const badge = isEn() ? item.badge_en : item.badge_zh;
              const dotCls = urgencyDotClass(item.urgency);
              const subText = formatCompactSub(item);
              return `
                <div class="c-ddl-row" title="${escapeHtml(item.due_date)}${item.note ? " · " + escapeHtml(item.note) : ""}">
                  <div class="c-ddl-left">
                    <span class="dot ${dotCls}"></span>
                    <span class="c-ddl-title">${escapeHtml(item.title)}</span>
                  </div>
                  <div class="c-ddl-right">
                    <span class="c-ddl-sub">${escapeHtml(subText)}</span>
                    <span class="ddl-pill tone-${escapeHtml(item.urgency)}">${escapeHtml(badge)}</span>
                  </div>
                </div>
              `;
            })
            .join("");
          const headHtml = showGroupHeaders
            ? `<div class="c-ddl-group-head">
                 <span class="c-ddl-group-title"><span class="c-ddl-group-dot cat-${escapeHtml(grp.cat)}"></span>${escapeHtml(categoryLabel(grp.cat))}</span>
                 <span class="c-ddl-group-count">${grp.items.length}</span>
               </div>`
            : "";
          return `<div class="c-ddl-group">${headHtml}${rowsHtml}</div>`;
        })
        .join("");
    }

    const health = widgetData.health || {};
    const tone = health.tone || "ok";
    hDot.className = "dot" + (tone === "danger" ? " danger" : tone === "warn" ? " warn" : "");
    hHead.textContent = isEn()
      ? health.headline_en || "All projects saved"
      : health.headline_zh || "全部已存档 · 笔记长度正常";
    hSub.textContent = isEn() ? health.subline_en || "" : health.subline_zh || "";
  }

  function updateStatus() {
    if (!widgetData) return;
    const topDot = document.getElementById("status-dot");
    const tone = widgetData.health?.tone;
    const hasRed = (widgetData.urgent_ddl_count || 0) > 0 || tone === "danger";
    const hasWarn = (widgetData.soon_ddl_count || 0) > 0 || tone === "warn";
    topDot.classList.toggle("danger", hasRed && !hostState.refreshing);
    topDot.classList.toggle("warn", !hasRed && hasWarn && !hostState.refreshing);
  }

  // Retain unchanged rows, including keyboard focus and in-progress copy feedback.
  function updateRows(list, rows, key, render) {
    const scroll = list.scrollTop;
    const old = new Map(Array.from(list.children, node => [node.dataset.key, node]));
    let cursor = list.firstElementChild;
    const template = document.createElement("template");
    for (const row of rows) {
      const id = key(row);
      const markup = render(row);
      let node = old.get(id);
      if (node?.markup !== markup) {
        template.innerHTML = markup;
        node = template.content.firstElementChild;
        node.dataset.key = id;
        node.markup = markup;
      } else old.delete(id);
      if (cursor !== node) list.insertBefore(node, cursor);
      cursor = node.nextElementSibling;
    }
    for (const node of old.values()) node.remove();
    list.scrollTop = scroll;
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

    updateRows(listEl, filtered, item => item.id, item => {
        const badge = isEn() ? item.badge_en : item.badge_zh;
        const srcTag = item.source === "auto" ? tr("自动同步", "Auto") : "";
        const metaParts = [categoryLabel(item.category), item.due_date];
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
    });
  }

  function renderExpandedProjects() {
    const listEl = document.getElementById("exp-proj-list");
    const badgeEl = document.getElementById("exp-proj-badge");
    const scanPill = document.getElementById("scan-time-pill");
    const bDot = document.getElementById("exp-health-dot");
    const bHead = document.getElementById("exp-health-headline");
    const bSub = document.getElementById("exp-health-sub");

    if (!widgetData?.health) {
      scanPill.textContent = tr("巡检中…", "Scanning…");
      bHead.textContent = tr("正在巡检项目…", "Scanning projects…");
      bSub.textContent = "";
      listEl.innerHTML = "";
      return;
    }

    const h = widgetData.health;
    scanPill.textContent = isEn() ? `Checked ${h.scanned_at || "--:--"}` : `${h.scanned_at || "--:--"} 已巡检`;
    badgeEl.textContent =
      h.attention_count > 0
        ? tr(`${h.attention_count} 项需关注`, h.attention_count === 1 ? "1 alert" : `${h.attention_count} alerts`)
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

    updateRows(listEl, filtered, p => p.project, p => {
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
    });
  }

  function renderData() {
    updateStatus();
    if (hostState.mode === "expanded") {
      renderExpandedDdls();
      renderExpandedProjects();
    } else renderCompact();
  }

  window.onWallpaperSync = (wp) => applyWallpaperSync(wp);

  window.onHostState = (st) => {
    if (!st || CardUI.stale(st, hostState) || CardUI.stale(st, pendingHostState)) return;
    if (isModeMorphing) {
      pendingHostState = st;
      return;
    }
    hostState = Object.assign({}, hostState, st);
    applyState();
  };

  window.onWidgetData = (data) => {
    if (!data || (data.data_seq && data.data_seq <= Math.max(
      widgetData?.data_seq || 0, pendingWidgetData?.data_seq || 0))) return;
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
        if (init.state) window.onHostState(init.state);
        if (!widgetData && !pendingWidgetData && init.data) window.onWidgetData(init.data);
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
