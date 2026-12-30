"""Offline chimes and gapless waveOut BGM streaming on a single audio thread."""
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

WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
CALLBACK_EVENT = 0x00050000
WHDR_DONE = 0x00000001
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF
INFINITE = 0xFFFFFFFF

BGM_BUFFERS = 4
BGM_CHUNK_MS = 160
BGM_FADE_IN_MS = 15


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
        # Align loop start at a quiet zero crossing for click-free startup.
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


class _WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


_WIN32_API = None


def _win32():
    global _WIN32_API
    if _WIN32_API is None:
        winmm = ctypes.WinDLL("winmm")
        kernel32 = ctypes.WinDLL("kernel32")

        winmm.waveOutOpen.argtypes = [
            ctypes.POINTER(wintypes.HANDLE), wintypes.UINT,
            ctypes.POINTER(_WAVEFORMATEX), ctypes.c_size_t,
            ctypes.c_size_t, wintypes.DWORD,
        ]
        winmm.waveOutOpen.restype = wintypes.UINT
        winmm.waveOutPrepareHeader.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_WAVEHDR), wintypes.UINT,
        ]
        winmm.waveOutPrepareHeader.restype = wintypes.UINT
        winmm.waveOutWrite.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_WAVEHDR), wintypes.UINT,
        ]
        winmm.waveOutWrite.restype = wintypes.UINT
        winmm.waveOutUnprepareHeader.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_WAVEHDR), wintypes.UINT,
        ]
        winmm.waveOutUnprepareHeader.restype = wintypes.UINT
        winmm.waveOutReset.argtypes = [wintypes.HANDLE]
        winmm.waveOutReset.restype = wintypes.UINT
        winmm.waveOutClose.argtypes = [wintypes.HANDLE]
        winmm.waveOutClose.restype = wintypes.UINT
        winmm.waveOutGetErrorTextW.argtypes = [wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
        winmm.waveOutGetErrorTextW.restype = wintypes.UINT

        kernel32.CreateEventW.argtypes = [
            ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR,
        ]
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.SetEvent.argtypes = [wintypes.HANDLE]
        kernel32.SetEvent.restype = wintypes.BOOL
        kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
        kernel32.ResetEvent.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.WaitForMultipleObjects.argtypes = [
            wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD,
        ]
        kernel32.WaitForMultipleObjects.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        _WIN32_API = (winmm, kernel32)
    return _WIN32_API


def _waveout_error_text(winmm, code):
    buf = ctypes.create_unicode_buffer(256)
    return buf.value.strip() if winmm.waveOutGetErrorTextW(code, buf, len(buf)) == 0 else ""


def _check_mm(winmm, code, verb):
    if code:
        detail = _waveout_error_text(winmm, code)
        raise OSError(code, f"waveOut {verb}: {detail}" if detail else f"waveOut {verb} ({code})")


class _Win32Event:
    def __init__(self, manual_reset=True):
        _, self._k32 = _win32()
        handle = self._k32.CreateEventW(None, bool(manual_reset), False, None)
        if not handle:
            raise OSError("CreateEventW failed")
        self.handle = handle

    def set(self):
        if self.handle:
            self._k32.SetEvent(self.handle)

    def reset(self):
        if self.handle:
            self._k32.ResetEvent(self.handle)

    def wait(self, timeout=None):
        if not self.handle:
            return False
        ms = INFINITE if timeout is None else max(0, int(math.ceil(timeout * 1000)))
        return self._k32.WaitForSingleObject(self.handle, ms) == WAIT_OBJECT_0

    def close(self):
        if self.handle:
            self._k32.CloseHandle(self.handle)
            self.handle = None


def _load_wav_pcm(path):
    with wave.open(str(path), "rb") as wav:
        if wav.getcomptype() != "NONE":
            raise OSError(f"unsupported WAV compression: {wav.getcomptype()}")
        channels = wav.getnchannels()
        sampwidth = wav.getsampwidth()
        framerate = wav.getframerate()
        pcm = wav.readframes(wav.getnframes())
    if channels < 1 or sampwidth not in (1, 2, 3, 4) or framerate < 1:
        raise OSError(f"unsupported WAV format: ch={channels} width={sampwidth} rate={framerate}")
    block_align = channels * sampwidth
    aligned = len(pcm) - (len(pcm) % block_align)
    if aligned <= 0:
        raise OSError("WAV file contains no audio frames")
    return pcm[:aligned], channels, sampwidth, framerate


def _read_ring_pcm(pcm, pos, size):
    n = len(pcm)
    if pos + size <= n:
        return pcm[pos : pos + size], (pos + size) % n
    out = bytearray(size)
    written = 0
    while written < size:
        take = min(size - written, n - pos)
        out[written : written + take] = pcm[pos : pos + take]
        written += take
        pos = (pos + take) % n
    return bytes(out), pos


def _apply_fade_in_16(chunk, channels, framerate, fade_ms=BGM_FADE_IN_MS):
    if fade_ms <= 0:
        return chunk
    total_frames = len(chunk) // (2 * channels)
    fade_frames = min(total_frames, max(1, round(framerate * fade_ms / 1000)))
    if fade_frames <= 1:
        return chunk
    n_samples = fade_frames * channels
    samples = list(struct.unpack_from(f"<{n_samples}h", chunk, 0))
    for frame in range(fade_frames):
        scale = frame / fade_frames
        base = frame * channels
        for ch in range(channels):
            samples[base + ch] = round(samples[base + ch] * scale)
    return struct.pack(f"<{n_samples}h", *samples) + chunk[n_samples * 2 :]


class _WaveOutLoopStream:
    """Gapless circular PCM stream backed by WinMM waveOut multi-buffering."""

    def __init__(self, path, wake_event, num_buffers=BGM_BUFFERS, chunk_ms=BGM_CHUNK_MS):
        self._winmm, self._k32 = _win32()
        self._wake_event = wake_event
        self._pcm, self._channels, self._sampwidth, self._framerate = _load_wav_pcm(path)
        block_align = self._channels * self._sampwidth
        chunk_frames = max(1, round(self._framerate * chunk_ms / 1000))
        self._chunk_bytes = chunk_frames * block_align
        self._pos = 0
        self._hwo = None
        self._done_event = None
        self._slots = []
        self._next_slot = 0
        self._closed = False
        self.stall_timeout = max(1.0, (num_buffers * chunk_ms) / 1000.0 + 1.0)

        wfx = _WAVEFORMATEX(
            WAVE_FORMAT_PCM,
            self._channels,
            self._framerate,
            self._framerate * block_align,
            block_align,
            self._sampwidth * 8,
            0,
        )
        try:
            self._done_event = _Win32Event(manual_reset=False)
            hwo = wintypes.HANDLE()
            code = self._winmm.waveOutOpen(
                ctypes.byref(hwo), WAVE_MAPPER, ctypes.byref(wfx),
                self._done_event.handle, 0, CALLBACK_EVENT,
            )
            _check_mm(self._winmm, code, "open")
            self._hwo = hwo
            self._done_event.reset()  # Discard initial WOM_OPEN signal.

            for idx in range(num_buffers):
                buf = ctypes.create_string_buffer(self._chunk_bytes)
                hdr = _WAVEHDR(lpData=ctypes.addressof(buf), dwBufferLength=self._chunk_bytes)
                code = self._winmm.waveOutPrepareHeader(
                    self._hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR),
                )
                _check_mm(self._winmm, code, "prepare")
                self._slots.append((buf, hdr))
                self._fill_and_write(buf, hdr, fade_in=(idx == 0))
        except Exception:
            self.close()
            raise

    def _fill_and_write(self, buf, hdr, fade_in=False):
        data, self._pos = _read_ring_pcm(self._pcm, self._pos, self._chunk_bytes)
        if fade_in and self._sampwidth == 2:
            data = _apply_fade_in_16(data, self._channels, self._framerate)
        buf.raw = data
        code = self._winmm.waveOutWrite(self._hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR))
        _check_mm(self._winmm, code, "write")

    def pump(self):
        if self._closed or not self._hwo:
            return 0
        refilled = 0
        count = len(self._slots)
        for _ in range(count):
            buf, hdr = self._slots[self._next_slot]
            if not (hdr.dwFlags & WHDR_DONE):
                break
            self._fill_and_write(buf, hdr)
            self._next_slot = (self._next_slot + 1) % count
            refilled += 1
        return refilled

    def wait(self, timeout):
        if self._closed or not self._done_event:
            return
        handles = (wintypes.HANDLE * 2)(self._wake_event.handle, self._done_event.handle)
        ms = INFINITE if timeout is None else max(0, int(math.ceil(timeout * 1000)))
        res = self._k32.WaitForMultipleObjects(2, handles, False, ms)
        if res == WAIT_FAILED:
            raise OSError("WaitForMultipleObjects failed")

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._hwo:
            try:
                self._winmm.waveOutReset(self._hwo)
            except OSError:
                pass
            for _, hdr in self._slots:
                try:
                    self._winmm.waveOutUnprepareHeader(
                        self._hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR),
                    )
                except OSError:
                    pass
            try:
                self._winmm.waveOutClose(self._hwo)
            except OSError:
                pass
            self._hwo = None
        self._slots.clear()
        if self._done_event:
            self._done_event.close()
            self._done_event = None


class SoundEngine:
    def __init__(self, stream_factory=None, play_sound=None, directory=SOUNDS, on_error=None, retry_delay=1.5):
        self.directory = Path(directory)
        ensure_sounds(self.directory, names=tuple(CHIMES))
        self._stream_factory = stream_factory or _WaveOutLoopStream
        self._play = play_sound or winsound.PlaySound
        self._on_error = on_error
        self._retry_delay = max(0.02, float(retry_delay))
        self._commands = queue.Queue()
        self._lock = threading.Lock()
        self._closed = False
        self._wake = _Win32Event(manual_reset=True)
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
            self._wake.set()
        if stopped:
            stopped.wait(timeout=1)

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                self._commands.put(("quit", None))
                self._wake.set()
                try:
                    self._play(None, 0)
                except (OSError, RuntimeError) as exc:
                    self._report_error(f"stop chime failed: {exc}")
        self._thread.join()
        self._wake.close()

    def _run(self):
        stream = None
        wanted = False
        failures = 0
        retry_at = 0.0
        last_logged = None
        last_progress = 0.0
        try:
            ensure_sounds(self.directory, names=("break_bgm",))
        except OSError as exc:
            self._report_error(f"ensure break_bgm failed: {exc}")

        def stop():
            nonlocal stream
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
                stream = None

        def open_and_play():
            nonlocal stream, failures, retry_at, last_logged, last_progress
            path = self.directory / "break_bgm.wav"
            stream = self._stream_factory(path, self._wake)
            last_progress = time.monotonic()
            if failures:
                self._report_error(f"break_bgm recovered after {failures} error(s)")
            failures = 0
            retry_at = 0.0
            last_logged = None

        def next_command():
            try:
                return self._commands.get_nowait()
            except queue.Empty:
                self._wake.reset()
                try:
                    return self._commands.get_nowait()
                except queue.Empty:
                    return None

        try:
            while True:
                item = next_command()
                if item is not None:
                    action, done = item
                else:
                    if stream is not None:
                        stall_timeout = getattr(stream, "stall_timeout", 2.0)
                        wait_for = max(0.01, stall_timeout - (time.monotonic() - last_progress))
                        stream.wait(wait_for)
                    elif wanted:
                        wait_for = max(0.0, retry_at - time.monotonic())
                        if wait_for > 0:
                            self._wake.wait(wait_for)
                    else:
                        self._wake.wait(None)
                    item = next_command()
                    if item is not None:
                        action, done = item
                    else:
                        action, done = "pump", None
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
                        if stream is None:
                            open_and_play()
                    elif action == "pump":
                        if stream is not None:
                            if not wanted:
                                stop()
                            else:
                                refilled = stream.pump()
                                now = time.monotonic()
                                if refilled > 0:
                                    last_progress = now
                                elif now - last_progress >= getattr(stream, "stall_timeout", 2.0):
                                    raise OSError("waveOut stream stalled")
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
