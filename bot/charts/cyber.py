"""Shared maximalist visual primitives for all `.c` charts and profile-inspired cards.

Provides curated high-contrast themes, dynamic profile-photo palette extraction,
chamfered glass panels with inner highlight rims, ambient glow blooms, HUD corner brackets,
tactical dot/line grids, gradient bars, sparklines, and photo-safe JPEG export.
"""
from bot.charts.palette import (  # noqa: F401
    DARK,
    MUTED,
    NEON_SEQ,
    PANEL_ALT,
    PANEL_FILL,
    PROFILE_TEMPLATES,
    TEXT,
    THEMES,
    lerp_color,
    palette_from_image,
)
from bot.charts.panels import (  # noqa: F401
    _fast_blur,
    backdrop,
    chamfer_panel,
    chamfer_points,
    glass_panel,
    gradient_bar,
    hazard_strip,
    hud_frame,
    save_photo,
    sparkline_bars,
    tinted_backdrop,
)
from bot.charts.shapes import (  # noqa: F401
    donut_3d,
    extruded_bar_3d,
    extruded_column_3d,
    gauge_arc,
    radar_poly,
    score_ring,
    spline_area,
)
