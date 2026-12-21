"""Offline chimes and a single owner for the MCI wave device."""
import ctypes
from ctypes import wintypes
import math
from pathlib import Path
import queue
import struct
import threading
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
        raise OSError(code, "MCI waveaudio")
    return buf.value.strip().lower()


class SoundEngine:
    def __init__(self, mci_send=None, play_sound=None, directory=SOUNDS):
        self.directory = Path(directory)
        ensure_sounds(self.directory, names=tuple(CHIMES))
        self._send = mci_send or _send
        self._play = play_sound or winsound.PlaySound
        self._commands = queue.Queue()
        self._lock = threading.Lock()
        self._closed = False
        self._thread = threading.Thread(target=self._run, name="HealthAudio", daemon=True)
        self._thread.start()

    def chime(self, name):
        with self._lock:
            if not self._closed and name in CHIMES:
                try:
                    self._play(str(self.directory / (name + ".wav")),
                               winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                except (OSError, RuntimeError):
                    pass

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
        self._thread.join()

    def _run(self):
        alias = "health_bgm"
        opened = False
        try:
            ensure_sounds(self.directory, names=("break_bgm",))
        except OSError:
            pass

        def stop():
            nonlocal opened
            if opened:
                for verb in ("stop", "close"):
                    try:
                        self._send(f"{verb} {alias}")
                    except OSError:
                        pass
                opened = False

        try:
            while True:
                try:
                    action, done = self._commands.get(timeout=0.08 if opened else None)
                except queue.Empty:
                    action, done = "poll", None
                try:
                    if action == "quit":
                        return
                    if action == "stop":
                        stop()
                    elif action == "start" and not opened:
                        path = self.directory / "break_bgm.wav"
                        self._send(f'open "{path}" type waveaudio alias {alias}')
                        opened = True
                        self._send(f"play {alias} from 0")
                    elif action == "poll" and self._send(f"status {alias} mode") == "stopped":
                        self._send(f"play {alias} from 0")
                except OSError:
                    stop()
                finally:
                    if done:
                        done.set()
        finally:
            stop()
