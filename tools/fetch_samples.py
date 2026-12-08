"""Downloads the sample library: public-domain NASA photos, podcast audio, short videos and report pages.

    python tools/fetch_samples.py            # everything missing
    python tools/fetch_samples.py --only images
    python tools/fetch_samples.py --neutral-names   # then rename photos, recordings and clips

Files go to samples/library/. samples/manifest.json records where each file came from, its NASA title and
the topic it was fetched for. Facet never reads the manifest while indexing: titles and descriptions would
make search too easy. The manifest is used for credits and to build the evaluation set.
Query images for the evaluation (photos that are NOT in the library) go to eval/query-images/.
"""
import argparse
import io
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / 'samples' / 'library'
MANIFEST = ROOT / 'samples' / 'manifest.json'
QUERY_IMAGES = ROOT / 'eval' / 'query-images'
UA = {'User-Agent': 'facet-sample-fetch/1.0'}
API = 'https://images-api.nasa.gov/search?'

# topic -> NASA image searches (query, how many for the library); two extra per topic become query images
IMAGES = {
    'artemis': [('Artemis II SLS rocket launch', 5), ('Orion spacecraft', 3)],
    'iss': [('International Space Station photographed from departing spacecraft', 4), ('space station cupola window', 3)],
    'spacewalk': [('astronaut spacewalk outside station', 6)],
    'lunar-rover': [('Apollo lunar roving vehicle', 4), ('lunar terrain vehicle prototype', 3)],
    'spacesuit': [('spacesuit testing', 4), ('AxEMU spacesuit', 3)],
    'mars': [('Perseverance rover Mars surface', 4), ('Curiosity rover selfie', 2), ('Jezero crater', 2)],
    'mars-habitat': [('CHAPEA habitat', 5)],
    'hubble': [('Hubble nebula', 4), ('Hubble spiral galaxy', 3)],
    'earth': [('hurricane seen from space station', 4), ('city lights at night from space station', 3)],
    'apollo': [('Earthrise Apollo 8', 2), ('Apollo 11 Aldrin lunar surface', 4)],
    'mission-control': [('flight controllers mission control Houston', 5)],
    'roman': [('Nancy Grace Roman Space Telescope', 5)],
}

# podcast episodes: (nasa_id, topic, start second, length in seconds). Speech, so Whisper can transcribe it.
AUDIO = [
    ('Ep417_Artemis_II_The_Crew', 'artemis', 150, 200),
    ('Ep398_Artemis_II_The_Orion_Spacecraft', 'artemis', 150, 200),
    ('Ep405_Building the ISS', 'iss', 150, 200),
    ('Ep385_Commercial_and_International_Lunar_Rovers', 'lunar-rover', 150, 200),
    ('Ep379_Commercial_Lunar_Spacesuits', 'spacesuit', 150, 200),
    ('Ep391_Mars_Is_Hard', 'mars', 150, 200),
    ('Ep411_CHAPEA_2_AudioLog_1', 'mars-habitat', 60, 200),
    ('Ep424_AI_at_NASA', 'ai', 150, 200),
    ('Ep436_The_Moon_Base', 'moon-base', 150, 200),
    ('Ep387_MCC_Eye_of_the_Storm', 'mission-control', 150, 200),
]

# short videos: (search, topic, seconds kept)
VIDEO = [
    ('Artemis II launch', 'artemis', 40),
    ('spacewalk International Space Station', 'spacewalk', 40),
    ('Perseverance rover landing', 'mars', 40),
    ('Earth from space station time lapse', 'earth', 40),
]

# NASA technical reports: (NTRS id, topic, first pages kept)
DOCS = [
    ('20240006096', 'lunar-rover', 8),
    ('20240000686', 'spacesuit', 8),
    ('20220000501', 'mars', 8),
    ('20230016107', 'roman', 8),
    ('20140017805', 'hubble', 8),
    ('20100042411', 'iss', 8),
]
DOC_SEARCHES = [('Orion spacecraft Artemis II mission overview', 'artemis', 8),
                ('CHAPEA Crew Health and Performance Exploration Analog', 'mars-habitat', 8)]


def get(url, tries=3):
    url = urllib.parse.quote(url, safe=':/?&=%~+#,')  # some NASA ids contain spaces
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return r.read()
        except Exception as e:  # network hiccups: try again a little later
            if attempt == tries - 1:
                raise
            print(f'  retry {url[:80]}: {e}')
            time.sleep(2 + attempt * 3)


def search(q, media, size=40):
    data = json.loads(get(API + urllib.parse.urlencode({'q': q, 'media_type': media, 'page_size': size})))
    return data['collection']['items']


def assets(nasa_id, media):
    return json.loads(get(f'https://images-assets.nasa.gov/{media}/{urllib.parse.quote(nasa_id)}/collection.json'))


def slug(text, n=60):
    out = ''.join(c.lower() if c.isalnum() else '-' for c in text)
    while '--' in out:
        out = out.replace('--', '-')
    return out.strip('-')[:n].strip('-')


def load_manifest():
    return json.loads(MANIFEST.read_text(encoding='utf-8')) if MANIFEST.exists() else {}


def save_manifest(m):
    MANIFEST.write_text(json.dumps(dict(sorted(m.items())), indent=1, ensure_ascii=False), encoding='utf-8')


def meta_of(item):
    d = item['data'][0]
    return {'nasa_id': d['nasa_id'], 'title': d.get('title', ''), 'description': (d.get('description') or '')[:1500],
            'date': d.get('date_created', '')[:10], 'center': d.get('center', ''), 'credit': d.get('photographer') or d.get('secondary_creator') or 'NASA'}


def save_jpeg(raw, path, longest=1024):
    from PIL import Image
    im = Image.open(io.BytesIO(raw)).convert('RGB')
    im.thumbnail((longest, longest))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, 'JPEG', quality=84, optimize=True)


def fetch_images(man):
    taken = {v['nasa_id'] for v in man.values() if 'nasa_id' in v}
    for topic, searches in IMAGES.items():
        extra = 0
        for q, want in searches:
            got = 0
            for item in search(q, 'image'):
                m = meta_of(item)
                if m['nasa_id'] in taken:
                    continue
                to_query = got >= want
                if to_query and extra >= 2:
                    break
                try:
                    links = [u for u in assets(m['nasa_id'], 'image') if u.lower().endswith(('.jpg', '.jpeg', '.png'))]
                    pick = next((u for u in links if '~medium' in u), None) or next((u for u in links if '~large' in u), None) \
                        or next((u for u in links if '~orig' in u), None)
                    if not pick:
                        continue
                    raw = get(pick.replace('http://', 'https://'))
                except Exception as e:
                    print('  skip', m['nasa_id'], e)
                    continue
                name = f"{slug(m['title'] or m['nasa_id'], 50)}-{slug(m['nasa_id'], 20)}.jpg"
                path = (QUERY_IMAGES if to_query else LIB / 'images') / name
                save_jpeg(raw, path)
                key = str(path.relative_to(ROOT)).replace('\\', '/')
                man[key] = {**m, 'topic': topic, 'search': q, 'source': pick, 'kind': 'query-image' if to_query else 'image'}
                taken.add(m['nasa_id'])
                if to_query:
                    extra += 1
                else:
                    got += 1
                print(f'  {topic:15} {key}')
                if got >= want and extra >= 2:
                    break
            save_manifest(man)


def cut_audio(src, dest, start, length):
    """Keeps `length` seconds from `start` as mono 64 kbit/s AAC (.m4a). PyAV streams the remote file."""
    import av
    from fractions import Fraction
    dest.parent.mkdir(parents=True, exist_ok=True)
    with av.open(src, options={'user_agent': UA['User-Agent']}) as inp, av.open(str(dest), 'w') as out:
        s = inp.streams.audio[0]
        inp.seek(int(start / s.time_base), stream=s)
        o = out.add_stream('aac', rate=24000, layout='mono')
        o.bit_rate = 64000
        res = av.AudioResampler(format='fltp', layout='mono', rate=24000)
        n = 0  # timestamps start at 0, not at the podcast's own time, or browsers seek to the wrong place

        def write(frames):
            nonlocal n
            for f in frames:
                f.pts, f.time_base = n, Fraction(1, 24000)
                n += f.samples
                for p in o.encode(f):
                    out.mux(p)
        for frame in inp.decode(s):
            if frame.time is None or frame.time < start:
                continue
            if frame.time > start + length:
                break
            write(res.resample(frame))
        write(res.resample(None))
        for p in o.encode(None):
            out.mux(p)


def fetch_audio(man):
    for nasa_id, topic, start, length in AUDIO:
        name = slug(nasa_id) + '.m4a'
        path = LIB / 'audio' / name
        key = str(path.relative_to(ROOT)).replace('\\', '/')
        if path.exists() and key in man:
            continue
        links = assets(nasa_id, 'audio')
        src = next((u for u in links if u.endswith('~64k.m4a')), None) or next(u for u in links if u.endswith('.mp3'))
        src = urllib.parse.quote(src, safe=':/~%')
        item = search(nasa_id.replace('_', ' '), 'audio', 20)
        meta = next((meta_of(i) for i in item if i['data'][0]['nasa_id'] == nasa_id), {'nasa_id': nasa_id, 'title': nasa_id})
        print(f'  {topic:15} {key} ({length}s from {start}s)')
        cut_audio(src, path, start, length)
        # the description is the whole episode's transcript; keep it whole for the evaluation set
        full = next((i['data'][0].get('description', '') for i in item if i['data'][0]['nasa_id'] == nasa_id), '')
        man[key] = {**meta, 'description': full[:6000], 'topic': topic, 'source': src, 'clip': [start, length], 'kind': 'audio'}
        save_manifest(man)


def cut_video(src, dest, length, width=640):
    """Keeps the first `length` seconds, 640 px wide, H.264 + mono AAC. Timestamps are renumbered so they always rise."""
    import av
    from fractions import Fraction
    dest.parent.mkdir(parents=True, exist_ok=True)
    with av.open(src, options={'user_agent': UA['User-Agent']}) as inp, av.open(str(dest), 'w') as out:
        vs = inp.streams.video[0]
        has_audio = bool(inp.streams.audio)
        fps = int(round(float(vs.average_rate or 30)))
        ov = out.add_stream('libx264', rate=fps)
        h = int(round(vs.codec_context.height * width / vs.codec_context.width / 2) * 2)
        ov.width, ov.height, ov.pix_fmt = width, h, 'yuv420p'
        ov.time_base = Fraction(1, fps)
        ov.options = {'crf': '28', 'preset': 'veryfast'}
        oa = res = None
        if has_audio:
            oa = out.add_stream('aac', rate=24000, layout='mono')
            oa.bit_rate = 64000
            res = av.AudioResampler(format='fltp', layout='mono', rate=24000, frame_size=1024)
        streams = [vs] + ([inp.streams.audio[0]] if has_audio else [])
        vn = an = 0
        done = {'video': False, 'audio': not has_audio}
        for packet in inp.demux(*streams):
            kind = packet.stream.type
            if done[kind]:
                if all(done.values()):
                    break
                continue
            for frame in packet.decode():
                if frame.time is not None and frame.time > length:
                    done[kind] = True
                    break
                if kind == 'video':
                    if vn >= length * fps:
                        done['video'] = True
                        break
                    frame = frame.reformat(width=width, height=h, format='yuv420p')
                    frame.pts, frame.time_base = vn, Fraction(1, fps)
                    vn += 1
                    for p in ov.encode(frame):
                        out.mux(p)
                else:
                    for f in res.resample(frame):
                        f.pts, f.time_base = an, Fraction(1, 24000)
                        an += f.samples
                        for p in oa.encode(f):
                            out.mux(p)
        for p in ov.encode(None):
            out.mux(p)
        if oa:
            for p in oa.encode(None):
                out.mux(p)


def fetch_video(man):
    taken = {v.get('nasa_id') for v in man.values()}
    for q, topic, length in VIDEO:
        if any(v.get('search') == q and v['kind'] == 'video' for v in man.values()):
            continue
        for item in search(q, 'video', 30):
            m = meta_of(item)
            if m['nasa_id'] in taken:
                continue
            links = assets(m['nasa_id'], 'video')
            src = next((u for u in links if u.endswith('~small.mp4')), None) or next((u for u in links if u.endswith('~mobile.mp4')), None)
            if not src:
                continue
            src = urllib.parse.quote(src, safe=':/~%')
            path = LIB / 'video' / f"{slug(m['title'] or m['nasa_id'], 50)}.mp4"
            key = str(path.relative_to(ROOT)).replace('\\', '/')
            print(f'  {topic:15} {key}')
            try:
                cut_video(src, path, length)
            except Exception as e:
                print('  skip', m['nasa_id'], e)
                path.unlink(missing_ok=True)
                continue
            man[key] = {**m, 'topic': topic, 'search': q, 'source': src, 'kind': 'video'}
            save_manifest(man)
            break


def ntrs(path):
    return json.loads(get('https://ntrs.nasa.gov/api/' + path))


def fetch_docs(man):
    import fitz
    picks = list(DOCS)
    for q, topic, pages in DOC_SEARCHES:
        if any(v.get('search') == q for v in man.values()):
            continue
        found = ntrs('citations/search?' + urllib.parse.urlencode({'q': q, 'page.size': 10}))['results']
        hit = next((r for r in found if r.get('downloads') and r['downloads'][0].get('links', {}).get('pdf')), None)
        if hit:
            picks.append((str(hit['id']), topic, pages, q))
    for pick in picks:
        nid, topic, pages = pick[:3]
        if any(v.get('ntrs_id') == nid for v in man.values()):
            continue
        rec = ntrs(f'citations/{nid}')
        pdf = next(d['links']['pdf'] for d in rec['downloads'] if d.get('links', {}).get('pdf'))
        raw = get('https://ntrs.nasa.gov' + pdf)
        src = fitz.open(stream=raw, filetype='pdf')
        out = fitz.open()
        out.insert_pdf(src, from_page=0, to_page=min(pages, src.page_count) - 1)
        path = LIB / 'docs' / f"{slug(rec['title'], 60)}.pdf"
        path.parent.mkdir(parents=True, exist_ok=True)
        out.save(path, garbage=4, deflate=True)
        key = str(path.relative_to(ROOT)).replace('\\', '/')
        authors = ', '.join(a['meta']['author']['name'] for a in rec.get('authorAffiliations', [])[:3] if 'meta' in a)
        man[key] = {'ntrs_id': nid, 'title': rec['title'], 'description': (rec.get('abstract') or '')[:1500], 'credit': authors or 'NASA',
                    'date': (rec.get('publications') or [{}])[0].get('publicationDate', '')[:10], 'topic': topic,
                    'source': 'https://ntrs.nasa.gov/citations/' + nid, 'pages': f'1-{out.page_count} of {src.page_count}', 'kind': 'doc',
                    **({'search': pick[3]} if len(pick) > 3 else {})}
        print(f'  {topic:15} {key} ({out.page_count} pages, {path.stat().st_size // 1024} KB)')
        save_manifest(man)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', choices=['images', 'audio', 'video', 'docs'])
    a = ap.parse_args()
    man = load_manifest()
    steps = {'images': fetch_images, 'audio': fetch_audio, 'video': fetch_video, 'docs': fetch_docs}
    for name, step in steps.items():
        if a.only in (None, name):
            print(name)
            step(man)
    print(f'{len(man)} files in the manifest')


if __name__ == '__main__' and '--neutral-names' not in sys.argv:
    sys.exit(main())


def neutral_names():
    """Renames photos, recordings and clips the way a phone or recorder would name them (IMG_0412.jpg), in an
    order unrelated to topic, so file names give search no help. Documents keep their titles, as real PDFs do.
    The manifest and eval/labels.json are updated to the new names; the NASA title stays in the manifest."""
    import hashlib
    man = load_manifest()
    man = {k: v for k, v in man.items() if (ROOT / k).exists()}
    labels_path = ROOT / 'eval' / 'labels.json'
    labels = json.loads(labels_path.read_text(encoding='utf-8')) if labels_path.exists() else {'files': {}}
    prefix = {'image': ('IMG_', '.jpg'), 'audio': ('Recording ', '.m4a'), 'video': ('VID_', '.mp4')}
    out = {}
    for kind, (pre, ext) in prefix.items():
        keys = sorted((k for k, v in man.items() if v['kind'] == kind and not Path(k).name.startswith(pre)),
                      key=lambda k: hashlib.sha1(man[k].get('nasa_id', k).encode()).hexdigest())
        start = {'image': 4100, 'audio': 1, 'video': 2310}[kind]
        for n, k in enumerate(keys):
            num = start + n * (7 if kind == 'image' else 1)
            new = Path(k).parent / (f'{pre}{num:04d}{ext}' if kind != 'audio' else f'{pre}{num:02d}{ext}')
            (ROOT / k).rename(ROOT / new)
            key = new.as_posix()
            out[key] = {**man.pop(k), 'original_name': Path(k).name}
            old = Path(k).name
            if old in labels['files']:
                labels['files'][new.name] = labels['files'].pop(old)
            print(f'  {old[:50]:50} -> {new.name}')
    out.update(man)
    save_manifest(out)
    if labels_path.exists():
        labels_path.write_text(json.dumps(labels, indent=1), encoding='utf-8')


if __name__ == '__main__' and '--neutral-names' in sys.argv:
    neutral_names()
