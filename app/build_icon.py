"""Generate a floating unboxed Jony Ive white-silver-blue abstract orb icon (D:\\Alex\\assets\\alex.ico)."""
import pathlib
from PIL import Image, ImageDraw, ImageFilter

ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)


def make_icon() -> pathlib.Path:
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # Soft luminous electric-blue ambient halo floating on transparent background (NO box)
    halo = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    hd.ellipse((18, 18, size - 18, size - 18), fill=(56, 189, 248, 120))
    hd.ellipse((36, 36, size - 36, size - 36), fill=(37, 99, 235, 160))
    halo = halo.filter(ImageFilter.GaussianBlur(16))
    img.alpha_composite(halo)

    # Brushed silver outer orbital ring
    d = ImageDraw.Draw(img)
    d.ellipse((28, 28, size - 28, size - 28), fill=(248, 250, 252, 245), outline=(203, 213, 225, 255), width=5)

    # Abstract silver + electric-blue orbital arcs
    d.arc((36, 36, size - 36, size - 36), start=200, end=25, fill=(148, 163, 184, 210), width=6)
    d.arc((40, 40, size - 40, size - 40), start=32, end=192, fill=(37, 99, 235, 240), width=8)

    # Luminous white-glass inner sphere
    d.ellipse((62, 62, size - 62, size - 62), fill=(255, 255, 255, 250), outline=(226, 232, 240, 255), width=3)

    # Radiant electric-blue core + Jony Ive specular glass highlight
    core = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cd = ImageDraw.Draw(core)
    cd.ellipse((78, 78, size - 78, size - 78), fill=(37, 99, 235, 220))
    cd.ellipse((90, 86, size - 94, size - 98), fill=(56, 189, 248, 220))
    core = core.filter(ImageFilter.GaussianBlur(5))
    img.alpha_composite(core)

    d = ImageDraw.Draw(img)
    d.ellipse((96, 94, size - 96, size - 98), fill=(56, 189, 248, 235))
    d.ellipse((100, 74, 146, 108), fill=(255, 255, 255, 225))
    d.ellipse((150, 148, 168, 166), fill=(255, 255, 255, 160))

    ico = ASSETS / "mimi.ico"
    png = ASSETS / "mimi-256.png"
    img.save(png)
    img.save(ico, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    img.save(ASSETS / "alex-256.png")
    img.save(ASSETS / "alex.ico", format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    return ico


if __name__ == "__main__":
    print(make_icon())
