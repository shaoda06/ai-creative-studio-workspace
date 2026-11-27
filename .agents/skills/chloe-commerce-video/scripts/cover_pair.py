"""Reproduce the historical E096 shared-sticker experiment.

The current series workflow uses independently typeset portrait and landscape layouts.

Usage: cover_pair.py style.json portrait.png landscape.png output
Final: append --scale 2 --title-master path/to/approved-title.png
Use adapted plates for previews, then their approved 2x upscales for final output.
Layout arrays are [left / canvas width, top / canvas height, width / canvas width].
"""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def make_title(style):
    colors = style["colors"]
    main_size = 320
    main = ImageFont.truetype(style["main_font"], main_size)
    sub = ImageFont.truetype(style["sub_font"], 112)
    if "sub_weight" in style:
        sub.set_variation_by_name(style["sub_weight"])
    title = style["title"]
    subtitle = style["subtitle"]
    stroke = 19
    box = main.getbbox(title, stroke_width=stroke)
    headline = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]))
    draw = ImageDraw.Draw(headline)
    origin = (-box[0], -box[1])
    draw.text(origin, title, font=main, fill=colors["main"], stroke_width=stroke,
              stroke_fill=colors["outline"])
    draw.text(origin, title, font=main, fill=colors["main"], stroke_width=4,
              stroke_fill=colors["main"])

    box = sub.getbbox(subtitle)
    w, h = box[2] - box[0] + 86, box[3] - box[1] + 42
    strip = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(strip)
    draw.polygon([(8, 6), (w // 3, 1), (2 * w // 3, 4), (w - 7, 1),
                  (w - 2, h // 3), (w - 8, h // 2), (w - 1, h - 5),
                  (w // 2, h - 1), (9, h - 4), (3, 2 * h // 3), (7, h // 2),
                  (1, h // 3)], fill=colors["strip"])
    draw.text((43 - box[0], 21 - box[1]), subtitle, fill=colors["sub"], font=sub)
    group = Image.new("RGBA", (max(headline.width, w), headline.height + 8 + h))
    group.alpha_composite(headline)
    group.alpha_composite(strip, (group.width - w, headline.height + 8))
    return group.rotate(style["angle"], Image.Resampling.BICUBIC, expand=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("style", "vertical", "horizontal", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--scale", choices=[1, 2], type=int, default=1)
    parser.add_argument("--title-master", type=Path, help="approved transparent title PNG")
    args = parser.parse_args()
    style = json.loads(args.style.read_text(encoding="utf-8-sig"))
    if args.scale == 2 and not args.title_master:
        parser.error("Final covers require --title-master from the approved preview.")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.title_master:
        with Image.open(args.title_master) as master:
            title = master.convert("RGBA")
    else:
        for key in ("main_font", "sub_font"):
            style[key] = str((args.style.parent / style[key]).resolve(strict=True))
        title = make_title(style)
        title.save(args.output / "标题母稿.png")
    for layout, path, base in [("vertical", args.vertical, (1080, 1440)),
                               ("horizontal", args.horizontal, (1440, 1080))]:
        size = tuple(i * args.scale for i in base)
        with Image.open(path) as source:
            if args.scale == 2 and source.size != size:
                raise ValueError(f"{layout}: expected a {size} upscaled plate, got {source.size}")
            canvas = ImageOps.fit(source.convert("RGB"), size, Image.Resampling.LANCZOS)
        x, y, width = style[layout]
        width = round(width * size[0])
        sticker = title.resize((width, round(width * title.height / title.width)),
                               Image.Resampling.LANCZOS)
        position = (round(x * size[0]), round(y * size[1]))
        left, top = position
        if not (0 <= left <= size[0] - width and 0 <= top <= size[1] - sticker.height):
            raise ValueError(f"{layout}: title extends outside the canvas")
        canvas.paste(sticker, position, sticker)
        canvas.save(args.output / f"{layout}.png")


if __name__ == "__main__":
    main()
