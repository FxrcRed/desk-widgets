import threading


class _CoalescingJsWorker:
    """Isolated per-window JS push thread that coalesces keyed updates so stale ticks never pile up."""

    def __init__(self, name: str, get_window_fn, stop_event: threading.Event):
        self._get_window = get_window_fn
        self._stop_event = stop_event
        self._cond = threading.Condition()
        self._keyed = {}     # key -> script (overwrites older pending script for same key)
        self._order = []     # FIFO of keys or (None, script) for non-coalesced calls
        self._thread = threading.Thread(target=self._run, daemon=True, name=name)
        self._thread.start()

    def push(self, script: str, coalesce_key: str | None = None):
        if self._stop_event.is_set():
            return
        with self._cond:
            if coalesce_key is not None:
                if coalesce_key not in self._keyed:
                    self._order.append(("key", coalesce_key))
                self._keyed[coalesce_key] = script
            else:
                self._order.append(("raw", script))
            self._cond.notify()

    def wake(self):
        with self._cond:
            self._cond.notify_all()

    def _run(self):
        while not self._stop_event.is_set():
            script = None
            with self._cond:
                while not self._order and not self._stop_event.is_set():
                    self._cond.wait(timeout=0.5)
                if self._stop_event.is_set():
                    break
                kind, val = self._order.pop(0)
                if kind == "key":
                    script = self._keyed.pop(val, None)
                else:
                    script = val
            if not script:
                continue
            win = self._get_window()
            if win is not None and not self._stop_event.is_set():
                try:
                    win.evaluate_js(script)
                except Exception:
                    pass

    def join(self, timeout=1.0):
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout)
