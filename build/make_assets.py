"""Make the files that cannot be typed in: the two fonts, the license texts, the app icon and the logo colors.

Run once from the repository folder:  python build/make_assets.py
- Downloads Fraunces and Inter (SIL Open Font License) and the GNU license texts from fixed GitHub commits,
  and checks each download against its SHA-256, so a changed file is refused.
- Rebuilds app/assets/app.ico from app/assets/icon_512.png with every size Windows uses (16 to 256 px).
- Recolors the EF mask logos to the style sheet's colors: off-white #ece8e1 on the dark looks,
  Light's text color #1d1b18 in Light.
"""
import hashlib
import sys
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
FONTS = "https://raw.githubusercontent.com/google/fonts/4662aa00aa3cbe69de11428b65ead922c2ab9683/ofl/"
SPDX = "https://raw.githubusercontent.com/spdx/license-list-data/cc4fe1ac462bd3ad3c81a07234baf7d9541ee871/text/"
DOWNLOADS = {   # file in the repository: (address, SHA-256)
    "app/assets/fonts/Fraunces-Variable.ttf": (FONTS + "fraunces/Fraunces%5BSOFT%2CWONK%2Copsz%2Cwght%5D.ttf",
                                               "177ff6c0f14e5550a3c624247cd1189611d4eb65d000b14944c63d967958abbb"),
    "app/assets/fonts/Inter-Variable.ttf": (FONTS + "inter/Inter%5Bopsz%2Cwght%5D.ttf",
                                            "29160a80ff49ddcab2c97711247e08b1fab27a484a329ce8b813d820dc559031"),
    "licenses/OFL-1.1-Fraunces.txt": (FONTS + "fraunces/OFL.txt",
                                      "bdf4c22802eaf804f998195871c6b8938aac2ac14b2d78a8bd66a6f1eced833b"),
    "licenses/OFL-1.1-Inter.txt": (FONTS + "inter/OFL.txt",
                                   "5b9321a4298cfeb6b34354164a1c3afc3db114569984c502b9b35d988fd58c57"),
    "licenses/LGPL-3.0.txt": (SPDX + "LGPL-3.0-only.txt",
                              "996af0513df21f7496288951c41428a03c174e9e4a9d63665c57d670f845ccb1"),
    "licenses/GPL-3.0.txt": (SPDX + "GPL-3.0-only.txt",
                             "fb981668c18a279e285fc4d83fba1e836cc84dd4daa73c9697d3cfd2d8aca6e0"),
    "licenses/GPL-2.0.txt": (SPDX + "GPL-2.0-only.txt",
                             "aaf135472f81c5b4a0dca9367e5bb5e9750032b5bebe5442b36e4c0a47430df3"),
    "licenses/LGPL-2.1.txt": (SPDX + "LGPL-2.1-only.txt",
                              "5749785c8bdefafcb5d798270ed0a967036fe2ca63dcedade1627565dfef81d2"),
}
ICO_SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
LOGOS = {"app/assets/logo_header.png": (0xEC, 0xE8, 0xE1), "app/assets/logo_header_dark.png": (0x1D, 0x1B, 0x18)}


def download():
    for rel, (url, sha) in DOWNLOADS.items():
        dest = ROOT / rel
        if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha:
            continue
        with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 - fixed https addresses
            data = r.read()
        if hashlib.sha256(data).hexdigest() != sha:
            sys.exit(f"{rel}: the download does not match its checksum. Nothing was written.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        print(f"Downloaded {rel}")


def icon():
    src = Image.open(ROOT / "app/assets/icon_512.png").convert("RGBA")
    src.save(ROOT / "app/assets/app.ico", sizes=[(z, z) for z in ICO_SIZES])
    print("Made app/assets/app.ico with sizes", ICO_SIZES)


def logos():
    for rel, rgb in LOGOS.items():
        im = Image.open(ROOT / rel).convert("RGBA")
        out = Image.new("RGBA", im.size, rgb + (0,))
        out.putalpha(im.getchannel("A"))       # same shape, new color
        out.save(ROOT / rel, optimize=True)
        print(f"Recolored {rel} to #{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}")


if __name__ == "__main__":
    download()
    icon()
    logos()
