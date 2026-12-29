#!/usr/bin/env python3
"""Make the Android app's icon from the 1024 x 1024 logo.

    pip install pillow
    python3 app/tool/make_android_icon.py                       # uses temp/bob-app_logo.png
    python3 app/tool/make_android_icon.py path/to/logo.png

Android 8 and later cut the icon to the phone's own shape (circle, squircle...) from a larger picture, and may slide it a little, so the logo fills
what is normally seen and its edges are carried on outward. Android 13 and later can also show it in one colour to match the wallpaper: for that
there is a plain silhouette. Older Android gets a ready-made rounded square. temp/bob-app_icon_android_preview.png shows the result.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent.parent
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "temp" / "bob-app_logo.png"
RES = ROOT / "app" / "android" / "app" / "src" / "main" / "res"
DENSITY = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}
WHOLE, SEEN = 108, 72                       # Android's icon canvas, and the part of it that is normally seen (dp)

logo = Image.open(SRC).convert("RGB")
if logo.size != (1024, 1024):
    sys.exit(f"{SRC} is {logo.size[0]} x {logo.size[1]}; it should be 1024 x 1024 pixels")


def carried_on(img: Image.Image, pad: int) -> Image.Image:
    """The picture with its edge pixels repeated outward."""
    n = img.width
    out = Image.new(img.mode, (n + 2 * pad, n + 2 * pad))
    for box, size, at in (((0, 0, n, 1), (n, pad), (pad, 0)), ((0, n - 1, n, n), (n, pad), (pad, pad + n)),
                          ((0, 0, 1, n), (pad, n), (0, pad)), ((n - 1, 0, n, n), (pad, n), (pad + n, pad)),
                          ((0, 0, 1, 1), (pad, pad), (0, 0)), ((n - 1, 0, n, 1), (pad, pad), (pad + n, 0)),
                          ((0, n - 1, 1, n), (pad, pad), (0, pad + n)), ((n - 1, n - 1, n, n), (pad, pad), (pad + n, pad + n))):
        out.paste(img.crop(box).resize(size), at)
    out.paste(img, (pad, pad))
    return out


def silhouette(img: Image.Image) -> Image.Image:
    """White, solid where the logo is dark (body and wires), lighter where it is yellow (the motor), clear where it is background."""
    px = []
    for r, g, b in img.getdata():
        if max(r, g, b) < 110:
            px.append(255)
        elif b < 110 and r > 120:
            px.append(150)
        elif max(r, g, b) - min(r, g, b) < 14 and r < 200:
            px.append(255)                  # the grey motor shaft
        else:
            px.append(0)
    alpha = Image.new("L", img.size)
    alpha.putdata(px)
    out = Image.new("RGBA", img.size, (255, 255, 255, 0))
    out.putalpha(alpha)
    return out


pad = round(1024 * (WHOLE - SEEN) / 2 / SEEN)
full = carried_on(logo, pad)
mono = silhouette(full)
mask = Image.new("L", (4096, 4096), 0)
ImageDraw.Draw(mask).rounded_rectangle((0, 0, 4095, 4095), radius=900, fill=255)
rounded = logo.convert("RGBA")
rounded.putalpha(mask.resize((1024, 1024), Image.LANCZOS))

for name, scale in DENSITY.items():
    folder = RES / f"mipmap-{name}"
    folder.mkdir(exist_ok=True)
    big = round(WHOLE * scale)
    full.resize((big, big), Image.LANCZOS).save(folder / "ic_launcher_foreground.png", optimize=True)
    mono.resize((big, big), Image.LANCZOS).save(folder / "ic_launcher_monochrome.png", optimize=True)
    small, inner = round(48 * scale), round(44 * scale)
    old = Image.new("RGBA", (small, small), (0, 0, 0, 0))
    old.paste(rounded.resize((inner, inner), Image.LANCZOS), ((small - inner) // 2,) * 2)
    old.save(folder / "ic_launcher.png", optimize=True)

background = "#%02X%02X%02X" % logo.getpixel((1000, 500))
(RES / "values" / "ic_launcher_background.xml").write_text(
    f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_background">{background}</color>\n</resources>\n')
(RES / "mipmap-anydpi-v26").mkdir(exist_ok=True)
(RES / "mipmap-anydpi-v26" / "ic_launcher.xml").write_text('''<?xml version="1.0" encoding="utf-8"?>
<!-- made by app/tool/make_android_icon.py -->
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@color/ic_launcher_background"/>
    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>
    <monochrome android:drawable="@mipmap/ic_launcher_monochrome"/>
</adaptive-icon>
''')

# what phones will show: a circle, a rounded square, one colour, and the old kind
sheet = Image.new("RGB", (4 * 300, 300), "#8899AA")
seen = full.crop((pad, pad, pad + 1024, pad + 1024))
shapes = []
for radius in (2048, 1200):
    m = Image.new("L", (4096, 4096), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, 4095, 4095), radius=radius, fill=255)
    shapes.append(m.resize((240, 240), Image.LANCZOS))
for i, shape in enumerate(shapes):
    sheet.paste(seen.resize((240, 240), Image.LANCZOS), (30 + 300 * i, 30), shape)
tint = Image.new("RGB", (240, 240), "#D8E2FF")
ink = mono.crop((pad, pad, pad + 1024, pad + 1024)).resize((240, 240), Image.LANCZOS).getchannel("A")
tint.paste(Image.new("RGB", (240, 240), "#1B3A7A"), (0, 0), ink)
sheet.paste(tint, (630, 30), shapes[0])
sheet.paste(rounded.resize((240, 240), Image.LANCZOS), (930, 30), rounded.resize((240, 240), Image.LANCZOS))
sheet.save(ROOT / "temp" / "bob-app_icon_android_preview.png")
print(f"Wrote the icons to {RES.relative_to(ROOT)} (background {background}); preview: temp/bob-app_icon_android_preview.png")
