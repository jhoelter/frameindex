"""Create a small project of generated images: python examples/make_demo.py FOLDER"""
import colorsys
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def scene(number: int, size: tuple[int, int]) -> Image.Image:
    """An abstract landscape: graded sky, sun and hills."""
    width, height = size
    hue = number * 0.083 % 1

    def colour(shift: float, light: float) -> tuple[int, ...]:
        return tuple(round(c * 255) for c in colorsys.hls_to_rgb((hue + shift) % 1, light, 0.55))
    top, bottom = colour(0, 0.35), colour(0.1, 0.8)
    column = Image.new('RGB', (1, height))
    for y in range(height):
        column.putpixel((0, y), tuple(a + (b - a) * y // height for a, b in zip(top, bottom, strict=True)))
    img = column.resize(size)
    draw = ImageDraw.Draw(img)
    x, y, r = width * (2 + number * 5 % 7) // 10, height * (3 + number % 3) // 10, min(size) // 9
    draw.ellipse((x - r, y - r, x + r, y + r), fill=colour(0.12, 0.92))
    for layer in range(3):
        base, peak = height * (6 + layer) // 10, height * (3 - layer) // 12
        points = [(i * width // 8, base - (number + i * 3 + layer) % 5 * peak // 4) for i in range(9)]
        draw.polygon([(0, height), *points, (width, height)], fill=colour(0.45 + layer * 0.04, 0.38 - layer * 0.1))
    return img


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    root = Path(sys.argv[1]) / 'project'
    if root.exists():
        sys.exit(f'{root} already exists')
    (root / 'Exports').mkdir(parents=True)
    (root / 'Scans').mkdir()
    for number in range(1, 11):
        portrait = number % 4 == 0
        img = scene(number, (800, 1200) if portrait else (1200, 800))
        img.save(root / 'Exports' / f'demo_{number}.jpg', quality=92)
    scene(3, (1200, 800)).save(root / 'Exports' / 'demo_3.png')  # a second version of demo_3
    scene(11, (1200, 900)).save(root / 'Scans' / 'scan_1.tif')
    (root / 'notes.txt').write_text('Ignored by FrameIndex and listed in ignored.csv.\n', encoding='utf-8')
    print(root)


if __name__ == '__main__':
    main()
