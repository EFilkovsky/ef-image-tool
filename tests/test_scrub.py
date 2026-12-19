"""The report scrubber (DEC-107, DEC-079): a problem report never carries a picture name, a folder path or a
Windows user name, in any spelling."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import scrub  # noqa: E402

HOME = "C:\\Users\\Zoë Testová"                                  # a made-up user folder, not Eyal's
USER = "Zoë Testová"
FOLDER = "Fotografías de la playa en Bryansk 2026 - ñandú, niños y mar"   # long, non-ASCII, spaces, a comma
PICTURE = "niño-día junto al río (copia) 2026.jpg"
SECRETS = (PICTURE, FOLDER, USER, "Testová", "ñandú", "niño", "Bryansk")


def test_made_up_folder_and_picture_names_are_gone():
    text = "\n".join([
        f"Could not open {HOME}\\Pictures\\{FOLDER}\\{PICTURE}",
        f"  {PICTURE}: cannot identify image file 'D:\\\\Fotos\\\\{FOLDER}\\\\{PICTURE}'",
        f'  File "{HOME}\\AppData\\Local\\Programs\\app.py", line 12, in convert',
        f"Looking in D:/Fotos/{FOLDER}",
        f"In the same folder: {FOLDER}",
    ])
    out = scrub.scrub(text, names=[PICTURE, FOLDER], user_folder=HOME, user_name=USER)
    for secret in SECRETS:
        assert secret not in out, secret
    assert scrub.USER_MARK in out and scrub.PATH_MARK in out


def test_user_folder_is_masked_in_every_spelling():
    spellings = [HOME, HOME.replace("\\", "/"), HOME.replace("\\", "\\\\"), HOME.lower(), HOME.upper()]
    for s in spellings:
        out = scrub.scrub(f"log: {s}\\x.txt", user_folder=HOME, user_name=USER)
        assert out == f"log: {scrub.USER_MARK}", s


def test_error_kind_lines_without_paths_are_kept():
    text = "Errors by file type: JPG 2, HEIC 1\nError kinds, with counts:\n  2 x not a picture"
    assert scrub.scrub(text, user_folder=HOME, user_name=USER) == text


def test_names_are_removed_wherever_they_appear_even_without_a_path():
    out = scrub.scrub(f"{PICTURE} failed", names=[PICTURE], user_folder=HOME, user_name=USER)
    assert out == f"{scrub.NAME_MARK} failed"
