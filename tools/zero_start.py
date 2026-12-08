"""Shifts the timestamps of audio files so they start at 0, copying the audio data unchanged.
Clips cut from the middle of a podcast kept the podcast's timestamps (starting at 2:30), so browsers seeked
to the wrong place. python tools/zero_start.py samples/library/audio/*.m4a"""
import os
import sys
from pathlib import Path

import av


def zero_start(path):
    path = Path(path)
    tmp = path.with_suffix('.tmp' + path.suffix)
    with av.open(str(path)) as inp:
        s = inp.streams.audio[0]
        if not s.start_time:
            return False
        with av.open(str(tmp), 'w', format='mp4') as out:
            o = out.add_stream_from_template(s)
            first = None
            for p in inp.demux(s):
                if p.dts is None:
                    continue
                first = p.dts if first is None else first
                p.pts -= first
                p.dts -= first
                p.stream = o
                out.mux(p)
    st = path.stat()
    os.replace(tmp, path)
    os.utime(path, (st.st_atime, st.st_mtime))
    return True


if __name__ == '__main__':
    for f in sys.argv[1:]:
        print(f, 'fixed' if zero_start(f) else 'already starts at 0')
