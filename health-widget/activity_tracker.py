import os
import threading
import time

if __package__:
    from desk_core import win32_glass as wg
else:
    import win32_glass as wg

MICRO_TIPS_ZH = [
    "起身走动，放松肩颈与手腕",
    "离开座椅活动一下，顺便喝口水",
    "远眺片刻，舒展肩背与双臂",
    "站立拉伸片刻，顺手做几组深呼吸",
]

MICRO_TIPS_EN = [
    "Stand up, walk around, and relax shoulders & wrists",
    "Step away from your desk and grab some water",
    "Look into the distance and stretch your neck & back",
    "Take a light stretch and a few slow deep breaths",
]


def _env_int(name: str, default=None):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        v = int(raw)
        return v if v > 0 else default
    except Exception:
        return default


class ActivityTracker:
    """
    Continuous-usage tracker & manual stand-up break state machine:
    - Uses Win32 GetLastInputInfo + OpenInputDesktop (lock screen) + wall-clock sleep detection.
    - Before reaching the work limit, prolonged away/lock/sleep (>= break_sec) resets the work timer.
    - Once the work limit is reached (reminding), waits for the user to explicitly click "Stand Up"
      to start the break countdown (resting).
    - Uses real wall-clock deadline for stand-up rest so OS sleep/resume finishes rest accurately.
    - Once the break finishes, stays in "break_done" and waits for the user to return and click
      "Start Next / Resume" before restarting the next work timer cycle.
    - Snooze uses an independent deadline without mutating active_sec.
    - Preview mode displays the popup without mutating live work timer or break stats.
    """

    def __init__(
        self,
        get_settings_fn,
        on_state_change=None,
        on_popup_visibility=None,
        on_break_completed=None,
    ):
        self._get_settings = get_settings_fn
        self._on_state_change = on_state_change
        self._on_popup_visibility = on_popup_visibility
        self._on_break_completed = on_break_completed

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None

        self._override_work_sec = _env_int("HEALTH_GLASS_WORK_SEC")
        self._override_break_sec = _env_int("HEALTH_GLASS_BREAK_SEC")
        self._override_snooze_sec = _env_int("HEALTH_GLASS_SNOOZE_SEC")
        self._override_grace_sec = _env_int("HEALTH_GLASS_GRACE_SEC")

        self.phase = "working"      # "working" | "snoozed" | "reminding" | "resting" | "break_done" | "paused"
        self.reset_seq = 0
        self._snapshot_seq = 0
        self._last_emitted_key = None
        self.active_sec = 0.0
        self.rest_started_wall = 0.0
        self.rest_elapsed_sec = 0.0
        self.snooze_until_wall = 0.0
        self.lock_started_wall = None

        self.last_idle_sec = 0.0
        self.is_idle_paused = False
        self.is_locked = False
        self.popup_visible = False
        self.preview_active = False
        self.tip_index = 0
        self.auto_reset_note = ""
        self.auto_reset_until = 0.0

        self._last_mono = time.monotonic()
        self._last_wall = time.time()

    def _limits(self):
        cfg = self._get_settings() or {}
        work_sec = self._override_work_sec or (int(cfg.get("work_minutes", 40)) * 60)
        break_sec = self._override_break_sec or (int(cfg.get("break_minutes", 5)) * 60)
        snooze_sec = self._override_snooze_sec or (int(cfg.get("snooze_minutes", 10)) * 60)
        grace_sec = self._override_grace_sec or min(90, max(10, break_sec // 3))
        enabled = bool(cfg.get("reminder_enabled", True))
        return work_sec, break_sec, snooze_sec, grace_sec, enabled

    def snapshot(self) -> dict:
        with self._lock:
            work_sec, break_sec, snooze_sec, _, enabled = self._limits()
            now_mono = time.monotonic()
            now_wall = time.time()
            rem_work = max(0, int(round(work_sec - self.active_sec)))
            rem_rest = max(0, int(round(break_sec - self.rest_elapsed_sec)))
            rem_snooze = max(0, int(round(self.snooze_until_wall - now_wall))) if self.phase == "snoozed" else 0
            cfg = self._get_settings() or {}
            lang = cfg.get("language", "en")
            note = ""
            if self.auto_reset_note and now_mono < self.auto_reset_until:
                note = (
                    "Auto-reset after stepping away / sleep"
                    if lang == "en"
                    else self.auto_reset_note
                )
            tips = MICRO_TIPS_EN if lang == "en" else MICRO_TIPS_ZH
            self._snapshot_seq += 1
            return {
                "tracker_seq": self._snapshot_seq,
                "enabled": enabled,
                "language": lang,
                "phase": self.phase,
                "reset_seq": self.reset_seq,
                "preview_active": self.preview_active,
                "active_sec": int(self.active_sec),
                "work_sec": int(work_sec),
                "work_minutes": max(1, int(round(work_sec / 60.0))),
                "break_minutes": max(1, int(round(break_sec / 60.0))),
                "remaining_work_sec": rem_work,
                "progress_pct": min(100.0, round((self.active_sec / max(work_sec, 1)) * 100.0, 1)),
                "rest_elapsed_sec": int(self.rest_elapsed_sec),
                "break_sec": int(break_sec),
                "remaining_rest_sec": rem_rest,
                "rest_progress_pct": min(100.0, round((self.rest_elapsed_sec / max(break_sec, 1)) * 100.0, 1)),
                "snooze_minutes": max(1, int(round(snooze_sec / 60.0))),
                "remaining_snooze_sec": rem_snooze,
                "idle_sec": int(self.last_idle_sec),
                "is_idle_paused": self.is_idle_paused,
                "is_locked": self.is_locked,
                "popup_visible": self.popup_visible or self.preview_active,
                "tip": tips[self.tip_index % len(tips)],
                "note": note,
            }

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._last_mono = time.monotonic()
        self._last_wall = time.time()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="ActivityTrackerLoop")
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=1)

    def _emit_changes(self, popup_changed, want_popup):
        if popup_changed and self._on_popup_visibility:
            try:
                self._on_popup_visibility(want_popup)
            except Exception:
                pass
        if self._on_state_change:
            try:
                self._on_state_change(self.snapshot())
            except Exception:
                pass

    def _loop(self):
        while not self._stop_event.wait(1.0):
            try:
                self.tick()
            except Exception:
                pass

    def _effective_popup_locked(self) -> bool:
        return bool(self.popup_visible or self.preview_active)

    def tick(self, override_idle=None, override_locked=None, override_wall=None, override_mono=None):
        now_mono = time.monotonic() if override_mono is None else float(override_mono)
        now_wall = time.time() if override_wall is None else float(override_wall)
        completed_break = False

        with self._lock:
            prev_popup = self._effective_popup_locked()
            mono_dt = max(0.0, now_mono - self._last_mono)
            wall_dt = max(0.0, now_wall - self._last_wall)
            work_dt = min(5.0, mono_dt)
            self._last_mono = now_mono
            self._last_wall = now_wall

            work_sec, break_sec, snooze_sec, grace_sec, enabled = self._limits()

            idle_sec = wg.get_idle_seconds() if override_idle is None else float(override_idle)
            locked = wg.is_workstation_locked() if override_locked is None else bool(override_locked)
            self.last_idle_sec = idle_sec
            self.is_locked = locked

            # Track continuous workstation lock duration independently from GetLastInputInfo
            if locked:
                if self.lock_started_wall is None:
                    self.lock_started_wall = now_wall
                lock_dur = max(0.0, now_wall - self.lock_started_wall)
            else:
                self.lock_started_wall = None
                lock_dur = 0.0

            away_sec = max(idle_sec, lock_dur)
            slept_long = wall_dt >= break_sec

            if not enabled:
                if self.phase != "paused":
                    self.phase = "paused"
                    self.active_sec = 0.0
                    self.rest_elapsed_sec = 0.0
                    self.snooze_until_wall = 0.0
                    self.lock_started_wall = None
                self.popup_visible = False
            elif self.phase == "paused":
                self.phase = "working"
                self.is_idle_paused = False

            if enabled:
                if self.phase == "snoozed" and (slept_long or away_sec >= break_sec):
                    self.snooze_until_wall = 0.0
                    self.phase = "working"
                if self.phase == "working":
                    if slept_long or away_sec >= break_sec:
                        self.is_idle_paused = True
                        if self.active_sec > 0:
                            if self.active_sec >= work_sec * 0.5:
                                completed_break = True
                            self.reset_seq += 1
                            self.active_sec = 0.0
                            self.auto_reset_note = "已自动识别离座/休眠休息，重新计时"
                            self.auto_reset_until = now_mono + 12.0
                    elif locked or idle_sec >= grace_sec:
                        self.is_idle_paused = True
                    else:
                        self.is_idle_paused = False
                        self.active_sec += work_dt
                        if self.active_sec >= work_sec:
                            self.active_sec = float(work_sec)
                            self.phase = "reminding"
                            self.preview_active = False
                            self.rest_elapsed_sec = 0.0
                            self.tip_index = (self.tip_index + 1) % len(MICRO_TIPS_ZH)
                            self.popup_visible = True

                elif self.phase == "snoozed":
                    if now_wall >= self.snooze_until_wall:
                        self.snooze_until_wall = 0.0
                        self.phase = "reminding"
                        self.preview_active = False
                        self.rest_elapsed_sec = 0.0
                        self.tip_index = (self.tip_index + 1) % len(MICRO_TIPS_ZH)
                        self.popup_visible = True

                elif self.phase == "reminding":
                    # Stay in reminding until user explicitly clicks Stand Up (or Snooze / Skip)
                    self.popup_visible = True

                elif self.phase == "resting":
                    # Check real wall-clock completion (handles rest completing across lock/sleep)
                    self.rest_elapsed_sec = max(0.0, now_wall - self.rest_started_wall)
                    if self.rest_elapsed_sec >= break_sec:
                        self.rest_elapsed_sec = float(break_sec)
                        self.phase = "break_done"
                        self.popup_visible = True
                        completed_break = True

                elif self.phase == "break_done":
                    # Stay in break_done until user sits back down and clicks Resume / Start Next
                    self.popup_visible = True

            cur_popup = self._effective_popup_locked()
            popup_changed = cur_popup != prev_popup
            rem_snooze = max(0, int(round(self.snooze_until_wall - now_wall))) if self.phase == "snoozed" else 0
            emit_key = (
                self.phase, self.preview_active, self.reset_seq,
                int(self.active_sec), int(self.rest_elapsed_sec), rem_snooze,
                self.is_idle_paused, enabled,
                bool(self.auto_reset_note and now_mono < self.auto_reset_until),
                int(work_sec), int(break_sec), int(snooze_sec),
            )
            should_emit = popup_changed or emit_key != self._last_emitted_key
            if should_emit:
                self._last_emitted_key = emit_key

        if should_emit:
            self._emit_changes(popup_changed, cur_popup)
        if completed_break and self._on_break_completed:
            try:
                self._on_break_completed()
            except Exception:
                pass

    # ---- User Controls ----
    def preview_reminder(self):
        """Show a non-destructive preview of the stand-up popup without changing real timer/stats."""
        with self._lock:
            prev_popup = self._effective_popup_locked()
            # Ignore preview request when a real reminder/rest popup is already active
            if not self.popup_visible:
                self.preview_active = True
                self.tip_index = (self.tip_index + 1) % len(MICRO_TIPS_ZH)
            cur_popup = self._effective_popup_locked()
            popup_changed = cur_popup != prev_popup
        self._emit_changes(popup_changed, cur_popup)
        return self.snapshot()

    def dismiss_preview(self):
        with self._lock:
            prev_popup = self._effective_popup_locked()
            self.preview_active = False
            cur_popup = self._effective_popup_locked()
            popup_changed = cur_popup != prev_popup
        self._emit_changes(popup_changed, cur_popup)
        return self.snapshot()

    def start_break_now(self):
        """Enter manual stand-up break countdown immediately."""
        with self._lock:
            _, _, _, _, enabled = self._limits()
            if not enabled or self.phase == "resting":
                return_early = True
                popup_changed = False
                cur_popup = False
            else:
                return_early = False
                prev_popup = self._effective_popup_locked()
                self.preview_active = False
                self.phase = "resting"
                self.rest_started_wall = time.time()
                self.rest_elapsed_sec = 0.0
                self.snooze_until_wall = 0.0
                self.popup_visible = True
                cur_popup = self._effective_popup_locked()
                popup_changed = cur_popup != prev_popup
        if not return_early:
            self._emit_changes(popup_changed, cur_popup)
        return self.snapshot()

    def snooze(self, minutes=None):
        """Delay an active reminder/rest independently without mutating active_sec (no-op while working)."""
        with self._lock:
            prev_popup = self._effective_popup_locked()
            if self.preview_active and not self.popup_visible:
                self.preview_active = False
            elif self.phase in ("reminding", "resting", "snoozed"):
                _, _, snooze_sec, _, _ = self._limits()
                delay = int(minutes) * 60 if minutes is not None else snooze_sec
                self.preview_active = False
                self.phase = "snoozed"
                self.snooze_until_wall = time.time() + max(1, delay)
                self.rest_elapsed_sec = 0.0
                self.popup_visible = False
            cur_popup = self._effective_popup_locked()
            popup_changed = cur_popup != prev_popup
        self._emit_changes(popup_changed, cur_popup)
        return self.snapshot()

    def _reset(self, clear_note):
        with self._lock:
            self.reset_seq += 1
            visible = self._effective_popup_locked()
            self.preview_active = self.popup_visible = False
            self.phase = "working" if self._limits()[-1] else "paused"
            self.active_sec = self.rest_elapsed_sec = self.snooze_until_wall = 0.0
            self.lock_started_wall = None
            self.is_idle_paused = False
            if clear_note:
                self.auto_reset_note = ""
                self.auto_reset_until = 0.0
            self._last_mono = time.monotonic()
            self._last_wall = time.time()
        self._emit_changes(visible, False)
        return self.snapshot()

    def start_next_session(self):
        return self._reset(clear_note=True)

    def skip_or_reset(self):
        return self._reset(clear_note=False)
