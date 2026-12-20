"""Arcadelux Platform Check: runs every check inside a real app window, speaking as it goes.

    (no arguments)          run the checks, speak the result, stay open: Escape quits,
                            other keys are spoken and logged
    --selftest              run the checks and quit (for run-checks.sh)
    --keys SECONDS          log every key the window receives, then quit
    --speech-watch SECONDS  speak every two seconds, noting the backend, to follow
                            VoiceOver being turned on and off (Command-F5)
    --install-update ZIP    replace this app with the one in ZIP and reopen it
    --soundfont FILE        also play a note through BASSMIDI with this SoundFont

Results go to report.json in ~/Library/Application Support/Arcadelux Platform Check.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import plistlib
import random
import sys
import time
import traceback

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pygame  # noqa: E402

from arcadelux_macos import paths, system  # noqa: E402

from . import checks  # noqa: E402

log = logging.getLogger("platformcheck")


def app_version() -> str:
    bundle = paths.app_bundle()
    if bundle is None:
        return "source"
    with open(bundle / "Contents" / "Info.plist", "rb") as f:
        return plistlib.load(f).get("CFBundleShortVersionString", "?")


def pump(seconds: float, on_key=None) -> bool:
    """Lets the main run loop deliver speech and events; False once the window is closed."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.KEYDOWN and on_key is not None and on_key(event) is False:
                return False
        time.sleep(0.02)
    return True


def open_window(title: str) -> pygame.Surface:
    pygame.display.init()
    pygame.font.init()
    screen = pygame.display.set_mode((720, 320))
    pygame.display.set_caption(title)
    font = pygame.font.Font(None, 30)
    screen.fill((16, 18, 28))
    screen.blit(font.render(title, True, (235, 235, 245)), (24, 24))
    screen.blit(font.render(f"Results: {paths.data_dir() / 'report.json'}", True, (170, 170, 190)), (24, 70))
    pygame.display.flip()
    pump(1.0)  # let the window become the key window before speech looks for it
    return screen


def write_report(name: str, report: dict) -> None:
    path = paths.data_dir() / name
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("wrote %s", path)


def describe_key(event) -> dict:
    mods = [name for name, bit in (("shift", pygame.KMOD_SHIFT), ("ctrl", pygame.KMOD_CTRL),
                                   ("alt/option", pygame.KMOD_ALT), ("cmd", pygame.KMOD_META))
            if event.mod & bit]
    return {"key": pygame.key.name(event.key), "mods": mods, "unicode": event.unicode}


def run_checks(soundfont: str | None) -> dict:
    results = {}
    plan = [
        ("app layout", checks.check_layout),
        ("writable data folder", checks.check_writable),
        ("numpy, scipy, pygame, prism, psutil", checks.check_python_stack),
        ("pygame audio", checks.check_pygame_audio),
        ("BASS and BASSMIDI", lambda: checks.check_bass(soundfont)),
        ("liblouis braille", checks.check_liblouis),
        ("UPnP client", checks.check_upnpc),
        ("HTTPS", checks.check_https),
        ("TCP", checks.check_tcp),
        ("clipboard", checks.check_clipboard),
        ("gamepads", checks.check_gamepads),
        ("diagnostic report", checks.check_diagnose),
    ]
    for name, check in plan:
        started = time.monotonic()
        try:
            ok, detail = check()
        except Exception as error:
            ok, detail = False, f"{type(error).__name__}: {error}\n{traceback.format_exc(limit=3)}"
        results[name] = {"ok": bool(ok), "detail": detail, "seconds": round(time.monotonic() - started, 2)}
        log.info("%s %s: %s", "PASS" if ok else "FAIL", name, detail)
        pygame.event.pump()  # keep the window responsive and speech flowing
    return results


def main() -> None:
    parser = argparse.ArgumentParser(prog="platformcheck")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--keys", type=float, metavar="SECONDS")
    parser.add_argument("--speech-watch", type=float, metavar="SECONDS")
    parser.add_argument("--install-update", metavar="ZIP")
    parser.add_argument("--after-update", action="store_true")
    parser.add_argument("--soundfont", metavar="FILE")
    args, _unknown = parser.parse_known_args()  # Finder may add its own arguments

    logging.basicConfig(filename=paths.logs_dir() / "platformcheck.log", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    version = app_version()
    log.info("version %s, arguments %s", version, sys.argv[1:])

    if args.after_update:
        write_report("after-update.json", {"version": version, "pid": os.getpid(),
                                           "app": str(paths.app_bundle()), "time": time.time()})
        return

    open_window(f"Arcadelux Platform Check {version}")
    from arcadelux_macos.speech import Speech  # after the window: see speech.py
    speech = Speech()
    spoken = []

    def say(text: str) -> None:
        delivered = speech.speak(text)
        spoken.append({"text": text, "backend": speech.name, "delivered": delivered, "time": time.time()})
        pump(0.3)

    if args.install_update:
        from arcadelux_macos.update import UpdateError, install_update
        try:
            installed = install_update(args.install_update, relaunch_args=["--after-update"])
            result = {"ok": True, "installed": str(installed)}
            say("Update installed. Reopening.")
        except UpdateError as error:
            result = {"ok": False, "error": str(error), "detail": error.detail}
            say(f"Update failed. {error}")
        write_report("update.json", {"from_version": version, **result})
        pump(1.0)
        return

    if args.speech_watch:
        end, tick = time.monotonic() + args.speech_watch, 0
        while time.monotonic() < end:
            tick += 1
            say(f"Tick {tick}.")
            if not pump(1.7):
                break
        write_report("speech-watch.json", {"version": version, "spoken": spoken})
        return

    if args.keys:
        received = []

        def on_key(event):
            received.append(describe_key(event))

        say("Key test. Press keys.")
        pump(args.keys, on_key)
        write_report("keys.json", {"version": version, "speech_backend": speech.name, "keys": received})
        return

    token = f"{random.randint(1000, 9999)}"
    say("Arcadelux platform check. Running checks.")
    results = run_checks(args.soundfont)
    passed = sum(r["ok"] for r in results.values())
    failed = [name for name, r in results.items() if not r["ok"]]
    summary = f"Platform check finished: {passed} of {len(results)} passed. Token {token}."
    if failed:
        summary += " Failed: " + ", ".join(failed) + "."
    say(summary)
    report = {"version": version, "token": token, "speech_backend": speech.name,
              "voiceover_running": system.voiceover_running(), "spoken": spoken,
              "passed": passed, "total": len(results), "checks": results}
    write_report("report.json", report)

    if args.selftest:
        pump(4.0)  # give VoiceOver time to speak the summary before the window goes
        return

    def on_key(event):
        if event.key == pygame.K_ESCAPE:
            return False
        key = describe_key(event)
        say(" ".join([*key["mods"], key["key"]]))

    say("Press Escape to quit. Other keys are spoken.")
    pump(3600, on_key)
