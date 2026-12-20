"""Installing an update the game has downloaded: a zip holding the new Arcadelux.app.

On Windows the updater overwrites files beside the program. A Mac app is signed
as a whole, so the whole bundle is replaced instead:

    install_update(zip_path)   unpacks the zip beside the running app, checks the
                               new app's signature, and starts a helper that waits
                               for the game to exit, swaps the two bundles and
                               opens the new app
    then the game quits.

The swap waits for the game to exit because a running PyInstaller app keeps
reading its own bundle (every first import of a module does), so the bundle
must not change under it. If the swap fails, the old app is put back and
opened again; ~/Library/Logs/Arcadelux/update.log says what happened.

The new app must be signed at least as well as the running one: by the same
Developer ID team when the running app has one, and accepted by Gatekeeper if
the running app is. Saves live in ~/Library/Application Support (paths.py), so
an update never touches them.

A translocated app (opened straight from Downloads) cannot be updated in place;
UpdateError says so, and the player moves Arcadelux to Applications.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import paths

# Run by /bin/sh after the game has exited: $0 is the game's pid, then the
# running app, the new app, the staging folder and the log, then the command
# that opens the app.
_SWAP_SCRIPT = r"""
pid=$0 app=$1 new=$2 staging=$3 log=$4
shift 4
while /bin/kill -0 "$pid" 2>/dev/null; do /bin/sleep 0.2; done
old="$staging/previous.app"
if /bin/mv "$app" "$old" 2>>"$log"; then
    if /bin/mv "$new" "$app" 2>>"$log"; then
        echo "$(/bin/date): installed the update at $app" >>"$log"
    else
        /bin/mv "$old" "$app" 2>>"$log"
        echo "$(/bin/date): could not move the update into place; kept the installed app" >>"$log"
    fi
else
    echo "$(/bin/date): could not move the installed app aside; update not installed" >>"$log"
fi
/bin/rm -rf "$staging"
exec "$@"
"""


class UpdateError(Exception):
    """The update was not installed.

    str(error) is a sentence a player can act on; error.detail is the technical
    reason, for the log.
    """

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


def _team_id(app: Path) -> str | None:
    """The Developer ID team that signed app, or None for an ad hoc signature."""
    result = subprocess.run(["/usr/bin/codesign", "-dv", "--verbose=2", str(app)],
                            capture_output=True, text=True, check=False)
    match = re.search(r"^TeamIdentifier=(\S+)$", result.stderr, re.MULTILINE)
    return match.group(1) if match else None


def _gatekeeper_accepts(app: Path) -> bool:
    result = subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "execute", str(app)],
                            capture_output=True, check=False)
    return result.returncode == 0


def _check_signature(new_app: Path, current_app: Path) -> None:
    verify = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(new_app)],
                            capture_output=True, text=True, check=False)
    if verify.returncode != 0:
        raise UpdateError("The downloaded update is damaged or not properly signed.", verify.stderr.strip())
    current_team = _team_id(current_app)
    if current_team is not None and _team_id(new_app) != current_team:
        raise UpdateError("The downloaded update was not signed by Arcadelux's developer.",
                          f"expected team {current_team}, got {_team_id(new_app)}")
    if _gatekeeper_accepts(current_app) and not _gatekeeper_accepts(new_app):
        raise UpdateError("macOS does not accept the downloaded update.", "Gatekeeper rejects it: not notarized")


def _find_app(folder: Path, name: str) -> Path:
    """The outermost .app in folder, preferring one named like the running app."""
    apps = [p for p in folder.rglob("*.app")
            if p.is_dir() and not any(q.suffix == ".app" for q in p.relative_to(folder).parents)]
    if not apps:
        raise UpdateError("The downloaded update does not contain the app.")
    return min(apps, key=lambda p: (p.name != name, len(p.parts)))


def install_update(zip_path: str | os.PathLike, relaunch_args: list[str] | None = None) -> Path:
    """Prepares the update in zip_path; quit right after it returns.

    Once this process has exited, a helper replaces the app with the new one and
    opens it, passing relaunch_args. Returns the path the new app will have.
    Raises UpdateError, with nothing changed, if the update cannot be installed.
    """
    current = paths.app_bundle()
    if current is None:
        raise UpdateError("Updates can only be installed into the Arcadelux app.")
    if paths.is_translocated():
        raise UpdateError("Move Arcadelux to your Applications folder, open it from there, and update again.")
    parent = current.parent
    if not os.access(parent, os.W_OK):
        raise UpdateError(f"Arcadelux cannot write to {parent}. Install the update by hand, "
                          "or ask an administrator.")

    staging = None
    try:
        # Beside the app, so the swap is a rename on the same volume.
        staging = Path(tempfile.mkdtemp(prefix=f".{current.stem}-update-", dir=parent))
        unzip = subprocess.run(["/usr/bin/ditto", "-x", "-k", os.fspath(zip_path), str(staging / "unpacked")],
                               capture_output=True, text=True, check=False)
        if unzip.returncode != 0:
            raise UpdateError("The downloaded update could not be unpacked.", unzip.stderr.strip())
        new_app = _find_app(staging / "unpacked", current.name)
        _check_signature(new_app, current)

        open_cmd = ["/usr/bin/open", "-n", str(current)]
        if relaunch_args:
            open_cmd += ["--args", *relaunch_args]
        log = paths.logs_dir() / "update.log"
        subprocess.Popen(["/bin/sh", "-c", _SWAP_SCRIPT, str(os.getpid()), str(current), str(new_app),
                          str(staging), str(log), *open_cmd],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)
    except UpdateError:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        raise
    except OSError as error:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        raise UpdateError("The update could not be installed.", str(error)) from error
    return current
