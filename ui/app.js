(() => {
  // Prevent accidental file/link drag-and-drop from navigating the desktop WebView2 shell
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  const shell = document.getElementById("glass-shell");
  const wpLayer = document.getElementById("glass-wallpaper");
  const ctxMenu = document.getElementById("ctx-menu");

  let loadedWpVer = -1;
  let isModeMorphing = false;
  let pendingHostState = null;
  let pendingTokenData = null;

  let hostState = {
    mode: "compact",
    always_on_top: false,
    include_history: false,
    glass_theme: "dark",
    effective_theme: "dark",
    language: "en",
    autostart: false,
    refreshing: false,
  };
  let tokenData = null;
  let expRange = "14";
  let expSrc = "all";
  let selExpDay = null;

  function isEn() {
    return hostState.language === "en";
  }

  function tr(zh, en) {
    return isEn() ? en : zh;
  }

  const TOOL_META = {
    cx: { name: "Codex", color: "var(--cx)" },
    ag: { name: "Antigravity", color: "var(--ag)" },
    dsh: { name: "DeepSeek", color: "var(--dsh)" },
    cc: { name: "Claude", color: "var(--cc)" },
  };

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

  function fmtTok(n) {
    if (!n) return "0";
    if (isEn()) {
      if (n >= 1e9) return (n / 1e9).toFixed(2) + " B";
      if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e8 ? 0 : n >= 1e7 ? 1 : 2).replace(/\.0+$/, "") + " M";
      if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, "") + " K";
      return n.toLocaleString("en-US");
    }
    if (n >= 1e8) return (n / 1e8).toFixed(2) + " 亿";
    if (n >= 1e4) return (n / 1e4).toFixed(n >= 1e6 ? 0 : 1).replace(/\.0$/, "") + " 万";
    return n.toLocaleString("zh-CN");
  }

  function fmtAxis(n) {
    if (!n) return "0";
    if (isEn()) {
      if (n >= 1e9) return (n / 1e9).toFixed(1).replace(/\.0$/, "") + "B";
      if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1).replace(/\.0$/, "") + "M";
      if (n >= 1e3) return (n / 1e3).toFixed(0) + "K";
      return String(Math.round(n));
    }
    if (n >= 1e8) return (n / 1e8).toFixed(1).replace(/\.0$/, "") + "亿";
    if (n >= 1e4) return (n / 1e4).toFixed(n >= 1e5 ? 0 : 1).replace(/\.0$/, "") + "万";
    if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, "") + "k";
    return String(Math.round(n));
  }

  function niceAxisMax(maxRaw) {
    if (!maxRaw || maxRaw <= 0) return 1;
    const exp = Math.pow(10, Math.floor(Math.log10(maxRaw)));
    const frac = maxRaw / exp;
    const steps = [1, 1.2, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6, 8, 10];
    const nice = steps.find((s) => frac <= s) || 10;
    return nice * exp;
  }

  function pct(part, whole) {
    return whole ? ((part / whole) * 100).toFixed(1) + "%" : "0.0%";
  }

  function shortTime(ts) {
    if (!ts) return "--:--";
    const m = ts.match(/\d{2}:\d{2}/);
    return m ? m[0] : ts;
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

  // ---- Dynamic Specular Sheen following pointer ----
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

  // ---- Smooth Pointer-Capture Move (with 4px deadzone) & 8-Direction Resize ----
  let pointerOpSeq = 0;
  let activePointer = null; // { seq, el, edge, pointerId, started, startX, startY }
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
        // User already released pointer before begin_pointer_op resolved — clean up only this op's ctx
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
      if (dx * dx + dy * dy < 16) return; // 4px deadzone avoids accidental drag on dblclick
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

  // ---- Pure GPU Composited Mode Transition (synchronized viewport wait + zero flicker) ----
  function waitMs(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }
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

  async function smoothSwitchMode(targetMode) {
    if (isModeMorphing) return;
    const a = api();
    if (!a) return;
    if (!targetMode) {
      targetMode = hostState.mode === "expanded" ? "compact" : "expanded";
    }
    if (targetMode === hostState.mode) return;

    await finishPointerOp();
    isModeMorphing = true;
    closeContextMenu();
    try {
      // 1. Predict exact anchor corner so exit & enter directions always match
      let origin = "right top";
      try {
        const predicted = await a.preview_mode_origin(targetMode);
        if (predicted) origin = predicted;
      } catch (_) {}

      shell.style.transformOrigin = origin;
      shell.classList.remove("gpu-in-prep", "gpu-in");
      shell.classList.add("gpu-out");
      await waitForTransition(shell, "opacity", 130);

      // 2. While fully transparent, atomically resize Win32 window once
      const info = await a.switch_mode_window(targetMode);
      if (!info) {
        clearGpuClasses();
        return;
      }

      shell.classList.remove("gpu-out");
      shell.classList.add("gpu-in-prep");
      shell.style.transformOrigin = info.origin || origin;

      // Wait until Edge WebView2 process actually commits the new viewport size (zero mid-anim jump!)
      await waitForViewportSize(info.target_lw, info.target_lh, 180);

      if (info.wallpaper) applyWallpaperSync(info.wallpaper);
      if (info.state) hostState = Object.assign({}, hostState, info.state);
      applyState();

      // Let Chromium rasterize the final 1:1 DOM/SVG once while still opacity: 0
      await nextFrame();
      void shell.offsetWidth;

      // 3. Pure GPU compositor spring pop-in (only transform + opacity!)
      shell.classList.remove("gpu-in-prep");
      shell.classList.add("gpu-in");
      await waitForTransition(shell, "transform", 270);
    } finally {
      clearGpuClasses();
      isModeMorphing = false;
      // Flush any state/data updates queued during the 350ms transition
      if (pendingHostState) {
        const s = pendingHostState;
        pendingHostState = null;
        hostState = Object.assign({}, hostState, s);
        applyState();
      }
      if (pendingTokenData) {
        const d = pendingTokenData;
        pendingTokenData = null;
        tokenData = d;
        renderData();
      }
    }
  }

  window.triggerSmoothMode = (mode) => {
    smoothSwitchMode(mode);
  };

  dragBar.addEventListener("dblclick", (e) => {
    if (e.target.closest("button")) return;
    smoothSwitchMode();
  });

  document.querySelectorAll(".top-actions button").forEach((btn) => {
    btn.addEventListener("pointerdown", (e) => e.stopPropagation());
  });

  // ---- Top Bar Buttons ----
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

  document.getElementById("btn-refresh").addEventListener("click", () => {
    const a = api();
    if (a) a.refresh();
  });
  document.getElementById("btn-mode").addEventListener("click", () => smoothSwitchMode());
  document.getElementById("btn-close").addEventListener("click", () => {
    const a = api();
    if (a) a.quit_app();
  });
  document.getElementById("btn-history").addEventListener("click", () =>
    callStateAction((a) => a.toggle_include_history())
  );
  document.getElementById("btn-lang").addEventListener("click", () =>
    callStateAction((a) => a.cycle_language())
  );
  document.getElementById("btn-theme").addEventListener("click", () =>
    callStateAction((a) => a.cycle_glass_theme())
  );
  document.getElementById("btn-open-html").addEventListener("click", () => {
    const a = api();
    if (a) a.open_desktop_dashboard();
  });

  document.querySelectorAll("#exp-range-group .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      expRange = btn.dataset.range;
      document.querySelectorAll("#exp-range-group .seg-btn").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      selExpDay = null;
      renderExpandedTrend();
    });
  });

  // ---- Custom Liquid Glass Context Menu ----
  function closeContextMenu() {
    ctxMenu.hidden = true;
  }

  shell.addEventListener("contextmenu", (e) => {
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
    if (e.key === "Escape") closeContextMenu();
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
    if (!a) return;
    if (act === "refresh") a.refresh();
    else if (act === "toggle-mode") smoothSwitchMode();
    else if (act === "toggle-history") callStateAction((x) => x.toggle_include_history());
    else if (act === "cycle-theme") callStateAction((x) => x.cycle_glass_theme());
    else if (act === "cycle-lang") callStateAction((x) => x.cycle_language());
    else if (act === "open-dashboard") a.open_desktop_dashboard();
    else if (act === "reset-geo") callStateAction((x) => x.reset_geometry());
    else if (act === "toggle-autostart") callStateAction((x) => x.toggle_autostart());
    else if (act === "quit") a.quit_app();
  });

  function syncContextMenuLabels() {
    document.getElementById("ctx-lbl-refresh").textContent = tr("立即刷新统计", "Refresh Stats");
    document.getElementById("ctx-mode-text").textContent =
      hostState.mode === "expanded" ? tr("收起为紧凑模式", "Collapse to Compact") : tr("展开详细视图", "Expand Detailed View");
    document.getElementById("ctx-lbl-hist").textContent = tr("含历史数据（Claude）", "Include Claude Archive");
    document.getElementById("ctx-lbl-theme").textContent = tr("切换玻璃主题", "Switch Glass Theme");
    document.getElementById("ctx-lbl-lang").textContent = tr("语言 / Language", "Language / 语言");
    document.getElementById("ctx-lang-val").textContent = isEn() ? "EN" : "中文";
    document.getElementById("ctx-lbl-dash").textContent = tr("打开桌面完整看板", "Open Full Dashboard");
    document.getElementById("ctx-lbl-reset").textContent = tr("重置位置与尺寸", "Reset Position & Size");
    document.getElementById("ctx-lbl-auto").textContent = tr("开机自动启动", "Launch at Startup");
    document.getElementById("ctx-lbl-quit").textContent = tr("退出小组件", "Quit Widget");
    document.getElementById("ctx-chk-hist").textContent = hostState.include_history ? "✓" : "";
    document.getElementById("ctx-chk-auto").textContent = hostState.autostart ? "✓" : "";
    const themeNames = isEn()
      ? { dark: "Dark", light: "Light", auto: "System" }
      : { dark: "深色", light: "浅色", auto: "跟随系统" };
    document.getElementById("ctx-theme-val").textContent = themeNames[hostState.glass_theme] || (isEn() ? "Dark" : "深色");
  }

  function applyStaticI18n() {
    document.documentElement.lang = isEn() ? "en" : "zh-CN";
    document.getElementById("btn-history-label").textContent = tr("含 Claude", "With Claude");
    document.getElementById("btn-lang-label").textContent = isEn() ? "中文" : "EN";
    document.getElementById("compact-net-label").textContent = tr("净消耗", "Net");
    document.getElementById("compact-chart-title").textContent = tr("近 7 天趋势", "Last 7 Days");
    document.getElementById("exp-trend-title").textContent = tr("每日消耗趋势", "Daily Usage");
    document.getElementById("exp-models-title").textContent = tr("Top 模型分布", "Top Models");
    document.getElementById("exp-cache-title").textContent = tr("缓存命中与净消耗", "Cache Hit & Net Usage");
    document.getElementById("btn-open-html").textContent = tr("完整看板 ↗", "Dashboard ↗");
    const setTitle = (id, zh, en) => { const el = document.getElementById(id); if (el) el.title = tr(zh, en); };
    setTitle("btn-history", "切换是否包含历史 Claude 数据", "Toggle Claude historical archive");
    setTitle("btn-lang", "切换界面语言 (中文 / English)", "Switch language (EN / 中文)");
    setTitle("btn-theme", "切换深色 / 浅色 / 跟随系统", "Switch glass theme");
    setTitle("btn-refresh", "立即刷新 (F5)", "Refresh now (F5)");
    setTitle("btn-mode", "展开 / 收起", "Expand / collapse");
    setTitle("btn-close", "退出小组件", "Quit widget");
    const rangeMap = isEn()
      ? { "7": "7D", "14": "14D", "30": "30D", all: "All" }
      : { "7": "7天", "14": "14天", "30": "30天", all: "全部" };
    document.querySelectorAll("#exp-range-group .seg-btn").forEach((b) => {
      b.textContent = rangeMap[b.dataset.range] || b.textContent;
    });
    const legendEl = document.getElementById("exp-cache-legend");
    if (legendEl) {
      legendEl.innerHTML = isEn()
        ? `<span><i class="lg-dot" style="background:var(--c-cache)"></i>Cache Read</span>` +
          `<span><i class="lg-dot" style="background:var(--c-write)"></i>Cache Write</span>` +
          `<span><i class="lg-dot" style="background:var(--c-newin)"></i>New In</span>` +
          `<span><i class="lg-dot" style="background:var(--c-out)"></i>Output</span>`
        : `<span><i class="lg-dot" style="background:var(--c-cache)"></i>缓存读</span>` +
          `<span><i class="lg-dot" style="background:var(--c-write)"></i>缓存写</span>` +
          `<span><i class="lg-dot" style="background:var(--c-newin)"></i>新输入</span>` +
          `<span><i class="lg-dot" style="background:var(--c-out)"></i>输出</span>`;
    }
  }

  // ---- Apply Host State ----
  function applyState() {
    document.documentElement.dataset.theme = hostState.effective_theme || "dark";
    document.documentElement.dataset.mode = hostState.mode || "compact";
    if (hostState.wallpaper) applyWallpaperSync(hostState.wallpaper);

    const scopePill = document.getElementById("scope-pill");
    scopePill.hidden = !hostState.include_history;
    scopePill.textContent = tr("含 Claude", "With Claude");
    scopePill.classList.toggle("with-hist", !!hostState.include_history);

    const histBtn = document.getElementById("btn-history");
    histBtn.classList.toggle("active", !!hostState.include_history);

    const dot = document.getElementById("status-dot");
    const refIcon = document.getElementById("icon-refresh");
    dot.classList.toggle("syncing", !!hostState.refreshing);
    refIcon.classList.toggle("spin", !!hostState.refreshing);

    const modeIcon = document.getElementById("icon-expand");
    if (hostState.mode === "expanded") {
      modeIcon.innerHTML =
        `<path d="M11 9H14.5V5.5M9 11H5.5V14.5M14.8 5.2L11 9M5.2 14.8L9 11" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>`;
    } else {
      modeIcon.innerHTML =
        `<path d="M12 4.5H15.5V8M8 15.5H4.5V12M15.3 4.7L11 9M4.7 15.3L9 11" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>`;
    }

    if (!hostState.include_history && expSrc === "cc") {
      expSrc = "all";
    }
    applyStaticI18n();
    syncContextMenuLabels();
    if (tokenData) renderData();
  }

  // ---- Render All Data ----
  function renderData() {
    if (!tokenData) return;
    if (hostState.mode === "expanded") {
      renderExpanded();
    } else {
      renderCompact();
    }
  }

  function renderCompactBars() {
    if (!tokenData) return;
    const incHist = !!hostState.include_history;
    const barsWrap = document.getElementById("compact-bars");
    const last7 = (tokenData.days || []).slice(-7).map((d) => {
      const cc = incHist ? (d.cc || 0) : 0;
      const cx = d.cx || 0;
      const ag = d.ag || 0;
      const dsh = d.dsh || 0;
      return { day: d.day, cx, ag, dsh, cc, total: cx + ag + dsh + cc };
    });
    const maxV = Math.max(...last7.map((d) => d.total), 1);
    const W = Math.max(180, Math.round(barsWrap.clientWidth || 256));
    const H = Math.max(46, Math.round(barsWrap.clientHeight || 72));
    const padX = 6, padT = 6, padB = 18;
    const cw = W - padX * 2, ch = Math.max(20, H - padT - padB);
    const colW = cw / Math.max(last7.length, 1);
    const barW = Math.max(8, Math.min(16, colW * 0.40));
    const barRx = Math.min(4.5, barW * 0.32);
    const segGap = 1.5;

    let defs = "<defs>";
    let body = "";
    body += `<line x1="${padX}" y1="${padT + ch}" x2="${W - padX}" y2="${padT + ch}" stroke="var(--grid-line)" stroke-width="1" />`;

    last7.forEach((d, idx) => {
      const center = padX + colW * idx + colW / 2;
      const x = center - barW / 2;
      const isToday = idx === last7.length - 1;
      const safeDay = escapeHtml(d.day);

      body += `<g class="bar-hit" data-day="${safeDay}">`;
      body += `<rect class="bar-hl" x="${(padX + colW * idx + 2).toFixed(1)}" y="${padT}" width="${Math.max(4, colW - 4).toFixed(1)}" height="${ch}" rx="6" fill="var(--fg)" />`;

      const segs = [
        [d.cc, "var(--cc)"],
        [d.cx, "var(--cx)"],
        [d.ag, "var(--ag)"],
        [d.dsh, "var(--dsh)"],
      ].filter(([val]) => (val / maxV) * ch > 0.5);

      if (segs.length > 0) {
        const totalGap = segGap * (segs.length - 1);
        const availH = Math.max(4, ch - totalGap);
        const heights = segs.map(([val]) => Math.max(3, (val / maxV) * availH));
        const stackH = heights.reduce((a, b) => a + b, 0) + totalGap;
        const clampedH = Math.min(ch, stackH);
        const topY = padT + ch - clampedH;
        const botY = padT + ch;
        const r = Math.min(barRx, clampedH / 2, barW / 2);
        const clipId = `cb-clip-${idx}`;
        defs += `<clipPath id="${clipId}"><path d="M${x.toFixed(1)},${botY.toFixed(1)} L${x.toFixed(1)},${(topY + r).toFixed(1)} Q${x.toFixed(1)},${topY.toFixed(1)} ${(x + r).toFixed(1)},${topY.toFixed(1)} L${(x + barW - r).toFixed(1)},${topY.toFixed(1)} Q${(x + barW).toFixed(1)},${topY.toFixed(1)} ${(x + barW).toFixed(1)},${(topY + r).toFixed(1)} L${(x + barW).toFixed(1)},${botY.toFixed(1)} Z"/></clipPath>`;

        let curY = botY;
        body += `<g clip-path="url(#${clipId})">`;
        segs.forEach(([, col], sIdx) => {
          const h = heights[sIdx];
          curY -= h;
          body += `<rect x="${x.toFixed(1)}" y="${curY.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" fill="${col}" />`;
          curY -= segGap;
        });
        body += `</g>`;
      } else {
        body += `<rect x="${x.toFixed(1)}" y="${(padT + ch - 2).toFixed(1)}" width="${barW.toFixed(1)}" height="2" rx="1" fill="var(--track-bg)" />`;
      }
      const dayLabel = isToday ? tr("今日", "Now") : (isEn() ? escapeHtml(d.day.slice(8)) : escapeHtml(d.day.slice(8)) + "日");
      body += `<text x="${center.toFixed(1)}" y="${H - 3}" text-anchor="middle" font-size="11" fill="${isToday ? "var(--fg)" : "var(--muted)"}" font-weight="${isToday ? "700" : "400"}">${dayLabel}</text>`;
      body += `</g>`;
    });
    defs += "</defs>";
    const svg = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${defs}${body}</svg>`;

    barsWrap.innerHTML = svg;
    const byDay = Object.fromEntries(last7.map((d) => [d.day, d]));
    const readout = document.getElementById("compact-hover-readout");
    const sum7 = last7.reduce((s, x) => s + x.total, 0);
    const defaultReadout = last7.length ? `${tr("7日合计", "7d")} ${fmtTok(sum7)}` : "";
    readout.textContent = defaultReadout;

    barsWrap.querySelectorAll(".bar-hit").forEach((el) => {
      el.addEventListener("mouseenter", () => {
        const d = byDay[el.dataset.day];
        if (!d) return;
        readout.textContent = `${d.day.slice(5)} · ${fmtTok(d.total)}`;
      });
      el.addEventListener("mouseleave", () => {
        readout.textContent = defaultReadout;
      });
    });
  }

  function renderCompact() {
    const incHist = !!hostState.include_history;
    const today = tokenData.today || {};
    const yest = tokenData.yesterday || {};
    const todayVal = incHist ? (today.total || 0) : (today.active_total || 0);
    const todayNet = incHist ? (today.total_net || 0) : (today.active_net || 0);
    const yestVal = incHist ? (yest.total || 0) : (yest.active_total || 0);

    const todayValEl = document.getElementById("compact-today-val");
    const formattedToday = fmtTok(todayVal);
    const unitMatch = formattedToday.match(/^([0-9.,]+)\s*(.+)$/);
    if (unitMatch) {
      todayValEl.innerHTML = `<span class="hero-num">${escapeHtml(unitMatch[1])}</span><span class="hero-unit">${escapeHtml(unitMatch[2])}</span>`;
    } else {
      todayValEl.textContent = formattedToday;
    }
    todayValEl.title = tr(
      `今日用量 · 更新于 ${shortTime(tokenData.generated_at)} · 昨日 ${fmtTok(yestVal)}`,
      `Today's usage · Updated ${shortTime(tokenData.generated_at)} · Yesterday ${fmtTok(yestVal)}`
    );
    document.getElementById("compact-today-net").textContent = fmtTok(todayNet);
    document.getElementById("compact-net-chip").title = tr(
      `不含缓存读取的新输入 + 输出 · 昨日合计 ${fmtTok(yestVal)}`,
      `New input + output (excl. cache read) · Yesterday ${fmtTok(yestVal)}`
    );

    renderCompactBars();

    const sources = incHist ? ["cx", "ag", "dsh", "cc"] : ["cx", "ag", "dsh"];
    const baseTotal = incHist ? (tokenData.grand_total || 1) : (tokenData.active_grand_total || 1);
    const totals = tokenData.totals || {};

    document.getElementById("compact-tools").innerHTML = sources
      .map((src) => {
        const t = totals[src] || { total: 0, net: 0 };
        const ratio = (t.total / baseTotal) * 100;
        const barWidth = t.total > 0 ? Math.max(2, ratio) : 0;
        const m = TOOL_META[src];
        return `
          <div class="tool-row" title="${tr(`${m.name}：累计 ${fmtTok(t.total)} · 净消耗 ${fmtTok(t.net)}`, `${m.name}: Total ${fmtTok(t.total)} · Net ${fmtTok(t.net)}`)}">
            <div class="tool-name">
              <span class="dot" style="background:${m.color}"></span>
              <span>${m.name}</span>
            </div>
            <div class="tool-track">
              <div class="tool-fill" style="width:${barWidth.toFixed(1)}%;background:${m.color}"></div>
            </div>
            <div class="tool-pct">${pct(t.total, baseTotal)}</div>
          </div>
        `;
      })
      .join("");
  }

  function renderExpanded() {
    const incHist = !!hostState.include_history;
    const totals = tokenData.totals || {};
    const tCx = totals.cx || { total: 0, net: 0 };
    const tAg = totals.ag || { total: 0, net: 0 };
    const tDsh = totals.dsh || { total: 0, net: 0 };
    const tCc = totals.cc || { total: 0, net: 0 };
    const today = tokenData.today || {};

    const sumTotal = incHist ? (tokenData.grand_total || 0) : (tokenData.active_grand_total || 0);
    const sumNet = (tokenData.active_net_total || 0) + (incHist ? tCc.net : 0);
    const todayVal = incHist ? (today.total || 0) : (today.active_total || 0);
    const todayNet = incHist ? (today.total_net || 0) : (today.active_net || 0);
    const base = sumTotal || 1;

    const kpis = [
      {
        label: incHist ? tr("四家累计", "All-Time Total") : tr("活跃三家累计", "Active Total"),
        color: null,
        val: fmtTok(sumTotal),
        sub: `${tr("净", "Net")} ${fmtTok(sumNet)} · ${tr("今日", "Today")} ${fmtTok(todayVal)}`,
      },
      {
        label: "Codex",
        color: "var(--cx)",
        val: fmtTok(tCx.total),
        sub: `${pct(tCx.total, base)} · ${tr("净", "Net")} ${fmtTok(tCx.net)}`,
      },
      {
        label: "Antigravity",
        color: "var(--ag)",
        val: fmtTok(tAg.total),
        sub: `${pct(tAg.total, base)} · ${tr("净", "Net")} ${fmtTok(tAg.net)}`,
      },
      {
        label: "DeepSeek",
        color: "var(--dsh)",
        val: fmtTok(tDsh.total),
        sub: `${pct(tDsh.total, base)} · ${tr("净", "Net")} ${fmtTok(tDsh.net)}`,
      },
    ];
    if (incHist) {
      kpis.push({
        label: "Claude",
        color: "var(--cc)",
        val: fmtTok(tCc.total),
        sub: `${pct(tCc.total, base)} · ${tr("净", "Net")} ${fmtTok(tCc.net)}`,
      });
    }

    const fmtKpiHtml = (str) => {
      const m = String(str).match(/^([0-9.,]+)\s*(.+)$/);
      if (m) return `<span>${escapeHtml(m[1])}</span><span class="exp-kpi-unit">${escapeHtml(m[2])}</span>`;
      return escapeHtml(str);
    };

    const kpiGrid = document.getElementById("expanded-kpis");
    kpiGrid.style.setProperty("--kpi-cols", String(kpis.length));
    kpiGrid.innerHTML = kpis
      .map(
        (k) => `
        <div class="glass-inset exp-kpi">
          <div class="exp-kpi-lbl">
            ${k.color ? `<span class="dot" style="background:${k.color}"></span>` : ""}
            <span>${k.label}</span>
          </div>
          <div class="exp-kpi-val">${fmtKpiHtml(k.val)}</div>
          <div class="exp-kpi-sub" title="${escapeHtml(k.sub)}">${escapeHtml(k.sub)}</div>
        </div>
      `
      )
      .join("");

    const srcs = [
      ["all", tr("全部", "All")],
      ["cx", "Codex"],
      ["ag", "AG"],
      ["dsh", "DS"],
    ];
    if (incHist) srcs.push(["cc", "Claude"]);
    const srcWrap = document.getElementById("exp-src-group");
    srcWrap.innerHTML = srcs
      .map(
        ([k, lbl]) =>
          `<button class="seg-btn ${expSrc === k ? "active" : ""}" data-src="${k}">${lbl}</button>`
      )
      .join("");
    srcWrap.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        expSrc = btn.dataset.src;
        selExpDay = null;
        srcWrap.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
        renderExpandedTrend();
      });
    });

    renderExpandedTrend();
    renderExpandedModels();
    renderExpandedCache();
  }

  function renderExpandedTrend() {
    if (!tokenData) return;
    const incHist = !!hostState.include_history;
    const allDays = tokenData.days || [];
    const rawList =
      expRange === "7"
        ? allDays.slice(-7)
        : expRange === "14"
        ? allDays.slice(-14)
        : expRange === "30"
        ? allDays.slice(-30)
        : allDays;

    const vals = rawList.map((d) => {
      const cx = expSrc === "all" || expSrc === "cx" ? (d.cx || 0) : 0;
      const ag = expSrc === "all" || expSrc === "ag" ? (d.ag || 0) : 0;
      const dsh = expSrc === "all" || expSrc === "dsh" ? (d.dsh || 0) : 0;
      const cc = incHist && (expSrc === "all" || expSrc === "cc") ? (d.cc || 0) : 0;
      return { day: d.day, raw: d, cx, ag, dsh, cc, total: cx + ag + dsh + cc };
    });

    const maxRaw = Math.max(...vals.map((v) => v.total), 1);
    const yMax = niceAxisMax(maxRaw);

    let peakDay = vals[vals.length - 1]?.day;
    let peakVal = -1;
    vals.forEach((v) => {
      if (v.total > peakVal) {
        peakVal = v.total;
        peakDay = v.day;
      }
    });
    if (!selExpDay || !vals.some((v) => v.day === selExpDay)) selExpDay = peakDay;

    const wrap = document.getElementById("exp-trend-svg");
    const W = Math.max(300, Math.round(wrap.clientWidth || 640));
    const H = Math.max(104, Math.round(wrap.clientHeight || 148));
    const padL = 44, padR = 10, padT = 10, padB = 22;
    const cw = W - padL - padR, ch = Math.max(40, H - padT - padB);
    const colW = cw / Math.max(vals.length, 1);
    const barW = Math.max(6, Math.min(22, colW * 0.56));
    const barRx = Math.min(5, barW * 0.28);
    const segGap = 1.5;
    const ticks = [0, 0.5, 1].map((r) => r * yMax);
    const maxLabels = Math.max(4, Math.floor(cw / 54));
    const labelStep = Math.max(1, Math.ceil(vals.length / maxLabels));

    let defs = "<defs>";
    let body = "";
    ticks.forEach((t) => {
      const y = padT + ch - (t / yMax) * ch;
      body += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="var(--grid-line)" stroke-dasharray="${t === 0 ? "" : "3 3"}" />`;
      body += `<text x="${padL - 6}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" font-size="11" fill="var(--muted)" font-weight="400">${fmtAxis(t)}</text>`;
    });

    vals.forEach((v, i) => {
      const center = padL + colW * i + colW / 2;
      const x = center - barW / 2;
      const isSel = v.day === selExpDay;
      const safeDay = escapeHtml(v.day);

      body += `<g class="bar-hit" data-day="${safeDay}" data-sel="${isSel}">`;
      body += `<rect class="bar-hl" x="${(padL + colW * i + 1).toFixed(1)}" y="${padT}" width="${Math.max(2, colW - 2).toFixed(1)}" height="${ch}" rx="4" fill="var(--fg)" />`;

      const segs = [
        [v.cc, "var(--cc)"],
        [v.cx, "var(--cx)"],
        [v.ag, "var(--ag)"],
        [v.dsh, "var(--dsh)"],
      ].filter(([val]) => (val / yMax) * ch > 0.4);

      if (segs.length > 0) {
        const totalGap = segGap * (segs.length - 1);
        const availH = Math.max(4, ch - totalGap);
        const heights = segs.map(([val]) => Math.max(2.4, (val / yMax) * availH));
        const stackH = heights.reduce((a, b) => a + b, 0) + totalGap;
        const clampedH = Math.min(ch, stackH);
        const topY = padT + ch - clampedH;
        const botY = padT + ch;
        const r = Math.min(barRx, clampedH / 2, barW / 2);
        const clipId = `eb-clip-${i}`;
        defs += `<clipPath id="${clipId}"><path d="M${x.toFixed(1)},${botY.toFixed(1)} L${x.toFixed(1)},${(topY + r).toFixed(1)} Q${x.toFixed(1)},${topY.toFixed(1)} ${(x + r).toFixed(1)},${topY.toFixed(1)} L${(x + barW - r).toFixed(1)},${topY.toFixed(1)} Q${(x + barW).toFixed(1)},${topY.toFixed(1)} ${(x + barW).toFixed(1)},${(topY + r).toFixed(1)} L${(x + barW).toFixed(1)},${botY.toFixed(1)} Z"/></clipPath>`;

        let curY = botY;
        body += `<g clip-path="url(#${clipId})">`;
        segs.forEach(([, col], sIdx) => {
          const h = heights[sIdx];
          curY -= h;
          body += `<rect x="${x.toFixed(1)}" y="${curY.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" fill="${col}" />`;
          curY -= segGap;
        });
        body += `</g>`;
      }
      if (i % labelStep === 0 || i === vals.length - 1) {
        body += `<text x="${center.toFixed(1)}" y="${H - 5}" text-anchor="middle" font-size="11" fill="${isSel ? "var(--fg)" : "var(--muted)"}" font-weight="${isSel ? "700" : "400"}">${escapeHtml(v.day.slice(5))}</text>`;
      }
      body += `</g>`;
    });
    defs += "</defs>";
    const svg = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${defs}${body}</svg>`;

    wrap.innerHTML = svg;
    const byDay = Object.fromEntries(vals.map((v) => [v.day, v]));

    const showDay = (d) => {
      const readoutEl = document.getElementById("exp-day-readout");
      if (!d) {
        readoutEl.textContent = "";
        return;
      }
      const bits = [`<strong>${escapeHtml(d.day)}</strong>`, `${tr("合计", "Total")} <strong>${fmtTok(d.total)}</strong>`];
      if (d.cx) bits.push(`CX ${fmtTok(d.cx)}`);
      if (d.ag) bits.push(`AG ${fmtTok(d.ag)}`);
      if (d.dsh) bits.push(`DS ${fmtTok(d.dsh)}`);
      if (incHist && d.cc) bits.push(`CC ${fmtTok(d.cc)}`);
      readoutEl.innerHTML = bits.join(" · ");
    };

    wrap.querySelectorAll(".bar-hit").forEach((el) => {
      const pick = () => {
        selExpDay = el.dataset.day;
        wrap.querySelectorAll(".bar-hit").forEach((n) => {
          n.dataset.sel = n.dataset.day === selExpDay ? "true" : "false";
        });
        showDay(byDay[selExpDay]);
      };
      el.addEventListener("mouseenter", pick);
      el.addEventListener("click", pick);
    });
    showDay(byDay[selExpDay]);
  }

  function renderExpandedModels() {
    const incHist = !!hostState.include_history;
    const list = (tokenData.models || []).filter((m) => incHist || m.src !== "cc").slice(0, 6);
    const maxV = list[0]?.total || 1;
    document.getElementById("exp-models-sub").textContent = "Top 6";
    document.getElementById("exp-models-list").innerHTML = list
      .map((m) => {
        const meta = TOOL_META[m.src] || TOOL_META.cx;
        const safeName = escapeHtml(m.model);
        return `
          <div class="exp-model-row" title="${safeName} (${fmtTok(m.total)})">
            <div class="exp-model-name">
              <span class="dot" style="background:${meta.color}"></span>
              <span style="overflow:hidden;text-overflow:ellipsis;">${safeName}</span>
            </div>
            <div class="tool-track">
              <div class="tool-fill" style="width:${Math.max(3, (m.total / maxV) * 100).toFixed(1)}%;background:${meta.color}"></div>
            </div>
            <div class="exp-model-val">${fmtTok(m.total)}</div>
          </div>
        `;
      })
      .join("");
  }

  function renderExpandedCache() {
    const incHist = !!hostState.include_history;
    const totals = tokenData.totals || {};
    const items = [
      { key: "cx", name: "Codex" },
      { key: "ag", name: "Antigravity" },
      { key: "dsh", name: "DeepSeek" },
    ];
    if (incHist) items.push({ key: "cc", name: "Claude" });

    document.getElementById("exp-cache-list").innerHTML = items
      .map(({ key, name }) => {
        const t = totals[key] || { detailed_total: 0, cache_read: 0, cache_write: 0, new_in: 0, out: 0, net: 0 };
        const base = t.detailed_total || 1;
        const pCR = (t.cache_read / base) * 100;
        const pCW = (t.cache_write / base) * 100;
        const pNI = (t.new_in / base) * 100;
        const pOU = (t.out / base) * 100;
        return `
          <div class="cache-item">
            <div class="cache-head">
              <span>${name}</span>
              <span class="cache-hit">${tr("命中", "Hit")} ${pCR.toFixed(1)}% · ${tr("净", "Net")} ${fmtTok(t.net)}</span>
            </div>
            <div class="cache-bar">
              ${t.cache_read > 0 ? `<div style="width:${pCR.toFixed(2)}%;background:var(--c-cache)" title="${tr("缓存读", "Cache Read")} ${fmtTok(t.cache_read)}"></div>` : ""}
              ${t.cache_write > 0 ? `<div style="width:${Math.max(1, pCW).toFixed(2)}%;background:var(--c-write)" title="${tr("缓存写", "Cache Write")} ${fmtTok(t.cache_write)}"></div>` : ""}
              ${t.new_in > 0 ? `<div style="width:${Math.max(1, pNI).toFixed(2)}%;background:var(--c-newin)" title="${tr("新输入", "New Input")} ${fmtTok(t.new_in)}"></div>` : ""}
              ${t.out > 0 ? `<div style="width:${Math.max(1, pOU).toFixed(2)}%;background:var(--c-out)" title="${tr("输出", "Output")} ${fmtTok(t.out)}"></div>` : ""}
            </div>
          </div>
        `;
      })
      .join("");
  }

  // ---- Host Callbacks (queue updates during mode transitions so animation never glitches) ----
  window.onHostState = (state) => {
    if (!state) return;
    if (isModeMorphing) {
      pendingHostState = Object.assign({}, pendingHostState || {}, state);
      return;
    }
    hostState = Object.assign({}, hostState, state);
    applyState();
  };

  window.onTokenData = (data) => {
    if (!data) return;
    if (isModeMorphing) {
      pendingTokenData = data;
      return;
    }
    tokenData = data;
    renderData();
  };

  window.onWidgetBlur = () => {
    closeContextMenu();
    finishPointerOp();
  };

  window.onWallpaperSync = (wp) => {
    applyWallpaperSync(wp);
  };

  async function bootstrap() {
    const a = api();
    if (!a) return;
    try {
      const payload = await a.get_initial_payload();
      if (payload && payload.state) {
        hostState = Object.assign({}, hostState, payload.state);
      }
      if (payload && payload.data) {
        tokenData = payload.data;
      }
      applyState();
    } catch (err) {
      console.error("Bootstrap error:", err);
    }
  }

  // ---- Re-render ONLY 1:1 SVGs when user resizes widget (zero unnecessary DOM rebuild) ----
  let resizeRaf = 0;
  const ro = new ResizeObserver(() => {
    if (!tokenData || isModeMorphing) return;
    if (resizeRaf) cancelAnimationFrame(resizeRaf);
    resizeRaf = requestAnimationFrame(() => {
      if (hostState.mode === "expanded") renderExpandedTrend();
      else renderCompactBars();
    });
  });
  ro.observe(document.getElementById("compact-bars"));
  ro.observe(document.getElementById("exp-trend-svg"));

  if (window.pywebview && window.pywebview.api) {
    bootstrap();
  } else {
    window.addEventListener("pywebviewready", bootstrap);
  }
})();
