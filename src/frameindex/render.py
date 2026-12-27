"""Drawing sheets."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

from frameindex.core.digest import sha256

FONTS = ('/System/Library/Fonts/Supplemental/Arial.ttf', '/System/Library/Fonts/Helvetica.ttc', 'DejaVuSans.ttf')


def font(size):
    for name in FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


def font_identity() -> dict:
    """What decides the shape of captions: the font file and the text engine."""
    path = getattr(font(20), 'path', None)
    digest = sha256(Path(path)) if isinstance(path, str) and Path(path).is_file() else 'Pillow default'
    return {'file': digest, 'freetype': features.version('freetype2'),
            'raqm': features.version('raqm')}


def fit(draw, text, ft, width):
    if draw.textlength(text, font=ft) <= width:
        return text
    while text and draw.textlength(text + '…', font=ft) > width:
        text = text[:-1]
    return text + '…' if text else ''


def make_sheet(root, layout, page, pages, total):
    sheet = Image.new('RGB', (layout.width, layout.height), '#151515')
    draw = ImageDraw.Draw(sheet)
    ft = font(max(18, round(layout.width / 147)))
    header = f'{root.name}  |  Contact sheet {page:03d}/{pages:03d}  |  {total} photographs'
    draw.text((2 * layout.pad, layout.header_h // 2),
              fit(draw, header, ft, layout.width - 4 * layout.pad),
              font=ft, fill='#dddddd', anchor='lm')
    return sheet, draw


def place(sheet, draw, layout, img, path, slot):
    col, row = slot % layout.cols, slot // layout.cols
    x = col * layout.cell_w + layout.pad
    y = layout.header_h + row * layout.cell_h + layout.pad
    ft = font(max(12, round(layout.width / 205)))
    if img is not None:
        sheet.paste(img, (x + (layout.thumb_w - img.width) // 2,
                          y + (layout.thumb_h - img.height) // 2))
    else:
        draw.rectangle((x, y, x + layout.thumb_w - 1, y + layout.thumb_h - 1), outline='#ff6666')
        draw.text((x + layout.thumb_w // 2, y + layout.thumb_h // 2),
                  'DECODE FAILED', font=ft, fill='#ff6666', anchor='mm')
    draw.text((x + layout.thumb_w // 2, y + layout.thumb_h + 3),
              fit(draw, path.name, ft, layout.thumb_w), font=ft, fill='#dddddd', anchor='mt')
