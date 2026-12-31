"""Colour themes and palettes for the .c cards."""
import colorsys
import io

from PIL import Image

# Core maximalist palettes — one distinct visual identity per `.c` subcommand
THEMES = {
    'active': {
        'bg_top': (6, 8, 22), 'bg_bot': (22, 7, 42),
        'primary': (0, 246, 255), 'secondary': (255, 48, 148), 'accent': (174, 255, 64),
        'grid': (0, 246, 255), 'tag': 'LEADERBOARD',
    },
    'inactive': {
        'bg_top': (18, 5, 16), 'bg_bot': (8, 9, 26),
        'primary': (255, 66, 102), 'secondary': (255, 200, 24), 'accent': (0, 232, 255),
        'grid': (255, 66, 102), 'tag': 'SILENT RADAR',
    },
    'report': {
        'bg_top': (5, 10, 28), 'bg_bot': (10, 26, 48),
        'primary': (0, 224, 255), 'secondary': (255, 214, 48), 'accent': (104, 255, 186),
        'grid': (0, 224, 255), 'tag': 'DAILY PULSE',
    },
    'growth': {
        'bg_top': (4, 15, 20), 'bg_bot': (7, 30, 30),
        'primary': (46, 255, 174), 'secondary': (0, 212, 255), 'accent': (255, 228, 68),
        'grid': (46, 255, 174), 'tag': 'MEMBER GROWTH',
    },
    'sticker': {
        'bg_top': (20, 5, 32), 'bg_bot': (9, 10, 34),
        'primary': (255, 62, 184), 'secondary': (152, 98, 255), 'accent': (0, 245, 255),
        'grid': (255, 62, 184), 'tag': 'TOP STICKERS',
    },
    'emoji': {
        'bg_top': (18, 11, 5), 'bg_bot': (28, 7, 38),
        'primary': (255, 210, 12), 'secondary': (198, 76, 255), 'accent': (0, 245, 255),
        'grid': (255, 210, 12), 'tag': 'TOP EMOJI',
    },
    'today': {
        'bg_top': (7, 7, 24), 'bg_bot': (24, 7, 42),
        'primary': (0, 245, 255), 'secondary': (255, 64, 168), 'accent': (255, 212, 54),
        'grid': (180, 96, 255), 'tag': '24H ACTIVITY',
    },
    'ask': {
        'bg_top': (5, 7, 20), 'bg_bot': (24, 5, 42),
        'primary': (0, 255, 240), 'secondary': (255, 36, 152), 'accent': (255, 216, 18),
        'grid': (0, 255, 240), 'tag': 'VISUAL BRIEF',
    },
    'details': {
        'bg_top': (6, 8, 24), 'bg_bot': (26, 8, 42),
        'primary': (0, 246, 255), 'secondary': (255, 44, 156), 'accent': (255, 210, 62),
        'grid': (0, 246, 255), 'tag': 'PROFILE DOSSIER',
    },
    'sum': {
        'bg_top': (6, 10, 26), 'bg_bot': (24, 9, 44),
        'primary': (0, 242, 255), 'secondary': (255, 76, 178), 'accent': (98, 255, 190),
        'grid': (0, 242, 255), 'tag': 'CHAT RECAP',
    },
}


# Fresh profile-inspired & premium template presets selectable via `.c details <template>` / `.c sum <template>`
PROFILE_TEMPLATES = {
    'obsidian': {
        'name': 'OBSIDIAN GOLD',
        'bg_top': (10, 10, 14), 'bg_bot': (24, 18, 12),
        'primary': (244, 198, 104), 'secondary': (255, 232, 182), 'accent': (146, 184, 255),
        'grid': (244, 198, 104), 'panel': (16, 15, 20, 228), 'panel_alt': (22, 20, 26, 235),
        'text': (252, 249, 242), 'muted': (176, 166, 148), 'dark': (12, 10, 10),
    },
    'aurora': {
        'name': 'AURORA',
        'bg_top': (4, 14, 22), 'bg_bot': (18, 8, 36),
        'primary': (64, 245, 198), 'secondary': (138, 114, 255), 'accent': (0, 210, 255),
        'grid': (64, 245, 198), 'panel': (8, 18, 28, 226), 'panel_alt': (12, 22, 38, 234),
        'text': (238, 252, 248), 'muted': (142, 184, 188), 'dark': (6, 14, 20),
    },
    'crimson': {
        'name': 'VELVET CRIMSON',
        'bg_top': (18, 6, 14), 'bg_bot': (36, 10, 22),
        'primary': (255, 86, 118), 'secondary': (255, 186, 92), 'accent': (214, 118, 255),
        'grid': (255, 86, 118), 'panel': (22, 10, 18, 228), 'panel_alt': (30, 14, 24, 236),
        'text': (255, 242, 244), 'muted': (194, 150, 164), 'dark': (16, 6, 12),
    },
    'neon': {
        'name': 'CYBER NEON',
        'bg_top': (5, 8, 24), 'bg_bot': (26, 6, 44),
        'primary': (0, 246, 255), 'secondary': (255, 42, 152), 'accent': (255, 214, 16),
        'grid': (0, 246, 255), 'panel': (8, 12, 28, 226), 'panel_alt': (15, 16, 38, 234),
        'text': (242, 247, 255), 'muted': (148, 162, 202), 'dark': (8, 10, 22),
    },
    'arctic': {
        'name': 'ARCTIC GLASS',
        'bg_top': (8, 18, 32), 'bg_bot': (14, 34, 54),
        'primary': (120, 228, 255), 'secondary': (220, 244, 255), 'accent': (112, 168, 255),
        'grid': (120, 228, 255), 'panel': (10, 24, 42, 222), 'panel_alt': (16, 34, 58, 232),
        'text': (245, 251, 255), 'muted': (158, 190, 218), 'dark': (8, 18, 30),
    },
    'ember': {
        'name': 'SOLAR EMBER',
        'bg_top': (18, 8, 6), 'bg_bot': (36, 12, 24),
        'primary': (255, 138, 56), 'secondary': (255, 216, 72), 'accent': (255, 68, 122),
        'grid': (255, 138, 56), 'panel': (24, 12, 12, 228), 'panel_alt': (34, 16, 20, 235),
        'text': (255, 246, 238), 'muted': (204, 164, 146), 'dark': (16, 8, 8),
    },
}


# Personality-matched fallback palettes when a user has no avatar photo
PERSONALITY_PALETTES = {
    'Night owl':         ('aurora', (158, 118, 255), (0, 224, 255), (255, 208, 104)),
    'Sticker fiend':     ('neon',   (255, 72, 188),  (148, 102, 255), (0, 244, 255)),
    'Curious mind':      ('aurora', (0, 236, 255),   (86, 255, 178), (255, 214, 96)),
    'Hype beast':        ('crimson',(255, 78, 108),  (255, 198, 66), (255, 122, 214)),
    'Link dropper':      ('neon',   (64, 196, 255),  (164, 108, 255), (46, 255, 174)),
    'Playful soul':      ('crimson',(255, 112, 184), (255, 214, 86), (86, 244, 255)),
    'Storyteller':       ('obsidian',(244, 198, 104),(186, 138, 255), (96, 224, 255)),
    'Blunt talker':      ('neon',   (0, 248, 218),   (255, 92, 132), (242, 247, 255)),
    'Conversationalist': ('aurora', (64, 245, 198),  (255, 186, 98), (132, 148, 255)),
    'Steady chatter':    ('neon',   (0, 238, 255),   (255, 68, 162), (255, 212, 72)),
}


PANEL_FILL = (8, 12, 26, 224)


PANEL_ALT = (14, 17, 36, 234)


TEXT = (242, 247, 255)


MUTED = (148, 162, 202)


DARK = (8, 10, 20)


NEON_SEQ = (
    (0, 246, 255),    # electric cyan
    (255, 48, 148),   # hot magenta
    (255, 214, 16),   # cyber gold
    (46, 255, 174),   # neon mint
    (168, 96, 255),   # ultra violet
    (255, 118, 56),   # laser orange
)


def lerp_color(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _hsv_rgb(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, max(0.0, min(1.0, s)), max(0.0, min(1.0, v)))
    return (round(r * 255), round(g * 255), round(b * 255))


def palette_from_image(raw, personality=''):
    """Extract a rich, high-contrast profile-inspired palette from an avatar image.
    Falls back cleanly to a curated personality-matched palette when unavailable."""
    if raw:
        try:
            img = Image.open(io.BytesIO(raw)).convert('RGB').resize((48, 48), Image.Resampling.BILINEAR)
            pixels = list(img.get_flattened_data())
            # Bucket hues into 12 bins weighted by saturation & mid-brightness
            bins = [0.0] * 12
            hue_sums = [0.0] * 12
            for r, g, b in pixels:
                h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                if s < 0.16 or v < 0.16:
                    continue
                weight = (s ** 1.3) * (0.4 + 0.6 * v)
                idx = int(h * 12) % 12
                bins[idx] += weight
                hue_sums[idx] += h * weight
            if max(bins) > 2.5:
                top_idx = max(range(12), key=lambda i: bins[i])
                h1 = hue_sums[top_idx] / bins[top_idx]
                # Pick a distinct secondary hue (at least 2 bins away) or triadic complement
                other_bins = [i for i in range(12) if min((i - top_idx) % 12, (top_idx - i) % 12) >= 2]
                best_other = max(other_bins, key=lambda i: bins[i])
                h2 = (hue_sums[best_other] / bins[best_other]) if bins[best_other] > 1.2 else (h1 + 0.42) % 1.0
                h3 = (h1 + 0.14) % 1.0
                return {
                    'name': 'PROFILE AURA',
                    'bg_top': _hsv_rgb(h1, 0.72, 0.10),
                    'bg_bot': _hsv_rgb(h2, 0.76, 0.16),
                    'primary': _hsv_rgb(h1, 0.80, 1.0),
                    'secondary': _hsv_rgb(h2, 0.76, 1.0),
                    'accent': _hsv_rgb(h3, 0.72, 1.0),
                    'grid': _hsv_rgb(h1, 0.70, 0.95),
                    'panel': _hsv_rgb(h1, 0.60, 0.11) + (226,),
                    'panel_alt': _hsv_rgb(h2, 0.56, 0.14) + (234,),
                    'text': (246, 248, 255),
                    'muted': _hsv_rgb(h1, 0.24, 0.78),
                    'dark': _hsv_rgb(h1, 0.68, 0.08),
                }
        except Exception:
            pass
    base_key, p, s, a = PERSONALITY_PALETTES.get(personality, PERSONALITY_PALETTES['Steady chatter'])
    base = dict(PROFILE_TEMPLATES[base_key])
    base.update(primary=p, secondary=s, accent=a, grid=p, name=f'{personality or "PROFILE"} AURA'.upper())
    return base
