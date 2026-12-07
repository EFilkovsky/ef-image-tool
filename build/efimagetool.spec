# PyInstaller spec: builds the program folder that the installer and the portable zip are made from.
# Run from the repository folder:  python -m PyInstaller --noconfirm --clean build/efimagetool.spec
# (build/build_windows.ps1 does this and everything else.)
import importlib.metadata as md
import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = os.path.abspath(os.path.join(SPECPATH, '..'))
APP = os.path.join(ROOT, 'app')

datas = [(os.path.join(APP, 'assets'), 'assets'),
         (os.path.join(ROOT, 'THIRD-PARTY-NOTICES.txt'), '.'),
         (os.path.join(ROOT, 'licenses'), 'licenses')]
# Each bundled package's own license files go to licenses/<package>/ (Pillow's lists every library it bundles).
for dist in ('pillow', 'pillow_heif', 'rawpy', 'numpy', 'pyinstaller', 'PySide6_Essentials', 'shiboken6'):
    for f in md.distribution(dist).files or ():
        if '.dist-info' in str(f) and any(k in f.name.lower() for k in ('licen', 'copying', 'notice')):
            datas.append((str(f.locate()), os.path.join('licenses', dist)))
binaries = collect_dynamic_libs('rawpy') + collect_dynamic_libs('pillow_heif')
datas += collect_data_files('pillow_heif')

a = Analysis([os.path.join(APP, 'launcher.py')], pathex=[APP], binaries=binaries, datas=datas,
             hiddenimports=['main', 'instance', 'pillow_heif', 'rawpy', 'rawpy._rawpy'],
             excludes=['tkinter', 'unittest', 'pydoc', 'PySide6.QtNetwork', 'PySide6.QtQml', 'PySide6.QtQuick',
                       'PySide6.QtOpenGL', 'PySide6.QtPdf', 'PySide6.QtSql', 'PySide6.QtTest', 'PySide6.QtDBus'],
             noarchive=False)


def _keep(entry):
    n = entry[0].replace('\\', '/').lower()
    if any(d in n for d in ('opengl32sw.dll', '/translations/', 'plugins/tls/', 'plugins/networkinformation/',
                            'plugins/generic/')):
        return False
    if 'plugins/imageformats/' in n:
        # Pillow reads every picture. Qt itself only needs the window icon (ico) and the arrows (svg).
        return any(k in n.rsplit('/', 1)[-1] for k in ('qico', 'qsvg'))
    return True


a.binaries = [b for b in a.binaries if _keep(b)]
a.datas = [d for d in a.datas if _keep(d)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='EF Image Tool',
          icon=os.path.join(APP, 'assets', 'app.ico'), version=os.path.join(SPECPATH, 'version_info.txt'),
          console=False, upx=False, debug=False, strip=False)
coll = COLLECT(exe, a.binaries, a.datas, name='EF Image Tool', upx=False)
