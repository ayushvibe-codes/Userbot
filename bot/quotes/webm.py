"""Video stickers: runs ffmpeg to build the WebM sticker within Telegram's time and size limits."""
import os
import logging
import asyncio

log = logging.getLogger(__name__)


FFMPEG_BUDGET = 120   # seconds for all attempts of one sticker


FFMPEG_RUN = 60       # seconds for one ffmpeg run
MAX_SECONDS = '2.9'   # Telegram allows 3
SIZE_LIMIT = 256000
# (quality, bitrate cap) from best to smallest. The cap makes the first attempt fit for most clips.
LADDER = ((32, '600k'), (42, '350k'), (52, '200k'), (63, '90k'))


async def run_ffmpeg(args, timeout):
    """Run ffmpeg without blocking the event loop. Returns the return code, or None when it could not run."""
    try:
        proc = await asyncio.create_subprocess_exec('ffmpeg', *args, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.DEVNULL)
    except OSError as e:
        log.error('ffmpeg could not start: %s', e)
        return None
    try:
        await asyncio.wait_for(proc.wait(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        log.warning('ffmpeg stopped after %d seconds', timeout)
        return None
    except asyncio.CancelledError:
        proc.kill()   # .stop: do not leave ffmpeg running after its command was cancelled
        raise
    return proc.returncode


async def make_webm(base, videos, out):
    """Build an animated sticker. Returns True when the file fits the 256 KB sticker limit."""
    inputs = ['-framerate', '30', '-loop', '1', '-i', base]
    chain, last = [], '0:v'
    for i, (x, y, w, h, path, sticker) in enumerate(videos, 1):
        if sticker and not path.endswith('.gif'):
            inputs += ['-c:v', 'libvpx-vp9']
        inputs += ['-stream_loop', '-1', '-i', path]
        chain.append(f'[{i}:v]fps=30,scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},format=rgba[v{i}]')
        chain.append(f'[{last}][v{i}]overlay={x}:{y}:format=auto[o{i}]')
        last = f'o{i}'
    return await encode_sticker(inputs, ';'.join(chain), last, out)


async def encode_sticker(inputs, filters, label, out, pix_fmt='yuva420p'):
    """Encode the filter output `label` as a VP9 sticker. Returns True when it fits the size limit."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + FFMPEG_BUDGET
    for crf, bitrate in LADDER:
        left = deadline - loop.time()
        if left <= 0:
            break
        code = await run_ffmpeg(['-y', *inputs, '-filter_complex', filters, '-map', f'[{label}]',
                                 '-t', MAX_SECONDS, '-an', '-c:v', 'libvpx-vp9', '-pix_fmt', pix_fmt,
                                 '-crf', str(crf), '-b:v', bitrate, '-deadline', 'good', '-cpu-used', '5',
                                 '-row-mt', '1', out], min(FFMPEG_RUN, left))
        if code == 0 and os.path.exists(out) and os.path.getsize(out) <= SIZE_LIMIT:
            return True
    return False
