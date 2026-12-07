"""Tests for app/converter.py, using small pictures made on the fly (no sample files needed).

Run from the repository folder:  python -m pytest -q
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import converter as cv  # noqa: E402


# ---------------------------------------------------------------- helpers
def photo(size=(400, 300), mode="RGB"):
    g = Image.linear_gradient("L").resize(size)
    if mode == "L":
        return g
    return Image.merge("RGB", (g, g.rotate(90).resize(size), Image.new("L", size, 90)))


def _ifd(entries, base):
    out, extra = b"", b""
    data = base + 2 + 12 * len(entries) + 4
    for tag, typ, count, payload in sorted(entries):
        if len(payload) <= 4:
            out += struct.pack("<HHI", tag, typ, count) + payload.ljust(4, b"\0")
        else:
            out += struct.pack("<HHII", tag, typ, count, data + len(extra))
            extra += payload + (b"\0" if len(payload) % 2 else b"")
    return struct.pack("<H", len(entries)) + out + struct.pack("<I", 0) + extra


def camera_exif(orientation=None):
    """EXIF like a camera writes: make, capture date, GPS position and an Interop block."""
    def build(o_exif, o_gps, o_int):
        e0 = [(0x010F, 2, 9, b"AuditCam\0"), (0x8769, 4, 1, struct.pack("<I", o_exif)),
              (0x8825, 4, 1, struct.pack("<I", o_gps))]
        if orientation:
            e0.append((0x0112, 3, 1, struct.pack("<H", orientation)))
        ee = [(0x9003, 2, 20, b"2026:11:20 10:00:00\0"), (0xA005, 4, 1, struct.pack("<I", o_int))]
        eg = [(0x0001, 2, 2, b"N\0"), (0x0002, 5, 3, struct.pack("<6I", 40, 1, 44, 1, 30, 1))]
        ei = [(0x0001, 2, 4, b"R98\0")]
        b0 = _ifd(e0, 8)
        be = _ifd(ee, 8 + len(b0))
        bg = _ifd(eg, 8 + len(b0) + len(be))
        bi = _ifd(ei, 8 + len(b0) + len(be) + len(bg))
        offs = (8 + len(b0), 8 + len(b0) + len(be), 8 + len(b0) + len(be) + len(bg))
        return offs, b"II*\0" + struct.pack("<I", 8) + b0 + be + bg + bi
    offs = (0, 0, 0)
    for _ in range(3):
        offs, tiff = build(*offs)
    return b"Exif\0\0" + tiff


def S(**kw):
    return cv.Settings(**kw)


def white_share(path):
    with Image.open(path) as o:
        h = o.convert("L").histogram()
    return sum(h[250:]) / sum(h)


# ---------------------------------------------------------------- originals are never touched
def test_never_saves_over_the_original(tmp_path):
    src = tmp_path / "IMG_0001.jpg"
    photo((800, 600)).save(src, quality=95)
    before = src.read_bytes()
    dest = cv.planned_destination(src, None, S(out_format="JPG", output_mode="beside"))
    assert cv.same_file(src, dest)
    with pytest.raises(cv.ConvertError):
        cv.convert_one(src, dest, S(out_format="JPG", resize_mode="percent", percent=50))
    assert src.read_bytes() == before


# ---------------------------------------------------------------- pixels
def test_16bit_grey_is_scaled_not_white(tmp_path):
    src = tmp_path / "scan16.png"
    im = Image.new("I;16", (512, 8))
    im.putdata([x * 128 for x in range(512)] * 8)
    im.save(src)
    for fmt in ("JPG", "WebP", "BMP", "GIF"):
        out = tmp_path / f"o.{fmt.lower()}"
        cv.convert_one(src, out, S(out_format=fmt))
        assert white_share(out) < 0.05, fmt
    cv.convert_one(src, tmp_path / "o16.png", S(out_format="PNG"))
    with Image.open(tmp_path / "o16.png") as o:
        assert o.mode == "I;16" and o.getextrema()[1] > 60000


def test_float_tiff_is_not_black(tmp_path):
    src = tmp_path / "f.tif"
    im = Image.new("F", (256, 4))
    im.putdata([x / 255 for x in range(256)] * 4)
    im.save(src)
    cv.convert_one(src, tmp_path / "f.png", S(out_format="PNG"))
    with Image.open(tmp_path / "f.png") as o:
        assert o.getextrema()[1] >= 250


def test_cmyk_becomes_srgb_with_a_matching_profile(tmp_path):
    fogra = Path("/usr/share/texlive/texmf-dist/tex/generic/colorprofiles/FOGRA39L_coated.icc")
    icc = fogra.read_bytes() if fogra.exists() else None
    src = tmp_path / "cmyk.jpg"
    photo().convert("CMYK").save(src, icc_profile=icc)
    for fmt in ("JPG", "PNG", "TIFF", "WebP"):
        out = tmp_path / f"c.{fmt.lower()}"
        cv.convert_one(src, out, S(out_format=fmt))
        with Image.open(out) as o:
            prof = o.info.get("icc_profile")
            assert o.mode in ("RGB", "RGBA")
            assert prof is None or prof[16:20] == b"RGB ", fmt


def test_grey_jpeg_stays_grey(tmp_path):
    src = tmp_path / "bw.jpg"
    photo(mode="L").save(src)
    cv.convert_one(src, tmp_path / "bw_out.jpg", S(out_format="JPG"))
    with Image.open(tmp_path / "bw_out.jpg") as o:
        assert o.mode == "L"


def test_orientation_applied_once(tmp_path):
    src = tmp_path / "rot.jpg"
    photo((400, 200)).save(src, exif=camera_exif(orientation=6))
    for fmt in ("JPG", "PNG", "WebP", "TIFF"):
        out = tmp_path / f"r.{fmt.lower()}"
        cv.convert_one(src, out, S(out_format=fmt))
        with Image.open(out) as o:
            assert o.size == (200, 400)
            assert o.getexif().get(0x0112, 1) == 1


def test_one_bit_scan_stays_small(tmp_path):
    src = tmp_path / "fax.tif"
    Image.new("1", (2480, 3508), 1).save(src, compression="group4")
    cv.convert_one(src, tmp_path / "fax.png", S(out_format="PNG"))
    with Image.open(tmp_path / "fax.png") as o:
        assert o.mode == "1"


def test_webp_larger_than_its_limit_is_made_smaller(tmp_path):
    src = tmp_path / "pano.jpg"
    photo((20000, 1000)).save(src, quality=70)
    w, h, note = cv.convert_one(src, tmp_path / "pano.webp", S(out_format="WebP"))
    assert max(w, h) <= cv.WEBP_MAX_SIDE and note


def test_ico_holds_all_sizes_and_reports_them(tmp_path):
    src = tmp_path / "big.png"
    photo((3000, 2000)).save(src)
    w, h, _ = cv.convert_one(src, tmp_path / "i.ico", S(out_format="ICO"))
    assert (w, h) == (256, 256)
    with Image.open(tmp_path / "i.ico") as o:
        assert {(20, 20), (24, 24), (64, 64), (256, 256)} <= set(o.info["sizes"])


def test_tiff_is_compressed_and_keeps_camera_details(tmp_path):
    src = tmp_path / "cam.jpg"
    noise = Image.effect_noise((1200, 800), 30).convert("L")
    Image.merge("RGB", (noise, photo((1200, 800), "L"), noise)).save(src, exif=camera_exif(), dpi=(300, 300))
    cv.convert_one(src, tmp_path / "cam.tif", S(out_format="TIFF"))
    with Image.open(tmp_path / "cam.tif") as o:
        assert o.tag_v2.get(317) == 2
        assert o.getexif().get(0x010F) == "AuditCam"   # TIFF keeps the main-block details
        assert round(o.info["dpi"][0]) == 300
    assert (tmp_path / "cam.tif").stat().st_size < 1200 * 800 * 3


# ---------------------------------------------------------------- photo details and privacy
def test_location_removed_unless_asked(tmp_path):
    src = tmp_path / "gps.jpg"
    photo().save(src, exif=camera_exif())
    cv.convert_one(src, tmp_path / "a.jpg", S(out_format="JPG"))
    cv.convert_one(src, tmp_path / "b.jpg", S(out_format="JPG", keep_location=True))
    with Image.open(tmp_path / "a.jpg") as a, Image.open(tmp_path / "b.jpg") as b:
        assert not a.getexif().get_ifd(0x8825)
        assert a.getexif().get(0x010F) == "AuditCam"
        assert b.getexif().get_ifd(0x8825)


def test_interop_pointer_is_not_copied(tmp_path):
    src = tmp_path / "cam.jpg"
    photo().save(src, exif=camera_exif())
    cv.convert_one(src, tmp_path / "o.jpg", S(out_format="JPG"))
    with Image.open(tmp_path / "o.jpg") as o:
        assert 0xA005 not in o.getexif().get_ifd(0x8769)


def test_dpi_is_kept(tmp_path):
    src = tmp_path / "print.jpg"
    photo().save(src, dpi=(300, 300))
    cv.convert_one(src, tmp_path / "print_out.jpg", S(out_format="JPG"))
    with Image.open(tmp_path / "print_out.jpg") as o:
        assert round(o.info["dpi"][0]) == 300


# ---------------------------------------------------------------- animation and pages
def _frames(n=4):
    out = []
    for i in range(n):
        im = Image.new("RGB", (80, 60), (40 * i, 90, 200 - 40 * i))
        ImageDraw.Draw(im).rectangle((10 * i, 10, 10 * i + 20, 30), fill=(255, 255, 0))
        out.append(im)
    return out


def test_play_once_gif_still_plays_once(tmp_path):
    fr = _frames()
    src = tmp_path / "once.gif"
    fr[0].save(src, save_all=True, append_images=fr[1:], duration=120)
    cv.convert_one(src, tmp_path / "o.gif", S(out_format="GIF"))
    cv.convert_one(src, tmp_path / "o.webp", S(out_format="WebP"))
    with Image.open(tmp_path / "o.gif") as g, Image.open(tmp_path / "o.webp") as w:
        assert g.n_frames == 4 and "loop" not in g.info
        assert w.n_frames == 4 and w.info.get("loop") == 1


def test_multipage_tiff(tmp_path):
    src = tmp_path / "pages.tif"
    pages = [photo() for _ in range(3)]
    pages[0].save(src, save_all=True, append_images=pages[1:])
    cv.convert_one(src, tmp_path / "p.tif", S(out_format="TIFF"))
    with Image.open(tmp_path / "p.tif") as o:
        assert o.n_frames == 3
    _, _, note = cv.convert_one(src, tmp_path / "p.jpg", S(out_format="JPG"))
    assert note == "Only page 1 of 3 was converted."


# ---------------------------------------------------------------- hostile input
def test_postscript_named_jpg_is_refused(tmp_path):
    eps = tmp_path / "holiday.jpg"
    eps.write_bytes(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\nshowpage\n")
    with pytest.raises(Image.UnidentifiedImageError):
        cv.convert_one(eps, tmp_path / "o.png", S(out_format="PNG"))


def test_decompression_bomb_is_refused(tmp_path):
    bomb = tmp_path / "bomb.png"
    Image.new("1", (30000, 30000)).save(bomb)   # tiny on disk, 900 megapixels decoded
    with pytest.raises(Image.DecompressionBombError):
        cv.convert_one(bomb, tmp_path / "o.jpg", S(out_format="JPG"))


def test_huge_output_is_refused():
    with pytest.raises(cv.ConvertError):
        cv.target_size(6000, 4000, S(resize_mode="percent", percent=1000, no_enlarge=False))


def test_bad_files_get_plain_messages(tmp_path):
    empty = tmp_path / "empty.jpg"
    empty.write_bytes(b"")
    with pytest.raises(Exception) as e:
        cv.convert_one(empty, tmp_path / "o.png", S(out_format="PNG"))
    assert cv.friendly_error(e.value) == "This file is not a picture EF Image Tool can open."


# ---------------------------------------------------------------- settings and scanning
@pytest.mark.parametrize("data", [None, [], {"quality": None}, {"quality": "85.5"},
                                  {"no_enlarge": "false"}, {"to_dict": 1}, {"out_format": "jpeg"},
                                  {"percent": -50}, {"conflict": "delete"}])
def test_damaged_settings_fall_back_to_defaults(data):
    s = cv.Settings.from_dict(data)
    assert s.out_format in cv.OUTPUT_FORMATS and 1 <= s.percent <= 1000
    assert s.conflict in cv.CONFLICT_MODES and isinstance(s.no_enlarge, bool)
    assert s.no_enlarge is True


def test_scan_skips_helper_files_and_the_output_folder(tmp_path):
    card = tmp_path / "card"
    (card / "DCIM").mkdir(parents=True)
    photo().save(card / "DCIM/IMG_0001.JPG")
    (card / "DCIM/._IMG_0001.JPG").write_bytes(b"\0\5\26\7")
    (card / "converted").mkdir()
    photo().save(card / "converted/IMG_0001.jpg")
    (card / "converted/.efimg_x.jpg").write_bytes(b"\xff\xd8")
    found = [f.relative_to(card).as_posix() for f, _ in cv.scan([card], True, exclude=card / "converted")]
    assert found == ["DCIM/IMG_0001.JPG"]


def test_proportions_are_kept():
    import random
    rnd = random.Random(7)  # noqa: S311 - repeatable test sizes, not security
    for _ in range(20000):
        w, h = rnd.randint(50, 20000), rnd.randint(50, 20000)
        tw, th = cv.target_size(w, h, S(resize_mode="long_edge", long_edge=rnd.randint(100, 8000), no_enlarge=False))
        assert tw >= 1 and th >= 1
        assert abs(th - tw * h / w) <= 1 if w >= h else abs(tw - th * w / h) <= 1
