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


def test_install_mode_asks_just_me_or_everyone_with_everyone_first():
    """DEC-106: the installer asks Just me or Everyone, and an update keeps the first install's mode."""
    iss = (ROOT / "build" / "installer.iss").read_text(encoding="utf-8")
    assert re.search(r"^PrivilegesRequired=admin$", iss, re.MULTILINE)
    assert re.search(r"^PrivilegesRequiredOverridesAllowed=commandline dialog$", iss, re.MULTILINE)
    assert re.search(r"^UsePreviousPrivileges=yes$", iss, re.MULTILINE)
    assert not re.search(r"^PrivilegesRequired=lowest$", iss, re.MULTILINE)
    assert "PrivilegesRequiredOverridesAllowed=lowest" not in iss


def test_explorer_options_start_unticked_and_the_desktop_shortcut_starts_ticked():
    """Piece 8, section 8: the right-click menu and Send to start unticked; the desktop shortcut starts ticked."""
    lines = (ROOT / "build" / "installer.iss").read_text(encoding="utf-8").splitlines()
    tasks = {}
    for line in lines:
        m = re.match(r'Name: "(desktopicon|contextmenu|sendto)";', line)
        if m:
            tasks[m.group(1)] = line
    assert set(tasks) == {"desktopicon", "contextmenu", "sendto"}
    assert "Flags: unchecked" in tasks["contextmenu"]
    assert "Flags: unchecked" in tasks["sendto"]
    assert "unchecked" not in tasks["desktopicon"]
    assert "UsePreviousTasks=yes" in lines


def test_update_removes_the_old_donate_shortcut_for_both_install_modes():
    """DEC-138, DEC-139: version 1.0.3 made a Donate shortcut. An update deletes it from {group}, the installer's own
    Start menu folder in both install modes, and deletes nothing else besides the program folder's _internal."""
    lines = (ROOT / "build" / "installer.iss").read_text(encoding="utf-8").splitlines()
    assert "[InstallDelete]" in lines
    start = lines.index("[InstallDelete]")
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("["))
    entries = [line for line in lines[start + 1:end] if line.startswith("Type:")]
    assert entries == [
        'Type: filesandordirs; Name: "{app}\\_internal"',
        'Type: files; Name: "{group}\\Donate*.url"',
    ]
    iss = "\n".join(lines)
    assert "{userprograms}" not in iss and "{commonprograms}" not in iss
