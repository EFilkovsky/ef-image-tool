#!/bin/bash
# Builds EF Image Tool for Windows (run under Wine on Linux, or adapt paths for native Windows)
set -e
cd "$(dirname "$0")"
export WINEPREFIX=/home/user/.wine WINEDEBUG=-all WINESERVER=/usr/lib/x86_64-linux-gnu/wine/wineserver
PY='C:\Py312\python.exe'
rm -rf dist
xvfb-run -a wine "$PY" -m PyInstaller --noconfirm --clean --distpath 'Z:\home\user\workspace\efimagetool\build\dist' --workpath 'Z:\tmp\pyiwork' efimagetool.spec
EF_ONEFILE=1 xvfb-run -a wine "$PY" -m PyInstaller --noconfirm --clean --distpath 'Z:\home\user\workspace\efimagetool\build\dist\portable' --workpath 'Z:\tmp\pyiwork1' efimagetool.spec
