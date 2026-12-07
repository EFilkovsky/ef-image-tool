# EF Image Tool

Current version: **1.0.2**

Free Windows desktop app by Eyal Filkovsky ([eyalf.com](https://www.eyalf.com/)) that converts pictures between formats and resizes them in batches. Opens JPG, PNG, BMP, GIF, WebP, TIFF, ICO, HEIC/HEIF (through Windows' own extensions, see below), AVIF and most camera RAW formats. Saves as JPG, PNG, BMP, GIF, WebP, TIFF or ICO. Resizing always keeps proportions. Originals are never changed or replaced.

## Layout

- `app/launcher.py` – starts the app; hands files to a copy that is already open
- `app/main.py` – the window (PySide6 / Qt), settings, presets and the self-test
- `app/converter.py` – the conversion and resize engine (Pillow, rawpy)
- `app/winheic.py` – HEIC and HEIF photos, decoded by Windows itself (PyWinRT); reads their photo details
- `app/errors.py` – the error with a plain sentence that the converter and the HEIC reader share
- `app/theme.py` – the EF Tools looks (Eyal's Theme, Light, Dark), built from `app/assets/ef-tools-tokens.json`
- `app/instance.py` – one open copy at a time; `app/logsetup.py` – the log file
- `app/assets/` – icon, logos, tokens, SVG arrows, fonts (Fraunces and Inter, SIL Open Font License)
- `tests/` – automatic checks (`python -m pytest`), the self-test sample maker and two small test pictures (`tests/data`)
- `build/efimagetool.spec` – PyInstaller spec (program folder)
- `build/installer.iss` – Inno Setup 6 script (per-user install, Start menu, right-click and Send to)
- `build/build_windows.ps1` – the whole build: checks, program folder, self-test, portable zip, installer
- `.github/workflows/ci.yml` – runs the build on a clean Windows machine on every push
- `THIRD-PARTY-NOTICES.txt` and `licenses/` – licenses of everything the app includes

## Run from source

```
python -m pip install -r requirements-build.txt
python app/launcher.py
```

Self-test (converts every picture in a folder to every format): `python app/launcher.py --selftest <source folder> <new output folder>`

## Build on Windows

Requires Python 3.12 and Inno Setup 6. From the repository folder in PowerShell:

```
.\build\build_windows.ps1
```

Output in `build/dist/`: the installer `EF-Image-Tool-Setup-<version>.exe` and `EF-Image-Tool-<version>-portable.zip`.

## Changing the version

Change `APP_VERSION` in `app/version.py`, `build/version_info.txt` and `#define AppVersion` in `build/installer.iss`. The checks fail if the three differ.

## HEIC photos

EF Image Tool ships no HEIF or HEVC code. Windows decodes HEIC and HEIF photos with two Microsoft add-ons from the Microsoft Store: [HEIF Image Extensions](https://apps.microsoft.com/detail/9PMMSR1CGPWG) (free) and [HEVC Video Extensions](https://apps.microsoft.com/detail/9NMZLZ57R3T7) ($0.99; many PCs already have the free "HEVC Video Extensions from Device Manufacturer"). Windows also turns the photo upright and converts its colors to sRGB. Where an add-on is missing, the photo's row says which one, the rest of the batch goes on, and the app offers the Store pages when the batch ends. About... says whether HEIC works on the PC. The app reaches Windows through PyWinRT (MIT); see `THIRD-PARTY-NOTICES.txt`.

## Where things are kept

- Settings and presets: `%APPDATA%\EF Image Tool\settings.json` (with `settings.bak.json`, the last good copy)
- Log: `%LOCALAPPDATA%\EF Image Tool\logs\ef-image-tool.log` (About... > Open log folder)

## Limits

- The right-click menu works for up to 100 selected files (a Windows limit). For more, use Send to > EF Image Tool, drag the files onto the window, or right-click their folder.
- To protect the computer's memory, pictures over 600 megapixels are refused and the app never makes a picture over 300 megapixels.
