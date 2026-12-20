"""Where Arcadelux finds its files on macOS, and where it may write.

The Windows release is portable: everything, saves included, lives beside
Arcadelux.exe. A Mac app cannot work that way. Arcadelux.app is signed as a
whole, so a file written inside it breaks the signature, and a copy opened
straight from Downloads runs read-only from a random path (App Translocation).
So the one folder splits in two:

    inside the app, read-only
        resource_dir()   what sits beside Arcadelux.exe on Windows:
                         Languages, docs, the catalogue, the changelog
        bundled_dir()    what Windows keeps in _internal (sys._MEIPASS):
                         the package's data, native libraries, vendored files
    in the user's Library, writable
        data_dir()       savedata, settings, replays, Workshop files
        logs_dir()       logs and the diagnostic report

Finder also starts an app with "/" as its working directory, so a relative path
never means "beside the program" here; build every path from these functions.
"""

from __future__ import annotations

import os
import plistlib
import sys
from functools import lru_cache
from pathlib import Path

DEFAULT_APP_NAME = "Arcadelux"


@lru_cache(maxsize=1)
def app_bundle() -> Path | None:
    """The running .app bundle, or None when running from source."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    contents = exe.parent.parent
    if exe.parent.name == "MacOS" and contents.name == "Contents" and contents.parent.suffix == ".app":
        return contents.parent
    return None


@lru_cache(maxsize=1)
def app_name() -> str:
    """The app's name from its Info.plist, which names the data folders."""
    bundle = app_bundle()
    if bundle is not None:
        try:
            with open(bundle / "Contents" / "Info.plist", "rb") as f:
                return plistlib.load(f).get("CFBundleName") or DEFAULT_APP_NAME
        except (OSError, plistlib.InvalidFileException):
            pass
    return DEFAULT_APP_NAME


def is_translocated() -> bool:
    """True when macOS runs the app from a read-only random path.

    It happens to a downloaded app opened where it was unzipped. Moving
    Arcadelux.app to Applications (or anywhere else, with Finder) ends it.
    An in-game updater cannot replace a translocated app.
    """
    bundle = app_bundle()
    return bundle is not None and "/AppTranslocation/" in str(bundle)


def resource_dir() -> Path:
    """Read-only files that sit beside Arcadelux.exe on Windows."""
    override = os.environ.get("ARCADELUX_RESOURCE_DIR")
    if override:
        return Path(override)
    bundle = app_bundle()
    if bundle is not None:
        return bundle / "Contents" / "Resources"
    main = sys.modules.get("__main__")
    main_file = getattr(main, "__file__", None)
    return Path(main_file).resolve().parent if main_file else Path.cwd()


def bundled_dir() -> Path:
    """Read-only files that Windows keeps in _internal (PyInstaller's sys._MEIPASS)."""
    meipass = getattr(sys, "_MEIPASS", None)
    return Path(meipass) if meipass else resource_dir()


@lru_cache(maxsize=1)
def _data_path() -> Path:
    override = os.environ.get("ARCADELUX_DATA_DIR")
    if override:
        # Made absolute once, against the folder the app was started in: the
        # runtime hook then changes the working directory to this folder.
        return Path(override).expanduser().absolute()
    return Path.home() / "Library" / "Application Support" / app_name()


def data_dir() -> Path:
    """Writable home of saves and settings: ~/Library/Application Support/Arcadelux.

    ARCADELUX_DATA_DIR overrides it, for a portable copy or for tests.
    """
    path = _data_path()
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    """Writable home of logs and diagnostic reports: ~/Library/Logs/Arcadelux."""
    path = Path.home() / "Library" / "Logs" / app_name()
    path.mkdir(parents=True, exist_ok=True)
    return path
