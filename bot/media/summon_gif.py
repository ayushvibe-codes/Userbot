"""Build the .summon animation: the user's profile photo replaces the head of the template.

The template (assets/summon.gif) is small (220x122), so every frame is upscaled first and the
photo is drawn at that higher resolution. The output is an MP4 rather than a GIF because a GIF
is limited to 256 colours, which makes photos look grainy.
"""
import io
import statistics
import subprocess
from PIL import Image, ImageDraw, ImageSequence

SCALE = 4              # template upscale factor
HEAD_PAD = 1.25        # photo diameter = head size x this, so it covers the orange hair
FPS = 10               # the template runs at 100 ms per frame

def head_boxes(frames):
    """Per frame: (cx, cy, size) of the orange hair, in template pixels. Falls back to the median."""
    boxes = []
    for f in frames:
        px = f.convert('RGB').load()
        xs, ys = [], []
        # the head sits in the top-left of the template: x < 160, y < 60
        for y in range(min(f.height, 60)):
            for x in range(min(f.width, 160)):
                r, g, b = px[x, y]
                if r > 120 and r - b > 70 and r > g + 30:
                    xs.append(x)
                    ys.append(y)
        if len(xs) < 40:
            boxes.append(None)
            continue
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        boxes.append(((x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0)))
    known = [b for b in boxes if b]
    median = tuple(statistics.median(col) for col in zip(*known, strict=True)) if known else (100, 31, 38)
    return [b or median for b in boxes]


def circle_photo(avatar_bytes, diameter):
    """The profile photo as a round, anti-aliased RGBA image."""
    with Image.open(io.BytesIO(avatar_bytes)) as raw:
        img = raw.convert('RGBA')
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((diameter, diameter), Image.LANCZOS)
    mask = Image.new('L', (diameter * 4, diameter * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diameter * 4 - 1, diameter * 4 - 1), fill=255)
    img.putalpha(mask.resize((diameter, diameter), Image.LANCZOS))
    return img

def summon_video(avatar_bytes, out_path, template):
    """avatar_bytes: profile photo bytes (download the big size). Writes an MP4 to out_path."""
    with Image.open(template) as src:
        frames = [f.convert('RGBA') for f in ImageSequence.Iterator(src)]
    boxes = head_boxes([f.convert('RGB') for f in frames])
    w, h = frames[0].size[0] * SCALE, frames[0].size[1] * SCALE
    w, h = w - w % 2, h - h % 2            # even sizes for H.264

    ff = subprocess.Popen(
        ['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}',
         '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '17',
         '-preset', 'slow', '-movflags', '+faststart', out_path],
        stdin=subprocess.PIPE)
    try:
        for frame, (cx, cy, size) in zip(frames, boxes, strict=True):
            big = frame.resize((w, h), Image.LANCZOS)
            d = int(size * SCALE * HEAD_PAD)
            photo = circle_photo(avatar_bytes, d)
            big.alpha_composite(photo, (int(cx * SCALE - d / 2), int(cy * SCALE - d / 2)))
            ff.stdin.write(big.convert('RGB').tobytes())
    finally:
        try:
            ff.stdin.close()
        except OSError:
            pass
        if ff.wait() != 0:
            raise RuntimeError('ffmpeg failed to render the summon video')
    return out_path
