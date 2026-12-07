# Test pictures

- `sample.heic` – a 64 × 48 HEIC photo with camera details (make, model, dates) and a GPS position at the
  Statue of Liberty, a real public place. The tests use it for the photo-details reader and the missing-codec
  path; the self-test copies it into its samples as `phone.heic`.
- `../../app/assets/heic-check.heic` – a 16 × 16 HEIC with no details. About... decodes it in the background to
  say whether Windows' HEIF and HEVC extensions work on the PC.

Both were made once with pillow-heif 1.9.0 in a throwaway Python environment, outside the app, which never
bundles pillow-heif (Windows decodes HEIC itself). To make them again:

```python
import pillow_heif
from PIL import Image

pillow_heif.register_heif_opener()
g = Image.linear_gradient("L").resize((64, 48))
rgb = Image.merge("RGB", (g, g.transpose(Image.Transpose.FLIP_LEFT_RIGHT), Image.new("L", (64, 48), 90)))
exif = Image.Exif()
exif[0x010F], exif[0x0110], exif[0x0132], exif[0x0112] = "EF Test Camera", "Sample One", "2026:12:06 12:00:00", 1
exif[0x8769] = {0x9003: "2026:12:06 12:00:00"}
exif[0x8825] = {1: "N", 2: (40.0, 41.0, 21.1), 3: "W", 4: (74.0, 2.0, 40.2)}
rgb.save("tests/data/sample.heic", quality=80, exif=exif.tobytes())
Image.new("RGB", (16, 16), (200, 65, 43)).save("app/assets/heic-check.heic", quality=80)
```
