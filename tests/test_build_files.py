"""Checks that the build files agree with the app: one version number, one list of file types."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import converter as cv  # noqa: E402
from version import APP_VERSION  # noqa: E402


def test_version_is_the_same_everywhere():
    info = (ROOT / "build" / "version_info.txt").read_text(encoding="utf-8")
    iss = (ROOT / "build" / "installer.iss").read_text(encoding="utf-8")
    parts = tuple(int(x) for x in APP_VERSION.split("."))
    assert f"StringStruct('FileVersion', '{APP_VERSION}')" in info
    assert f"StringStruct('ProductVersion', '{APP_VERSION}')" in info
    assert f"filevers=({parts[0]},{parts[1]},{parts[2]},0)" in info
    assert f'#define AppVersion "{APP_VERSION}"' in iss


def test_right_click_menu_covers_every_file_type_the_app_opens():
    iss = (ROOT / "build" / "installer.iss").read_text(encoding="utf-8")
    registered = set(re.findall(r'#emit ImgVerb\("(\.[a-z0-9]+)"\)', iss))
    assert registered == set(cv.INPUT_EXTS)


def test_build_starts_the_app_through_the_launcher():
    spec = (ROOT / "build" / "efimagetool.spec").read_text(encoding="utf-8")
    assert "'launcher.py'" in spec
    assert (ROOT / "THIRD-PARTY-NOTICES.txt").exists()


def test_no_heif_or_hevc_library_is_bundled():
    """HEIC photos are decoded by Windows (C3): pillow-heif, with its libheif, libde265 and x265, stays out."""
    for name in ("requirements.txt", "requirements-build.txt", "build/efimagetool.spec"):
        text = (ROOT / name).read_text(encoding="utf-8").lower()
        assert "pillow-heif" not in text and "pillow_heif" not in text, name
    assert "heif" not in "".join(cv.ALLOWED_FORMATS).lower()
