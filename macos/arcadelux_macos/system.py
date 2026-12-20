"""The macOS counterparts of the Windows calls a game reaches for.

    os.startfile(path or url)          open_path()
    the Windows clipboard              copy_text(), paste_text()
    "is a screen reader running?"      voiceover_running()
    WMI facts for --diagnose           system_report()
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys

from . import paths

# pbcopy and pbpaste read the locale to pick an encoding; an app started by
# Finder has none, and Arabic or Chinese text would turn to question marks.
_UTF8 = {**os.environ, "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"}


def open_path(target: str | os.PathLike) -> bool:
    """Opens a file, folder or URL with its default app, as os.startfile does on Windows."""
    return subprocess.run(["/usr/bin/open", os.fspath(target)], check=False).returncode == 0


def copy_text(text: str) -> bool:
    """Puts text on the clipboard."""
    result = subprocess.run(["/usr/bin/pbcopy"], input=text.encode("utf-8"), env=_UTF8, check=False)
    return result.returncode == 0


def paste_text() -> str:
    """The clipboard's text, or an empty string."""
    result = subprocess.run(["/usr/bin/pbpaste"], capture_output=True, env=_UTF8, check=False)
    return result.stdout.decode("utf-8", "replace") if result.returncode == 0 else ""


def voiceover_running() -> bool:
    """True while VoiceOver is on."""
    return subprocess.run(["/usr/bin/pgrep", "-qx", "VoiceOver"], check=False).returncode == 0


def _sysctl(name: str) -> str:
    result = subprocess.run(["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True, check=False)
    return result.stdout.strip()


def system_report() -> dict[str, str]:
    """Facts for a diagnostic report: the macOS side of what --diagnose prints on Windows."""
    bundle = paths.app_bundle()
    return {
        "macOS": platform.mac_ver()[0],
        "Mac model": _sysctl("hw.model"),
        "Processor": _sysctl("machdep.cpu.brand_string"),
        "Architecture": platform.machine(),
        "Running under Rosetta": "yes" if _sysctl("sysctl.proc_translated") == "1" else "no",
        "VoiceOver running": "yes" if voiceover_running() else "no",
        "Python": sys.version.split()[0],
        "App": str(bundle) if bundle else "running from source",
        "Translocated": "yes" if paths.is_translocated() else "no",
        "Data folder": str(paths.data_dir()),
    }
