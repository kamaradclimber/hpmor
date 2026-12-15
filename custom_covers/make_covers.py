#!/usr/bin/env python3
"""Build Lulu print-ready wrap covers for HPMOR (French 2nd edition).

Geometry follows the current Lulu cover template (see
q6mkpvp-cover-template-1.pdf):
  - trim size: 4.25 x 6.875 in (306 x 495 pt)
  - bleed: 0.125 in (9 pt) on every side
  - spine: 0.06 in + interior page count * 0.002252 in (519 pages -> 1.229 in)
  - total document size: 2*306 + spine + 18 pt wide, 513 pt high

Visual layout is the same as the book 3 cover:
  - starfield background (art/stars.png) across the full bleed page
  - author name (DejaVu Sans, white) top-centre of the front trim panel
  - title lines in "Harry P" font, gold (#A89860)
  - spine number in "Harry P" font, gold, bottom-centre of the spine
  - back-cover art centred on the back trim panel
  - front-cover art centred on the front trim panel, bleeding off the bottom

Usage example:
  python3 make_covers.py --book 5 --pages 366 \
      --title "Harry Potter" --subtitle "et le Dernier Ennemi" \
      --back art/hands.png --front art/grave.png \
      --out hpmor-5-cover.pdf
"""

from __future__ import annotations

import argparse
import io
import os
import zlib

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_HARRY = "/usr/share/fonts/TTF/HarryP-MVZ6w.ttf"
FONT_SANS = "/usr/share/fonts/TTF/DejaVuSans.ttf"
FONT_QUOTE = "/usr/share/fonts/TTF/DejaVuSerif-Italic.ttf"

DPI = 300
PT_PER_PX = 72.0 / DPI
PX = 1.0 / PT_PER_PX  # pixels per pt

GOLD = (168, 152, 96)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)

# --- Lulu template geometry (pt) -------------------------------------------
BLEED = 9.0                  # 0.125 in
TRIM_W = 306.0               # 4.25 in
TRIM_H = 495.0               # 6.875 in
PAGE_H = TRIM_H + 2 * BLEED  # 513.0 pt = 7.125 in

# Lulu spine width: base 0.06 in + page count * 0.002252 in per page
# (366 pages -> 0.884 in; 519 pages -> 1.229 in)
SPINE_BASE_IN = 0.06
SPINE_PER_PAGE_IN = 0.002252

# --- Layout (pt), scaled from the book 3 cover to the 306 pt trim panel ----
S = TRIM_W / 324.0           # 0.944444
Y_SCALE = TRIM_H / 512.64    # 0.965593


def _y(y_old: float) -> float:
    return BLEED + y_old * Y_SCALE


AUTHOR_SIZE = 19.1 * S
AUTHOR_TOP = _y(17.3)

TITLE_SIZE = 78.0 * S
TITLE_TRACKING = 2.02 * S
TITLE_TOP = _y(73.4)
TITLE_MAX_W = 298.0 * S

SUBTITLE_SIZE = 27.3 * S
SUBTITLE_TRACKING = 1.4 * S
SUBTITLE_TOP = _y(153.9)
SUBTITLE_MAX_W = 290.0 * S

NUMBER_SIZE = 57.8 * S
NUMBER_BOTTOM = _y(489.1)

BACK_CENTER_Y = _y(248.4)
BACK_BOX = (200.0 * S, 170.0 * S)  # max width, max height in pt

FRONT_MAX_W = 300.0 * S
FRONT_MAX_H = 303.0 * S

BACK_QUOTE_SIZE = 11.0 * S
BACK_QUOTE_TRACKING = 0.25 * S
BACK_QUOTE_MAX_W = 264.0 * S
BACK_QUOTE_BOTTOM = _y(482.0)
BACK_QUOTE_LINE_GAP = 5.5 * S


def px(pt: float) -> int:
    return int(round(pt * PX))


def render_text(text: str, font_path: str, size_pt: float, fill, tracking_pt: float = 0.0) -> Image.Image:
    """Render text on a transparent image and crop to its ink bounding box."""
    font = ImageFont.truetype(font_path, max(1, px(size_pt)))
    tracking = tracking_pt * PX
    est_w = int(font.getlength(text) + tracking * len(text) + px(size_pt) * 2)
    est_h = int(px(size_pt) * 3)
    img = Image.new("RGBA", (max(est_w, 10), est_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    x = px(size_pt) * 0.5
    base = px(size_pt) * 1.8
    for ch in text:
        draw.text((x, base), ch, font=font, fill=(*fill, 255), anchor="ls")
        x += font.getlength(ch) + tracking
    bbox = img.getbbox()
    assert bbox is not None, f"empty text render: {text!r}"
    return img.crop(bbox)


def text_width_pt(text: str, font_path: str, size_pt: float, tracking_pt: float) -> float:
    img = render_text(text, font_path, size_pt, WHITE, tracking_pt)
    return img.width * PT_PER_PX


def paste_alpha(canvas: Image.Image, img: Image.Image, x: int, y: int) -> None:
    """Alpha-composite RGBA img onto RGB canvas."""
    region = canvas.crop((x, y, x + img.width, y + img.height))
    out = Image.alpha_composite(region.convert("RGBA"), img).convert("RGB")
    canvas.paste(out, (x, y))


def add_text(canvas: Image.Image, img: Image.Image, center_x_pt: float, top_pt: float | None = None,
             bottom_pt: float | None = None) -> None:
    x = px(center_x_pt) - img.width // 2
    if top_pt is not None:
        y = px(top_pt)
    else:
        assert bottom_pt is not None
        y = px(bottom_pt) - img.height
    paste_alpha(canvas, img, x, y)


def fit_art(path: str, max_w_pt: float, max_h_pt: float) -> Image.Image:
    img = Image.open(path).convert("RGBA")
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    scale = min(px(max_w_pt) / img.width, px(max_h_pt) / img.height)
    new_size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
    return img.resize(new_size, Image.LANCZOS)


def save_raster_pdf(img: Image.Image, out_pdf: str, width_pt: float, height_pt: float) -> None:
    """Write a single-page PDF with an exact MediaBox and a full-bleed JPEG image."""
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=95, subsampling=0, optimize=True)
    jpeg = buf.getvalue()

    content = f"q {width_pt:.4f} 0 0 {height_pt:.4f} 0 0 cm /Im0 Do Q\n".encode()
    compressed = zlib.compress(content, 9)

    objs: list[bytes] = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width_pt:.4f} {height_pt:.4f}] "
        f"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>".encode()
    )
    objs.append(
        f"<< /Type /XObject /Subtype /Image /Width {img.width} /Height {img.height} "
        f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode "
        f"/Length {len(jpeg)} >>\nstream\n".encode() + jpeg + b"\nendstream"
    )
    objs.append(
        f"<< /Filter /FlateDecode /Length {len(compressed)} >>\nstream\n".encode()
        + compressed + b"\nendstream"
    )

    out = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    with open(out_pdf, "wb") as f:
        f.write(out)


def wrap_text(text: str, font_path: str, size_pt: float, tracking_pt: float,
              max_w_pt: float) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for word in words:
        candidate = word if not cur else cur + " " + word
        if text_width_pt(candidate, font_path, size_pt, tracking_pt) <= max_w_pt or not cur:
            cur = candidate
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def draw_back_quote(canvas: Image.Image, quote: str) -> None:
    lines = wrap_text(quote, FONT_QUOTE, BACK_QUOTE_SIZE, BACK_QUOTE_TRACKING, BACK_QUOTE_MAX_W)
    rendered = [render_text(line, FONT_QUOTE, BACK_QUOTE_SIZE, GOLD, BACK_QUOTE_TRACKING) for line in lines]
    center_x = BLEED + TRIM_W / 2
    y_bottom_px = px(BACK_QUOTE_BOTTOM)
    gap_px = px(BACK_QUOTE_LINE_GAP)
    # stack from the bottom line upward, bottom-aligned at BACK_QUOTE_BOTTOM
    y = y_bottom_px
    for img in reversed(rendered):
        y -= img.height
        add_text(canvas, img, center_x, top_pt=y * PT_PER_PX)
        y -= gap_px


def build_cover(book: int, pages: int, title: str, subtitle: str, out_pdf: str,
                back_art: str | None = None, front_art: str | None = None,
                preview: str | None = None, stars: str | None = None,
                back_quote: str = "", front_gap: float = 0.0) -> None:
    # round to 1/1000 in, matching Lulu's published cover dimensions
    spine = round(SPINE_BASE_IN + pages * SPINE_PER_PAGE_IN, 3) * 72.0
    width_pt = 2 * TRIM_W + spine + 2 * BLEED
    height_pt = PAGE_H
    width_px = px(width_pt)
    height_px = px(height_pt)

    back_center_x = BLEED + TRIM_W / 2
    spine_center = width_pt / 2
    front_center = BLEED + TRIM_W + spine + TRIM_W / 2

    # background stars (crop centered from the reusable starfield)
    stars_path = stars or os.path.join(HERE, "art", "stars.png")
    bg = Image.open(stars_path).convert("RGB")
    if bg.width < width_px:
        reps = (width_px + bg.width - 1) // bg.width
        bg = Image.fromarray(np.concatenate([np.asarray(bg)] * reps, axis=1))
    if bg.height < height_px:
        reps = (height_px + bg.height - 1) // bg.height
        bg = Image.fromarray(np.concatenate([np.asarray(bg)] * reps, axis=0))
    left = (bg.width - width_px) // 2
    top = (bg.height - height_px) // 2
    canvas = bg.crop((left, top, left + width_px, top + height_px)).copy()

    # back-cover art
    if back_art:
        art = fit_art(back_art, *BACK_BOX)
        x = px(back_center_x) - art.width // 2
        y = px(BACK_CENTER_Y) - art.height // 2
        paste_alpha(canvas, art, x, y)

    # back-cover quote, bottom-aligned and centred on the back trim panel
    if back_quote:
        draw_back_quote(canvas, back_quote)

    # front-cover art, centred on the front trim panel, bleeding off the bottom
    if front_art:
        art = fit_art(front_art, FRONT_MAX_W, FRONT_MAX_H)
        x = px(front_center) - art.width // 2
        y = px(BLEED + TRIM_H - front_gap) - art.height
        paste_alpha(canvas, art, x, y)

    # author
    author = render_text("E. Yudkowsky", FONT_SANS, AUTHOR_SIZE, WHITE)
    add_text(canvas, author, front_center, top_pt=AUTHOR_TOP)

    # title line 1
    size, tracking = TITLE_SIZE, TITLE_TRACKING
    w = text_width_pt(title, FONT_HARRY, size, tracking)
    if w > TITLE_MAX_W:
        k = TITLE_MAX_W / w
        size, tracking = size * k, tracking * k
    title_img = render_text(title, FONT_HARRY, size, GOLD, tracking)
    add_text(canvas, title_img, front_center, top_pt=TITLE_TOP)

    # subtitle
    if subtitle:
        size, tracking = SUBTITLE_SIZE, SUBTITLE_TRACKING
        w = text_width_pt(subtitle, FONT_HARRY, size, tracking)
        if w > SUBTITLE_MAX_W:
            k = SUBTITLE_MAX_W / w
            size, tracking = size * k, tracking * k
        sub_img = render_text(subtitle, FONT_HARRY, size, GOLD, tracking)
        add_text(canvas, sub_img, front_center, top_pt=SUBTITLE_TOP)

    # spine number
    num_img = render_text(str(book), FONT_HARRY, NUMBER_SIZE, GOLD)
    add_text(canvas, num_img, spine_center, bottom_pt=NUMBER_BOTTOM)

    save_raster_pdf(canvas, out_pdf, width_pt, height_pt)
    if preview:
        canvas.save(preview)
    print(f"book {book}: {pages} pages -> spine {spine:.3f} pt, page {width_pt:.3f} x {height_pt:.3f} pt "
          f"({width_pt / 72:.4f} x {height_pt / 72:.4f} in), {width_px} x {height_px} px -> {out_pdf}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--book", type=int, required=True)
    p.add_argument("--pages", type=int, required=True, help="interior page count (spine width is derived from it)")
    p.add_argument("--title", required=True, help="first title line (in 'Harry P' font)")
    p.add_argument("--subtitle", default="", help="second title line")
    p.add_argument("--back", dest="back_art", help="back-cover artwork (transparent PNG)")
    p.add_argument("--back-quote", default="", help="quote rendered at the bottom of the back panel")
    p.add_argument("--front", dest="front_art", help="front-cover artwork (transparent PNG)")
    p.add_argument("--out", required=True, help="output PDF path")
    p.add_argument("--preview", help="optional preview PNG path")
    p.add_argument("--stars", help="override starfield image")
    p.add_argument("--front-gap", type=float, default=0.0, help="gap (pt) between front art bottom and trim bottom")
    a = p.parse_args()
    build_cover(a.book, a.pages, a.title, a.subtitle, a.out,
                back_art=a.back_art, front_art=a.front_art, preview=a.preview, stars=a.stars,
                back_quote=a.back_quote, front_gap=a.front_gap)


if __name__ == "__main__":
    main()
