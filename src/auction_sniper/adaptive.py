"""Fit the two measured auction layouts without stretching wide or tall clients."""
from __future__ import annotations

from .layout import Layout, GridCfg

TOP = {"tab_onsale", "btn_filter", "ddl_public_period", "ddl_sort", "btn_refresh",
       "detail_title", "detail_star", "currency"}
BOTTOM = {"detail_unlock_hint", "btn_action", "watch_count", "pager", "esc_hint"}


def aspect_mode(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        raise ValueError("客户区尺寸无效")
    if abs(width - height * 1.6) <= max(2, height * .008):
        return "16x10"
    if abs(width - height * 16 / 9) <= max(2, height * .008):
        return "16x9"
    return "center" if width / height > 16 / 9 else "tall" if width / height < 1.6 else "blend"


def adapt(wide: Layout, tall: Layout, size: tuple[int, int]) -> Layout:
    """The game scales card widths uniformly. Anchor top/bottom controls separately."""
    w, h = size
    mode = aspect_mode(w, h)
    if mode == "16x9":
        return wide
    if mode == "16x10":
        return tall
    width = min(w, round(h * 16 / 9))
    left = (w - width) // 2
    mix = min(1., max(0., (h / width - 9 / 16) / (10 / 16 - 9 / 16)))
    extra = max(0, h - round(width * 10 / 16))
    a, b = width / wide.ref_w, width / tall.ref_w

    def interp(x, y):
        return round((1 - mix) * a * x + mix * b * y)

    def row(v1, v2):
        return [interp(x, y) for x, y in zip(v1, v2)]

    rois = {}
    for key, coords in wide.rois.items():
        x, y, rw, rh = row(coords, tall.rois[key])
        if key == "panel_detail":
            rh += extra
        elif key in BOTTOM:
            y += extra
        elif key not in TOP:
            y += extra // 2
        x = max(0, min(w - 1, left + x))
        y = max(0, min(h - 1, y))
        rois[key] = [x, y, min(w - x, max(1, rw)), min(h - y, max(1, rh))]

    g1, g2 = wide.grid, tall.grid
    grid = None
    if g1 and g2:
        offsets = {key: row(getattr(g1, key), getattr(g2, key))
                   for key in ("name", "price", "lock", "quality")}
        grid = GridCfg(columns=[left+x for x in row(g1.columns, g2.columns)],
                       rows=row(g1.rows, g2.rows), width=interp(g1.width, g2.width),
                       height=interp(g1.height, g2.height), **offsets)
    return Layout(name=f"auto-{mode}", reference_size=size, rois=rois, grid=grid)
