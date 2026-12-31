// Shared by the three resizable cards. WebView bridge calls run on independent threads.
(() => {
  const controls = "button, input, select, textarea, label, a, [role=button], .top-actions";
  const dragBar = document.getElementById("drag-bar");

  function bindPointer({ api, busy, closeMenu, sync, toggle, onDesktopBlur }) {
    let active = null, seq = 0, ended = Promise.resolve();

    function finish() {
      const op = active;
      if (!op) return ended;
      active = null;
      cancelAnimationFrame(op.frame);
      if (op.el.hasPointerCapture(op.id)) op.el.releasePointerCapture(op.id);
      if (op.begin) {
        ended = op.begin.then(async ok => {
          if (!ok) return;
          await op.step;
          await op.bridge.end_pointer_op(op.seq);
        }).catch(() => {});
      }
      return ended;
    }

    function begin(op) {
      op.begin = ended.then(() => active === op && op.bridge.begin_pointer_op(op.edge, op.seq))
        .catch(() => false);
      op.begin.then(ok => {
        if (active !== op) return;
        if (!ok) finish();
        else {
          op.ready = true;
          if (op.dirty) schedule(op);
        }
      });
    }

    function schedule(op) {
      if (!op.ready || op.step || op.frame) return;
      op.frame = requestAnimationFrame(() => {
        op.frame = 0;
        if (active !== op) return;
        op.dirty = false;
        op.step = op.bridge.step_pointer_op().then(wp => {
          if (active === op && wp) sync(wp);
        }).catch(() => {}).finally(() => {
          op.step = null;
          if (active === op && op.dirty) schedule(op);
        });
      });
    }

    for (const el of [dragBar, ...document.querySelectorAll("[data-resize]")]) {
      el.addEventListener("pointerdown", e => {
        if (active || busy() || e.button !== 0 || e.target.closest(controls)) return;
        const bridge = api();
        if (!bridge) return;
        e.preventDefault();
        closeMenu();
        try { el.setPointerCapture(e.pointerId); } catch { return; }
        const edge = el.dataset.resize || "move";
        active = { el, edge, bridge, seq: ++seq, id: e.pointerId, x: e.clientX, y: e.clientY };
        if (edge !== "move") begin(active);
      });
      el.addEventListener("pointermove", e => {
        const op = active;
        if (op?.el !== el || op.id !== e.pointerId) return;
        if (!op.begin) {
          if (Math.hypot(e.clientX - op.x, e.clientY - op.y) < 4) return;
          begin(op);
        }
        op.dirty = true;
        schedule(op);
      });
      for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
        el.addEventListener(event, e => {
          if (active?.el === el && active.id === e.pointerId) finish();
        });
      }
    }
    dragBar.addEventListener("dblclick", e => {
      if (!e.target.closest(controls)) toggle();
    });
    window.onWidgetBlur = (opts) => {
      closeMenu();
      finish();
      if (opts?.collapseDesktop && onDesktopBlur) onDesktopBlur();
    };
    return finish;
  }

  // Keep clicks in input order even when a state push beats the bridge response.
  function stateActions(api, onError) {
    let tail = Promise.resolve();
    return fn => {
      tail = tail.then(async () => {
        const bridge = api();
        if (!bridge) return null;
        const state = await fn(bridge);
        if (state?.ok === false) throw Error(state.error);
        if (!state?.mode) return null;
        window.onHostState(state);
        return state;
      }).catch(error => { onError(error); return null; });
      return tail;
    };
  }

  function stale(incoming, current) {
    return incoming?.state_seq > 0 && incoming.state_seq <= (current?.state_seq || 0);
  }

  let lastView;
  function applyShell(state, extra) {
    const root = document.documentElement;
    const theme = state.effective_theme || "dark";
    if (root.dataset.theme !== theme) root.dataset.theme = theme;
    if (state.wallpaper) window.LiquidGlass.sync(state.wallpaper);
    document.getElementById("status-dot").classList.toggle("syncing", !!state.refreshing);
    document.getElementById("icon-refresh").classList.toggle("spin", !!state.refreshing);
    const key = [state.mode, state.language, extra].join("/");
    if (key === lastView) return false;
    lastView = key;
    root.dataset.mode = state.mode;
    root.lang = state.language === "zh" ? "zh-CN" : "en";
    document.querySelector("#icon-expand path").setAttribute("d", state.mode === "expanded"
      ? "M11 9H14.5V5.5M9 11H5.5V14.5M14.8 5.2L11 9M5.2 14.8L9 11"
      : "M12 4.5H15.5V8M8 15.5H4.5V12M15.3 4.7L11 9M4.7 15.3L9 11");
    return true;
  }

  window.CardUI = { bindPointer, stateActions, stale, applyShell };
})();
