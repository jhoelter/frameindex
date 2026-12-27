"""Pixel decoding. Every function returns an sRGB image that owns its pixels."""
from __future__ import annotations

import gc
import io
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

from frameindex.core.errors import MissingCodecError
from frameindex.core.formats import missing_codec

SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB'))


def _fixed_date(profile: bytes) -> bytes:
    """LittleCMS stamps the current time into the header; pin it so identical sheets are identical bytes."""
    date = b''.join(n.to_bytes(2, 'big') for n in (2000, 1, 1, 0, 0, 0))
    return profile[:24] + date + profile[36:]


ICC = _fixed_date(SRGB.tobytes())


def flatten_rgb(img):
    """Flatten transparency against the contact-sheet background."""
    if 'A' in img.getbands() or 'transparency' in img.info:
        rgba = img.convert('RGBA')
        bg = Image.new('RGBA', rgba.size, '#151515')
        img = Image.alpha_composite(bg, rgba)
    return img.convert('RGB')


def _require(path: Path) -> None:
    if hint := missing_codec(path):
        raise MissingCodecError(hint)


def load_psd(path):
    """Prefer Photoshop's stored composite; approximate layers only as fallback."""
    _require(Path(path))
    from psd_tools import PSDImage  # lazy import for JPEG/RAW-only projects
    psd = PSDImage.open(path)
    warnings = []
    img = None
    if psd.has_preview():
        try:
            img = psd.topil(apply_icc=True)
            if img is None:
                warnings.append('PSD saved composite unavailable')
            else:
                img.load()
        except Exception as exc:
            img = None
            warnings.append(f'PSD saved composite failed: {exc}')
    if img is None:
        warnings.append('PSD layer rendering fallback; may differ from Photoshop. Visual review required.')
        img = psd.composite(ignore_preview=True, apply_icc=True)
        if img is None:
            raise ValueError('PSD has no renderable composite')
        img.load()
    # psd-tools applies the document ICC profile to sRGB when available.
    # Do not apply the original ICC a second time.
    img = flatten_rgb(img)
    del psd
    gc.collect()  # layer trees are cyclic and can hold gigabytes
    return img, warnings


def develop_raw(path: Path, *, half_size: bool | None = None, max_edge: int | None = None) -> Image.Image:
    """Develop with LibRaw. Without ``half_size``, use half resolution only if it still covers ``max_edge``."""
    _require(path)
    import rawpy  # lazy import; JPEG-only projects do not require RAW decoding
    with rawpy.imread(str(path)) as raw:
        if half_size is None:
            half_size = max_edge is not None and max(raw.sizes.iwidth, raw.sizes.iheight) // 2 >= max_edge
        rgb = raw.postprocess(use_camera_wb=True, output_color=rawpy.ColorSpace.sRGB,
                              output_bps=8, half_size=half_size, no_auto_bright=False)
    return Image.fromarray(rgb)


def to_srgb(source: Image.Image) -> tuple[Image.Image, list[str]]:
    """Apply EXIF orientation and the embedded profile."""
    warnings: list[str] = []
    img = ImageOps.exif_transpose(source)
    profile = img.info.get('icc_profile')
    if profile:
        try:
            converted = ImageCms.profileToProfile(img, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                                  SRGB, outputMode='RGB')
            assert converted is not None  # only None for in-place conversion
            img = converted
        except Exception as exc:
            warnings.append(f'ICC conversion failed; RGB fallback: {exc}')
    elif img.mode == 'CMYK':
        warnings.append('Unprofiled CMYK; approximate RGB conversion')
    return flatten_rgb(img), warnings


def load_raster(path: Path) -> tuple[Image.Image, list[str]]:
    with Image.open(path) as source:
        source.seek(0)
        warnings = ['Multiple image frames; used first frame only'] if getattr(source, 'n_frames', 1) > 1 else []
        img, notes = to_srgb(source)
        return img, warnings + notes
