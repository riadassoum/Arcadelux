"""macOS support for Arcadelux.

Import it only on macOS; macos/build.py bundles it into the app:

    if sys.platform == "darwin":
        from arcadelux_macos import paths, system
        from arcadelux_macos.speech import Speech      # after the window is open
        from arcadelux_macos.update import install_update, UpdateError

paths    where files are read from and written to inside and outside the app
speech   VoiceOver speech through Prism, following VoiceOver as it starts and stops
system   opening files and links, the clipboard, facts for --diagnose
update   replacing the app with a downloaded update

Every part runs both in the built app and from source. macos/README.md says
where each fits into the game.
"""

from . import paths, system

__all__ = ["paths", "system"]
