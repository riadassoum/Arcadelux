#!/usr/bin/env python3
"""Builds a Mac app from Arcadelux's source tree.

    python3.12 macos/build.py --source ~/src/Arcadelux
    python3.12 macos/build.py --source ~/src/Arcadelux --sign "Developer ID Application: Riad Assoum (TEAMID)"

Run it with the Python the app should carry: 3.12, as in the Windows release.
The app is built for that Python's architecture (arm64 on Apple silicon). The
steps, in build/ beside this file unless --build-dir says otherwise:

  1. a virtual environment with requirements.txt and requirements-build.txt
  2. the native libraries (native/fetch-native.sh), once
  3. the game package compiled to native code with Nuitka, as on Windows
  4. the app, with PyInstaller (arcadelux.spec)
  5. every binary signed inside-out with the hardened runtime, which
     notarization requires; ad hoc ("-") unless --sign names a certificate
  6. dist/<Name>-<version>-macOS-<arch>.zip, ready for notarize.sh

What goes where is in a JSON configuration: arcadelux.json for the game,
platformcheck/build.json for the stand-in app that tests this kit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent
MACHO_MAGICS = {
    b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",  # thin
    b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf",  # universal
}


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=True, **kwargs)


def run_quiet(cmd: list) -> None:
    """Runs a command without echoing it; on failure shows its output and stops the build."""
    result = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if result.returncode != 0:
        sys.exit(f"error: {' '.join(str(c) for c in cmd)} failed:\n{result.stdout}{result.stderr}")


def is_macho(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with open(path, "rb") as f:
        return f.read(4) in MACHO_MAGICS


def load_config(args) -> dict:
    config_path = Path(args.config).resolve()
    config = json.loads(config_path.read_text())
    if args.source:
        source = Path(args.source).expanduser().resolve()
    elif "source" in config:
        source = (config_path.parent / config["source"]).resolve()
    else:
        sys.exit(f"error: give --source, the folder of the game's source ({config_path.name} names no source)")
    config["source"] = str(source)
    config["version"] = args.version or config.get("version") or "0.0.0"
    for key in ("entry", "icon"):
        if config.get(key):
            config[key] = str(source / config[key])
    missing = [r for r in [config["entry"], *(str(source / r) for r in config.get("resources", []))]
               if not Path(r).exists()]
    if missing:
        sys.exit("error: missing from the source tree (edit the configuration to match it):\n  "
                 + "\n  ".join(missing))
    return config


def ensure_venv(build: Path, config: dict) -> Path:
    """A virtual environment for this Python and architecture, kept while the requirements match."""
    requirements = [KIT / "requirements.txt", KIT / "requirements-build.txt"]
    requirements += [Path(config["source"]) / r for r in config.get("extra_requirements", [])]
    digest = hashlib.sha256(b"".join(r.read_bytes() for r in requirements)).hexdigest()
    tag = f"py{sys.version_info.major}{sys.version_info.minor}-{platform.machine()}"
    venv = build / f"venv-{tag}"
    python = venv / "bin" / "python"
    stamp = venv / ".requirements.sha256"
    if stamp.exists() and stamp.read_text() == digest and python.exists():
        return python
    shutil.rmtree(venv, ignore_errors=True)
    run([sys.executable, "-m", "venv", venv])
    run([python, "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
    run([python, "-m", "pip", "install", "--quiet", *sum((["-r", r] for r in requirements), [])])
    stamp.write_text(digest)
    return python


def ensure_native(build: Path) -> Path:
    native = build / "native"
    script = KIT / "native" / "fetch-native.sh"
    stamp = native / ".fetch-native.sha256"
    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    if not (stamp.exists() and stamp.read_text() == digest):
        shutil.rmtree(native, ignore_errors=True)
        run(["/bin/bash", script, native])
        stamp.write_text(digest)
    return native


def compile_package(python: Path, build: Path, config: dict) -> Path:
    """The package compiled with Nuitka into one extension module, as on Windows."""
    out = build / f"nuitka-{platform.machine()}"
    shutil.rmtree(out, ignore_errors=True)
    package_dir = Path(config["source"]) / config["package"]
    run([python, "-m", "nuitka", "--module", package_dir, f"--include-package={config['package']}",
         f"--output-dir={out}", "--remove-output", "--assume-yes-for-downloads",
         *config.get("nuitka_args", [])], cwd=config["source"])
    built = sorted(out.glob(f"{config['package']}.cpython-*-darwin.so"))
    if not built:
        sys.exit(f"error: Nuitka produced no module in {out}")
    return built[0]


def minimum_macos(app: Path) -> str:
    """The newest deployment target among the app's binaries: the oldest macOS it can run on."""
    newest = (11, 0)
    for path in app.rglob("*"):
        if not is_macho(path):
            continue
        result = subprocess.run(["vtool", "-show-build", path], capture_output=True, text=True)
        command = None
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) != 2:
                continue
            if parts[0] == "cmd":
                command = parts[1]
            elif (command, parts[0]) in (("LC_BUILD_VERSION", "minos"), ("LC_VERSION_MIN_MACOSX", "version")):
                newest = max(newest, tuple(int(p) for p in parts[1].split(".")[:2]))
    return ".".join(str(v) for v in newest)


def sign_app(app: Path, identity: str, entitlements: Path, build: Path) -> None:
    """Signs inside-out: loose binaries, then frameworks, then the app with its entitlements.

    Under the hardened runtime, macOS loads only libraries signed by the app's own
    team. A Developer ID build re-signs every library with that team, so it
    passes; an ad hoc signature has no team, so an ad hoc build also gets
    disable-library-validation, and keeps the rest of the hardened runtime.
    """
    if identity == "-":
        relaxed = plistlib.loads(entitlements.read_bytes())
        relaxed["com.apple.security.cs.disable-library-validation"] = True
        entitlements = build / "entitlements-adhoc.plist"
        entitlements.write_bytes(plistlib.dumps(relaxed))
    base = ["codesign", "--force", "--sign", identity, "--options", "runtime",
            "--timestamp" if identity != "-" else "--timestamp=none"]
    main_exe = app / "Contents" / "MacOS" / app.stem
    binaries = [p for p in app.rglob("*") if p != main_exe and is_macho(p)]
    for path in sorted(binaries, key=lambda p: len(p.parts), reverse=True):
        run_quiet([*base, path])
    for framework in sorted(app.rglob("*.framework"), key=lambda p: len(p.parts), reverse=True):
        for version in (framework / "Versions").glob("*"):
            if version.is_dir() and not version.is_symlink():
                run_quiet([*base, version])
    print(f"signed {len(binaries)} binaries inside {app.name}")
    run([*base, "--entitlements", entitlements, app])
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=1", app])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", default=KIT / "arcadelux.json", help="the build configuration (JSON)")
    parser.add_argument("--source", help="the source tree; overrides the configuration's")
    parser.add_argument("--version", help="the app's version; overrides the configuration's")
    parser.add_argument("--sign", default="-", metavar="IDENTITY",
                        help='a "Developer ID Application" certificate in the keychain; ad hoc by default')
    parser.add_argument("--no-compile", action="store_true", help="ship the package as bytecode, skipping Nuitka")
    parser.add_argument("--build-dir", default=KIT / "build")
    parser.add_argument("--dist-dir", default=KIT / "dist")
    args = parser.parse_args()

    if sys.platform != "darwin":
        sys.exit("error: the Mac app is built on a Mac")
    if sys.version_info[:2] != (3, 12):
        print(f"warning: building with Python {platform.python_version()}; the Windows release uses 3.12")

    config = load_config(args)
    build, dist = Path(args.build_dir).resolve(), Path(args.dist_dir).resolve()
    build.mkdir(parents=True, exist_ok=True)
    dist.mkdir(parents=True, exist_ok=True)
    arch = platform.machine()

    python = ensure_venv(build, config)
    native = ensure_native(build)
    compiled = None
    if config.get("compile_package", True) and not args.no_compile:
        compiled = compile_package(python, build, config)

    # PyInstaller reads everything it needs from this file (see arcadelux.spec).
    native_map = []
    for name, dest in config.get("native", {}).items():
        if not (native / name).exists():
            sys.exit(f"error: {name} is not among the native libraries in {native}")
        native_map.append([str(native / name), dest])
    resolved = {**config, "compiled_module": str(compiled) if compiled else None, "native": native_map,
                "resources": [str(Path(config["source"]) / r) for r in config.get("resources", [])]}
    build_file = build / "build.json"
    build_file.write_text(json.dumps(resolved, indent=2))
    work, pyi_dist = build / f"pyinstaller-{arch}", build / f"pyinstaller-dist-{arch}"
    run([python, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
         "--workpath", work, "--distpath", pyi_dist, KIT / "arcadelux.spec"],
        env={**os.environ, "ARCADELUX_BUILD": str(build_file)})

    name = config["name"]
    app = dist / f"{name}.app"
    shutil.rmtree(app, ignore_errors=True)
    shutil.copytree(pyi_dist / f"{name}.app", app, symlinks=True)

    info_path = app / "Contents" / "Info.plist"
    info = plistlib.loads(info_path.read_bytes())
    info["LSMinimumSystemVersion"] = minimum_macos(app)
    info_path.write_bytes(plistlib.dumps(info))
    print(f"{name}.app needs macOS {info['LSMinimumSystemVersion']} or later")

    sign_app(app, args.sign, KIT / "entitlements.plist", build)

    archive = dist / f"{name.replace(' ', '-')}-{config['version']}-macOS-{arch}.zip"
    archive.unlink(missing_ok=True)
    run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, archive])
    print(f"\nbuilt {app}\n      {archive}")
    if args.sign == "-":
        print("signed ad hoc: it runs on this Mac; to publish it, build with --sign and run notarize.sh")


if __name__ == "__main__":
    main()
