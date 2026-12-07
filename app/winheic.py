"""EF Image Tool - HEIC and HEIF photos, read through Windows' own codecs.

EF Image Tool ships no HEIF or HEVC code. Windows decodes these photos with two Microsoft Store add-ons,
HEIF Image Extensions (free) and HEVC Video Extensions, and hands back pixels that are already upright and in
sRGB: Windows applies the photo's rotation and converts its colors, including the Display P3 colors of newer
iPhones. The photo details (camera, date and place) are read from the file here, by a small reader of the HEIF
container, because Windows does not hand them back.

Only _windows_decode() talks to Windows (through PyWinRT, MIT). It always runs on this module's own threads,
which are set up for COM, so the functions below are safe to call from any thread, the window's included.
"""
from __future__ import annotations

import contextlib
import logging
import struct
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageCms

from errors import ConvertError

log = logging.getLogger("ef.winheic")

HEIF_EXTS = (".heic", ".heif", ".hif")
HEIF_NAME = "HEIF Image Extensions"
HEVC_NAME = "HEVC Video Extensions"
HEIF_STORE_URL = "ms-windows-store://pdp/?ProductId=9PMMSR1CGPWG"   # free
HEVC_STORE_URL = "ms-windows-store://pdp/?ProductId=9NMZLZ57R3T7"   # $0.99; many PCs have the free OEM one

# What Windows reports when it cannot start a reader for a file: WINCODEC_ERR_COMPONENTNOTFOUND,
# WINCODEC_ERR_UNKNOWNIMAGEFORMAT, and WINCODEC_ERR_COMPONENTINITIALIZEFAILURE ("The component initialization
# has failed"), which a clean Windows without HEIF Image Extensions gives for a HEIC photo (seen on GitHub's
# Windows Server). For a real HEIF file these mean the add-ons are missing.
_NO_READER = frozenset({0x88982F50, 0x88982F07, 0x88982F8B})
# What the HEIF reader reports when the HEVC decoder it needs is missing: MF_E_TOPO_CODEC_NOT_FOUND ("No
# suitable transform was found to encode or decode the content"), or its own "component not found" or
# "component initialization has failed".
_NO_HEVC = frozenset({0xC00D5212, 0x88982F50, 0x88982F8B})
# Brands in the "ftyp" box that mark a HEIF file (HEVC-coded and generic image brands).
_HEIF_BRANDS = frozenset({b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"hevm", b"hevs",
                          b"mif1", b"msf1", b"mif2", b"miaf"})
_MAX_EXIF = 1 << 20   # a photo's details are a few kilobytes; anything over 1 MB is not trusted

_SENTENCES = {
    "both": f"Windows needs {HEIF_NAME} and {HEVC_NAME} from the Microsoft Store to open HEIC photos. "
            "Install them, then convert this photo again.",
    "heif": f"Windows needs {HEIF_NAME} from the Microsoft Store to open HEIC photos. "
            "Install it, then convert this photo again.",
    "hevc": f"Windows needs {HEVC_NAME} from the Microsoft Store to open HEIC photos. "
            "Install it, then convert this photo again.",
}


class MissingWindowsHeicCodecError(ConvertError):
    """Windows lacks the add-on it needs to open HEIC photos. The row shows the sentence and the batch goes on.

    missing: "hevc" when Windows read the photo's container but could not decode the picture inside (only
    HEVC Video Extensions is missing), "both" when it found no reader at all (HEIF Image Extensions is missing,
    and HEVC Video Extensions may be too).
    """

    def __init__(self, missing: str = "both"):
        self.missing = missing if missing in _SENTENCES else "both"
        super().__init__(_SENTENCES[self.missing])


class _WindowsError(Exception):
    """A Windows imaging call failed. stage: "open" (reading the container) or "decode" (the pixels)."""

    def __init__(self, stage: str, hresult: int | None):
        super().__init__(f"{stage} failed, HRESULT {_hex(hresult)}")
        self.stage, self.hresult = stage, hresult


def _hex(hresult):
    return "unknown" if hresult is None else f"0x{hresult:08X}"


def _hresult(exc: BaseException) -> int | None:
    """The HRESULT of a failed Windows call, as an unsigned 32-bit number."""
    for value in (getattr(exc, "winerror", None), getattr(exc, "errno", None)):
        if isinstance(value, int) and value != 0:
            return value & 0xFFFFFFFF
    return None


# ------------------------------------------------------------ the HEIF container (ISO base media file format)
def _boxes(data: bytes, start: int, end: int):
    """(type, body start, box end) of each box from start to end. Stops at the first malformed box."""
    pos = start
    while pos + 8 <= end:
        size, typ = struct.unpack_from(">I4s", data, pos)
        head = 8
        if size == 1:                      # a 64-bit size follows the type
            if pos + 16 > end:
                return
            size, head = struct.unpack_from(">Q", data, pos + 8)[0], 16
        elif size == 0:                    # the box runs to the end
            size = end - pos
        if size < head or pos + size > end:
            return
        yield typ, pos + head, pos + size
        pos += size


def _child(data: bytes, start: int, end: int, typ: bytes):
    for t, body, box_end in _boxes(data, start, end):
        if t == typ:
            return body, box_end
    return None


def _uint(data: bytes, pos: int, size: int) -> int:
    """A big-endian number of 0, 1, 2, 4 or 8 bytes."""
    if size == 0:
        return 0
    return int.from_bytes(data[pos:pos + size], "big") if pos + size <= len(data) else 0


def is_heif(data: bytes) -> bool:
    """True when data starts like a HEIF file (an "ftyp" box naming a HEIF brand)."""
    try:
        typ_box = next(_boxes(data, 0, min(len(data), 4096)), None)
        if typ_box is None or typ_box[0] != b"ftyp":
            return False
        body, box_end = typ_box[1], typ_box[2]
        brands = {data[body:body + 4]} | {data[p:p + 4] for p in range(body + 8, box_end - 3, 4)}
        return bool(brands & _HEIF_BRANDS)
    except (struct.error, IndexError):
        return False


def _meta(data: bytes):
    """Body start and end of the top-level "meta" box (after its version and flags)."""
    found = _child(data, 0, len(data), b"meta")
    return (found[0] + 4, found[1]) if found else None


def _item_types(data: bytes, start: int, end: int) -> dict:
    """item ID -> item type, from the "iinf" box inside "meta"."""
    found = _child(data, start, end, b"iinf")
    if not found:
        return {}
    body, box_end = found
    version = data[body]
    pos = body + 4 + (2 if version == 0 else 4)        # after version, flags and the entry count
    types = {}
    for t, b, _ in _boxes(data, pos, box_end):
        if t != b"infe" or data[b] < 2:                 # item types exist from infe version 2 on
            continue
        if data[b] == 2:
            item_id, typ = struct.unpack_from(">H", data, b + 4)[0], data[b + 8:b + 12]
        else:
            item_id, typ = struct.unpack_from(">I", data, b + 4)[0], data[b + 10:b + 14]
        types[item_id] = typ
    return types


def _item_data(data: bytes, start: int, end: int, wanted: int) -> bytes | None:
    """The bytes of one item, from the "iloc" box inside "meta" (file offsets or the "idat" box)."""
    found = _child(data, start, end, b"iloc")
    if not found:
        return None
    body, _ = found
    version = data[body]
    pos = body + 4
    offset_size, length_size = data[pos] >> 4, data[pos] & 15
    base_size, index_size = data[pos + 1] >> 4, (data[pos + 1] & 15) if version in (1, 2) else 0
    pos += 2
    id_size = 2 if version < 2 else 4
    count = _uint(data, pos, id_size)
    pos += id_size
    for _ in range(count):
        item_id = _uint(data, pos, id_size)
        pos += id_size
        method = 0
        if version in (1, 2):
            method = _uint(data, pos, 2) & 15
            pos += 2
        pos += 2                                         # data reference index
        base = _uint(data, pos, base_size)
        pos += base_size
        extents = _uint(data, pos, 2)
        pos += 2
        parts = []
        for _ in range(extents):
            pos += index_size
            offset, length = _uint(data, pos, offset_size), _uint(data, pos + offset_size, length_size)
            pos += offset_size + length_size
            parts.append((base + offset, length))
        if item_id != wanted:
            continue
        if method == 0:                                  # offsets into the file
            source, src_start, src_end = data, 0, len(data)
        elif method == 1:                                # offsets into the "idat" box
            idat = _child(data, start, end, b"idat")
            if not idat:
                return None
            source, src_start, src_end = data, idat[0], idat[1]
        else:
            return None
        out = b""
        for offset, length in parts:
            a = src_start + offset
            b = src_end if length == 0 else a + length
            if b > src_end or b - a > _MAX_EXIF:
                return None
            out += source[a:b]
        return out
    return None


def read_exif_block(data: bytes) -> bytes | None:
    """The photo details (EXIF) of a HEIF file, as a TIFF-format block, or None if it has none."""
    try:
        meta = _meta(data)
        if not meta:
            return None
        exif_ids = [i for i, t in _item_types(data, *meta).items() if t == b"Exif"]
        if not exif_ids:
            return None
        payload = _item_data(data, *meta, exif_ids[0])
        if not payload or len(payload) < 12:
            return None
        tiff = payload[4 + struct.unpack_from(">I", payload, 0)[0]:]   # skip the offset to the TIFF header
        if tiff.startswith(b"Exif\x00\x00"):
            tiff = tiff[6:]
        return tiff if tiff[:4] in (b"II*\x00", b"MM\x00*") else None
    except (struct.error, IndexError, ValueError):
        return None


def container_size(data: bytes):
    """The upright (width, height) the HEIF container states for its main picture, or None.
    Used for the Size column when Windows cannot read the photo yet."""
    try:
        meta = _meta(data)
        if not meta:
            return None
        start, end = meta
        pitm = _child(data, start, end, b"pitm")
        iprp = _child(data, start, end, b"iprp")
        if not pitm or not iprp:
            return None
        primary = _uint(data, pitm[0] + 4, 2 if data[pitm[0]] == 0 else 4)
        ipco = _child(data, iprp[0], iprp[1], b"ipco")
        ipma = _child(data, iprp[0], iprp[1], b"ipma")
        if not ipco or not ipma:
            return None
        props = list(_boxes(data, ipco[0], ipco[1]))      # referred to by 1-based index
        body = ipma[0]
        version, flags = data[body], _uint(data, body + 1, 3)
        pos, entries = body + 4, _uint(data, body + 4, 4)
        pos += 4
        size = None
        for _ in range(entries):
            item_id = _uint(data, pos, 2 if version < 1 else 4)
            pos += 2 if version < 1 else 4
            n = data[pos]
            pos += 1
            for _ in range(n):
                if flags & 1:
                    index, pos = _uint(data, pos, 2) & 0x7FFF, pos + 2
                else:
                    index, pos = data[pos] & 0x7F, pos + 1
                if item_id != primary or not 0 < index <= len(props):
                    continue
                # The stored size, then the crop and the rotation, in the order the file lists them
                typ, b, _ = props[index - 1]
                if typ == b"ispe":
                    size = struct.unpack_from(">II", data, b + 4)
                elif typ == b"clap" and size:          # clean aperture: the encoder's padding cropped away
                    wn, wd, hn, hd = struct.unpack_from(">IIII", data, b)
                    if wd and hd:
                        size = (round(wn / wd), round(hn / hd))
                elif typ == b"irot" and size and data[b] & 1:
                    size = (size[1], size[0])
        return size if size and all(size) else None
    except (struct.error, IndexError, ValueError):
        return None


# ------------------------------------------------------------ Windows
_SRGB_ICC = None
_pool = None
_pool_lock = threading.Lock()


def _srgb_icc() -> bytes:
    global _SRGB_ICC
    if _SRGB_ICC is None:
        _SRGB_ICC = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    return _SRGB_ICC


def _com_thread():
    """Each of this module's threads joins COM's multi-threaded apartment, where WinRT calls may block."""
    try:
        from winrt.runtime import ApartmentType, init_apartment
        init_apartment(ApartmentType.MULTI_THREADED)
    except Exception as e:  # noqa: BLE001 - not on Windows, or already set up; the decode reports real problems
        log.debug("COM set-up on this thread: %r", e)


def _run(fn, *args):
    """fn(*args) on this module's threads, so Windows calls never run on the window's own thread."""
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="winheic", initializer=_com_thread)
    return _pool.submit(fn, *args).result()


def _api():
    """The Windows imaging and stream classes. Raises ImportError where PyWinRT or Windows is missing."""
    from winrt.windows.graphics.imaging import (
        BitmapAlphaMode,
        BitmapDecoder,
        BitmapPixelFormat,
        BitmapTransform,
        ColorManagementMode,
        ExifOrientationMode,
    )
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream
    return SimpleNamespace(BitmapAlphaMode=BitmapAlphaMode, BitmapDecoder=BitmapDecoder,
                           BitmapPixelFormat=BitmapPixelFormat, BitmapTransform=BitmapTransform,
                           ColorManagementMode=ColorManagementMode, ExifOrientationMode=ExifOrientationMode,
                           DataWriter=DataWriter, InMemoryRandomAccessStream=InMemoryRandomAccessStream)


def _windows_decode(data: bytes, pixels: bool = True):
    """(width, height, RGBA bytes or None) of the picture in data, upright and in sRGB, decoded by Windows.
    With pixels=False only the size is read. Raises _WindowsError when a Windows call fails."""
    api = _api()
    stream = api.InMemoryRandomAccessStream()
    try:
        writer = api.DataWriter(stream)
        writer.write_bytes(data)
        writer.store_async().get()
        writer.flush_async().get()
        writer.detach_stream()                       # the stream stays open after the writer is gone
        stream.seek(0)
        try:
            decoder = api.BitmapDecoder.create_async(stream).get()
        except OSError as e:
            raise _WindowsError("open", _hresult(e)) from e
        w, h = int(decoder.oriented_pixel_width), int(decoder.oriented_pixel_height)
        if not pixels:
            return w, h, None
        limit = Image.MAX_IMAGE_PIXELS
        if limit and w * h > 2 * limit:
            raise Image.DecompressionBombError(f"{w} x {h} pixels is over the limit")
        try:
            provider = decoder.get_pixel_data_async(
                api.BitmapPixelFormat.RGBA8, api.BitmapAlphaMode.STRAIGHT, api.BitmapTransform(),
                api.ExifOrientationMode.RESPECT_EXIF_ORIENTATION,
                api.ColorManagementMode.COLOR_MANAGE_TO_SRGB).get()
        except OSError as e:
            raise _WindowsError("decode", _hresult(e)) from e
        return w, h, bytes(memoryview(provider.detach_pixel_data()))
    finally:
        with contextlib.suppress(Exception):
            stream.close()


def _explain(err: _WindowsError, heif: bool) -> ConvertError:
    """The plain-sentence error for a failed Windows call."""
    log.info("Windows could not read a photo: %s (looks like HEIF: %s)", err, heif)
    if err.stage == "open":
        if heif and err.hresult in _NO_READER:
            return MissingWindowsHeicCodecError("both")
        if not heif:
            return ConvertError("This file is not a picture EF Image Tool can open.")
        return ConvertError("This HEIC photo could not be read. It may be damaged or incomplete.")
    if err.hresult in _NO_HEVC:
        return MissingWindowsHeicCodecError("hevc")
    return ConvertError(f"Windows could not decode this photo. It may be damaged, or {HEVC_NAME} may be "
                        "missing from this PC.")


def load_heic_via_windows(path: Path) -> Image.Image:
    """The photo at path as a Pillow picture, decoded by Windows: upright, in sRGB with the sRGB profile
    attached, RGB (RGBA only when some pixels are transparent), with the file's photo details in info["exif"].

    Raises MissingWindowsHeicCodecError when Windows lacks HEIF Image Extensions or HEVC Video Extensions,
    and ConvertError with a plain sentence for anything else that stops it.
    """
    data = Path(path).read_bytes()
    heif = is_heif(data)
    try:
        w, h, rgba = _run(_windows_decode, data, True)
    except ImportError as e:
        log.warning("The Windows imaging bindings are missing: %r", e)
        raise ConvertError("HEIC photos are opened by Windows 10 or 11 with its HEIF and HEVC extensions. "
                           "This copy of EF Image Tool cannot reach them.") from e
    except _WindowsError as e:
        raise _explain(e, heif) from e
    if not w or not h or len(rgba) != w * h * 4:
        raise ConvertError("This HEIC photo could not be read. It may be damaged or incomplete.")
    im = Image.frombuffer("RGBA", (w, h), rgba, "raw", "RGBA", 0, 1)
    im = im.convert("RGB") if im.getchannel("A").getextrema()[0] == 255 else im.copy()
    im.info["icc_profile"] = _srgb_icc()
    exif = read_exif_block(data) if heif else None
    if exif:
        im.info["exif"] = b"Exif\x00\x00" + exif
    return im


def probe_size(path: Path):
    """The upright (width, height) of a HEIC photo for the Size column, or None. Asks Windows first, which also
    applies the photo's rotation; falls back to the size the file states when Windows cannot read it yet."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    with contextlib.suppress(Exception):   # no extensions or not on Windows: the container still has the size
        w, h, _ = _run(_windows_decode, data, False)
        if w and h:
            return w, h
    return container_size(data)


# ------------------------------------------------------------ "does it work on this PC?" for About...
_check: Future | None = None


def check(sample: Path) -> str:
    """Decode a small HEIC sample and say, in a few words, whether Windows can open HEIC photos here."""
    try:
        load_heic_via_windows(sample)
        return "working on this PC"
    except MissingWindowsHeicCodecError as e:
        need = f"{HEIF_NAME} and {HEVC_NAME}" if e.missing == "both" else (
            HEVC_NAME if e.missing == "hevc" else HEIF_NAME)
        return f"not set up on this PC yet; it needs {need} from the Microsoft Store"
    except Exception as e:  # noqa: BLE001 - any other failure is reported in words and logged
        log.warning("HEIC check failed: %r", e)
        return "not available on this PC"


def start_check(sample: Path) -> Future:
    """Run check() in the background once; status() then gives the answer without waiting."""
    global _check
    if _check is None:
        runner = ThreadPoolExecutor(max_workers=1, thread_name_prefix="heic-check")
        _check = runner.submit(check, sample)
        runner.shutdown(wait=False)   # its one thread ends when the check is done
        _check.add_done_callback(lambda f: log.info("HEIC through Windows: %s", f.result()))
    return _check


def status() -> str | None:
    """The answer of the background check, or None while it is still running (or was never started)."""
    return _check.result() if _check is not None and _check.done() else None
