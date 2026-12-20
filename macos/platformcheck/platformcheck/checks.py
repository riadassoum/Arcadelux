"""The checks. Each returns (passed, detail) and exercises something Arcadelux relies on."""

from __future__ import annotations

import ctypes
import json
import os
import socket
import ssl
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from arcadelux_macos import paths, system

PACKAGE_DIR = Path(__file__).resolve().parent


def _native(name: str) -> Path:
    return paths.bundled_dir() / "platformcheck" / "native" / name


def check_layout():
    bundle = paths.app_bundle()
    if bundle is None:
        return False, "not running from an app bundle"
    lng = paths.resource_dir() / "Languages" / "check.lng"
    via_file = PACKAGE_DIR / "data" / "sample.txt"
    via_meipass = paths.bundled_dir() / "platformcheck" / "data" / "sample.txt"
    found = {p: p.is_file() for p in (lng, via_file, via_meipass)}
    detail = "; ".join(f"{'found' if ok else 'MISSING'} {p}" for p, ok in found.items())
    return all(found.values()), detail


def check_writable():
    cwd = Path.cwd()
    save = paths.data_dir() / "savedata" / "profile-check.dat"
    save.parent.mkdir(parents=True, exist_ok=True)
    payload = os.urandom(4096)
    tmp = save.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, save)
    same = save.read_bytes() == payload
    in_data_dir = cwd == paths.data_dir()
    return same and in_data_dir, f"saved and read back {save}; working directory {cwd}"


def check_python_stack():
    import cffi
    import numpy
    import prism
    import psutil
    import pygame
    import scipy
    from scipy import fft, signal

    sos = signal.butter(4, 2000, "lowpass", fs=44100, output="sos")
    noise = numpy.random.default_rng(1).standard_normal(44100)
    filtered = signal.sosfilt(sos, noise)
    spectrum = numpy.abs(fft.rfft(filtered))
    low, high = spectrum[:2000].mean(), spectrum[10000:].mean()
    rss = psutil.Process().memory_info().rss
    versions = (f"numpy {numpy.__version__}, scipy {scipy.__version__}, pygame {pygame.version.ver} "
                f"(SDL {'.'.join(map(str, pygame.get_sdl_version()))}), cffi {cffi.__version__}, "
                f"prism {prism.__version__}, psutil {psutil.__version__}")
    return bool(low > 100 * high and rss > 0), f"{versions}; low-pass filter attenuates {low / high:.0f}x"


def check_pygame_audio():
    import numpy
    import pygame

    pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=512)
    rate, _, channels = pygame.mixer.get_init()
    n = int(rate * 0.8)
    t = numpy.arange(n) / rate
    tone = 0.06 * numpy.sin(2 * numpy.pi * 660 * t) * numpy.minimum(1, (n - numpy.arange(n)) / 2000)
    pan = numpy.linspace(0, 1, n)  # left to right, as a cabinet's target would move
    stereo = numpy.stack([tone * numpy.cos(pan * numpy.pi / 2), tone * numpy.sin(pan * numpy.pi / 2)], axis=1)
    sound = pygame.sndarray.make_sound((stereo * 32767).astype(numpy.int16).copy(order="C"))
    channel = sound.play()
    time.sleep(0.3)
    busy = channel is not None and channel.get_busy()
    time.sleep(0.6)
    try:
        from pygame._sdl2 import audio as sdl_audio
        devices = ", ".join(sdl_audio.get_audio_device_names(False)) or "none listed"
    except Exception as error:  # informational only
        devices = f"not listed ({error})"
    pygame.mixer.quit()
    return busy, f"{rate} Hz, {channels} channels, played a tone panned left to right; outputs: {devices}"


class _Bass:
    def __init__(self):
        self.bass = ctypes.CDLL(str(_native("libbass.dylib")))
        self.midi = ctypes.CDLL(str(_native("libbassmidi.dylib")))
        u32, i32, vp = ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p
        for name, res, args in [
            ("BASS_GetVersion", u32, []), ("BASS_ErrorGetCode", i32, []),
            ("BASS_Init", i32, [i32, u32, u32, vp, vp]), ("BASS_Free", i32, []),
            ("BASS_StreamCreate", u32, [u32, u32, u32, vp, vp]), ("BASS_StreamFree", i32, [u32]),
            ("BASS_StreamPutData", u32, [u32, vp, u32]), ("BASS_ChannelPlay", i32, [u32, i32]),
            ("BASS_ChannelIsActive", u32, [u32]), ("BASS_ChannelGetLevel", u32, [u32]),
        ]:
            fn = getattr(self.bass, name)
            fn.restype, fn.argtypes = res, args
        for name, res, args in [
            ("BASS_MIDI_GetVersion", u32, []), ("BASS_MIDI_StreamCreate", u32, [u32, u32, u32]),
            ("BASS_MIDI_FontInit", u32, [ctypes.c_char_p, u32]), ("BASS_MIDI_FontFree", i32, [u32]),
            ("BASS_MIDI_StreamSetFonts", i32, [u32, vp, u32]), ("BASS_MIDI_StreamEvent", i32, [u32, u32, u32, u32]),
        ]:
            fn = getattr(self.midi, name)
            fn.restype, fn.argtypes = res, args

    @staticmethod
    def version(v: int) -> str:
        return ".".join(str((v >> s) & 0xFF) for s in (24, 16, 8, 0))


class _MidiFont(ctypes.Structure):
    _fields_ = [("font", ctypes.c_uint32), ("preset", ctypes.c_int), ("bank", ctypes.c_int)]


def _peak(b, handle, seconds):
    peak, end = 0, time.monotonic() + seconds
    while time.monotonic() < end:
        level = b.bass.BASS_ChannelGetLevel(handle)
        if level != 0xFFFFFFFF:
            peak = max(peak, level & 0xFFFF, level >> 16)
        time.sleep(0.02)
    return peak


def check_bass(soundfont: str | None):
    import numpy

    b = _Bass()
    if not b.bass.BASS_Init(-1, 44100, 0, None, None):
        return False, f"BASS_Init failed with error {b.bass.BASS_ErrorGetCode()}"
    try:
        details = [f"BASS {b.version(b.bass.BASS_GetVersion())}, BASSMIDI {b.version(b.midi.BASS_MIDI_GetVersion())}"]
        # A push stream of synthesized samples, played through the default output.
        stream = b.bass.BASS_StreamCreate(44100, 2, 0, ctypes.c_void_p(-1), None)
        t = numpy.arange(int(44100 * 0.5)) / 44100
        pcm = numpy.repeat((0.05 * numpy.sin(2 * numpy.pi * 440 * t) * 32767).astype(numpy.int16), 2)
        b.bass.BASS_StreamPutData(stream, pcm.ctypes.data, pcm.nbytes)
        b.bass.BASS_ChannelPlay(stream, 0)
        pcm_peak = _peak(b, stream, 0.3)
        b.bass.BASS_StreamFree(stream)
        details.append(f"synthesized stream peak level {pcm_peak}")
        ok = pcm_peak > 0
        if soundfont:
            font = b.midi.BASS_MIDI_FontInit(soundfont.encode("utf-8"), 0)
            midi = b.midi.BASS_MIDI_StreamCreate(16, 0, 44100)
            fonts = _MidiFont(font, -1, 0)
            b.midi.BASS_MIDI_StreamSetFonts(midi, ctypes.byref(fonts), 1)
            b.bass.BASS_ChannelPlay(midi, 0)
            b.midi.BASS_MIDI_StreamEvent(midi, 0, 1, 60 | (80 << 8))  # MIDI_EVENT_NOTE: middle C
            midi_peak = _peak(b, midi, 0.6)
            b.midi.BASS_MIDI_StreamEvent(midi, 0, 1, 60)
            b.bass.BASS_StreamFree(midi)
            b.midi.BASS_MIDI_FontFree(font)
            details.append(f"SoundFont {Path(soundfont).name} note peak level {midi_peak}" if font
                           else f"SoundFont {soundfont} did not load (error {b.bass.BASS_ErrorGetCode()})")
            ok = ok and bool(font) and midi_peak > 0
        else:
            details.append("no SoundFont given, BASSMIDI playback not tried")
        return ok, "; ".join(details)
    finally:
        b.bass.BASS_Free()


def check_liblouis():
    louis = ctypes.CDLL(str(_native("liblouis.dylib")))
    louis.lou_version.restype = ctypes.c_char_p
    louis.lou_charSize.restype = ctypes.c_int
    char_size = louis.lou_charSize()
    if char_size != 4:
        return False, f"liblouis uses {char_size}-byte characters; the Windows release's uses 4"
    tables = paths.bundled_dir() / "platformcheck" / "louis-tables"
    table_list = f"{tables / 'unicode.dis'},{tables / 'en-us-g1.ctb'}".encode()
    text = "hello world"
    inbuf = (ctypes.c_uint32 * len(text))(*map(ord, text))
    outbuf = (ctypes.c_uint32 * 64)()
    inlen, outlen = ctypes.c_int(len(text)), ctypes.c_int(64)
    louis.lou_translateString.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
                                          ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
                                          ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    if not louis.lou_translateString(table_list, inbuf, ctypes.byref(inlen), outbuf, ctypes.byref(outlen),
                                     None, None, 0):
        return False, "lou_translateString failed"
    braille = "".join(chr(c) for c in outbuf[:outlen.value])
    expected = "⠓⠑⠇⠇⠕⠀⠺⠕⠗⠇⠙"
    return braille == expected, f"liblouis {louis.lou_version().decode()}, '{text}' -> {braille}"


def check_upnpc():
    result = subprocess.run([str(_native("upnpc-static"))], capture_output=True, text=True, timeout=20)
    output = (result.stdout + result.stderr).strip().splitlines()
    ran = result.returncode >= 0 and any("upnpc" in line for line in output)
    return ran, f"exit {result.returncode}: {output[0] if output else 'no output'}"


def check_https():
    url = "https://api.github.com/repos/riadassoum/Arcadelux/releases/latest"
    request = urllib.request.Request(url, headers={"User-Agent": "Arcadelux-platform-check"})
    with urllib.request.urlopen(request, timeout=20) as response:
        tag = json.load(response).get("tag_name")
        status = response.status
    return status == 200 and bool(tag), (f"GET {url} -> {status}, latest release {tag}; "
                                         f"certificates from {os.environ.get('SSL_CERT_FILE') or ssl.get_default_verify_paths().cafile}")


def check_tcp():
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    received = []

    def serve():
        conn, _ = server.accept()
        with conn:
            received.append(conn.recv(64))
            conn.sendall(b"pong")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        client.sendall(b"ping")
        reply = client.recv(64)
    thread.join(5)
    server.close()
    firewall = subprocess.run(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"],
                              capture_output=True, text=True).stdout.strip()
    return received == [b"ping"] and reply == b"pong", f"local round trip on port {port}; {firewall}"


def check_clipboard():
    previous = system.paste_text()
    sample = "Arcadelux ✓ مرحبا 你好 Olá Szia"
    try:
        system.copy_text(sample)
        back = system.paste_text()
    finally:
        system.copy_text(previous)
    return back == sample, f"copied and pasted {sample!r}" if back == sample else f"got back {back!r}"


def check_gamepads():
    import pygame

    pygame.joystick.init()
    pads = [pygame.joystick.Joystick(i).get_name() for i in range(pygame.joystick.get_count())]
    return True, f"{len(pads)} connected" + (f": {', '.join(pads)}" if pads else " (none to test)")


def check_diagnose():
    report = system.system_report()
    path = paths.logs_dir() / "diagnose.txt"
    path.write_text("".join(f"{key}: {value}\n" for key, value in report.items()), encoding="utf-8")
    return True, f"wrote {path}: " + ", ".join(f"{k} {v}" for k, v in report.items()
                                                if k in ("macOS", "Architecture", "VoiceOver running"))
