"""EF Image Tool - conversion engine (no GUI code here).

Everything in this module is plain Python and Pillow, so it can be tested without Qt. HEIC and HEIF photos are
decoded by Windows itself, through winheic.py.
"""
from __future__ import annotations

import contextlib
import errno
import io
import logging
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from PIL import Image, ImageCms, ImageOps, ImageSequence, UnidentifiedImageError

import winheic  # HEIC and HEIF photos are decoded by Windows' own HEIF and HEVC extensions
from errors import ConvertError
from winheic import MissingWindowsHeicCodecError

try:
    import rawpy
    RAW_OK, RAW_ERROR = True, ""
except Exception as exc:  # noqa: BLE001 - optional codec; the app logs RAW_ERROR
    RAW_OK, RAW_ERROR = False, repr(exc)

log = logging.getLogger("ef.converter")

# Pillow warns above MAX_IMAGE_PIXELS and refuses above twice that (DecompressionBombError).
# 300 MP keeps big scans and panoramas working; a refused picture would need over 1.8 GB of memory.
Image.MAX_IMAGE_PIXELS = 300_000_000
MAX_OUTPUT_PIXELS = 300_000_000          # the largest picture the app will make
MAX_ANIMATION_BYTES = 1_500_000_000      # frames of one animation held in memory at once
WEBP_MAX_SIDE = 16383                    # WebP cannot be wider or taller than this

# Only these Pillow decoders ever see the user's files. Anything else is refused even when it has a
# picture extension: an EPS file renamed to .jpg would otherwise be handed to Ghostscript.
# (Multi-picture JPEGs, "MPO", are opened by the JPEG decoder. HEIC and HEIF go to Windows, see winheic.py;
# AVIF stays with Pillow, which reads it by itself.)
ALLOWED_FORMATS = ("JPEG", "PNG", "BMP", "DIB", "GIF", "WEBP", "TIFF", "ICO", "AVIF")

RAW_EXTS = {
    ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".dng",
    ".orf", ".rw2", ".raf", ".pef", ".srw", ".3fr", ".erf", ".kdc", ".dcr",
    ".mrw", ".x3f", ".iiq", ".mos", ".rwl", ".raw",
}
STD_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".bmp", ".dib", ".gif",
    ".webp", ".tif", ".tiff", ".ico", ".heic", ".heif", ".hif", ".avif",
}
INPUT_EXTS = STD_EXTS | RAW_EXTS

# label -> (Pillow format, extension)
OUTPUT_FORMATS = {
    "JPG": ("JPEG", ".jpg"),
    "PNG": ("PNG", ".png"),
    "BMP": ("BMP", ".bmp"),
    "GIF": ("GIF", ".gif"),
    "WebP": ("WEBP", ".webp"),
    "TIFF": ("TIFF", ".tif"),
    "ICO": ("ICO", ".ico"),
}

# name -> (resize mode, size). "Instagram" fits inside 1080 x 1350, Instagram's largest portrait post.
RESIZE_PRESETS = {
    "4K": ("long_edge", 3840),
    "1080p": ("long_edge", 1920),
    "Instagram": ("exact", (1080, 1350)),
    "Email": ("long_edge", 1280),
}

RESIZE_MODES = ("none", "percent", "exact", "long_edge")
OUTPUT_MODES = ("folder", "beside")
CONFLICT_MODES = ("ask", "rename", "skip", "overwrite")
LIMITS = {"quality": (1, 100), "percent": (1, 1000), "width": (1, 65000),
          "height": (1, 65000), "long_edge": (1, 65000)}


@dataclass
class Settings:
    out_format: str = "JPG"
    quality: int = 85
    resize_mode: str = "none"        # one of RESIZE_MODES
    percent: int = 50
    width: int = 1920
    height: int = 1080
    long_edge: int = 1920
    no_enlarge: bool = True
    output_mode: str = "folder"      # one of OUTPUT_MODES
    output_folder: str = ""
    mirror_subfolders: bool = True
    include_subfolders: bool = True
    conflict: str = "ask"            # one of CONFLICT_MODES
    strip_metadata: bool = False
    keep_location: bool = False      # GPS position in the photo details; removed unless asked for

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d) -> Settings:
        """Settings from saved data. Missing keys, unknown keys, wrong types and out-of-range values
        fall back to the defaults, so a damaged or older settings file can never stop the app."""
        s = cls()
        if not isinstance(d, dict):
            return s
        for f in fields(cls):
            if f.name not in d:
                continue
            value, default = d[f.name], getattr(s, f.name)
            if isinstance(default, bool):
                ok = isinstance(value, bool)
            elif isinstance(default, int):
                ok = isinstance(value, (int, float)) and not isinstance(value, bool)
                value = int(value) if ok else value
            else:
                ok = isinstance(value, str)
            if ok:
                setattr(s, f.name, value)
        return s.normalized()

    def normalized(self) -> Settings:
        """Clamp numbers to the ranges the window allows and replace unknown choices with defaults."""
        default = Settings()
        for name, choices in (("out_format", OUTPUT_FORMATS), ("resize_mode", RESIZE_MODES),
                              ("output_mode", OUTPUT_MODES), ("conflict", CONFLICT_MODES)):
            if getattr(self, name) not in choices:
                setattr(self, name, getattr(default, name))
        for name, (lo, hi) in LIMITS.items():
            setattr(self, name, min(hi, max(lo, getattr(self, name))))
        return self


def kind_of(path: str | Path) -> str:
    ext = Path(path).suffix.lower()
    if ext in RAW_EXTS:
        return "RAW"
    return {
        ".jpg": "JPG", ".jpeg": "JPG", ".jpe": "JPG", ".jfif": "JPG",
        ".tif": "TIFF", ".tiff": "TIFF", ".heic": "HEIC", ".heif": "HEIC",
        ".hif": "HEIC", ".dib": "BMP", ".webp": "WebP",
    }.get(ext, ext.lstrip(".").upper())


def is_supported(path: str | Path) -> bool:
    return Path(path).suffix.lower() in INPUT_EXTS


def _helper_file(name: str) -> bool:
    """Files that look like pictures but never are: macOS "._IMG_0001.JPG" companions and this
    app's own ".efimg_" temporary files."""
    return name.startswith(("._", ".efimg_"))


def _walk(top: Path, recursive: bool, skip_dir: str | None):
    """Supported files under top, folder by folder in name order. Symbolic links and Windows
    junctions are not followed, so a link that points back up the tree cannot make the walk endless.
    Hidden dot folders and files are skipped, and so is skip_dir (the output folder)."""
    stack = [top]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as it:
                entries = sorted(it, key=lambda e: e.name.lower())
        except OSError:
            continue  # a folder Windows will not let us read is skipped, as Explorer does
        subfolders = []
        for e in entries:
            if e.name.startswith("."):
                continue
            try:
                if e.is_symlink() or (hasattr(e, "is_junction") and e.is_junction()):
                    continue
                if e.is_dir(follow_symlinks=False):
                    if recursive and os.path.normcase(os.path.abspath(e.path)) != skip_dir:
                        subfolders.append(Path(e.path))
                elif e.is_file(follow_symlinks=False) and is_supported(e.name):
                    yield Path(e.path)
            except OSError:
                continue
        stack.extend(reversed(subfolders))


def scan(paths, include_subfolders=True, exclude=None):
    """Yield (file_path, root_folder_or_None) for every supported picture, each file once.

    exclude: a folder to leave out (the output folder), so earlier results are not added again.
    """
    seen = set()
    skip_dir = os.path.normcase(os.path.abspath(exclude)) if exclude else None
    for p in paths:
        p = Path(p)
        if p.is_dir():
            found = ((f, p) for f in _walk(p, include_subfolders, skip_dir))
        elif p.is_file() and is_supported(p) and not _helper_file(p.name):
            found = iter([(p, None)])
        else:
            continue
        for f, root in found:
            key = os.path.normcase(os.path.realpath(f))
            if key not in seen:
                seen.add(key)
                yield f, root


def probe_size(path: str | Path):
    """Return the upright (w, h) of a picture quickly, or None if it cannot be read."""
    path = Path(path)
    if path.suffix.lower() in winheic.HEIF_EXTS:
        return winheic.probe_size(path)
    try:
        if path.suffix.lower() in RAW_EXTS:
            if not RAW_OK:
                return None
            with rawpy.imread(str(path)) as r:  # opens the file and reads its header; no decoding
                s = r.sizes
                return (s.height, s.width) if s.flip in (5, 6) else (s.width, s.height)
        with Image.open(path, formats=ALLOWED_FORMATS) as im:
            w, h = im.size
            with contextlib.suppress(Exception):  # damaged EXIF only affects the size shown
                if im.getexif().get(0x0112, 1) in (5, 6, 7, 8):
                    w, h = h, w
            return w, h
    except Exception:  # noqa: BLE001 - shown as "?"; the real reason appears if it is converted
        return None


# ---------------------------------------------------------------- metadata
# Main-block tags copied to the output: description, make, model, x and y resolution, resolution
# unit, software, date and time, artist and copyright. Orientation is written as 1 separately.
_BASE_TAGS = (0x010E, 0x010F, 0x0110, 0x011A, 0x011B, 0x0128, 0x0131, 0x0132, 0x013B, 0x8298)
_EXIF_IFD, _GPS_IFD = 0x8769, 0x8825
# Never copied: the MakerNote (camera-private, breaks when moved), the Interop pointer (an offset
# into the old file that would point at nothing in the new one) and Microsoft's padding block.
_DROP_SUB = {0x927C, 0xA005, 0xEA1C}


def _clean_exif(src, keep_location: bool = False) -> Image.Exif | None:
    """Copy the useful photo details into a fresh, writer-safe Exif block.

    The GPS block (where the photo was taken) is left out unless keep_location is True.
    Returns None when nothing worth keeping is left.
    """
    if src is None:
        return None
    out = Image.Exif()
    try:
        for t in _BASE_TAGS:
            if t in src and not isinstance(src[t], bytes):
                out[t] = src[t]
        for ifd in (_EXIF_IFD, _GPS_IFD) if keep_location else (_EXIF_IFD,):
            try:
                d = src.get_ifd(ifd)
            except Exception:  # noqa: BLE001 - an unreadable sub-block is left out
                d = {}
            d = {k: v for k, v in d.items()
                 if k not in _DROP_SUB and not isinstance(v, dict)
                 and not (isinstance(v, bytes) and len(v) > 4096)}
            if d:
                out[ifd] = d
    except Exception:  # noqa: BLE001 - damaged details are dropped; the picture still converts
        return None
    out[0x0112] = 1  # the pixels are saved upright
    return out if len(out) > 1 else None


# ---------------------------------------------------------------- color
_SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
_SRGB_ICC = _SRGB.tobytes()
# Bytes 16-20 of an ICC profile name the color space it describes. A profile is only written into
# a file whose pixels are in that color space; anything else confuses color-managed programs.
_MODE_SPACE = {"1": b"GRAY", "L": b"GRAY", "LA": b"GRAY", "I;16": b"GRAY", "I": b"GRAY",
               "F": b"GRAY", "RGB": b"RGB ", "RGBA": b"RGB ", "P": b"RGB ", "PA": b"RGB ",
               "CMYK": b"CMYK"}


def _icc_fits(mode: str, icc: bytes | None) -> bool:
    return bool(icc) and len(icc) > 20 and icc[16:20] == _MODE_SPACE.get(mode)


def _cmyk_to_rgb(im: Image.Image, icc: bytes | None):
    """CMYK pixels to sRGB, through the picture's own profile when it has a usable one.
    Returns (picture, profile to embed)."""
    if icc:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            return ImageCms.profileToProfile(im, src, _SRGB, outputMode="RGB"), _SRGB_ICC
        except Exception as e:  # noqa: BLE001 - a broken profile falls back to a plain conversion
            log.info("Color profile not usable (%s); converting CMYK without it", e)
    return im.convert("RGB"), None


def _to_8bit(im: Image.Image) -> Image.Image:
    """16-bit and 32-bit grey pictures scaled to 8-bit grey ("L").

    Pillow's own conversion cuts every value above 255 to white, which turns a 16-bit scan into a
    white page; this scales the whole range instead.
    """
    if im.mode.startswith("I;16"):
        return im.convert("I").point(lambda v: v * (1 / 257)).convert("L")
    if im.mode == "I":
        return (im.point(lambda v: v * (1 / 257)) if im.getextrema()[1] > 255 else im).convert("L")
    if im.mode == "F":
        hi = im.getextrema()[1]
        scale = 255.0 if hi <= 1.0 else (255.0 / hi if hi > 255 else 1.0)
        return im.point(lambda v: v * scale).convert("L")
    return im


# ---------------------------------------------------------------- loading
@dataclass
class Loaded:
    """A picture read from disk, ready to resize and save."""
    frames: list
    durations: list | None = None
    loop: int | None = None          # None: plays once (or not animated)
    exif: Image.Exif | None = None
    icc: bytes | None = None
    dpi: tuple | None = None
    xmp: bytes | None = None
    multipage: bool = False          # frames are TIFF pages to keep, not an animation
    note: str = ""                   # a sentence for the row, such as "Only page 1 of 4 was converted."
    extra: dict = field(default_factory=dict)


def _load(path: Path, s: Settings) -> Loaded:
    ext = path.suffix.lower()
    if ext in RAW_EXTS:
        if not RAW_OK:
            raise ConvertError("Camera RAW support is missing from this copy of EF Image Tool.")
        with rawpy.imread(str(path)) as r:
            # Camera white balance, 8 bits per channel, sRGB, LibRaw's standard demosaic and brightness.
            rgb = r.postprocess(use_camera_wb=True, output_bps=8)
        im = Image.fromarray(rgb)
        del rgb
        exif = None
        with contextlib.suppress(Exception):  # most RAW files are TIFF-based and carry camera details
            with Image.open(path, formats=("TIFF",)) as tif:
                exif = _clean_exif(tif.getexif(), s.keep_location)
        return Loaded([im], exif=exif)

    if ext in winheic.HEIF_EXTS:
        # Windows hands back the picture upright and in sRGB, so it is not turned or converted again here.
        pic = winheic.load_heic_via_windows(path)
        exif = None
        try:
            exif = _clean_exif(pic.getexif(), s.keep_location)
        except Exception:  # noqa: BLE001 - photo details are optional
            log.info("Photo details of %s could not be read", path.name)
        return Loaded([pic], exif=exif, icc=_SRGB_ICC)

    with Image.open(path, formats=ALLOWED_FORMATS) as im:
        try:
            exif = _clean_exif(im.getexif(), s.keep_location)
        except Exception:  # noqa: BLE001 - photo details are optional
            exif = None
        icc = im.info.get("icc_profile")
        n = getattr(im, "n_frames", 1)
        animated = n > 1 and im.format in ("GIF", "WEBP", "PNG")

        if animated and s.out_format in ("GIF", "WebP"):
            if n * im.width * im.height * 4 > MAX_ANIMATION_BYTES:
                raise ConvertError(f"This animation is too long to convert safely ({n:,} frames).")
            frames, durations = [], []
            for fr in ImageSequence.Iterator(im):
                durations.append(fr.info.get("duration", 100))
                frames.append(fr.convert("RGBA"))
            return Loaded(frames, durations, im.info.get("loop"), exif, icc)

        if n > 1 and im.format == "TIFF" and s.out_format == "TIFF":
            pages, page_icc = [], icc
            for page in ImageSequence.Iterator(im):
                page.load()
                p = page.copy()
                if p.mode == "CMYK":
                    p, page_icc = _cmyk_to_rgb(p, icc)
                pages.append(p)
            return Loaded(pages, exif=exif, icc=page_icc, dpi=im.info.get("dpi"), multipage=True)

        note = ""
        if n > 1 and im.format == "TIFF":
            note = f"Only page 1 of {n:,} was converted."
        elif animated:
            note = f"Only the first of {n:,} frames was kept."
        im.load()
        pic = ImageOps.exif_transpose(im)  # a new, upright copy; the file is closed after this block
    dpi, xmp = pic.info.get("dpi"), pic.info.get("xmp")  # exif_transpose removes the XMP orientation
    if pic.mode == "CMYK":
        pic, icc = _cmyk_to_rgb(pic, icc)
    return Loaded([pic], exif=exif, icc=icc, dpi=dpi, xmp=xmp, note=note)


# ---------------------------------------------------------------- resizing
def target_size(w, h, s: Settings):
    """Output size for a w x h picture. Proportions are always kept and neither side is ever 0."""
    m = s.resize_mode
    if m == "percent":
        f = max(1, s.percent) / 100.0
    elif m == "long_edge":
        f = max(1, s.long_edge) / max(w, h)
    elif m == "exact":
        # "Fit inside": the largest size that fits in width x height, never stretched
        f = min(max(1, s.width) / w, max(1, s.height) / h)
    else:
        return w, h
    if s.no_enlarge and f > 1:
        f = 1.0
    tw, th = max(1, int(w * f + 0.5)), max(1, int(h * f + 0.5))
    if tw * th > MAX_OUTPUT_PIXELS:
        raise ConvertError(f"The new size, {tw:,} × {th:,} pixels, is too large to make safely. "
                           "Pick a smaller size.")
    return tw, th


def _resize(im: Image.Image, size):
    # size always comes from target_size(), which keeps the proportions
    if im.size == size:
        return im
    if im.mode == "P":
        # Pillow resizes palette pictures with "nearest", which looks jagged: work in full color
        im = im.convert("RGBA" if "transparency" in im.info else "RGB")
    elif im.mode == "1":
        im = im.convert("L")
    return im.resize(size, Image.Resampling.LANCZOS)


# ---------------------------------------------------------------- saving
def _has_alpha(im):
    return im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)


def _flatten(im, bg=255):
    """Transparent areas filled with white, for formats without transparency."""
    if not _has_alpha(im):
        return im
    grey = im.mode == "LA"
    im = im.convert("LA" if grey else "RGBA")
    base = Image.new("L" if grey else "RGB", im.size, bg if grey else (bg, bg, bg))
    base.paste(im, mask=im.getchannel("A"))
    return base


def _prep_mode(im: Image.Image, fmt: str) -> Image.Image:
    """Pixels in a mode the output format can store, without losing range or transparency needlessly."""
    if im.mode in ("I;16", "I;16L", "I;16B", "I;16N", "I", "F"):
        if fmt == "TIFF" or (fmt == "PNG" and im.mode != "F"):
            return im                    # 16-bit grey (and 32-bit float in TIFF) kept as it is
        im = _to_8bit(im)
    if fmt == "JPEG":
        im = _flatten(im)
        return im if im.mode in ("L", "RGB") else im.convert("RGB")
    if fmt == "BMP":
        if _has_alpha(im):
            return im.convert("RGBA")
        return im if im.mode in ("1", "L", "RGB") else im.convert("RGB")
    if fmt == "GIF":
        return im if im.mode in ("P", "L") else im.convert("RGBA")
    if fmt in ("PNG", "TIFF"):
        if im.mode in ("1", "L", "LA", "RGB", "RGBA"):
            return im
        return im.convert("RGBA") if _has_alpha(im) else im.convert("RGB")
    if fmt in ("WEBP", "ICO"):
        if im.mode in ("RGB", "RGBA"):
            return im
        return im.convert("RGBA") if _has_alpha(im) else im.convert("RGB")
    return im


def _save_with_fallback(im, tmp, fmt, kw, meta, extra):
    """Save; if the writer rejects the copied photo details, save once more without them."""
    try:
        im.save(tmp, format=fmt, **kw, **meta, **extra)
    except Exception:
        if not meta:
            raise
        im.save(tmp, format=fmt, **kw, **extra)


def _save_ico(im, tmp):
    """A square Windows icon holding every standard size up to 256 px. Returns the largest size."""
    im = im.convert("RGBA")
    side = max(im.size)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    if side > 256:
        sq, side = sq.resize((256, 256), Image.Resampling.LANCZOS), 256
    sizes = [z for z in (16, 20, 24, 32, 40, 48, 64, 128, 256) if z <= side] or [side]
    sq.save(tmp, format="ICO", sizes=[(z, z) for z in sizes])
    return max(sizes), max(sizes)


def _replace(tmp: str, dest: Path, tries: int = 8):
    """os.replace, retried briefly: on Windows a virus scanner or the thumbnail maker can hold a
    just-written file for a moment, and the swap then fails with "Access is denied"."""
    for attempt in range(tries):
        try:
            os.replace(tmp, dest)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(0.15 * (attempt + 1))


def save_image(pic: Loaded, frames, dest: Path, s: Settings):
    """Write frames to dest safely and return the saved (width, height).

    The picture is written to a temporary file in the destination folder first and then swapped in,
    so a crash, a full disk or a pulled card never leaves a half-written file or harms an old one.
    """
    fmt, _ = OUTPUT_FORMATS[s.out_format]
    keep = not s.strip_metadata
    q = max(1, min(100, int(s.quality)))
    frames = [_prep_mode(f, fmt) for f in frames]
    first = frames[0]
    kw = {}
    if fmt == "JPEG":
        kw = {"quality": q, "optimize": True, "subsampling": 0 if q >= 90 else 2}
    elif fmt == "WEBP":
        kw = {"quality": q, "method": 4, "lossless": q >= 100}
    elif fmt == "PNG":
        kw = {"optimize": False, "compress_level": 6}
    elif fmt == "TIFF":
        kw = {"compression": "tiff_adobe_deflate"}
        info = {}
        if first.mode in ("L", "LA", "RGB", "RGBA", "I;16"):
            info[317] = 2                # horizontal predictor: about a quarter smaller for photos
        if keep and pic.exif is not None:
            # libtiff cannot write the Exif and GPS sub-blocks, so a TIFF keeps the main-block details
            # (make, model, date, artist, copyright); the resolution comes from dpi below.
            info.update({t: pic.exif[t] for t in _BASE_TAGS
                         if t in pic.exif and t not in (0x011A, 0x011B, 0x0128)})
        if info:
            kw["tiffinfo"] = info
    if pic.dpi and fmt in ("JPEG", "PNG", "TIFF"):
        with contextlib.suppress(TypeError, ValueError):
            kw["dpi"] = tuple(max(1, round(float(v))) for v in pic.dpi[:2])
    if _icc_fits(first.mode, pic.icc) and fmt in ("JPEG", "WEBP", "PNG", "TIFF"):
        kw["icc_profile"] = pic.icc
    meta = {}
    if keep and pic.exif is not None and fmt in ("JPEG", "WEBP", "PNG"):
        with contextlib.suppress(Exception):   # unusual details the writer can't handle are dropped
            meta["exif"] = pic.exif.tobytes()
    if keep and pic.xmp and fmt in ("JPEG", "WEBP", "PNG") and (s.keep_location or b"GPS" not in pic.xmp):
        meta["xmp"] = pic.xmp

    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".efimg_", suffix=dest.suffix, dir=str(dest.parent))
    os.close(fd)
    try:
        size = first.size
        if fmt == "ICO":
            size = _save_ico(first, tmp)
        elif len(frames) > 1 and pic.multipage:
            _save_with_fallback(first, tmp, fmt, kw, meta, {"save_all": True, "append_images": frames[1:]})
        elif len(frames) > 1 and fmt in ("GIF", "WEBP"):
            extra = {"save_all": True, "append_images": frames[1:], "duration": pic.durations or 100}
            if pic.loop is not None:
                extra["loop"] = pic.loop
            elif fmt == "WEBP":
                extra["loop"] = 1        # the source plays once; 0 would mean "forever"
            if fmt == "GIF":
                extra["disposal"] = 2
            _save_with_fallback(first, tmp, fmt, kw, meta, extra)
        else:
            _save_with_fallback(first, tmp, fmt, kw, meta, {})
        _replace(tmp, dest)
        return size
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


# ---------------------------------------------------------------- planning
def planned_destination(src: Path, root: Path | None, s: Settings) -> Path:
    _, ext = OUTPUT_FORMATS[s.out_format]
    name = src.stem + ext
    if s.output_mode == "beside" or not s.output_folder:
        return src.with_name(name)
    out = Path(s.output_folder)
    if s.mirror_subfolders and root is not None:
        try:
            rel = src.parent.relative_to(root)
            return out / root.name / rel / name
        except ValueError:
            pass
    return out / name


def same_file(a: Path, b: Path) -> bool:
    """True when a and b name the same file: case-insensitive on Windows, links followed."""
    if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def convert_one(src: Path, dest: Path, s: Settings):
    """Convert one file. Returns (width, height, note); note is "" or a sentence for the row."""
    if same_file(src, dest):
        raise ConvertError("EF Image Tool never saves over the original picture.")
    pic = _load(src, s)
    note = pic.note
    if pic.multipage:
        frames = [_resize(f, target_size(*f.size, s)) for f in pic.frames]
    else:
        size = target_size(*pic.frames[0].size, s)
        if s.out_format == "WebP" and max(size) > WEBP_MAX_SIDE:
            k = WEBP_MAX_SIDE / max(size)
            size = (max(1, int(size[0] * k)), max(1, int(size[1] * k)))
            note = "Made smaller to fit WebP's limit of 16,383 pixels."
        frames = [_resize(f, size) for f in pic.frames]
    pic.frames = []  # let the full-size frames go before saving
    w, h = save_image(pic, frames, dest, s)
    return w, h, note


def friendly_error(exc: BaseException) -> str:
    """One plain sentence for the row, instead of a Python error name."""
    if isinstance(exc, MissingWindowsHeicCodecError):
        return str(exc)   # names the Microsoft Store add-on Windows is missing; the window offers to get it
    if isinstance(exc, ConvertError):
        return str(exc)
    if isinstance(exc, Image.DecompressionBombError):
        return "This picture is too large to open safely (over 600 megapixels)."
    if isinstance(exc, UnidentifiedImageError):
        return "This file is not a picture EF Image Tool can open."
    if isinstance(exc, FileNotFoundError):
        return "The file is not there any more. It may have been moved or deleted."
    if isinstance(exc, PermissionError):
        return "Windows did not allow access. The file or folder may be read-only or open in another program."
    if isinstance(exc, MemoryError):
        return "There was not enough memory for this picture. Close other programs and try it on its own."
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "The disk is full."
    if type(exc).__module__.startswith("rawpy"):
        return "This RAW file could not be read. It may be damaged or from a camera LibRaw does not know yet."
    text = str(exc)
    if "truncated" in text or "broken data stream" in text:
        return "This file is damaged or incomplete."
    return "This file could not be converted. The details are in the log."
