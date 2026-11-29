"""EF Image Tool - conversion engine (no GUI code here)."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field, asdict
from pathlib import Path

from PIL import Image, ImageOps, ImageSequence

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIF_OK = True
except Exception:  # pragma: no cover
    HEIF_OK = False

try:
    import rawpy
    RAW_OK = True
except Exception:  # pragma: no cover
    RAW_OK = False

Image.MAX_IMAGE_PIXELS = None  # allow very large scans / panoramas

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

RESIZE_PRESETS = {  # name -> long edge in pixels
    "4K": 3840,
    "1080p": 1920,
    "Instagram": 1080,
    "Email": 1280,
}


@dataclass
class Settings:
    out_format: str = "JPG"
    quality: int = 85
    resize_mode: str = "none"        # none | percent | exact | long_edge
    percent: int = 50
    width: int = 1920
    height: int = 1080
    long_edge: int = 1920
    no_enlarge: bool = True
    output_mode: str = "folder"      # folder | beside
    output_folder: str = ""
    mirror_subfolders: bool = True
    include_subfolders: bool = True
    conflict: str = "ask"            # ask | overwrite | skip | rename
    strip_metadata: bool = False

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        s = cls()
        for k, v in (d or {}).items():
            if hasattr(s, k):
                setattr(s, k, type(getattr(s, k))(v))
        return s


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


def scan(paths, include_subfolders=True):
    """Yield (file_path, root_folder_or_None) for every supported image."""
    seen = set()
    for p in paths:
        p = Path(p)
        if p.is_dir():
            it = p.rglob("*") if include_subfolders else p.glob("*")
            for f in sorted(it):
                if f.is_file() and is_supported(f):
                    key = os.path.normcase(str(f.resolve()))
                    if key not in seen:
                        seen.add(key)
                        yield f, p
        elif p.is_file() and is_supported(p):
            key = os.path.normcase(str(p.resolve()))
            if key not in seen:
                seen.add(key)
                yield p, None


def probe_size(path: str | Path):
    """Return (w, h) quickly, or None."""
    path = Path(path)
    try:
        if path.suffix.lower() in RAW_EXTS and RAW_OK:
            with rawpy.imread(str(path)) as r:
                s = r.sizes
                w, h = s.width, s.height
                if s.flip in (5, 6):
                    w, h = h, w
                return w, h
        with Image.open(path) as im:
            w, h = im.size
            try:
                o = im.getexif().get(0x0112, 1)
                if o in (5, 6, 7, 8):
                    w, h = h, w
            except Exception:
                pass
            return w, h
    except Exception:
        return None


# ---------------------------------------------------------------- metadata
_BASE_TAGS = (0x010E, 0x010F, 0x0110, 0x011A, 0x011B, 0x0128, 0x0131, 0x0132,
              0x013B, 0x8298)
_SUB_IFDS = (0x8769, 0x8825)  # Exif, GPS
_DROP_SUB = {0x927C}           # MakerNote: often breaks when re-written


def _clean_exif(src) -> Image.Exif | None:
    """Copy the useful photo details into a fresh, writer-safe Exif block."""
    if src is None:
        return None
    out = Image.Exif()
    try:
        for t in _BASE_TAGS:
            if t in src:
                v = src[t]
                if isinstance(v, bytes):
                    continue
                out[t] = v
        for ifd in _SUB_IFDS:
            try:
                d = src.get_ifd(ifd)
            except Exception:
                d = {}
            d = {k: v for k, v in d.items() if k not in _DROP_SUB and
                 not isinstance(v, dict) and not (isinstance(v, bytes) and len(v) > 4096)}
            if d:
                out[ifd] = d
    except Exception:
        return None
    out[0x0112] = 1  # pixels are saved upright
    return out if len(out) > 1 else None


# ---------------------------------------------------------------- loading
def _load(path: Path):
    """Return (frames:list[Image], durations, loop, exif:Image.Exif|None, icc)."""
    ext = path.suffix.lower()
    if ext in RAW_EXTS:
        if not RAW_OK:
            raise RuntimeError("RAW support is not available")
        with rawpy.imread(str(path)) as r:
            rgb = r.postprocess(use_camera_wb=True, output_bps=8)
        im = Image.fromarray(rgb)
        exif = None
        try:  # many RAWs are TIFF-based; try to read their EXIF block
            with Image.open(path) as tif:
                exif = _clean_exif(tif.getexif())
        except Exception:
            pass
        return [im], None, 0, exif, None

    im = Image.open(path)
    exif = None
    try:
        exif = _clean_exif(im.getexif())
    except Exception:
        pass
    icc = im.info.get("icc_profile")
    n = getattr(im, "n_frames", 1)
    if n > 1 and im.format in ("GIF", "WEBP", "PNG"):
        frames, durs = [], []
        for fr in ImageSequence.Iterator(im):
            durs.append(fr.info.get("duration", 100))
            frames.append(fr.convert("RGBA"))
        loop = im.info.get("loop", 0)
        im.close()
        return frames, durs, loop, exif, icc
    im.load()
    im = ImageOps.exif_transpose(im)
    return [im], None, 0, exif, icc


# ---------------------------------------------------------------- resizing
def target_size(w, h, s: Settings):
    m = s.resize_mode
    if m == "none":
        return w, h
    if m == "percent":
        f = max(1, s.percent) / 100.0
        if s.no_enlarge and f > 1:
            f = 1.0
        return max(1, round(w * f)), max(1, round(h * f))
    if m == "long_edge":
        le = max(1, s.long_edge)
        f = le / max(w, h)
        if s.no_enlarge and f > 1:
            f = 1.0
        return max(1, round(w * f)), max(1, round(h * f))
    if m == "exact":
        # always keep proportions: fit inside W x H, never stretch
        tw, th = max(1, s.width), max(1, s.height)
        f = min(tw / w, th / h)
        if s.no_enlarge and f > 1:
            f = 1.0
        return max(1, round(w * f)), max(1, round(h * f))
    return w, h


def _resize(im: Image.Image, size):
    # size always comes from target_size(), which preserves the aspect ratio
    if im.size == size:
        return im
    if im.mode in ("P", "1"):
        im = im.convert("RGBA")
    return im.resize(size, Image.LANCZOS)


# ---------------------------------------------------------------- saving
def _has_alpha(im):
    return im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)


def _flatten(im, bg=(255, 255, 255)):
    if _has_alpha(im):
        im = im.convert("RGBA")
        base = Image.new("RGB", im.size, bg)
        base.paste(im, mask=im.getchannel("A"))
        return base
    return im.convert("RGB")


def _prep_mode(im: Image.Image, fmt: str):
    if fmt == "JPEG":
        return _flatten(im)
    if fmt == "BMP":
        return im.convert("RGBA") if _has_alpha(im) else im.convert("RGB")
    if fmt == "GIF":
        return im if im.mode == "P" else im.convert("RGBA")
    if fmt in ("PNG", "WEBP", "ICO", "TIFF"):
        if im.mode in ("RGB", "RGBA", "L", "LA"):
            return im
        if im.mode in ("I;16", "I;16B", "I;16L", "I") and fmt in ("PNG", "TIFF"):
            return im
        return im.convert("RGBA") if _has_alpha(im) else im.convert("RGB")
    return im


def save_image(frames, durations, loop, exif, icc, dest: Path, s: Settings):
    fmt, _ = OUTPUT_FORMATS[s.out_format]
    keep = not s.strip_metadata
    exif_bytes = exif.tobytes() if (keep and exif is not None) else None
    q = max(1, min(100, int(s.quality)))
    kw = {}
    if fmt == "JPEG":
        kw = dict(quality=q, optimize=True, subsampling=0 if q >= 90 else 2)
    elif fmt == "WEBP":
        kw = dict(quality=q, method=4, lossless=(q >= 100))
    elif fmt == "PNG":
        kw = dict(optimize=False, compress_level=6)
    elif fmt == "TIFF":
        kw = dict(compression="tiff_lzw")
    if exif_bytes and fmt in ("JPEG", "WEBP", "PNG"):
        kw["exif"] = exif_bytes
    if keep and exif is not None and fmt == "TIFF":
        # TIFF stores camera details as plain tags (make, model, date, artist...)
        kw["tiffinfo"] = {t: exif[t] for t in _BASE_TAGS if t in exif}
    if icc and fmt in ("JPEG", "WEBP", "PNG", "TIFF"):
        kw["icc_profile"] = icc

    frames = [_prep_mode(f, fmt) for f in frames]
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".efimg_", suffix=dest.suffix, dir=str(dest.parent))
    os.close(fd)
    try:
        if fmt == "ICO":
            im = frames[0].convert("RGBA")
            side = max(im.size)
            sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
            sizes = [z for z in (16, 24, 32, 48, 64, 128, 256) if z <= side] or [side]
            if side > 256:
                sq = sq.resize((256, 256), Image.LANCZOS)
            sq.save(tmp, format="ICO", sizes=[(z, z) for z in sizes])
        elif len(frames) > 1 and fmt in ("GIF", "WEBP"):
            extra = dict(save_all=True, append_images=frames[1:], loop=loop or 0,
                         duration=durations or 100)
            if fmt == "GIF":
                extra["disposal"] = 2
            frames[0].save(tmp, format=fmt, **kw, **extra)
        else:
            try:
                frames[0].save(tmp, format=fmt, **kw)
            except Exception:
                if "exif" not in kw and "tiffinfo" not in kw:
                    raise
                kw.pop("exif", None)
                kw.pop("tiffinfo", None)  # unusual metadata the writer can't handle: save without it
                frames[0].save(tmp, format=fmt, **kw)
        os.replace(tmp, dest)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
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


def numbered(dest: Path) -> Path:
    i = 1
    while True:
        cand = dest.with_name(f"{dest.stem} ({i}){dest.suffix}")
        if not cand.exists():
            return cand
        i += 1


def convert_one(src: Path, dest: Path, s: Settings):
    frames, durs, loop, exif, icc = _load(src)
    w, h = frames[0].size
    size = target_size(w, h, s)
    frames = [_resize(f, size) for f in frames]
    save_image(frames, durs, loop, exif, icc, dest, s)
    return size
