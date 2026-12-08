"""Saves real results from the app as examples for the landing page's "Try it" panel, so it works on a static host.
Each example is one search run through Facet as it is; results are not edited. Writes facet/web/examples/.
    python tools/make_examples.py"""
import json
import shutil
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from facet import models  # noqa: E402
from facet.answer import local_answer  # noqa: E402
from facet.ingest import thumbs_dir  # noqa: E402
from facet.search import Index, clock  # noqa: E402
from facet.store import Store  # noqa: E402

OUT = ROOT / 'facet' / 'web' / 'examples'
NEBULA = ROOT / 'eval' / 'query-images' / 'most-detailed-image-of-the-crab-nebula-pia03606.jpg'
VOICE = ROOT / 'tools' / 'demo-question.wav'

EXAMPLES = [
    {'id': 'storm', 'how': 'typed', 'text': 'swirling storm clouds', 'label': 'Describe a photo',
     'note': 'Result 3 is a nebula, not a storm: swirling clouds of gas look a lot like swirling clouds of water. '
             'Facet searches by what pictures look like, so it can be fooled the way a person can.'},
    {'id': 'mars', 'how': 'spoken', 'voice': VOICE, 'answer': True, 'label': 'Ask out loud'},
    {'id': 'nebula', 'how': 'photo', 'image': NEBULA, 'cross': True, 'label': 'Show a photo'},
    {'id': 'suit', 'how': 'typed', 'text': 'testing spacesuits', 'cross': True, 'label': 'Search a topic'},
]


def pages(info):
    n = info.get('pages') or 0
    return f"{'an' if str(n).startswith('8') or n in (11, 18) else 'a'} {n}-page"


def plain(r, m, item):
    """What a result is, in words anyone understands."""
    info = item['info']
    if m['source'] == 'photo':
        return 'A photo with no caption. Found by what it shows.'
    if m['source'] == 'ocr' and item['kind'] == 'image':
        return 'Facet read the words written in this photo.'
    if m['source'] == 'frame':
        return f"A moment in a {clock(info.get('duration'))} video, at {clock(m['start'])}."
    if m['source'] == 'speech':
        kind = 'video' if item['kind'] == 'video' else 'recording'
        return f"Said at {clock(m['start'])} in a {clock(info.get('duration'))} {kind}."
    if m['source'] == 'page-image':
        return f"A picture on page {m['page']} of {pages(info)} PDF."
    if m['page']:
        return f"Page {m['page']} of {pages(info)} PDF."
    return 'Found in a file.'


def cut_audio(src, start, dest, seconds=25):
    """A short clip from `start`, so the page can play the moment without the whole file."""
    import av
    with av.open(str(src)) as inp, av.open(str(dest), 'w') as out:
        s = inp.streams.audio[0]
        inp.seek(int(max(0, start - 0.5) / s.time_base), stream=s)
        o = out.add_stream('aac', rate=24000, layout='mono')
        o.bit_rate = 48000
        res = av.AudioResampler(format='fltp', layout='mono', rate=24000, frame_size=1024)
        n = 0

        def write(frames):
            nonlocal n
            for f in frames:
                f.pts, f.time_base = n, Fraction(1, 24000)
                n += f.samples
                for p in o.encode(f):
                    out.mux(p)
        for frame in inp.decode(s):
            if frame.time is None or frame.time < start - 0.5:
                continue
            if frame.time > start + seconds:
                break
            write(res.resample(frame))
        write(res.resample(None))
        for p in o.encode(None):
            out.mux(p)


def picture(r, m):
    """The thumbnail file that shows this result."""
    if m['source'] == 'frame':
        return thumbs_dir() / f"p{m['piece']}.jpg"
    if r['kind'] == 'doc':
        return thumbs_dir() / f"{r['id']}-page{m['page'] or 1}.jpg"
    return thumbs_dir() / f"{r['id']}.jpg"


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    store = Store()
    index = Index(store)
    saved = []
    for ex in EXAMPLES:
        image = Image.open(ex['image']).convert('RGB') if ex.get('image') else None
        probes, notes = index.probes(ex.get('text'), image, str(ex['voice']) if ex.get('voice') else None)
        out = index.search(probes=probes, limit=8)
        # the top results in order; for some examples the best file of another kind if it is in the top 8 overall
        picks = out['results'][:3 if ex.get('cross') else 4]
        for b in out['best_by_kind'] if ex.get('cross') else []:
            if len(picks) >= 4:
                break
            if b['rank'] <= 8 and all(p['id'] != b['id'] for p in picks) and all(p['kind'] != b['kind'] for p in picks):
                picks.append(b)
        for r in out['results'][2:]:
            if len(picks) >= 4:
                break
            if all(p['id'] != r['id'] for p in picks):
                picks.append(r)
        picks.sort(key=lambda r: r.get('rank') or (out['results'].index(r) + 1))
        results = []
        for k, r in enumerate(picks):
            m = r['matches'][0]
            item = index.items[r['id']]
            entry = {'kind': r['kind'], 'name': r['name'], 'rank': r.get('rank', out['results'].index(r) + 1 if r in out['results'] else None),
                     'what': plain(r, m, item), 'text': m['text'] if m['kind'] == 'text' else ''}
            pic = picture(r, m)
            if r['kind'] != 'audio' and pic.exists():
                name = f"{ex['id']}-{k}.jpg"
                im = Image.open(pic).convert('RGB')
                im.thumbnail((640, 640))
                im.save(OUT / name, quality=82)
                entry['picture'] = name
            if m['source'] == 'speech':
                clip = f"{ex['id']}-{k}.m4a"
                cut_audio(item['path'], m['start'], OUT / clip)
                entry.update(audio=clip, start=m['start'])
            results.append(entry)
        query = {'how': ex['how'], 'text': ex.get('text') or notes.get('heard', '')}
        if image is not None:
            im = image.copy()
            im.thumbnail((480, 480))
            im.save(OUT / f"{ex['id']}-query.jpg", quality=82)
            query['picture'] = f"{ex['id']}-query.jpg"
        if ex.get('voice'):
            shutil.copyfile(ex['voice'], OUT / f"{ex['id']}-question.wav")
            query['audio'] = f"{ex['id']}-question.wav"
        record = {'id': ex['id'], 'label': ex['label'], 'note': ex.get('note', ''), 'query': query, 'results': results}
        if ex.get('answer'):
            a = local_answer(index, query['text'])
            record['answer'] = [line for line in a['answer'].split('\n\n') if line.startswith('“')][:2]
        saved.append(record)
        print(ex['id'], '|', query['text'] or 'photo', '->', ', '.join(f"{r['kind']}:{r['name']}" for r in results))
    (OUT / 'examples.json').write_text(json.dumps(saved, indent=1, ensure_ascii=False), encoding='utf-8')
    models.unload()
    print('saved', OUT, f"{sum(p.stat().st_size for p in OUT.iterdir()) / 1e6:.1f} MB")


if __name__ == '__main__':
    main()
