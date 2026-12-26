"""Offline chimes and a single owner for the MCI wave device."""
import ctypes
from ctypes import wintypes
import math
from pathlib import Path
import queue
import struct
import threading
import time
import wave
import winsound

SOUNDS = Path(__file__).with_name("sounds")
RATE = 32000
CHIMES = {
    "stand_up": (0.82, [76, 81, 85]),
    "break_done": (1.12, [72, 76, 79, 84]),
    "resume_work": (0.36, [79, 84]),
}
CHORDS = ((50, 57, 61, 66), (45, 52, 59, 64), (47, 54, 57, 62), (43, 50, 57, 59))


def _render(name):
    loop = name == "break_bgm"
    duration, notes = (24, []) if loop else CHIMES[name]
    n = round(duration * RATE)
    mix = [0.0] * n

    def note(key, start, length, gain, attack):
        step = math.tau * 440 * 2 ** ((key - 69) / 12) / RATE
        offset = round(start * RATE)
        size = round(length * RATE)
        for i in range(size):
            u = i / size
            phase = step * i
            env = min(1, i / (RATE * attack)) ** 2 * math.exp(-3.4 * u)
            env *= min(1, (1 - u) * 4) ** 2
            tone = (math.sin(phase) + 0.26 * math.sin(phase * 1.0015)
                    + 0.24 * math.sin(phase * 2.002) + 0.08 * math.sin(phase * 3.01))
            # Wrap releases into the next attack, including the last -> first chord.
            mix[(offset + i) % n] += gain * env * tone

    if loop:
        for bar, chord in enumerate(CHORDS):
            for j, key in enumerate(chord):
                note(key, bar * 6 + j * 0.12, 9, 0.043, 0.65)
            for j, index in enumerate((2, 3, 1, 3)):
                note(chord[index] + 12, bar * 6 + j * 1.5, 4.5, 0.055, 0.028)
    else:
        for j, key in enumerate(notes):
            start = j * duration * 0.14
            note(key, start, duration - start, 0.19, 0.012)
    samples = [round(32767 * math.tanh(x)) for x in mix]
    if loop:
        # Align the circular crossfade at a quiet zero crossing for MCI restarts.
        seam = min(range(1, RATE // 2), key=lambda i: abs(samples[i-1]) + abs(samples[i]))
        samples = samples[seam:] + samples[:seam]
        samples[0] = samples[-1] = 0
    return struct.pack(f"<{n}h", *samples)


def ensure_sounds(directory=SOUNDS, names=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name in (names or (*CHIMES, "break_bgm")):
        path = directory / (name + ".wav")
        if not path.exists():
            pcm = _render(name)
            try:
                with path.open("xb") as file, wave.open(file, "wb") as out:
                    out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                    out.writeframes(pcm)
            except FileExistsError:
                pass


_WINMM_MCI = None
_WINMM_ERR = None


def _mci_error_text(code):
    global _WINMM_ERR
    if _WINMM_ERR is None:
        fn = ctypes.WinDLL("winmm").mciGetErrorStringW
        fn.argtypes = [wintypes.DWORD, wintypes.LPWSTR, wintypes.UINT]
        fn.restype = wintypes.BOOL
        _WINMM_ERR = fn
    buf = ctypes.create_unicode_buffer(256)
    return buf.value.strip() if _WINMM_ERR(code, buf, len(buf)) else ""


def _send(command):
    global _WINMM_MCI
    if _WINMM_MCI is None:
        mci = ctypes.WinDLL("winmm").mciSendStringW
        mci.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.UINT, wintypes.HANDLE]
        mci.restype = wintypes.UINT
        _WINMM_MCI = mci
    buf = ctypes.create_unicode_buffer(128)
    code = _WINMM_MCI(command, buf, len(buf), None)
    if code:
        detail = _mci_error_text(code)
        raise OSError(code, f"MCI waveaudio: {detail}" if detail else "MCI waveaudio")
    return buf.value.strip().lower()


class SoundEngine:
    def __init__(self, mci_send=None, play_sound=None, directory=SOUNDS, on_error=None, retry_delay=1.5):
        self.directory = Path(directory)
        ensure_sounds(self.directory, names=tuple(CHIMES))
        self._send = mci_send or _send
        self._play = play_sound or winsound.PlaySound
        self._on_error = on_error
        self._retry_delay = max(0.02, float(retry_delay))
        self._commands = queue.Queue()
        self._lock = threading.Lock()
        self._closed = False
        self._thread = threading.Thread(target=self._run, name="HealthAudio", daemon=True)
        self._thread.start()

    def _report_error(self, msg):
        if self._on_error:
            try:
                self._on_error(msg)
            except Exception:
                pass

    def chime(self, name):
        with self._lock:
            if not self._closed and name in CHIMES:
                try:
                    self._play(str(self.directory / (name + ".wav")),
                               winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                except (OSError, RuntimeError) as exc:
                    self._report_error(f"chime({name}) failed: {exc}")

    def set_bgm(self, enabled):
        stopped = None if enabled else threading.Event()
        with self._lock:
            if self._closed:
                return
            self._commands.put(("start" if enabled else "stop", stopped))
        if stopped:
            stopped.wait(timeout=1)

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                self._commands.put(("quit", None))
                try:
                    self._play(None, 0)
                except (OSError, RuntimeError) as exc:
                    self._report_error(f"stop chime failed: {exc}")
        self._thread.join()

    def _run(self):
        alias = "health_bgm"
        opened = False
        wanted = False
        failures = 0
        retry_at = 0.0
        last_logged = None
        try:
            ensure_sounds(self.directory, names=("break_bgm",))
        except OSError as exc:
            self._report_error(f"ensure break_bgm failed: {exc}")

        def stop():
            nonlocal opened
            if opened:
                for verb in ("stop", "close"):
                    try:
                        self._send(f"{verb} {alias}")
                    except OSError:
                        pass
                opened = False

        def open_and_play():
            nonlocal opened, failures, retry_at, last_logged
            path = self.directory / "break_bgm.wav"
            self._send(f'open "{path}" type waveaudio alias {alias}')
            opened = True
            self._send(f"play {alias} from 0")
            if failures:
                self._report_error(f"break_bgm recovered after {failures} error(s)")
            failures = 0
            retry_at = 0.0
            last_logged = None

        try:
            while True:
                if opened:
                    timeout = 0.08
                elif wanted:
                    timeout = max(0.0, retry_at - time.monotonic())
                else:
                    timeout = None
                try:
                    action, done = self._commands.get(timeout=timeout)
                except queue.Empty:
                    action, done = "poll", None
                try:
                    if action == "quit":
                        return
                    if action == "stop":
                        wanted = False
                        failures = 0
                        retry_at = 0.0
                        last_logged = None
                        stop()
                    elif action == "start":
                        wanted = True
                        retry_at = 0.0
                        if not opened:
                            open_and_play()
                    elif action == "poll":
                        if opened:
                            if not wanted:
                                stop()
                            elif self._send(f"status {alias} mode") == "stopped":
                                self._send(f"play {alias} from 0")
                        elif wanted and time.monotonic() >= retry_at:
                            open_and_play()
                except OSError as exc:
                    stop()
                    if wanted:
                        failures += 1
                        delay = min(self._retry_delay * (2 ** min(failures - 1, 3)), max(self._retry_delay, 8.0))
                        retry_at = time.monotonic() + delay
                        err_text = str(exc)
                        if failures == 1 or err_text != last_logged:
                            last_logged = err_text
                            self._report_error(f"break_bgm error (attempt {failures}, retry in {delay:.1f}s): {err_text}")
                finally:
                    if done:
                        done.set()
        finally:
            stop()
