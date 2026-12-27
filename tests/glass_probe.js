// Loaded before the engine only in the isolated WebView2 smoke fixture.
(() => {
  const errors = [], pending = new Set();
  const stats = window.probe = { errors, draws: 0, blur: 0, uploads: 0, links: 0 };
  addEventListener("securitypolicyviolation", e => errors.push(e.violatedDirective + " " + e.blockedURI));
  addEventListener("error", e => errors.push(e.message || e.target.src || "resource error"), true);
  addEventListener("unhandledrejection", e => errors.push(String(e.reason)));
  console.error = (...args) => errors.push(args.join(" "));
  const schedule = window.requestAnimationFrame.bind(window);
  const cancel = window.cancelAnimationFrame.bind(window);
  window.requestAnimationFrame = fn => {
    const id = schedule(t => {
      pending.delete(id);
      fn(t);
    });
    pending.add(id);
    return id;
  };
  window.cancelAnimationFrame = id => {
    pending.delete(id);
    cancel(id);
  };
  const prototype = WebGL2RenderingContext.prototype;
  const { drawArrays, texImage2D, linkProgram } = prototype;
  let gl, offscreen = false;
  prototype.linkProgram = function(program) {
    gl = this;
    linkProgram.call(this, program);
    if (!this.getProgramParameter(program, this.LINK_STATUS)) errors.push(this.getProgramInfoLog(program));
    stats.links++;
  };
  prototype.texImage2D = function(...args) {
    if (args.at(-1) instanceof HTMLImageElement) {
      if (!args.at(-1).src.startsWith("data:image/jpeg;base64,")) errors.push("Bad image URL");
      stats.uploads++;
    }
    return texImage2D.apply(this, args);
  };
  const bind = prototype.bindFramebuffer;
  prototype.bindFramebuffer = function(target, fb) {
    offscreen = !!fb;
    return bind.call(this, target, fb);
  };
  prototype.drawArrays = function(...args) {
    drawArrays.apply(this, args);
    if (offscreen) stats.blur++;
    else if (++stats.draws === 1) {
      const pixel = new Uint8Array(4);
      const read = (x,y) => {
        this.readPixels(x, y, 1, 1, this.RGBA, this.UNSIGNED_BYTE, pixel);
        return [...pixel];
      };
      stats.corner = read(0,0);
      stats.center = read(this.canvas.width >> 1,this.canvas.height >> 1);
    }
  };
  const root = document.documentElement;
  const layer = () => document.querySelector(".glass-wallpaper-layer");
  window.report = () => ({
    ...stats, active: root.classList.contains("webgl-glass"), theme: root.dataset.theme,
    fallback: getComputedStyle(layer()).visibility, pending: pending.size, glError: gl?.getError(),
    size: [innerWidth,innerHeight], dpr: devicePixelRatio, webview: navigator.userAgent,
  });
  window.exercise = () => {
    const popup = !!window.onReminderUpdate;
    const wp = { ...window.fixtureWP };
    const update = theme => {
      const state = { effective_theme: theme, glass_theme: theme, wallpaper: wp };
      if (popup) window.onReminderUpdate(state);
      else window.onHostState(state);
    };
    stats.beforeDrag = stats.draws;
    const start = performance.now();
    for (let i = 0; i < 60; i++) {
      wp.win_lx++;
      if (popup) window.onReminderUpdate({ wallpaper: { ...wp } });
      else window.onWallpaperSync({ ...wp });
    }
    stats.syncMs = (performance.now()-start)/60;
    stats.afterDrag = [stats.blur,stats.draws,stats.uploads];
    update("light");
    update("clear");
    update("clear");
    stats.afterTheme = [stats.blur,stats.draws,stats.uploads];
    layer().parentElement.dispatchEvent(new PointerEvent("pointermove", { clientX: innerWidth - 8, clientY: 20 }));
  };
  window.checkInteractions = () => {
    const $ = selector => document.querySelector(selector);
    const check = (ok, msg) => { if (!ok) errors.push(msg); };
    const rect = el => JSON.stringify(el.getBoundingClientRect());
    const buttons = selector => Array.from(document.querySelectorAll(selector), rect).join();
    const start = stats.draws;
    const pointer = el => {
      // pywebview injects its own mousedown listener independently of Pointer Events.
      const bridge = window.pywebview;
      const callback = bridge._jsApiCallback;
      bridge._jsApiCallback = (fn, ...args) => {
        if (fn === "pywebviewMoveWindow") errors.push("native drag on " + el.tagName);
        else callback.call(bridge, fn, ...args);
      };
      try {
        for (const type of ["mousedown", "mousemove", "mouseup"]) {
          el.dispatchEvent(new MouseEvent(type, {
            bubbles: true, clientX: type === "mousedown" ? 12 : 13, clientY: 15
          }));
        }
      } finally {
        bridge._jsApiCallback = callback;
      }
      for (const type of ["pointerdown", "pointermove", "pointerup", "dblclick"]) {
        el.dispatchEvent(new PointerEvent(type, {
          bubbles: true, pointerId: 55, clientX: type === "pointerdown" ? 10 : 350, clientY: 20
        }));
      }
    };
    if (window.onReminderUpdate) {
      onReminderUpdate({ language: "zh", phase: "resting", tracker_seq: 5 });
      onReminderUpdate({ language: "en", phase: "reminding", tracker_seq: 4 });
      check(root.lang === "zh-CN" && $("#btn-start-rest").hidden, "stale popup");
      onReminderUpdate({ phase: "break_done", tracker_seq: 6 });
      check($("#btn-start-rest").textContent.includes("继续"), "missing popup language");
      pointer($("#btn-start-rest"));
    } else {
      let seq = 10;
      const push = fields => onHostState({ state_seq: ++seq, ...fields });
      const top = buttons(".top-actions button");
      push({ language: "en" });
      check(top === buttons(".top-actions button"), "top buttons moved");
      onHostState({ state_seq: 9, mode: "compact", language: "zh" });
      check(root.dataset.mode === "expanded" && root.lang === "en", "stale state");
      for (const button of document.querySelectorAll(".top-actions button")) pointer(button.firstElementChild || button);
      const stable = selector => {
        const node = $(selector);
        const before = rect(node);
        push({ refreshing: true });
        push({ refreshing: false });
        check(node === $(selector) && before === rect(node), "refresh replaced " + selector);
      };
      const cycle = group => {
        const layout = buttons(group);
        for (const button of document.querySelectorAll(group)) {
          if (button.hidden) continue;
          button.click();
          check(layout === buttons(group), "selection shifted " + group);
        }
      };
      if (window.onTokenData) {
        const days = Array.from({length: 150}, (_, i) =>
          ({ day: new Date(Date.UTC(2026, 0, i+1)).toISOString().slice(0,10), cx: i+1, ag: 2, dsh: 3, cc: 4 }));
        onTokenData({ days });
        push({ include_history: true });
        cycle("#exp-range-group button");
        cycle("#exp-src-group button");
        stable("#exp-trend-svg svg");
        const bars = document.querySelectorAll("#exp-trend-svg .bar-hl");
        check(bars.length === days.length && bars[0].getBBox().width <= $("#exp-trend-svg").clientWidth / days.length, "overlapping bars");
        push({ include_history: false });
        check($("[data-src=cc]").hidden && $("[data-src=all]").classList.contains("active"), "Claude filter stuck");
      } else if (window.onHealthData) {
        const schedule = Array.from({length: 24}, (_, i) => ({row:i+4, date:"01/01", weekday:"周一",
          plan_masked:"Walk", duration_masked:"30", pelvic_count:1, pelvic_target:3, ex_group:"Walk"}));
        onHealthData({ok:true, privacy_mask:true, schedule, today_row:schedule[0], file_version:"v1", data_seq:1});
        stable("#exp-btn-done");
        cycle("#exp-tab-group button");
        const body = $("#exp-tab-body");
        const input = $("#set-work-min");
        input.value = "53";
        input.dispatchEvent(new Event("input"));
        body.scrollTop = 80;
        const y = body.scrollTop, preview = rect($("#preview-bgm"));
        push({ sound_enabled:true, bgm_enabled:true, bgm_preview:true, autostart:true });
        check(input === $("#set-work-min") && input.value === "53" && body.scrollTop === y &&
          preview === rect($("#preview-bgm")), "settings reset or moved");
        $("[data-tab=exercises]").click();
        cycle("[data-exf]");
        $("[data-tab=schedule]").click();
        body.scrollTop = 130;
        $("[data-edit-sched]").click();
        $("#ed-plan").value = "draft";
        $("[data-tab=schedule]").click();
        stable("#ed-plan");
        check($("#ed-plan").value === "draft" && body.scrollTop > 0, "lost editor or scroll");
        $("#ed-cancel").click();
        $("[data-tab=settings]").click();
        check($("#set-work-min").value === "53" && body.scrollTop === y, "lost interval draft");
      } else {
        const ddls = Array.from({length: 22}, (_, i) => ({id:String(i), title:"Deadline " + i, due_date:"2026-12-29",
          done:false, urgency:"soon", badge_en:"3d", badge_zh:"3天"}));
        const project = {project:"project", name_en:"Example project", name_zh:"示例", needs_attention:true, prompt_en:"Wrap up project."};
        const health = {projects:[project], attention_count:1, headline_en:"Review", scanned_at:"14:00"};
        onWidgetData({ddls, health, data_seq:1});
        cycle("#ddl-filter-group button");
        cycle("#proj-filter-group button");
        stable("[data-ddl-action=toggle]");
        const list = $("#exp-ddl-list"), row = list.children[6], copy = $("[data-proj-action=copy]");
        list.scrollTop = 100;
        const scroll = list.scrollTop;
        ddls[0].done = true;
        onWidgetData({ddls, health, data_seq:2});
        onWidgetData({ddls:[], health, data_seq:1});
        check(scroll > 0 && list.scrollTop === scroll && row === list.children[6] &&
          copy === $("[data-proj-action=copy]") && $(".chk-btn.checked"), "DDL update lost rows");
        const box = rect(copy);
        copy.textContent = "Copied ✓";
        check(rect(copy) === box, "copy feedback moved");
        copy.textContent = "Copy";
      }
    }
    check(stats.draws === start && !pending.size, "controls triggered glass motion");
    stats.controlsChecked = true;
  };

  window.checkRapidActions = async () => {
    const api = window.pywebview.api;
    let switches = 0, submissions = 0;
    const saved = {preview_mode_origin: api.preview_mode_origin, switch_mode_window: api.switch_mode_window,
      add_ddl: api.add_ddl, copy_text: api.copy_text};
    try {
      if (window.onHealthData) {
        const $ = selector => document.querySelector(selector);
        $("[data-tab=schedule]").click();
        $("[data-edit-sched]").click();
        let resolveSave;
        const original = api.update_schedule_row;
        api.update_schedule_row = () => new Promise(resolve => { resolveSave = resolve; });
        $("#ed-plan").value = "first draft";
        $("#ed-save").click();
        $('[data-edit-sched="5"]').click();
        $("#ed-plan").value = "second draft";
        resolveSave({ok:true});
        await Promise.resolve();
        api.update_schedule_row = original;
        if ($("#ed-plan")?.value !== "second draft") errors.push("delayed save lost new editor");
        $("#ed-cancel").click();
      }
      if (window.onWidgetData) {
        const copyBtn = document.querySelector("[data-proj-action=copy]");
        const beforeBox = JSON.stringify(copyBtn.getBoundingClientRect());
        let copiedText = "";
        api.copy_text = async text => { copiedText = text; return true; };
        copyBtn.click();
        await Promise.resolve();
        await Promise.resolve();
        if (copiedText !== "Wrap up project." || !copyBtn.classList.contains("copied") ||
            JSON.stringify(copyBtn.getBoundingClientRect()) !== beforeBox) {
          errors.push("DDL copy prompt feedback broken");
        }
        const input = document.getElementById("ddl-title-input");
        api.add_ddl = async () => { submissions++; return {ok:true}; };
        input.value = "fixture";
        const form = document.getElementById("ddl-form");
        form.requestSubmit();
        form.requestSubmit();
        input.value = "new draft";
        await Promise.resolve();
        if (submissions !== 1 || input.value !== "new draft") errors.push("double submit or lost draft");
      }
      api.preview_mode_origin = async () => "right top";
      api.switch_mode_window = async mode => {
        switches++;
        // A refresh from before the switch is delivered during the transition.
        onHostState({mode:root.dataset.mode, state_seq:100 + switches*2});
        return {state:{mode, state_seq:101 + switches*2}, target_lw:innerWidth, target_lh:innerHeight};
      };
      for (const mode of ["compact", "expanded"]) {
        await Promise.all([triggerSmoothMode(mode), triggerSmoothMode(mode)]);
        if (root.dataset.mode !== mode) errors.push("late state reverted mode");
      }
      if (switches !== 2) errors.push("overlapping mode switches");
      stats.rapidChecked = true;
    } finally {
      Object.assign(api, saved);
    }
  };

  window.loseGlass = () => {
    const ext = gl.getExtension("WEBGL_lose_context");
    window.restoreGlass = () => ext.restoreContext();
    ext.loseContext();
  };
})();
