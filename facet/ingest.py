"""Turns files into searchable pieces.

photo   the picture itself, plus any text read off it (OCR)
audio   speech transcribed by Whisper, in stretches of about half a minute, with times
video   key frames (a new one when the picture changes) plus the speech in its sound track
pdf     passages of each page; pages that are mostly pictures are also kept as pictures; scanned pages are read by OCR
text    passages of .txt and .md notes
"""
import re
import threading
import time
from pathlib import Path

import numpy as np

from . import config, models

IMAGE = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif'}
AUDIO = {'.mp3', '.m4a', '.wav', '.ogg', '.flac', '.aac', '.opus'}
VIDEO = {'.mp4', '.mov', '.webm', '.mkv', '.m4v'}
DOC = {'.pdf'}
NOTE = {'.txt', '.md'}


def kind_of(path):
    ext = Path(path).suffix.lower()
    for kind, exts in (('image', IMAGE), ('audio', AUDIO), ('video', VIDEO), ('doc', DOC), ('note', NOTE)):
        if ext in exts:
            return kind
    return None


def thumbs_dir():
    path = config.home() / 'thumbs'
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_thumb(image, name, longest=480):
    im = image.convert('RGB').copy()
    im.thumbnail((longest, longest))
    im.save(thumbs_dir() / f'{name}.jpg', 'JPEG', quality=80)


# text
_SENT = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"“(])')


# symbol-font glyphs and control characters PDFs leave behind; some of them are bullets
_PUA = re.compile('[-�\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]')


def clean(text):
    text = text.replace('', '•').replace('\x87', '•').replace('­', '').replace('\r', '')
    text = _PUA.sub(' ', text)
    text = re.sub(r'-\n(?=[a-z])', '', text)       # words broken over lines
    text = re.sub(r'[ \t]*\n[ \t]*', '\n', text)
    text = re.sub(r'(?<![.!?:\n])\n(?!\n)', ' ', text)  # lines inside a paragraph
    text = re.sub(r'[ \t]{2,}', ' ', text)
    return text.strip()


def chunks(text, size=110, overlap=1):
    """Passages of about `size` words, cut at sentence ends, each repeating the last sentence of the one before."""
    sentences = [s.strip() for para in clean(text).split('\n') for s in _SENT.split(para) if s.strip()]
    out, cur, words = [], [], 0
    for s in sentences:
        n = len(s.split())
        if cur and words + n > size:
            out.append(' '.join(cur))
            cur = cur[-overlap:] if overlap else []
            words = sum(len(x.split()) for x in cur)
        cur.append(s)
        words += n
    if cur and (not out or words > len(' '.join(cur[:overlap]).split())):
        out.append(' '.join(cur))
    return [c for c in out if len(c.split()) >= 4]


def speech_chunks(segments, seconds=40, max_words=95):
    """Joins Whisper's short segments into stretches of speech that keep their start and end times."""
    out, cur = [], []
    for seg in segments:
        if cur and (seg[1] - cur[0][0] > seconds or sum(len(s[2].split()) for s in cur) + len(seg[2].split()) > max_words):
            out.append((cur[0][0], cur[-1][1], ' '.join(s[2] for s in cur)))
            cur = cur[-1:] if len(cur) > 2 else []
        cur.append(seg)
    if cur:
        out.append((cur[0][0], cur[-1][1], ' '.join(s[2] for s in cur)))
    return out


def peaks(samples, n=160):
    if samples is None or not len(samples):
        return []
    buckets = np.array_split(np.abs(samples), n)
    p = np.array([b.max() if len(b) else 0 for b in buckets])
    return [round(float(x), 3) for x in p / max(p.max(), 1e-6)]


# extractors: each returns (pieces, info). A piece is a dict: kind, source, text, page, start, end, image (PIL or None)
def from_image(path):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(path)).convert('RGB')
    pieces = [{'kind': 'image', 'source': 'photo', 'image': im}]
    lines = models.read_text(im)
    text = ' '.join(lines)
    if len(text.split()) >= 3:
        pieces.append({'kind': 'text', 'source': 'ocr', 'text': text[:2000]})
    return pieces, {'width': im.width, 'height': im.height, 'ocr_words': len(text.split()) if len(text.split()) >= 3 else 0, 'thumb': im}


def decode_audio(path):
    from faster_whisper.audio import decode_audio as dec
    return dec(str(path), sampling_rate=16000)


def from_audio(path):
    samples = decode_audio(path)
    segments, duration = models.transcribe(samples)
    pieces = [{'kind': 'text', 'source': 'speech', 'text': t, 'start': a, 'end': b} for a, b, t in speech_chunks(segments)]
    spoken = sum(b - a for a, b, _ in segments)
    return pieces, {'duration': round(len(samples) / 16000, 2), 'speech_seconds': round(spoken, 1),
                    'words': sum(len(t.split()) for _, _, t in segments), 'peaks': peaks(samples)}


def key_frames(path, every=1.0, max_frames=40, min_gap=2.0, force_gap=10.0):
    """Frames where the picture changes, sampled about once a second. Returns [(seconds, PIL image)]."""
    import av
    kept, last_hist, last_t, next_t = [], None, -1e9, 0.0
    with av.open(str(path)) as c:
        vs = c.streams.video[0]
        vs.thread_type = 'AUTO'
        for frame in c.decode(vs):
            t = frame.time or 0.0
            if t < next_t:
                continue
            next_t = t + every
            im = frame.to_image()
            im.thumbnail((448, 448))
            small = np.asarray(im.resize((32, 18)).convert('RGB'), dtype=np.float32) / 255
            hist = small.reshape(-1, 3)
            change = 1.0 if last_hist is None else float(np.abs(hist - last_hist).mean())
            if (change > 0.09 and t - last_t >= min_gap) or t - last_t >= force_gap:
                kept.append((round(t, 2), im))
                last_hist, last_t = hist, t
                if len(kept) >= max_frames:
                    break
    return kept


def from_video(path):
    frames = key_frames(path)
    pieces = []
    for i, (t, im) in enumerate(frames):
        end = frames[i + 1][0] if i + 1 < len(frames) else None
        pieces.append({'kind': 'image', 'source': 'frame', 'image': im, 'start': t, 'end': end})
    seen = set()
    for t, im in frames:  # captions and slides shown on screen
        text = ' '.join(models.read_text(im))
        if len(text.split()) >= 3 and text not in seen:
            seen.add(text)
            pieces.append({'kind': 'text', 'source': 'ocr', 'text': text[:1000], 'start': t})
    info = {'frames': len(frames)}
    try:
        samples = decode_audio(path)
        segments, _ = models.transcribe(samples)
        pieces += [{'kind': 'text', 'source': 'speech', 'text': tx, 'start': a, 'end': b} for a, b, tx in speech_chunks(segments)]
        info.update(speech_seconds=round(sum(b - a for a, b, _ in segments), 1), words=sum(len(t.split()) for _, _, t in segments), peaks=peaks(samples))
    except Exception:
        info.update(speech_seconds=0, words=0)  # no sound track
    import av
    with av.open(str(path)) as c:
        vs = c.streams.video[0]
        info.update(duration=round(float(c.duration / 1e6), 2) if c.duration else (frames[-1][0] if frames else 0),
                    width=vs.codec_context.width, height=vs.codec_context.height)
    if frames:
        info['thumb'] = frames[min(1, len(frames) - 1)][1]
    return pieces, info


def from_pdf(path):
    import fitz
    from PIL import Image
    doc = fitz.open(str(path))
    pieces, info = [], {'pages': doc.page_count, 'title': (doc.metadata or {}).get('title', '') or ''}
    pages_seen = []
    for page in doc:
        n = page.number + 1
        area = page.rect.width * page.rect.height or 1
        pix = page.get_pixmap(matrix=fitz.Matrix(1.25, 1.25), alpha=False)
        render = Image.frombytes('RGB', (pix.width, pix.height), pix.samples)
        text = page.get_text('text')
        source = 'page'
        if len(text.strip()) < 40:  # a scanned page: read it
            text, source = '\n'.join(models.read_text(render)), 'ocr'
        for c in chunks(text):
            pieces.append({'kind': 'text', 'source': source, 'text': c, 'page': n})
        picture = 0.0
        for im in page.get_image_info():
            x0, y0, x1, y1 = im['bbox']
            picture += max(0, x1 - x0) * max(0, y1 - y0)
        if picture / area > 0.15:  # a page that is mostly pictures is also searchable as a picture
            pieces.append({'kind': 'image', 'source': 'page-image', 'image': render, 'page': n})
        pages_seen.append((n, render))
    info['page_thumbs'] = pages_seen
    info['thumb'] = pages_seen[0][1] if pages_seen else None
    if not info['title']:
        first = next((p['text'] for p in pieces if p['kind'] == 'text'), '')
        info['title'] = ' '.join(first.split()[:12])
    return pieces, info


def from_note(path):
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    return [{'kind': 'text', 'source': 'note', 'text': c} for c in chunks(text)], {'words': len(text.split())}


EXTRACT = {'image': from_image, 'audio': from_audio, 'video': from_video, 'doc': from_pdf, 'note': from_note}


class Indexer:
    """Indexes the library folders. Progress is in `state` for the web page to show."""

    def __init__(self, store, spaces=None):
        self.store = store
        self.spaces = spaces or [config.SPACE]
        self.state = {'running': False, 'done': 0, 'total': 0, 'current': '', 'stage': '', 'errors': []}
        self.lock = threading.Lock()
        self.on_change = None

    def scan(self):
        files = []
        for folder in config.library_dirs():
            if folder.exists():
                files += [p for p in sorted(folder.rglob('*')) if p.is_file() and kind_of(p) and not p.name.startswith('.')]
        return files

    def todo(self, force=False):
        files = self.scan()
        present = {str(p) for p in files}
        for item in self.store.items():  # files that were deleted
            if item['path'] not in present and Path(item['path']).parent.exists():
                self.store.remove_item(item['id'])
        need = []
        for p in files:
            st = p.stat()
            old = self.store.item_by_path(p)
            if force or not old or old['status'] != 'ready' or old['size'] != st.st_size or abs((old['mtime'] or 0) - st.st_mtime) > 1:
                need.append(p)
        return need

    def run(self, force=False, files=None, log=print):
        if not self.lock.acquire(blocking=False):
            return False
        try:
            need = files if files is not None else self.todo(force)
            self.state.update(running=True, done=0, total=len(need), current='', errors=[], started=time.time())
            for p in need:
                self.state.update(current=Path(p).name, stage='reading')
                t0 = time.time()
                ok, detail = self.index_file(Path(p))
                self.state['done'] += 1
                log(f"  {'ok ' if ok else 'ERR'} {Path(p).name:60} {detail} ({time.time() - t0:.1f}s)")
                if not ok:
                    self.state['errors'].append(f'{Path(p).name}: {detail}')
            if need and self.on_change:
                self.on_change()
            return True
        finally:
            self.state.update(running=False, current='', stage='', finished=time.time())
            self.lock.release()

    def fill_space(self, name, log=print):
        """Adds vectors in another space for pieces already extracted, without transcribing or reading again."""
        from PIL import Image
        have = {r[0] for r in self.store.db.execute('select piece_id from vectors where space = ?', (name,))}
        items = {i['id']: i for i in self.store.items() if i['status'] == 'ready'}
        todo = [p for p in self.store.pieces() if p['id'] not in have and p['item_id'] in items]
        if not todo:
            return 0
        space = models.Space(name)
        texts = [p for p in todo if p['kind'] == 'text']
        for k in range(0, len(texts), 64):
            batch = texts[k:k + 64]
            self.store.add_vectors(name, [p['id'] for p in batch], space.documents([p['text'] for p in batch]))
        pics = [p for p in todo if p['kind'] == 'image']
        for k in range(0, len(pics), 16):
            batch = pics[k:k + 16]
            ims = []
            for p in batch:
                item = items[p['item_id']]
                if p['source'] == 'photo':
                    from PIL import ImageOps
                    ims.append(ImageOps.exif_transpose(Image.open(item['path'])).convert('RGB'))
                elif p['source'] == 'frame':
                    ims.append(Image.open(thumbs_dir() / f"p{p['id']}.jpg").convert('RGB'))
                else:
                    ims.append(Image.open(thumbs_dir() / f"{item['id']}-page{p['page']}.jpg").convert('RGB'))
            self.store.add_vectors(name, [p['id'] for p in batch], space.images(ims))
        log(f'  {name}: {len(texts)} passages and {len(pics)} pictures added')
        return len(todo)

    def index_file(self, path):
        kind = kind_of(path)
        st = path.stat()
        item_id = self.store.add_item(path, kind, path.name, st.st_size, st.st_mtime)
        try:
            pieces, info = EXTRACT[kind](path)
            self.state['stage'] = 'embedding'
            thumb = info.pop('thumb', None)
            page_thumbs = info.pop('page_thumbs', [])
            if thumb is not None:
                save_thumb(thumb, str(item_id))
            for n, im in page_thumbs:
                save_thumb(im, f'{item_id}-page{n}', longest=640)
            ids = []
            for p in pieces:
                pid = self.store.add_piece(item_id, p['kind'], p['source'], p.get('text', ''), p.get('page'), p.get('start'), p.get('end'))
                ids.append(pid)
                if p['kind'] == 'image' and p['source'] == 'frame':
                    save_thumb(p['image'], f'p{pid}', longest=360)
            for name in self.spaces:
                space = models.Space(name)
                t_idx = [i for i, p in enumerate(pieces) if p['kind'] == 'text']
                i_idx = [i for i, p in enumerate(pieces) if p['kind'] == 'image']
                if t_idx:
                    self.store.add_vectors(name, [ids[i] for i in t_idx], space.documents([pieces[i]['text'] for i in t_idx]))
                if i_idx:
                    self.store.add_vectors(name, [ids[i] for i in i_idx], space.images([pieces[i]['image'] for i in i_idx]))
            info['pieces'] = {'text': sum(p['kind'] == 'text' for p in pieces), 'image': sum(p['kind'] == 'image' for p in pieces)}
            self.store.finish_item(item_id, info)
            return True, f"{info['pieces']['text']} passages, {info['pieces']['image']} pictures"
        except Exception as e:  # one bad file must not stop the rest
            self.store.finish_item(item_id, {}, 'failed', f'{type(e).__name__}: {e}'[:300])
            return False, f'{type(e).__name__}: {e}'[:200]
