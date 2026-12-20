# -*- mode: python -*-
# PyInstaller spec of the Mac app. Run it through build.py, which resolves the
# JSON configuration (arcadelux.json) into the file named by ARCADELUX_BUILD.
#
# The layout matches the Windows release's, so code that finds files relative to
# sys._MEIPASS or to its own package works unchanged:
#
#   Windows                           macOS
#   Arcadelux.exe                     Arcadelux.app/Contents/MacOS/Arcadelux
#   _internal/ (sys._MEIPASS)         Arcadelux.app/Contents/Frameworks/
#   Languages, docs, ... beside exe   Arcadelux.app/Contents/Resources/ (paths.resource_dir())
#
# PyInstaller keeps data files in Contents/Resources and links them into
# Contents/Frameworks, so both places see them.

import json
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

build = json.loads(Path(os.environ["ARCADELUX_BUILD"]).read_text())
KIT = Path(SPECPATH)
SOURCE = Path(build["source"])
PACKAGE = build["package"]
NAME = build["name"]

# Never ship code, build leftovers or Windows binaries from the source tree as data.
NOT_DATA = {".py", ".pyc", ".pyo", ".pyd", ".pyi", ".dll", ".exe", ".lib", ".so", ".dylib",
            ".c", ".h", ".bat", ".cmd", ".ps1"}
NOT_DATA_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
MACHO_MAGICS = {b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
                b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"}


def is_macho(path):
    with open(path, "rb") as f:
        return f.read(4) in MACHO_MAGICS


def data_files(root, dest):
    """The data files under root, each going to the matching folder under dest."""
    found = []
    for f in sorted(Path(root).rglob("*")):
        if f.is_file() and f.suffix.lower() not in NOT_DATA and f.name not in NOT_DATA_NAMES \
                and "__pycache__" not in f.parts:
            found.append((str(f), str(Path(dest) / f.parent.relative_to(root))))
    return found


datas, binaries = [], []
hiddenimports = ["arcadelux_macos", "arcadelux_macos.paths", "arcadelux_macos.system",
                 "arcadelux_macos.speech", "arcadelux_macos.update", "certifi",
                 *build.get("hidden_imports", [])]
# The package's data (music, the SoundFont, tables...), beside it as in _internal.
for package in build.get("data_packages", []):
    datas += data_files(SOURCE / package, package)
# What sits beside Arcadelux.exe on Windows: a named file as it is, a folder filtered.
for resource in map(Path, build.get("resources", [])):
    if resource.is_file():
        datas.append((str(resource), "."))
    else:
        datas += data_files(resource, resource.name)
for src, dest in build.get("native", []):
    if Path(src).is_dir():
        datas += data_files(src, dest)
    else:
        (binaries if is_macho(src) else datas).append((src, dest))
for name in build.get("collect_all", []):
    d, b, h = collect_all(name)
    datas, binaries, hiddenimports = datas + d, binaries + b, hiddenimports + h

a = Analysis(
    [build["entry"]],
    pathex=[str(SOURCE), str(KIT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(KIT / "hooks")],
    runtime_hooks=[str(KIT / "pyi_rth_arcadelux_macos.py")],
    excludes=build.get("excludes", []),
)

if build.get("compiled_module"):
    # Analysis read the package's source to find everything it imports; ship
    # the module Nuitka compiled from it instead of that source.
    a.pure = [m for m in a.pure if not (m[0] == PACKAGE or m[0].startswith(PACKAGE + "."))]
    module = Path(build["compiled_module"])
    a.binaries.append((module.name, str(module), "EXTENSION"))

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, console=False,
          argv_emulation=False, upx=False, codesign_identity=None, entitlements_file=None)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)
app = BUNDLE(
    coll,
    name=f"{NAME}.app",
    icon=build.get("icon"),
    bundle_identifier=build["bundle_id"],
    version=build["version"],
    info_plist={
        "CFBundleName": NAME,
        "CFBundleDisplayName": NAME,
        "CFBundleVersion": build["version"],
        "CFBundleDevelopmentRegion": "en",
        "LSApplicationCategoryType": "public.app-category.games",
        "LSMinimumSystemVersion": "11.0",  # raised by build.py to what the binaries need
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": build.get("copyright", ""),
        "NSAppleEventsUsageDescription": build.get(
            "apple_events_reason",
            f"{NAME} speaks through VoiceOver, so you hear it in your own voice and settings."),
    },
)
