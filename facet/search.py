"""Any-to-any search.

A query can be words, a picture, a voice recording, or a mix. Each becomes one or more probes (vectors in the
shared space; a voice note is transcribed first, and text found in a query picture becomes a second probe).

The difficulty: in a shared text-and-image space, a sentence is always much closer to other sentences than to any
picture (the "modality gap"). Ranking by raw similarity would bury every photo under passages of text. So for each
probe Facet standardises the scores separately for text pieces and picture pieces (how unusual is this score
among all pictures?) and only then merges them. Keyword matching (BM25) on the same passages is added on top, since
dense vectors miss exact names and numbers.
"""
import math
import re
from statistics import NormalDist
import threading
import time
from collections import Counter, defaultdict

import numpy as np

from . import config, models

WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
WORD_ANY = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?")
STOP = set('''a an and are as at be but by for from has have how i in is it its of on or that the this to was were what when where which
who whom why will with you your do does did can could show me find any all about there their they them my our we us so very much many
into than then also just like get got go going goes come make made one some more most other such only own same too would should may
might must been being am if because until while both each few no nor not off once out over under again here now up down he she his
her him these those yes oh um uh really thing things something said say says tell picture photo photos image images look looking
see seen shows showing'''.split())


def tokens(text):
    return [w for w in WORD.findall(text.lower()) if w not in STOP and len(w) > 1]


class BM25:
    def __init__(self, docs, k1=1.2, b=0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(tokens(d)) for d in docs]
        self.len = np.array([sum(t.values()) for t in self.tf], dtype=np.float32)
        self.avg = float(self.len.mean()) if len(self.len) else 1.0
        df = Counter(w for t in self.tf for w in t)
        n = len(docs)
        self.idf = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}
        self.post = defaultdict(list)
        for i, t in enumerate(self.tf):
            for w in t:
                self.post[w].append(i)

    def scores(self, query):
        out = np.zeros(len(self.tf), dtype=np.float32)
        for w in set(tokens(query)):
            if w not in self.idf:
                continue
            for i in self.post[w]:
                f = self.tf[i][w]
                out[i] += self.idf[w] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return out


_N = NormalDist()


def best_of(z, n):
    """How remarkable the best of n scores is, as a single score (Sidak correction). A file with 40 passages gets
    40 chances to score high by luck; a photo gets one. This turns "the best of n" back into a z-score that can be
    compared across files with different numbers of pieces. n = 1 leaves the score unchanged."""
    if n <= 1:
        return z
    tail = 0.5 * math.erfc(z / math.sqrt(2))           # chance one piece scores this high by luck
    p = -math.expm1(n * math.log1p(-min(tail, 1 - 1e-16)))  # chance the best of n does
    p = min(max(p, 1e-300), 1 - 1e-16)
    return -_N.inv_cdf(p)


def zscore(s):
    if len(s) < 2:
        return s - s.mean() if len(s) else s
    sd = float(s.std())
    return (s - float(s.mean())) / (sd if sd > 1e-6 else 1.0)


class Index:
    """The searchable library in memory, for one embedding space."""

    def __init__(self, store, space=None):
        self.store = store
        self.space = models.Space(space)
        self.lock = threading.RLock()
        self.version = 0
        self.load()

    def load(self):
        with self.lock:
            ids, mat = self.store.matrix(self.space.name)
            self.ids = ids
            self.mat = mat if mat is not None else np.zeros((0, self.space.dim), np.float32)
            meta = {p['id']: p for p in self.store.pieces()}
            self.items = {i['id']: i for i in self.store.items()}
            self.meta = [meta[int(i)] for i in ids]
            self.item_of = np.array([m['item_id'] for m in self.meta], dtype=np.int64)
            self.is_image = np.array([m['kind'] == 'image' for m in self.meta], dtype=bool)
            self.item_kind = np.array([self.items[m['item_id']]['kind'] for m in self.meta]) if self.meta else np.array([])
            text_rows = np.where(~self.is_image)[0]
            self.text_rows = text_rows
            self.count = np.bincount(self.item_of) if len(self.item_of) else np.zeros(1, int)
            self.count_text = np.bincount(self.item_of[~self.is_image], minlength=len(self.count)) if len(self.item_of) else self.count
            self.bm25 = BM25([self.meta[i]['text'] + ' ' + self._name_words(self.meta[i]['item_id']) for i in text_rows])
            self.names = BM25([self._name_words(i) for i in self.items])
            self.name_ids = list(self.items)
            # every piece is scored exactly: a matrix product, milliseconds for tens of thousands of pieces. The
            # standardisation needs the score spread of all pieces anyway, which an approximate index would not give.
            self._map = None
            self.version += 1

    def _name_words(self, item_id):
        item = self.items.get(item_id)
        if not item:
            return ''
        return re.sub(r'[_\-.]+', ' ', item['name'].rsplit('.', 1)[0])

    # probes
    def probes(self, text=None, image=None, audio=None, log=None):
        """Turns the query into vectors. Returns (probes, notes): notes say what was heard or read."""
        probes, notes = [], {}
        if audio is not None:
            segments, _ = models.transcribe(audio, config.WHISPER_QUERY)
            heard = ' '.join(s[2] for s in segments).strip()
            notes['heard'] = heard
            if heard:
                probes.append({'from': 'voice', 'text': heard, 'vec': self.space.queries([heard])[0], 'weight': 1.0})
        if text and text.strip():
            probes.append({'from': 'text', 'text': text.strip(), 'vec': self.space.queries([text.strip()])[0], 'weight': 1.0})
        if image is not None:
            probes.append({'from': 'image', 'text': None, 'vec': self.space.images([image])[0], 'weight': 1.0})
            words = ' '.join(models.read_text(image))
            if len(words.split()) >= 3:
                notes['read'] = words[:300]
                probes.append({'from': 'image-text', 'text': words[:500], 'vec': self.space.queries([words[:500]])[0], 'weight': 0.5})
        return probes, notes

    # scoring
    def piece_scores(self, probe, method):
        """Scores of every piece for one probe. `method`: 'z' (standardise per kind of piece) or 'raw' (cosine)."""
        s = self.mat @ probe['vec']
        if method == 'raw':
            return s
        out = np.empty_like(s)
        for rows in (np.where(self.is_image)[0], self.text_rows):
            if len(rows):
                out[rows] = zscore(s[rows])
        return out

    def search(self, text=None, image=None, audio=None, kinds=None, limit=24, method='facet', probes=None):
        """method: facet (standardised + keywords), dense (standardised only), raw (plain cosine), rrf (rank fusion),
        text-only (passages only, no pictures), filename (names only)."""
        t0 = time.time()
        with self.lock:
            notes = {}
            if probes is None:
                probes, notes = self.probes(text, image, audio)
            if not len(self.ids) or not probes:
                return {'results': [], 'notes': notes, 'probes': [], 'ms': 0}
            if method == 'filename':
                q = ' '.join(p['text'] for p in probes if p['text'])
                s = self.names.scores(q)
                order = [self.name_ids[i] for i in np.argsort(-s) if s[i] > 0]
                ranked = [(iid, float(s[self.name_ids.index(iid)]), []) for iid in order]
                return self._finish(ranked, kinds, limit, probes, notes, t0)
            mask = np.ones(len(self.ids), dtype=bool)
            if method == 'text-only':
                # a text-only system has no image model: it sees passages, and only the words of a query
                mask &= ~self.is_image
                probes = [p for p in probes if p['from'] != 'image']
                if not probes:
                    return {'results': [], 'notes': notes, 'probes': [], 'ms': 0}
            lists = []  # (weight, per-piece score array, label)
            for p in probes:
                sc = self.piece_scores(p, 'raw' if method == 'raw' else 'z')
                lists.append((p['weight'], sc, p['from']))
                if method in ('facet', 'rrf', 'text-only') and p['text']:
                    b = self.bm25.scores(p['text'])
                    if b.max() > 0:
                        # bounded: exact words help, but one rare word must not outweigh meaning
                        lex = np.zeros(len(self.ids), dtype=np.float32)
                        lex[self.text_rows] = 1 - np.exp(-b / 6.0)
                        lists.append((1.5 * p['weight'], lex, 'keywords'))
            self._raw = method == 'raw'
            ranked = self._rrf(lists, mask) if method == 'rrf' else self._sum(lists, mask)
            return self._finish(ranked, kinds, limit, probes, notes, t0)

    def _item_best(self, score, mask, correct=True, text_only=False):
        """For each item, its best piece: {item_id: (score, row)}. With `correct`, the best score is adjusted
        for how many pieces the item had (see best_of)."""
        best = {}
        order = np.argsort(-np.where(mask, score, -np.inf))
        for r in order:
            if not mask[r]:
                break
            iid = int(self.item_of[r])
            if iid not in best:
                s = float(score[r])
                if correct:
                    s = best_of(s, int((self.count_text if text_only else self.count)[iid]))
                best[iid] = (s, int(r))
        return best

    def _sum(self, lists, mask):
        total = defaultdict(float)
        evidence = defaultdict(list)
        text_only = not mask[self.is_image].any() if self.is_image.any() else False
        for w, sc, label in lists:
            raw = self._raw
            for iid, (s, r) in self._item_best(sc, mask, correct=not raw and label != 'keywords', text_only=text_only).items():
                # a keyword list only adds when the words were actually found
                if label == 'keywords' and s <= 0:
                    continue
                total[iid] += w * s
                evidence[iid].append((w * s, r, label))
        ranked = sorted(total.items(), key=lambda kv: -kv[1])
        return [(iid, s, sorted(evidence[iid], reverse=True)) for iid, s in ranked]

    def _rrf(self, lists, mask, k=60):
        total = defaultdict(float)
        evidence = defaultdict(list)
        for w, sc, label in lists:
            for rank, (iid, (s, r)) in enumerate(sorted(self._item_best(sc, mask, correct=label != 'keywords').items(), key=lambda kv: -kv[1][0])):
                total[iid] += w / (k + rank + 1)
                evidence[iid].append((s, r, label))
        ranked = sorted(total.items(), key=lambda kv: -kv[1])
        return [(iid, s, sorted(evidence[iid], reverse=True)) for iid, s in ranked]

    def _finish(self, ranked, kinds, limit, probes, notes, t0):
        results, best = [], {}
        for rank, (iid, score, ev) in enumerate(ranked):
            item = self.items.get(iid)
            if not item:
                continue
            if item['kind'] not in best:  # the best file of each kind, wherever it ranks overall
                best[item['kind']] = {**self.describe(item, score, ev, probes), 'rank': rank + 1}
            if (kinds and item['kind'] not in kinds) or len(results) >= limit:
                continue
            results.append(self.describe(item, score, ev, probes))
        return {'results': results, 'best_by_kind': [best[k] for k in ('image', 'audio', 'video', 'doc', 'note') if k in best],
                'notes': notes, 'ms': round((time.time() - t0) * 1000), 'probes': [{'from': p['from'], 'text': p['text']} for p in probes]}

    def describe(self, item, score, evidence, probes):
        """A result as the web page shows it: the file and where inside it the match is."""
        seen, matches = set(), []
        for s, r, label in evidence:
            if r in seen:
                continue
            seen.add(r)
            m = self.meta[r]
            matches.append(piece_view(m, label, s, query_words=set(w for p in probes if p['text'] for w in tokens(p['text']))))
            if len(matches) >= 3:
                break
        return {'id': item['id'], 'kind': item['kind'], 'name': item['name'], 'score': round(score, 3),
                'info': {k: v for k, v in item['info'].items() if k not in ('peaks',)}, 'matches': matches}

    # the map of the space
    def space_map(self, max_points=4000):
        """3D coordinates of every piece (PCA), with and without the gap between text and pictures removed."""
        with self.lock:
            if self._map is not None:
                return self._map
            n = len(self.ids)
            if n < 4:
                self._map = {'points': [], 'axes': None}
                return self._map
            rows = np.arange(n) if n <= max_points else np.random.default_rng(0).choice(n, max_points, replace=False)
            X = self.mat[rows]
            mu = X.mean(0)
            _, _, vt = np.linalg.svd(X - mu, full_matrices=False)
            P = vt[:3]
            raw = (X - mu) @ P.T
            # remove the gap: centre text and pictures separately, then project again
            Y = X.copy()
            img = self.is_image[rows]
            for sel in (img, ~img):
                if sel.any():
                    Y[sel] -= Y[sel].mean(0)
            _, _, vt2 = np.linalg.svd(Y, full_matrices=False)
            P2 = vt2[:3]
            joined = Y @ P2.T
            R = (raw / (np.abs(raw).max(0) + 1e-9)).round(4)
            J = (joined / (np.abs(joined).max(0) + 1e-9)).round(4)
            pts = []
            for k, r in enumerate(rows):
                m = self.meta[r]
                pts.append({'piece': int(self.ids[r]), 'item': m['item_id'], 'kind': self.items[m['item_id']]['kind'], 'piece_kind': m['kind'],
                            'source': m['source'], 'page': m['page'], 'start': m['start'], 'name': self.items[m['item_id']]['name'],
                            'text': (m['text'] or '')[:160], 'raw': R[k].tolist(), 'joined': J[k].tolist()})
            self._map = {'points': pts, 'mu': mu, 'P': P, 'P2': P2, 'raw_max': np.abs(raw).max(0) + 1e-9,
                         'joined_max': np.abs(joined).max(0) + 1e-9,
                         'means': {'image': X[img].mean(0) if img.any() else mu, 'text': X[~img].mean(0) if (~img).any() else mu}}
            return self._map

    def place(self, vec, is_image):
        m = self.space_map()
        if not m['points']:
            return None
        raw = ((vec - m['mu']) @ m['P'].T) / m['raw_max']
        joined = ((vec - m['means']['image' if is_image else 'text']) @ m['P2'].T) / m['joined_max']
        return {'raw': raw.round(4).tolist(), 'joined': joined.round(4).tolist()}


def clock(t):
    if t is None:
        return ''
    t = int(t)
    return f'{t // 60}:{t % 60:02d}'


def where(m):
    if m['source'] in ('speech',):
        return f"{clock(m['start'])}–{clock(m['end'])}"
    if m['source'] == 'frame':
        return f"frame at {clock(m['start'])}"
    if m['page']:
        return f"page {m['page']}"
    if m['source'] == 'ocr' and m['start'] is not None:
        return f"on screen at {clock(m['start'])}"
    return ''


SOURCE_LABEL = {'photo': 'The picture', 'frame': 'A frame of the video', 'page-image': 'The page, as a picture', 'speech': 'Said',
                'page': 'Written', 'ocr': 'Text in the picture', 'note': 'Written'}


def piece_view(m, label, score, query_words=()):
    text = m['text'] or ''
    return {'piece': m['id'], 'kind': m['kind'], 'source': m['source'], 'label': SOURCE_LABEL.get(m['source'], m['source']),
            'where': where(m), 'page': m['page'], 'start': m['start'], 'end': m['end'], 'via': label, 'score': round(float(score), 3),
            'text': snippet(text, query_words) if text else ''}


def snippet(text, words, width=260):
    """The part of a passage around the query words, with those words marked as **word**."""
    if len(text) > width and words:
        hits = [m.start() for m in WORD.finditer(text.lower()) if m.group() in words]
        if hits:
            start = max(0, hits[0] - width // 3)
            text = ('…' if start else '') + text[start:start + width] + ('…' if start + width < len(text) else '')
        else:
            text = text[:width] + '…'
    elif len(text) > width:
        text = text[:width] + '…'
    if words:
        text = WORD_ANY.sub(lambda mm: f'**{mm.group()}**' if mm.group().lower() in words else mm.group(), text)
    return text
