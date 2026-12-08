"""Measures search quality on the sample library.

Query groups
  text → any        a sentence; everything in the library may answer
  text → one kind   a sentence, asking only for pictures, recordings or documents (crosses from words to pictures/sound)
  photo → any       a photo that is not in the library; find what belongs to the same subject
  photo → words     the same photos, but only recordings and documents may answer (pictures to words)
  voice → any       the text queries read aloud, transcribed by Whisper, then searched

Methods
  filename          file names only, the way a plain file search works
  text-only         passages only: document text, transcripts and OCR (classic text RAG; pictures are invisible)
  raw               one shared space, plain cosine similarity
  calibrated        one shared space, scores standardised per kind of piece (closes the modality gap)
  facet             calibrated + keyword matching (the default)
  rrf               rank fusion instead of standardised scores, for comparison

Metrics: P@5 (share of the first five that are relevant), MRR (1 / rank of the first relevant result),
nDCG@10. Relevance is by topic: see eval/queries.json.
"""
import json
import math
import time
from pathlib import Path

import numpy as np

from . import config, models

EVAL = config.ROOT / 'eval'
CAVEAT = ('One small library ({files} public-domain NASA files on {subjects} subjects) and {queries} queries written by the person who built Facet. '
          'Relevance is by subject, so a photo of a different Mars rover counts as right for a Mars question. The labels were '
          'checked by eye once (eval/labels.json), before any search was scored. Image queries are other NASA photos of the same '
          'subjects, which is easier than a phone photo of a real thing. Voice queries were read by a speech synthesiser in a quiet '
          'room, which is easier than real speech. Treat the numbers as a comparison between methods on the same data, not as '
          'a promise about your own files.')
METHODS = [('filename', 'nomic', 'filename'), ('text-only', 'nomic', 'text-only'), ('clip raw', 'clip', 'raw'),
           ('clip calibrated', 'clip', 'dense'), ('nomic raw', 'nomic', 'raw'), ('nomic rrf', 'nomic', 'rrf'),
           ('calibrated', 'nomic', 'dense'), ('facet', 'nomic', 'facet')]
GROUPS = ['text → any', 'text → one kind', 'photo → any', 'photo → words', 'voice → any']


def manifest():
    return json.loads((config.ROOT / 'samples' / 'manifest.json').read_text(encoding='utf-8'))


def labels():
    path = EVAL / 'labels.json'
    return json.loads(path.read_text(encoding='utf-8'))['files'] if path.exists() else {}


def topics_of(key, entry, fixes):
    """The topics a sample file belongs to: the one it was downloaded for, corrected by eval/labels.json."""
    fix = fixes.get(Path(key).name, {})
    return {fix.get('topic', entry['topic']), *fix.get('also', [])}


def topic_of_items(store):
    man = manifest()
    fixes = labels()
    out = {}
    for item in store.items():
        rel = Path(item['path']).resolve()
        try:
            key = str(rel.relative_to(config.ROOT)).replace('\\', '/')
        except ValueError:
            continue
        if key in man:
            out[item['id']] = topics_of(key, man[key], fixes)
    return out


def build_queries():
    spec = json.loads((EVAL / 'queries.json').read_text(encoding='utf-8'))
    man = manifest()
    fixes = labels()
    qs = []
    for q in spec['text']:
        qs.append({**q, 'group': 'text → any', 'kinds': None})
    for q in spec['text_kind']:
        qs.append({**q, 'group': 'text → one kind'})
    for key, m in sorted(man.items()):
        if m['kind'] != 'query-image':
            continue
        name = Path(key).stem[:40]
        t = sorted(topics_of(key, m, fixes))
        qs.append({'id': 'p-' + name, 'image': str(config.ROOT / key), 'topics': t, 'group': 'photo → any', 'kinds': None})
        qs.append({'id': 'w-' + name, 'image': str(config.ROOT / key), 'topics': t, 'group': 'photo → words', 'kinds': ['audio', 'doc']})
    voice = EVAL / 'voice'
    for q in spec['text']:
        wav = voice / f"{q['id']}.wav"
        if wav.exists():
            qs.append({'id': 'v' + q['id'], 'voice': str(wav), 'said': q['q'], 'topics': q['topics'], 'group': 'voice → any', 'kinds': None})
    return qs


def metrics(ranked, relevant):
    rel = [1 if r in relevant else 0 for r in ranked]
    p5 = sum(rel[:5]) / 5
    first = next((i for i, x in enumerate(rel) if x), None)
    mrr = 1 / (first + 1) if first is not None else 0.0
    dcg = sum(x / math.log2(i + 2) for i, x in enumerate(rel[:10]))
    ideal = sum(1 / math.log2(i + 2) for i in range(min(10, len(relevant))))
    return {'p5': p5, 'mrr': mrr, 'ndcg': dcg / ideal if ideal else 0.0, 'hit1': float(bool(rel and rel[0]))}


def word_accuracy(said, heard):
    from .search import tokens
    a, b = tokens(said), set(tokens(heard))
    return sum(w in b for w in a) / (len(a) or 1)


def run(spaces=('nomic', 'clip'), log=print):
    from PIL import Image
    from .search import Index
    from .store import Store
    store = Store()
    topics = topic_of_items(store)
    kinds_of = {i['id']: i['kind'] for i in store.items()}
    queries = build_queries()
    indexed = set(store.spaces())
    methods = [m for m in METHODS if m[1] in spaces and m[1] in indexed]
    per_query = []
    heard = {}
    for space in sorted({m[1] for m in methods}):
        index = Index(store, space)
        t0 = time.time()
        probes = {}
        for q in queries:
            if 'voice' in q:
                if q['id'] not in heard:
                    segs, _ = models.transcribe(q['voice'], config.WHISPER_QUERY)
                    heard[q['id']] = ' '.join(s[2] for s in segs)
                text = heard[q['id']]
                probes[q['id']] = index.probes(text=text)[0]
            elif 'image' in q:
                probes[q['id']] = index.probes(image=Image.open(q['image']).convert('RGB'))[0]
            else:
                probes[q['id']] = index.probes(text=q['q'])[0]
        log(f'{space}: {len(queries)} queries encoded in {time.time() - t0:.0f}s')
        for label, sp, method in methods:
            if sp != space:
                continue
            for q in queries:
                relevant = {i for i, t in topics.items() if t & set(q['topics']) and (not q['kinds'] or kinds_of[i] in q['kinds'])}
                if not relevant:
                    continue
                out = index.search(probes=probes[q['id']], kinds=q['kinds'], limit=20, method=method)
                ranked = [r['id'] for r in out['results']]
                per_query.append({'query': q['id'], 'group': q['group'], 'method': label, 'relevant': len(relevant),
                                  'top5': ranked[:5], **metrics(ranked, relevant)})
        models.unload()
    table = {}
    for label, _, _ in methods:
        table[label] = {}
        for g in GROUPS:
            rows = [r for r in per_query if r['method'] == label and r['group'] == g]
            if rows:
                table[label][g] = {k: round(float(np.mean([r[k] for r in rows])), 3) for k in ('p5', 'mrr', 'ndcg', 'hit1')} | {'n': len(rows)}
    voice_acc = [word_accuracy(q['said'], heard.get(q['id'], '')) for q in queries if 'voice' in q]
    counts = store.counts()
    qtext = {}
    for q in queries:
        qtext[q['id']] = 'img:' + Path(q['image']).name if 'image' in q else ('voice: ' + q['said'] if 'voice' in q else q['q'])
    subjects = {t for ts in topics.values() for t in ts}
    caveat = CAVEAT.format(files=len(topics), subjects=len(subjects), queries=len(queries))
    return {'query_text': qtext, 'caveat': caveat,'when': time.strftime('%Y-%m-%d %H:%M'), 'library': {k: counts.get(k, 0) for k in ('image', 'audio', 'video', 'doc', 'note')},
            'methods': [m[0] for m in methods], 'groups': GROUPS, 'table': table, 'queries': per_query,
            'voice_word_accuracy': round(float(np.mean(voice_acc)), 3) if voice_acc else None,
            'heard': {k: v for k, v in heard.items()}, 'n_queries': {g: sum(q['group'] == g for q in queries) for g in GROUPS}}


def print_table(res):
    groups = res['groups']
    print(f"\n{'':18}" + ''.join(f'{g:>22}' for g in groups))
    print(f"{'':18}" + ''.join(f"{'P@5  MRR  nDCG':>22}" for _ in groups))
    for m in res['methods']:
        row = res['table'][m]
        cells = ''.join(f"{row[g]['p5']:>10.2f}{row[g]['mrr']:>6.2f}{row[g]['ndcg']:>6.2f}" if g in row else f"{'-':>22}" for g in groups)
        print(f'{m:18}{cells}')
    if res['voice_word_accuracy'] is not None:
        print(f"\nVoice queries: Whisper heard {res['voice_word_accuracy']:.0%} of the content words.")


def main(a):
    res = run(tuple(a.spaces.split(',')))
    print_table(res)
    if a.write:
        (EVAL / 'results.json').write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding='utf-8')
        print('saved eval/results.json')
