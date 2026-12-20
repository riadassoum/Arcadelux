"""PyInstaller runtime hook of the macOS app; runs before Arcadelux's own code.

1. HTTPS. A frozen app carries no certificate store of its own, and OpenSSL's
   default paths point into the Python it was built with, so every HTTPS request
   (update checks and downloads) would fail with CERTIFICATE_VERIFY_FAILED.
   OpenSSL is pointed at certifi's bundle unless SSL_CERT_FILE is already set.
   Windows never needed this: Python reads the Windows certificate store there.

2. Working directory. Finder starts an app in "/", which is read-only. The app
   starts in its writable data folder instead, so a relative write lands with
   the saves rather than failing.
"""

import os

try:
    import certifi
except ImportError:
    certifi = None

if certifi is not None:
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())

from arcadelux_macos import paths as _paths

try:
    os.chdir(_paths.data_dir())
except OSError:
    pass
