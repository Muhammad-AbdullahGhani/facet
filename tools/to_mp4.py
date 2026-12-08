"""Turns the screencast frames from tools/demo_video.mjs into demo.mp4 (H.264, plays everywhere) and a poster.
Chrome sends a frame only when the screen changes, so each frame is held until the next one's timestamp.
    python tools/to_mp4.py"""
import json
import shutil
from fractions import Fraction
from pathlib import Path

import av
from PIL import Image

SHOTS = Path(__file__).resolve().parents[1] / 'facet' / 'web' / 'shots'
REC = SHOTS / 'rec'


def convert(fps=25):
    frames = json.loads((REC / 'frames.json').read_text())
    t0 = frames[0]['t']
    dest = SHOTS / 'demo.mp4'
    with Image.open(REC / frames[0]['name']) as first:  # closed at once: Windows cannot delete open files
        w, h = first.width // 2 * 2, first.height // 2 * 2
    with av.open(str(dest), 'w', options={'movflags': '+faststart'}) as out:
        ov = out.add_stream('libx264', rate=fps)
        ov.width, ov.height, ov.pix_fmt = w, h, 'yuv420p'
        ov.time_base = Fraction(1, fps)
        ov.options = {'crf': '27', 'preset': 'slow'}
        n = 0
        end = frames[-1]['t'] - t0 + 0.5
        k = 0
        while n / fps < end:
            t = n / fps
            while k + 1 < len(frames) and frames[k + 1]['t'] - t0 <= t:
                k += 1
            with Image.open(REC / frames[k]['name']) as src:
                im = src.convert('RGB').resize((w, h))
            if n == fps * 4:
                im.save(SHOTS / 'demo-poster.jpg', quality=82)
            f = av.VideoFrame.from_image(im).reformat(format='yuv420p')
            f.pts, f.time_base = n, Fraction(1, fps)
            for p in ov.encode(f):
                out.mux(p)
            n += 1
        for p in ov.encode(None):
            out.mux(p)
    shutil.rmtree(REC)
    print(f'{dest} {dest.stat().st_size / 1e6:.1f} MB, {n / fps:.0f} s, {w}x{h}')


if __name__ == '__main__':
    convert()
