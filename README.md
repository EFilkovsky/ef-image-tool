# EF Image Tool

Current version: **1.0.1**

Free Windows desktop app by Eyal Filkovsky ([eyalf.com](https://www.eyalf.com/)) that converts images between formats and resizes them in batches. Opens JPG, PNG, BMP, GIF, WebP, TIFF, ICO, HEIC/HEIF, AVIF, and most camera RAW formats. Saves as JPG, PNG, BMP, GIF, WebP, TIFF, or ICO. Resizing always keeps proportions.

## Layout

- `app/main.py` – the window (PySide6 / Qt)
- `app/converter.py` – the conversion and resize engine (Pillow, pillow-heif, rawpy)
- `app/assets/` – icon, logos, arrow images, fonts (Jura and Open Sans, SIL Open Font License)
- `build/efimagetool.spec` – PyInstaller spec (folder build, or single-file portable build with `EF_ONEFILE=1`)
- `build/installer.iss` – Inno Setup 6 script (per-user install, Start menu, right-click "Convert with EF Image Tool")
- `build/version_info.txt` – Windows file version info
- `build/build_all.sh` – build script used under Wine on Linux

## Run from source

```
python -m pip install -r requirements.txt
python app/main.py
```

Self-test (converts every file in a folder to every format): `python app/main.py --selftest <source folder> <output folder>`

## Build on Windows

Requires Python 3.12 and Inno Setup 6.

```
cd build
python -m PyInstaller --noconfirm --clean efimagetool.spec
set EF_ONEFILE=1
python -m PyInstaller --noconfirm --clean --distpath dist\portable efimagetool.spec
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss
```

Output:
- `build/dist/EF Image Tool/` – folder build used by the installer
- `build/dist/portable/` – single-file portable exe
- Installer `EF-Image-Tool-Setup-<version>.exe` (from Inno Setup)

Keep PySide6 at 6.8.x if building under Wine (newer versions need ICU DLLs that Wine lacks).

## Changing the version

Update the version in `app/main.py` (`APP_VERSION`), `build/installer.iss` (`AppVersion`), and `build/version_info.txt`.

Settings are stored in `%APPDATA%\EF Image Tool\settings.json`.
