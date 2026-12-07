"""Make the sample pictures the self-test converts: the kinds that broke in version 1.0.1.

Usage: python tests/make_samples.py <new folder>
"""
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def make(folder: Path):
    folder.mkdir(parents=True, exist_ok=False)
    grad16 = np.tile(np.linspace(0, 65535, 320, dtype=np.uint16), (240, 1))
    grad8 = (grad16 // 257).astype(np.uint8)
    rgb = Image.merge("RGB", (Image.fromarray(grad8), Image.fromarray(grad8).transpose(Image.Transpose.FLIP_LEFT_RIGHT),
                              Image.new("L", (320, 240), 90)))
    rgb.save(folder / "photo.jpg", quality=90)
    Image.fromarray(grad16).save(folder / "grey-16-bit.png")                    # came out white
    rgb.convert("CMYK").save(folder / "print-cmyk.jpg")                          # wrong colour profile
    logo = rgb.convert("RGBA")
    logo.putalpha(Image.fromarray(grad8))
    logo.save(folder / "logo-transparent.png")
    frames = [Image.new("RGB", (120, 80), c) for c in ((200, 40, 40), (40, 160, 40), (40, 40, 200))]
    frames[0].save(folder / "animated.gif", save_all=True, append_images=frames[1:], duration=120, loop=0)
    frames[0].save(folder / "pages.tiff", save_all=True, append_images=frames[1:])   # lost pages 2 and 3
    Image.fromarray(np.linspace(0.0, 1.0, 320 * 240, dtype=np.float32).reshape(240, 320)).save(folder / "float.tif")
    # Stored on its side with EXIF orientation 6 and a red corner at the stored top left: once turned upright
    # (240 x 320) the red corner is at the top right. The self-test decodes it through Windows' own decoder.
    side = Image.new("RGB", (320, 240), (30, 60, 160))
    side.paste((220, 30, 30), (0, 0, 80, 60))
    exif = Image.Exif()
    exif[0x0112] = 6
    side.save(folder / "rotated-6.jpg", quality=92, exif=exif.tobytes())
    # A real HEIC photo, made once outside the app (see tests/data/README.md): Windows decodes it, or, where
    # its HEIF and HEVC extensions are missing (GitHub's Windows Server), the self-test lists it as skipped.
    shutil.copyfile(Path(__file__).resolve().parent / "data" / "sample.heic", folder / "phone.heic")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python tests/make_samples.py <new folder>")
    make(Path(sys.argv[1]))
