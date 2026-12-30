"""Draws the Generative Workbench icon (setup/workbench.png and setup/workbench.ico). Needs Pillow:
    pip install pillow   then   python setup/make-icon.py
The mark: a "W" made of a circuit trace with a node at every bend, in the teal-to-violet of the workbench's web pages,
on a dark rounded square. It is original artwork (not taken from any other program)."""
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
S = 1024                                   # drawn big, then scaled down for every size
TEAL, VIOLET = (34, 211, 238), (167, 112, 255)


def gradient(size, left=TEAL, right=VIOLET):
    row = Image.new("RGB", (size, 1))
    for x in range(size):
        t = x / (size - 1)
        row.putpixel((x, 0), tuple(round(a + (b - a) * t) for a, b in zip(left, right)))
    return row.resize((size, size))


def background():
    top, bottom = (14, 20, 44), (6, 9, 22)
    img = Image.new("RGB", (S, S))
    for y in range(S):
        t = y / (S - 1)
        ImageDraw.Draw(img).line([(0, y), (S, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=255)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(img, mask=mask)
    return out, mask


def mark():
    """The W: five points, joined by a trace of constant width, a ring at each point."""
    pts = [(190, 300), (350, 720), (512, 410), (674, 720), (834, 300)]
    trace = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(trace)
    d.line(pts, fill=255, width=74, joint="curve")
    for x, y in pts:
        d.ellipse([x - 37, y - 37, x + 37, y + 37], fill=255)
    rings = Image.new("L", (S, S), 0)
    r = ImageDraw.Draw(rings)
    for x, y in pts:
        r.ellipse([x - 62, y - 62, x + 62, y + 62], fill=255)
        r.ellipse([x - 34, y - 34, x + 34, y + 34], fill=0)
    return trace, rings


def render():
    base, mask = background()
    trace, rings = mark()
    color = gradient(S)
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    glow.paste(color, mask=ImageChops.lighter(trace, rings).filter(ImageFilter.GaussianBlur(34)))
    base = Image.alpha_composite(base, glow)
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    layer.paste(color, mask=trace)
    base = Image.alpha_composite(base, layer)
    ring_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ring_layer.paste(Image.new("RGB", (S, S), (235, 250, 255)), mask=rings)
    base = Image.alpha_composite(base, ring_layer)
    base.putalpha(ImageChops.multiply(base.getchannel("A"), mask))
    return base


if __name__ == "__main__":
    img = render()
    img.resize((512, 512), Image.LANCZOS).save(HERE / "workbench.png")
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(HERE / "workbench.ico", sizes=sizes)
    print("wrote", HERE / "workbench.png", "and", HERE / "workbench.ico")
