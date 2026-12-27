"""Sheet geometry."""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Layout:
    per_page: int = 48
    width: int = 2656
    columns: int | None = None
    quality: int = 90

    def __post_init__(self):
        if self.per_page < 1 or self.width < 320 or not 1 <= self.quality <= 100:
            raise ValueError('Require positive per-page, width >= 320 and quality 1–100')
        if self.columns is not None and not 1 <= self.columns <= self.per_page:
            raise ValueError('Columns must be between 1 and per-page')
        if self.thumb_w < 80:
            raise ValueError('Sheet width is too small for this grid')
        if self.width * self.height > 100_000_000 or max(self.width, self.height) > 65000:
            raise ValueError('Sheet exceeds safe image dimensions (100 MP / 65000 px)')

    @property
    def cols(self):
        # Common presets match the documented landscape grids.
        return self.columns or {4: 2, 6: 3, 12: 4, 24: 6, 48: 8, 96: 12}.get(
            self.per_page, max(1, min(self.per_page, round(math.sqrt(self.per_page * 4 / 3)))))

    @property
    def rows(self): return math.ceil(self.per_page / self.cols)
    @property
    def pad(self): return max(6, round(self.width / 440))
    @property
    def label_h(self): return max(20, round(self.width / 130))
    @property
    def header_h(self): return max(42, round(self.width / 63))
    @property
    def cell_w(self): return self.width // self.cols
    @property
    def thumb_w(self): return self.cell_w - 2 * self.pad
    @property
    def thumb_h(self): return self.thumb_w * 3 // 4
    @property
    def cell_h(self): return self.thumb_h + self.label_h + 2 * self.pad
    @property
    def height(self): return self.header_h + self.rows * self.cell_h
