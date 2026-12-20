# Arcadelux on macOS

This folder builds Arcadelux as a native Mac app from the game's own source, which stays private. It handles everything around the game:

- the build itself
- macOS builds of the native libraries
- the macOS code the game needs: where files live, speech through VoiceOver, the clipboard, updates
- signing and notarization

You point it at your source tree and get `Arcadelux.app`, packaged the way the Windows build is, with your package compiled to native code by Nuitka.

The game's source is not public, so this kit was not run on Arcadelux itself. Instead it was proven on a stand-in: Arcadelux Platform Check, in `platformcheck/`. It is built by the same pipeline and laid out like the game: an entry script, a package compiled with Nuitka, package data, `native/` libraries, and resources beside the program. At run time it exercises everything Arcadelux depends on. See [Tested](#tested) for what passed and what could not be tested.

## What is here

- `build.py` builds the app: virtual environment, native libraries, Nuitka, PyInstaller, signing, zip.
- `arcadelux.json` says what goes where. It mirrors the layout of the 2.3.0 Windows release; edit it to match your source tree.
- `arcadelux.spec` is the PyInstaller spec, driven by that configuration.
- `arcadelux_macos/` is macOS code for the game to import: `paths`, `speech`, `system`, `update`.
- `pyi_rth_arcadelux_macos.py` runs before the game: HTTPS certificates and the working directory.
- `hooks/hook-prism.py` lets PyInstaller find Prism's native parts.
- `native/fetch-native.sh` fetches and builds BASS and BASSMIDI, liblouis 3.39.0 and MiniUPnPc.
- `entitlements.plist` holds the app's hardened-runtime entitlements.
- `notarize.sh` sends a signed build to Apple and staples the ticket. It needs your Apple Developer account.
- `requirements.txt` lists what the app carries; `requirements-build.txt` the build tools.
- `platformcheck/` contains the stand-in app and `run-checks.sh`.

## Building

You need a Mac, Apple's Command Line Tools (`xcode-select --install`) and Python 3.12. I tested with `uv python install 3.12`; Python.org's installer should also work.

```sh
python3.12 macos/build.py --source ~/src/Arcadelux
```

The first run downloads the Python packages and the native sources, and takes a few minutes. Later runs reuse them. The results:

- `macos/dist/Arcadelux.app`
- `macos/dist/Arcadelux-2.3.0-macOS-arm64.zip`

The app is built for the architecture of the Python that runs `build.py`: arm64 on Apple silicon. For Intel Macs, run the same command on an Intel Mac. The native libraries are already universal. I have not tested an Intel build.

The app needs macOS 14 or later. `build.py` works this out from the binaries inside (NumPy and SciPy's current wheels target 14) and writes it into the app's `Info.plist`.

### The configuration

`arcadelux.json` is my reading of your source tree from the 2.3.0 release. Check these entries:

- `entry`: the script that `Arcadelux.exe` starts. I guessed `Arcadelux.py`.
- `package`: the package Nuitka compiles (`arcadelux`).
- `nuitka_args`: any flags your Windows Nuitka build uses.
- `data_packages`: packages whose data files ship beside them. For example `studio.sf2`, the music, `genny/data` and the liblouis tables.
- `resources`: what sits beside `Arcadelux.exe` on Windows. It goes to `Arcadelux.app/Contents/Resources`.
- `native`: where each macOS library goes, as on Windows: BASS and the UPnP client in `arcadelux/native`, liblouis in `arcadelux_vendor/liblouis`.
- `extra_requirements`: your own requirements file, if the game needs more than `requirements.txt`.

Code and Windows binaries in the source tree (`.py`, `.pyd`, `.dll`, `.exe` and the like) are never copied into the app, whether they sit in a data package or in a resource folder. The Mac libraries come from `native/fetch-native.sh`.

## Changes the game's code needs

I cannot see your code, so this is a list of what a Windows Python game usually needs changed on a Mac. It is not a list of known call sites. Each item names the part of `arcadelux_macos` that covers it.

### Where files are (`arcadelux_macos.paths`)

The Windows release is portable: saves sit in `savedata` beside the program. A Mac app is signed as a whole, so anything written inside it breaks the signature. And an app opened straight from Downloads runs read-only from a random path. So:

- Read from `paths.resource_dir()`. That is `Arcadelux.app/Contents/Resources`, which holds Languages, docs and the catalogue.
- Read from `paths.bundled_dir()`. That is `sys._MEIPASS`, the same as `_internal` on Windows. Code that already finds files from `sys._MEIPASS` or from its own package works unchanged.
- Write saves, settings, replays and Workshop files to `paths.data_dir()`, which is `~/Library/Application Support/Arcadelux`.
- Write logs and `diagnose.txt` to `paths.logs_dir()`, which is `~/Library/Logs/Arcadelux`.

Finder starts apps with `/` as the working directory. The runtime hook changes it to `data_dir()`, so a stray relative write lands with the saves. But a relative read will not find `Languages`, and a relative path given on the command line is read from the data folder.

All versions of the app share one data folder, so there is no "import from the previous copy" to do between Mac versions. A player coming from Windows can use Restore a backup.

### Native libraries

- File names change. `bass.dll` becomes `libbass.dylib`, `bassmidi.dll` becomes `libbassmidi.dylib`, `liblouis.dll` becomes `liblouis.dylib`, and `upnpc-static.exe` becomes `upnpc-static`.
- Load them with `ctypes.CDLL`, not `WinDLL`, and declare callbacks with `ctypes.CFUNCTYPE`, not `WINFUNCTYPE`. BASS uses the C calling convention on macOS.
- BASS: pass `None` as `BASS_Init`'s window. Pass file names as UTF-8 bytes without `BASS_UNICODE`; on macOS that flag means UTF-16.
- liblouis is built like the project's own Windows release, with 32-bit characters (`--enable-ucs4`), so code that fills 32-bit buffers works unchanged. The tables are the same files.

### Speech (`arcadelux_macos.speech`)

Prism 0.18.4 speaks through VoiceOver on macOS. Its VoiceOver backend hands the text to VoiceOver, which speaks it with the player's own voice and settings and, as with any announcement, shows it on a braille display. When VoiceOver is off, Prism uses the system voice (AVSpeech). Three things differ from Windows, and `Speech` handles them:

1. Create Prism's backend after the window opens. It speaks by posting announcements on the app's window, so its VoiceOver backend refuses to start before pygame has a display. Created too early, the game uses the system voice even with VoiceOver running.
2. Speak from the main thread. Speech is delivered when pygame pumps events.
3. Follow VoiceOver. Players toggle it with Command-F5 at any time, and Prism does not revisit its choice. `Speech` listens to Prism's availability reports and chooses again.

Also:

- The VoiceOver backend has no `stop()` or `speaking`; new speech replaces old. Speech calibration that relies on those will not work through VoiceOver.
- When VoiceOver allows AppleScript control, Prism can instead send text with VoiceOver's own `output` command. macOS then asks the player once whether Arcadelux may control VoiceOver. Either way the text is spoken. The entitlement and the `Info.plist` message for this are already in place.
- Genny self-voicing is plain audio and needs nothing.

### Keyboard

These come from macOS's default shortcuts and VoiceOver's documented behaviour. I did not measure them with the app, because the test Mac's screen was locked. Running the platform check with `--keys 30` and pressing the game's shortcuts shows exactly what arrives.

- Control-arrow keys switch Spaces and open Mission Control by default. While those shortcuts are on, the review buffers' Ctrl+arrows do not reach the game. Offer Command-arrows as well; no standard menu uses them in a pygame window.
- Control on its own silences VoiceOver's speech. Ctrl shortcuts still work.
- Command-Q quits, Command-H hides, Command-M minimizes and Command-W closes the window: These come from SDL's standard menu. Don't use them for game actions. Do add Command-C and Command-V for copy and paste beside Ctrl+C and Ctrl+V, because that is what Mac players will press first.
- F1 to F12 need the Fn key on Mac laptops and Apple keyboards, unless the player has turned on standard function keys. Page Up and Page Down are Fn-Up and Fn-Down.
- VoiceOver's Quick Nav (Left and Right arrows pressed together) takes the arrow keys for VoiceOver. Tell players to turn it off while playing.

### Windows-only calls to guard

Guard each of these with `sys.platform == "win32"`, or replace it:

- `winreg`, `msvcrt` (including `msvcrt.locking`, which becomes `fcntl.flock`), `winsound`, and `ctypes.windll` / `WinDLL`.
- `os.startfile`, which becomes `system.open_path()`.
- `os.add_dll_directory`, and `subprocess` arguments such as `creationflags=CREATE_NO_WINDOW` and `STARTUPINFO`.
- The Windows clipboard, which becomes `system.copy_text()` and `system.paste_text()`. Those keep Arabic and Chinese text intact, which `pbcopy` alone does not in an app started by Finder.
- WMI and `platform.win32_ver()` for `--diagnose`, which become `system.system_report()`. The diagnostic command on a Mac is `/Applications/Arcadelux.app/Contents/MacOS/Arcadelux --diagnose`.
- `%APPDATA%`, `USERPROFILE` and backslash paths.

### Updates (`arcadelux_macos.update`)

A Mac app is replaced whole, not file by file. Have the updater:

1. download the macOS asset, for example `Arcadelux-2.3.1-macOS-arm64.zip`;
2. call `install_update(zip_path)`;
3. quit.

`install_update` unpacks the zip beside the running app and checks the new app's signature. If the running app is signed with a Developer ID, it refuses an update signed by a different team, and an update that is not notarized when the running app is. Then a small helper waits for the game to quit, swaps the two bundles and opens the new app. The swap has to wait: a running PyInstaller app keeps reading its own bundle, every time it first imports a module. If the swap fails, the helper puts the old app back, opens it, and writes what happened to `~/Library/Logs/Arcadelux/update.log`.

`install_update` cannot update an app running from Downloads (App Translocation); the error tells the player to move Arcadelux to Applications. An `UpdateError` carries a sentence for the player and, in `detail`, the technical reason for the log.

HTTPS needs no change. A frozen Mac app has no certificate store of its own, so the runtime hook points OpenSSL at the bundled certifi certificates.

### Online play

- The UPnP client is the same program, so its output parses the same way.
- With the macOS firewall on, the first time the app listens for players macOS asks whether to allow incoming connections. For an app signed with a Developer ID, the answer is remembered.
- The dedicated server, `arcadelux_server.py`, already runs unchanged on a Mac with the Python macOS provides (`/usr/bin/python3`, 3.9). I started it and connected to it on macOS 27.2.

## Signing and notarization

This is the part the kit cannot do for you. It needs your Apple account:

1. Join the Apple Developer Program.
2. Create a Developer ID Application certificate (Xcode, or developer.apple.com) and install it in your login keychain.
3. Save notarization credentials once. It asks for an app-specific password, which you make at account.apple.com:

   ```sh
   xcrun notarytool store-credentials arcadelux --apple-id you@example.com --team-id TEAMID
   ```

4. Build signed, then notarize:

   ```sh
   python3.12 macos/build.py --source ~/src/Arcadelux --sign "Developer ID Application: Your Name (TEAMID)"
   macos/notarize.sh macos/dist/Arcadelux.app
   ```

`notarize.sh` waits for Apple's answer. If Apple rejects the build, it prints Apple's log. Otherwise it staples the ticket and rebuilds the zip for the release page.

Without notarization, a downloaded copy does not open. Current macOS says Apple could not verify it, and offers no Open button. A tester can still run it, either from System Settings, Privacy & Security, Open Anyway, or with `xattr -dr com.apple.quarantine Arcadelux.app`. That is fine for testing, but not for a release.

By default `build.py` signs ad hoc: the build runs on the Mac that made it, with the hardened runtime switched on. An ad hoc signature has no team, and the hardened runtime only loads libraries from the app's own team. So ad hoc builds also carry `disable-library-validation`. Developer ID builds do not need it and do not get it.

## Testing with the platform check

```sh
python3.12 macos/build.py --config macos/platformcheck/build.json
macos/platformcheck/run-checks.sh --soundfont /path/to/studio.sf2
```

`run-checks.sh` opens the app as Finder would and prints each check. If VoiceOver is on, it also reads what VoiceOver last spoke, to confirm that the app's speech reached it. That needs VoiceOver Utility, General, "Allow VoiceOver to be controlled with AppleScript". You can also open the app by hand: it speaks its results, then speaks the name of each key you press, until you press Escape.

## Tested

These were tested on a Mac Studio (Apple M5 Max, macOS 27.2) with an ad hoc build of the platform check. The build is signed with the hardened runtime and compiled with Nuitka, and was opened through Launch Services as Finder opens apps:

- Layout: the resources beside the program and the package data beside the compiled module are both found. That holds both from `__file__` and from `sys._MEIPASS`.
- Data folder: saves are written and read back in `~/Library/Application Support`, and the app starts in that folder.
- Python stack: NumPy 2.3.5, SciPy 1.18.1, pygame 2.6.1 (SDL 2.28.4), cffi 2.1.1, Prism 0.18.4 and psutil 7.2.2 all work, including a SciPy filter on NumPy noise.
- Sound: a synthesized tone, panned from left to right, plays through pygame's mixer on the Mac's speakers. BASS 2.4.18 plays a synthesized stream, and BASSMIDI plays a note from the 2.3.0 release's `studio.sf2`, both with measured output levels.
- Braille translation: liblouis 3.39.0 with 32-bit characters translates "hello world" to ⠓⠑⠇⠇⠕⠀⠺⠕⠗⠇⠙.
- Network: the MiniUPnPc 2.3.5 client runs inside the signed app. HTTPS reaches the GitHub API with certifi's certificates, and a TCP connection works on the local machine.
- Clipboard: Arabic, Chinese, Portuguese and Hungarian text round-trips intact.
- Diagnostics: a diagnostic report is written to `~/Library/Logs`.
- Speech backend: with VoiceOver off, the app speaks through AVSpeech. With VoiceOver on, it chooses Prism's "VoiceOver (macOS)" backend, which accepts every phrase. While the app ran, VoiceOver was turned on and off with Command-F5, and the next phrase each time, about two seconds later, used the new backend.
- Updates: `install_update` replaced a 1.0.0 app with 1.0.1 once 1.0.0 had quit, and 1.0.1 reopened by itself. It refused an update that had been altered after signing, and left the installed app as it was. When the swap was made to fail, the helper put the old app back.
- Gatekeeper: Apple's `syspolicy_check distribution` reports only two problems with the build, "ad hoc signed" and "no notarization ticket". Both go away with a Developer ID signature and `notarize.sh`.
- Server: the dedicated server ran with macOS's own Python 3.9.

Not tested, and why:

- The game itself: its source is not public.
- VoiceOver audibly speaking, and which keys reach the window: the test Mac's screen was locked. While a Mac is locked, VoiceOver cannot be read back, and typed keys would go into the password field. Prism did choose VoiceOver and accept the text; whether VoiceOver then speaks it in the game window still needs a person to listen. Opening the platform check with VoiceOver on does exactly that, and the keyboard list above needs the same check.
- Notarization: it needs a Developer ID. `notarize.sh` was run only as far as refusing an ad hoc build.
- Intel Macs, and macOS 14 to 26: only an Apple-silicon Mac on macOS 27.2 was available. On Intel, ctypes and cffi callbacks under the hardened runtime may need the `com.apple.security.cs.allow-unsigned-executable-memory` entitlement; Apple silicon did not.
- Gamepads and braille displays: none were connected.

## Licences of what the kit adds

- BASS and BASSMIDI for macOS are Un4seen's own builds, on the same terms as the Windows DLLs the release already ships: free for non-commercial use.
- liblouis is LGPL 2.1 or later. As on Windows, it is a separate library file, replaceable by the player. Its licence is in `build/native` after a build.
- MiniUPnPc is under the BSD licence.
- Prism is MPL 2.0, and is used unmodified from PyPI as on Windows.
