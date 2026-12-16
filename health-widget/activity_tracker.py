import os
import threading
import time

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
    Robust continuous-usage tracker & stand-up reminder state machine:
    - Uses Win32 GetLastInputInfo + OpenInputDesktop (lock screen) + wall-clock sleep detection.
    - Tracks continuous lock-screen duration independently so mouse movement on lock screen
      cannot prevent the 5-minute away reset.
    - Uses real wall-clock deadline for stand-up rest so OS sleep/resume finishes rest accurately.
    - Distinguishes manual rest vs auto-detected away rest: if user resumes active input during
      auto-rest, returns to reminding instead of falsely crediting a completed break.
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
        self._override_auto_rest_idle = _env_int("HEALTH_GLASS_AUTO_REST_IDLE_SEC")

        self.phase = "working"      # "working" | "snoozed" | "reminding" | "resting" | "done_flash" | "paused"
        self.active_sec = 0.0
        self.rest_mode = "manual"   # "manual" | "auto"
        self.rest_started_wall = 0.0
        self.rest_elapsed_sec = 0.0
        self.auto_fresh_input_ticks = 0
        self.snooze_until_wall = 0.0
        self.lock_started_wall = None

        self.last_idle_sec = 0.0
        self.is_idle_paused = False
        self.is_locked = False
        self.popup_visible = False
        self.preview_active = False
        self.done_flash_until = 0.0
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
        auto_rest_idle = self._override_auto_rest_idle or min(15, max(3, break_sec // 10))
        enabled = bool(cfg.get("reminder_enabled", True))
        return work_sec, break_sec, snooze_sec, grace_sec, auto_rest_idle, enabled

    def snapshot(self) -> dict:
        with self._lock:
            work_sec, break_sec, snooze_sec, _, _, enabled = self._limits()
            now_mono = time.monotonic()
            now_wall = time.time()
            note = self.auto_reset_note if now_mono < self.auto_reset_until else ""
            rem_work = max(0, int(round(work_sec - self.active_sec)))
            rem_rest = max(0, int(round(break_sec - self.rest_elapsed_sec)))
            rem_snooze = max(0, int(round(self.snooze_until_wall - now_wall))) if self.phase == "snoozed" else 0
            cfg = self._get_settings() or {}
            lang = cfg.get("language", "zh")
            tips = MICRO_TIPS_EN if lang == "en" else MICRO_TIPS_ZH
            return {
                "enabled": enabled,
                "language": lang,
                "phase": self.phase,
                "preview_active": self.preview_active,
                "rest_mode": self.rest_mode,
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
            self.tick()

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

            work_sec, break_sec, _, grace_sec, auto_rest_idle, enabled = self._limits()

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
                self.popup_visible = False
            elif self.phase == "paused":
                self.phase = "working"

            if enabled:
                if self.phase == "working":
                    if slept_long or away_sec >= break_sec:
                        self.is_idle_paused = True
                        if self.active_sec > 0:
                            if self.active_sec >= work_sec * 0.5:
                                completed_break = True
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
                    if slept_long or away_sec >= break_sec:
                        if self.active_sec >= work_sec * 0.5:
                            completed_break = True
                        self.active_sec = 0.0
                        self.snooze_until_wall = 0.0
                        self.phase = "working"
                        self.is_idle_paused = True
                        self.auto_reset_note = "延后期间已离座休息，重新计时"
                        self.auto_reset_until = now_mono + 12.0
                    elif now_wall >= self.snooze_until_wall:
                        self.snooze_until_wall = 0.0
                        self.phase = "reminding"
                        self.preview_active = False
                        self.rest_elapsed_sec = 0.0
                        self.tip_index = (self.tip_index + 1) % len(MICRO_TIPS)
                        self.popup_visible = True

                elif self.phase == "reminding":
                    if slept_long:
                        # Slept through break while reminding
                        completed_break = True
                        self.phase = "working"
                        self.active_sec = 0.0
                        self.rest_elapsed_sec = 0.0
                        self.popup_visible = False
                    elif locked or idle_sec >= auto_rest_idle:
                        self.phase = "resting"
                        self.rest_mode = "auto"
                        credit = min(float(break_sec), max(0.0, away_sec))
                        self.rest_started_wall = now_wall - credit
                        self.rest_elapsed_sec = credit
                        self.auto_fresh_input_ticks = 0
                        self.popup_visible = True

                elif self.phase == "resting":
                    # Always check real wall-clock completion FIRST (handles rest completing across sleep)
                    self.rest_elapsed_sec = max(0.0, now_wall - self.rest_started_wall)
                    if self.rest_elapsed_sec >= break_sec:
                        self.rest_elapsed_sec = float(break_sec)
                        self.phase = "done_flash"
                        self.done_flash_until = now_mono + 4.0
                        self.auto_fresh_input_ticks = 0
                        completed_break = True
                    elif self.rest_mode == "auto" and not locked:
                        # Require >= 3 distinct ticks with fresh input (idle < 1.1s) so one accidental mouse bump never cancels rest
                        if idle_sec < 1.1:
                            self.auto_fresh_input_ticks += 1
                            if self.auto_fresh_input_ticks >= 3:
                                self.phase = "reminding"
                                self.rest_elapsed_sec = 0.0
                                self.auto_fresh_input_ticks = 0
                                self.popup_visible = True
                        elif idle_sec >= 5.0:
                            self.auto_fresh_input_ticks = 0

                elif self.phase == "done_flash":
                    if now_mono >= self.done_flash_until:
                        self.phase = "working"
                        self.active_sec = 0.0
                        self.rest_elapsed_sec = 0.0
                        self.is_idle_paused = False
                        self.popup_visible = False
                        self.preview_active = False

            cur_popup = self._effective_popup_locked()
            popup_changed = cur_popup != prev_popup

        if completed_break and self._on_break_completed:
            try:
                self._on_break_completed()
            except Exception:
                pass
        self._emit_changes(popup_changed, cur_popup)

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
            prev_popup = self._effective_popup_locked()
            self.preview_active = False
            self.phase = "resting"
            self.rest_mode = "manual"
            self.rest_started_wall = time.time()
            self.rest_elapsed_sec = 0.0
            self.snooze_until_wall = 0.0
            self.popup_visible = True
            cur_popup = self._effective_popup_locked()
            popup_changed = cur_popup != prev_popup
        self._emit_changes(popup_changed, cur_popup)
        return self.snapshot()

    def snooze(self, minutes=None):
        """Delay an active reminder/rest independently without mutating active_sec (no-op while working)."""
        with self._lock:
            prev_popup = self._effective_popup_locked()
            if self.preview_active and not self.popup_visible:
                self.preview_active = False
            elif self.phase in ("reminding", "resting", "snoozed"):
                _, _, snooze_sec, _, _, _ = self._limits()
                delay = int(minutes) * 60 if minutes is not None else snooze_sec
                self.preview_active = False
                self.phase = "snoozed"
                self.snooze_until_wall = time.time() + max(60, delay)
                self.rest_elapsed_sec = 0.0
                self.popup_visible = False
            cur_popup = self._effective_popup_locked()
            popup_changed = cur_popup != prev_popup
        self._emit_changes(popup_changed, cur_popup)
        return self.snapshot()

    def skip_or_reset(self):
        """If in pure preview mode, dismiss preview without affecting timer; else reset work timer."""
        with self._lock:
            prev_popup = self._effective_popup_locked()
            if self.preview_active and not self.popup_visible:
                self.preview_active = False
            else:
                self.preview_active = False
                self.phase = "working"
                self.active_sec = 0.0
                self.rest_elapsed_sec = 0.0
                self.snooze_until_wall = 0.0
                self.is_idle_paused = False
                self.popup_visible = False
            cur_popup = self._effective_popup_locked()
            popup_changed = cur_popup != prev_popup
        self._emit_changes(popup_changed, cur_popup)
        return self.snapshot()
