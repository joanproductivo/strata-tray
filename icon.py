"""The tray icon: a coloured disc with an S, one colour per state."""
import os

from PIL import Image, ImageDraw, ImageFont

COLOURS = {"stopped": (120, 120, 128), "loading": (230, 160, 40), "serving": (60, 180, 90),
           "idle": (70, 130, 190), "failed": (200, 60, 60)}


def draw(state, size=64):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = size // 16
    d.ellipse((m, m, size - m, size - m), fill=COLOURS.get(state, COLOURS["stopped"]))
    try:
        font = ImageFont.load_default(size=int(size * 0.62))
        d.text((size / 2, size / 2), "S", fill=(255, 255, 255), font=font, anchor="mm")
    except (TypeError, ValueError, OSError):       # Pillow without FreeType: the small bitmap font
        d.text((size * 0.4, size * 0.35), "S", fill=(255, 255, 255))
    return img


def write_ico(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    draw("serving", 256).save(path, sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
