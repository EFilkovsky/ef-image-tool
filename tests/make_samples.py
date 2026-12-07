"""Make the sample pictures the self-test converts: the kinds that broke in version 1.0.1.

Usage: python tests/make_samples.py <new folder>
"""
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
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        rgb.save(folder / "phone.heic", quality=80)
    except Exception as e:  # noqa: BLE001 - HEIC samples are optional
        print(f"No HEIC sample: {e}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python tests/make_samples.py <new folder>")
    make(Path(sys.argv[1]))
