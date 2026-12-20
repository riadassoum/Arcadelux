# PyInstaller hook for Prism (the prismatoid package).
#
# Prism keeps its library and its cffi extension in prism/_native/, and
# prism/_native.py adds that folder to the package's path at run time, where
# PyInstaller's analysis cannot follow. Without this hook the app starts and
# fails with "No module named 'prism._prism_cffi'".
from PyInstaller.utils.hooks import collect_dynamic_libs

binaries = collect_dynamic_libs("prism", search_patterns=["*.dylib", "*.so"])
hiddenimports = ["_cffi_backend"]
