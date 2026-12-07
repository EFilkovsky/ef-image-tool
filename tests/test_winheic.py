"""Tests for app/winheic.py: HEIC photos decoded by Windows' own HEIF and HEVC extensions.

Windows is replaced by small fakes of the PyWinRT classes, so these run on any system. The last two tests use the
real Windows decoder and run only on Windows (the GitHub build runs them on a clean Windows Server, which has no
HEIF or HEVC extension).
"""
from __future__ import annotations

import io
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageCms

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import converter as cv  # noqa: E402
import winheic  # noqa: E402

SAMPLE = Path(__file__).resolve().parent / "data" / "sample.heic"   # 64 x 48, camera details and GPS


# ---------------------------------------------------------------- fakes of the Windows classes
class WinError(OSError):
    """What a failed Windows call raises: an OSError carrying the HRESULT, which Windows gives as signed."""

    def __init__(self, hresult: int):
        super().__init__(f"HRESULT 0x{hresult:08X}")
        self.winerror = hresult - (1 << 32) if hresult >= 1 << 31 else hresult


class Done:
    """A Windows operation that has already finished, with its result or its error."""

    def __init__(self, value=None, error=None):
        self.value, self.error = value, error

    def get(self):
        if self.error is not None:
            raise self.error
        return self.value


def fake_windows(size=(3, 2), rgba=None, open_error=None, decode_error=None, seen=None):
    """Stands in for winheic._api(): Windows decodes to size, as RGBA bytes, or fails where asked."""
    w, h = size
    rgba = rgba if rgba is not None else bytes([10, 20, 30, 255]) * (w * h)
    seen = {} if seen is None else seen

    class Stream:
        def __init__(self):
            self.data = b""

        def seek(self, pos):
            seen["seek"] = pos

        def close(self):
            seen["closed"] = True

    class Writer:
        def __init__(self, stream):
            self.stream = stream

        def write_bytes(self, data):
            self.stream.data += bytes(data)

        def store_async(self):
            return Done(len(self.stream.data))

        def flush_async(self):
            return Done(True)

        def detach_stream(self):
            return self.stream

    class Provider:
        def detach_pixel_data(self):
            return bytearray(rgba)

    class Decoder:
        oriented_pixel_width, oriented_pixel_height = w, h

        def get_pixel_data_async(self, fmt, alpha, transform, orientation, color):
            seen.update(fmt=fmt, alpha=alpha, orientation=orientation, color=color)
            return Done(Provider(), decode_error)

    class BitmapDecoder:
        @staticmethod
        def create_async(stream):
            seen["bytes"] = stream.data
            return Done(Decoder(), open_error)

    return SimpleNamespace(
        BitmapDecoder=BitmapDecoder, BitmapTransform=object, DataWriter=Writer, InMemoryRandomAccessStream=Stream,
        BitmapPixelFormat=SimpleNamespace(RGBA8="RGBA8"), BitmapAlphaMode=SimpleNamespace(STRAIGHT="straight"),
        ExifOrientationMode=SimpleNamespace(RESPECT_EXIF_ORIENTATION="respect EXIF orientation"),
        ColorManagementMode=SimpleNamespace(COLOR_MANAGE_TO_SRGB="to sRGB"))


@pytest.fixture
def heic(tmp_path):
    p = tmp_path / "IMG_0001.HEIC"
    shutil.copyfile(SAMPLE, p)
    return p


def windows(monkeypatch, **kw):
    api = fake_windows(**kw)
    monkeypatch.setattr(winheic, "_api", lambda: api)
    return api


def gradient_rgba(w=64, h=48):
    g = Image.linear_gradient("L").resize((w, h))
    return Image.merge("RGBA", (g, g.transpose(Image.Transpose.FLIP_LEFT_RIGHT), Image.new("L", (w, h), 90),
                                Image.new("L", (w, h), 255))).tobytes()


# ---------------------------------------------------------------- missing extensions never stop a batch
def test_missing_heif_extension_names_both_add_ons(monkeypatch, heic, tmp_path):
    windows(monkeypatch, open_error=WinError(0x88982F50))          # WINCODEC_ERR_COMPONENTNOTFOUND
    with pytest.raises(winheic.MissingWindowsHeicCodecError) as caught:
        winheic.load_heic_via_windows(heic)
    err = caught.value
    assert err.missing == "both" and isinstance(err, cv.ConvertError)
    text = cv.friendly_error(err)
    assert "HEIF Image Extensions" in text and "HEVC Video Extensions" in text and "Microsoft Store" in text
    # Through the converter, the row fails with that sentence and nothing is written.
    dest = tmp_path / "out" / "IMG_0001.jpg"
    with pytest.raises(cv.MissingWindowsHeicCodecError):
        cv.convert_one(heic, dest, cv.Settings())
    assert not dest.exists()


def test_reader_that_cannot_start_counts_as_missing_add_ons(monkeypatch, heic):
    # WINCODEC_ERR_COMPONENTINITIALIZEFAILURE: what a clean Windows Server gives for a HEIC photo
    windows(monkeypatch, open_error=WinError(0x88982F8B))
    with pytest.raises(winheic.MissingWindowsHeicCodecError) as caught:
        winheic.load_heic_via_windows(heic)
    assert caught.value.missing == "both"


def test_missing_hevc_extension_names_only_that_one(monkeypatch, heic):
    windows(monkeypatch, decode_error=WinError(0xC00D5212))         # MF_E_TOPO_CODEC_NOT_FOUND
    with pytest.raises(winheic.MissingWindowsHeicCodecError) as caught:
        winheic.load_heic_via_windows(heic)
    assert caught.value.missing == "hevc"
    text = cv.friendly_error(caught.value)
    assert "HEVC Video Extensions" in text and "HEIF Image Extensions" not in text


def test_a_file_that_is_not_heic_is_not_blamed_on_windows(monkeypatch, tmp_path):
    windows(monkeypatch, open_error=WinError(0x88982F50))
    p = tmp_path / "broken.heic"
    p.write_bytes(b"this is not a photo at all" * 10)
    with pytest.raises(cv.ConvertError) as caught:
        winheic.load_heic_via_windows(p)
    assert not isinstance(caught.value, winheic.MissingWindowsHeicCodecError)
    assert "not a picture" in str(caught.value)


def test_unknown_decode_failure_gets_a_plain_sentence(monkeypatch, heic):
    windows(monkeypatch, decode_error=WinError(0x80004005))         # E_FAIL
    with pytest.raises(cv.ConvertError) as caught:
        winheic.load_heic_via_windows(heic)
    assert not isinstance(caught.value, winheic.MissingWindowsHeicCodecError)
    assert "damaged" in str(caught.value)


# ---------------------------------------------------------------- a normal decode
def test_normal_decode_returns_upright_rgb_with_srgb_and_details(monkeypatch, heic):
    seen = {}
    api = fake_windows(size=(3, 2), seen=seen)
    monkeypatch.setattr(winheic, "_api", lambda: api)
    im = winheic.load_heic_via_windows(heic)
    assert im.mode == "RGB" and im.size == (3, 2) and im.getpixel((2, 1)) == (10, 20, 30)
    # Windows was asked for upright, color-managed sRGB pixels, from the file's own bytes
    assert seen["orientation"] == "respect EXIF orientation" and seen["color"] == "to sRGB"
    assert seen["fmt"] == "RGBA8" and seen["alpha"] == "straight"
    assert seen["bytes"] == heic.read_bytes() and seen["seek"] == 0 and seen["closed"]
    profile = ImageCms.ImageCmsProfile(io.BytesIO(im.info["icc_profile"]))
    assert "sRGB" in ImageCms.getProfileDescription(profile)
    assert im.getexif().get(0x010F) == "EF Test Camera"


def test_transparent_pixels_keep_their_alpha(monkeypatch, heic):
    windows(monkeypatch, size=(2, 1), rgba=bytes([200, 0, 0, 255, 0, 0, 200, 0]))
    im = winheic.load_heic_via_windows(heic)
    assert im.mode == "RGBA" and im.getpixel((1, 0))[3] == 0


def test_picture_too_large_to_open_safely_is_refused(monkeypatch, heic):
    windows(monkeypatch, size=(40_000, 20_000))                    # 800 megapixels
    with pytest.raises(Image.DecompressionBombError) as caught:
        winheic.load_heic_via_windows(heic)
    assert "too large" in cv.friendly_error(caught.value)


def test_heic_converts_with_details_but_no_location_unless_asked(monkeypatch, heic, tmp_path):
    windows(monkeypatch, size=(64, 48), rgba=gradient_rgba())
    out = tmp_path / "out"
    w, h, note = cv.convert_one(heic, out / "IMG_0001.jpg", cv.Settings(output_folder=str(out)))
    assert (w, h, note) == (64, 48, "")
    with Image.open(out / "IMG_0001.jpg") as o:
        exif = o.getexif()
        assert o.size == (64, 48) and o.info.get("icc_profile")      # sRGB profile, as Windows decoded to sRGB
        assert exif.get(0x010F) == "EF Test Camera" and exif.get(0x0110) == "Sample One"
        assert exif.get(0x0112) == 1                                 # the pixels are already upright
        assert not exif.get_ifd(0x8825)                              # no GPS position by default
    cv.convert_one(heic, out / "kept.jpg", cv.Settings(output_folder=str(out), keep_location=True))
    with Image.open(out / "kept.jpg") as o:
        assert o.getexif().get_ifd(0x8825).get(1) == "N"


# ---------------------------------------------------------------- the HEIF container reader
def test_photo_details_are_read_from_the_heic_container():
    tiff = winheic.read_exif_block(SAMPLE.read_bytes())
    assert tiff[:4] in (b"II*\x00", b"MM\x00*")
    exif = Image.Exif()
    exif.load(tiff)
    assert exif.get(0x010F) == "EF Test Camera" and exif.get(0x0110) == "Sample One"
    assert exif.get_ifd(0x8825).get(1) == "N"                       # the GPS block is in the file


def test_heif_files_are_recognized():
    assert winheic.is_heif(SAMPLE.read_bytes())
    assert not winheic.is_heif(b"\xff\xd8\xff\xe0" + bytes(100))     # a JPEG
    assert not winheic.is_heif(b"")


def test_size_column_from_the_file_when_windows_cannot_read_it(monkeypatch):
    def no_windows():
        raise ImportError("no PyWinRT here")
    monkeypatch.setattr(winheic, "_api", no_windows)
    assert winheic.probe_size(SAMPLE) == (64, 48)
    assert cv.probe_size(SAMPLE) == (64, 48)


def test_size_column_asks_windows_first(monkeypatch):
    windows(monkeypatch, size=(48, 64))                              # a photo Windows turns upright
    assert cv.probe_size(SAMPLE) == (48, 64)


# ---------------------------------------------------------------- the real Windows decoder (Windows only)
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="uses Windows' own decoder")


@windows_only
def test_windows_turns_a_rotated_jpeg_upright(tmp_path):
    side = Image.new("RGB", (320, 240), (30, 60, 160))
    side.paste((220, 30, 30), (0, 0, 80, 60))                        # red at the stored top left
    exif = Image.Exif()
    exif[0x0112] = 6                                                 # "turn 90 degrees clockwise to view"
    side.save(tmp_path / "rotated-6.jpg", quality=92, exif=exif.tobytes())
    im = winheic.load_heic_via_windows(tmp_path / "rotated-6.jpg")
    assert im.size == (240, 320)
    right, left = im.getpixel((236, 3)), im.getpixel((3, 3))
    assert right[0] > 180 and right[1] < 90 and left[0] < 180        # the red corner is now at the top right


@windows_only
def test_windows_heic_sample_decodes_or_names_the_missing_add_on():
    try:
        im = winheic.load_heic_via_windows(SAMPLE)
    except winheic.MissingWindowsHeicCodecError as e:                # GitHub's Windows Server has neither add-on
        assert e.missing in ("both", "hevc")
    else:
        assert im.size == (64, 48)
