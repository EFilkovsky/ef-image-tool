# PyInstaller spec - builds both the portable one-file exe and the folder used by the installer
import os
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_data_files
APP = os.path.abspath(os.path.join(SPECPATH, '..', 'app'))
ONEFILE = os.environ.get('EF_ONEFILE') == '1'

datas = [(os.path.join(APP, 'assets'), 'assets')]
binaries = collect_dynamic_libs('rawpy') + collect_dynamic_libs('pillow_heif')
datas += collect_data_files('pillow_heif')

a = Analysis([os.path.join(APP, 'main.py')], pathex=[APP], binaries=binaries, datas=datas,
             hiddenimports=['pillow_heif', 'rawpy', 'rawpy._rawpy'],
             excludes=['tkinter', 'unittest', 'pydoc', 'PySide6.QtQml', 'PySide6.QtQuick',
                       'PySide6.QtOpenGL', 'PySide6.QtPdf', 'PySide6.QtSql', 'PySide6.QtTest'],
             noarchive=False)
def _keep(entry):
    n = entry[0].replace('\\', '/').lower()
    drop = ('opengl32sw.dll', '/translations/', 'plugins/tls/', 'plugins/networkinformation/',
            'plugins/generic/')
    return not any(d in n for d in drop)
a.binaries = [b for b in a.binaries if _keep(b)]
a.datas = [d for d in a.datas if _keep(d)]
pyz = PYZ(a.pure)
common = dict(name='EF Image Tool', icon=os.path.join(APP, 'assets', 'app.ico'),
              version=os.path.join(SPECPATH, 'version_info.txt'), console=False,
              upx=False, debug=False, strip=False)
if ONEFILE:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], runtime_tmpdir=None, **common)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common)
    coll = COLLECT(exe, a.binaries, a.datas, name='EF Image Tool', upx=False)
