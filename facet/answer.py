"""Answers with sources.

local   (default) Nothing leaves the computer. Facet searches, then quotes the sentences that best answer the
        question, each with its source, and lists the matching pictures. It does not write new sentences.
claude  A research agent. Claude gets three tools over the library (search, look at a source, read around it),
        decides what to look for, may look at matching pictures, and writes an answer that cites every claim.
        Before anything is sent, emails, phone numbers and card numbers are masked, and every request is logged
        with exactly what it carried. A spending cap stops the agent mid-way if it would cost more.
"""
import base64
import io
import re
import time

import numpy as np

from . import config
from .search import tokens, where

# dollars per million tokens (input, output), Anthropic list prices, November 2026
PRICES = {'claude-opus-5-5': (4.0, 20.0), 'claude-sonnet-5-5': (2.0, 10.0), 'claude-haiku-5-5': (0.10, 0.50)}

_EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+')
_CARD = re.compile(r'\b(?:\d[ -]?){13,19}\b')
_PHONE = re.compile(r'(?<!\w)\+?\d[\d ()-]{7,}\d(?!\w)')


def redact(text):
    """Masks emails, card numbers and phone numbers. Returns (text, how many were masked)."""
    n = 0
    for pattern, label in ((_EMAIL, '[email]'), (_CARD, '[number]'), (_PHONE, '[phone]')):
        text, k = pattern.subn(label, text)
        n += k
    return text, n


def _sentences(text):
    parts = re.split(r'(?<=[.!?])\s+', text.replace('**', ''))
    return [p.strip() for p in parts if len(p.split()) >= 5]


class Sources:
    """Numbered sources an answer can cite: [S1], [S2] ..."""

    def __init__(self, index):
        self.index, self.list, self.by_piece = index, [], {}

    def add(self, item, match):
        key = match['piece']
        if key in self.by_piece:
            return self.by_piece[key]
        sid = f"S{len(self.list) + 1}"
        self.list.append({'id': sid, 'item': item['id'], 'name': item['name'], 'kind': item['kind'], 'piece': match['piece'],
                          'piece_kind': match['kind'], 'source': match['source'], 'where': match['where'], 'start': match['start'],
                          'page': match['page'], 'text': match['text'].replace('**', '')})
        self.by_piece[key] = sid
        return sid

    def get(self, sid):
        return next((s for s in self.list if s['id'] == sid), None)

    def cited(self, text):
        used = sorted(set(re.findall(r'\[(S\d+)\]', text)), key=lambda s: int(s[1:]))
        return [s for s in self.list if s['id'] in used]


def local_answer(index, question, kinds=None):
    """Quotes the passages that answer best. Free, private, never invents a sentence."""
    t0 = time.time()
    found = index.search(text=question, kinds=kinds, limit=10)
    sources = Sources(index)
    trace = [{'step': 'search', 'query': question, 'hits': len(found['results'])}]
    # candidate sentences from every passage of the best files
    cands = []
    for rank, r in enumerate(found['results'][:8]):
        # the passages that matched, and the ones next to them: enough to find the answer, few enough to be quick
        pieces = [p for p in index.store.pieces(r['id']) if p['kind'] == 'text']
        hit = {m['piece'] for m in r['matches']}
        keep = {i for i, p in enumerate(pieces) if p['id'] in hit}
        keep |= {j for i in keep for j in (i - 1, i + 1) if 0 <= j < len(pieces)}
        for i in sorted(keep):
            for s in _sentences(pieces[i]['text']):
                cands.append((s, r, pieces[i], rank))
    answer_lines, used = [], []
    if cands:
        if len(cands) > 60:  # embedding sentences is the slow step: keep the likeliest 60 (better-ranked files, shared words)
            qw = set(tokens(question))
            cands = sorted(cands, key=lambda c: (c[3] - 2 * len(qw & set(tokens(c[0])))))[:60]
        q = index.space.queries([question])[0]
        S = index.space.documents([c[0] for c in cands])
        sim = S @ q
        words = set(tokens(question))
        lex = np.array([len(words & set(tokens(c[0]))) / (len(words) or 1) for c in cands])
        score = sim + 0.15 * lex - 0.01 * np.array([c[3] for c in cands])
        picked = []
        for i in np.argsort(-score):
            if len(picked) >= 4 or score[i] < 0.45:
                break
            if any(float(S[i] @ S[j]) > 0.85 for j in picked):  # skip near-repeats
                continue
            picked.append(i)
        for i in picked:
            s, r, p, _ = cands[i]
            item = index.items[r['id']]
            sid = sources.add(item, {'piece': p['id'], 'kind': 'text', 'source': p['source'], 'where': where(p), 'start': p['start'],
                                     'page': p['page'], 'text': p['text']})
            answer_lines.append(f'“{s}” [{sid}]')
            used.append(float(score[i]))
    pictures = []
    for r in found['results']:
        m = r['matches'][0] if r['matches'] else None
        if m and m['kind'] == 'image' and len(pictures) < 4:
            pictures.append(sources.add(index.items[r['id']], m))
    if answer_lines:
        text = 'The closest passages in your files:\n\n' + '\n\n'.join(answer_lines)
    else:
        text = 'Nothing in your files says this directly.'
    if pictures:
        text += '\n\nPictures that match: ' + ', '.join(f'[{p}]' for p in pictures)
    trace.append({'step': 'quote', 'sentences_read': len(cands), 'kept': len(answer_lines)})
    return {'mode': 'local', 'answer': text, 'sources': sources.cited(text), 'trace': trace, 'sent': [],
            'cost_usd': 0.0, 'seconds': round(time.time() - t0, 2), 'results': found['results'][:8]}


SYSTEM = """You answer questions about the user's own files: photos, recordings, videos and documents, indexed by Facet.
Use the tools to find evidence. Search more than once when the question has several parts or the first search misses;
look at a picture when what it shows matters. Then answer.

Rules:
- Every factual sentence ends with the source ids it rests on, like [S2] or [S1][S4]. Use only ids the tools gave you.
- Say plainly when the files do not contain the answer, or only part of it. Never fill gaps from general knowledge.
- Recordings are machine transcripts and may mishear names; say so when a name matters.
- Keep it short: a direct answer first, then the details. No headings."""

TOOLS = [
    {'name': 'search_library', 'description': 'Searches the files by meaning (any language of description works). Finds passages, '
     'transcribed speech, text in pictures, and pictures or video frames that look like the description. Returns sources with ids.',
     'input_schema': {'type': 'object', 'properties': {
         'query': {'type': 'string', 'description': 'What to look for, in words.'},
         'kinds': {'type': 'array', 'items': {'type': 'string', 'enum': ['image', 'audio', 'video', 'doc', 'note']},
                   'description': 'Only these kinds of file. Leave out to search everything.'}},
         'required': ['query'], 'additionalProperties': False}},
    {'name': 'look_at', 'description': 'Shows a picture source (a photo, a video frame or a page) so you can see it.',
     'input_schema': {'type': 'object', 'properties': {'source': {'type': 'string', 'description': 'A source id such as S3.'}},
                      'required': ['source'], 'additionalProperties': False}},
    {'name': 'read_around', 'description': 'Returns the full text of a source and the passages just before and after it '
     '(the neighbouring stretch of a recording, or the rest of the page).',
     'input_schema': {'type': 'object', 'properties': {'source': {'type': 'string'}}, 'required': ['source'], 'additionalProperties': False}},
]


class Budget:
    def __init__(self, model, max_usd):
        self.model, self.max_usd, self.spent, self.calls = model, max_usd, 0.0, 0
        self.rate = PRICES.get(model)

    def add(self, usage):
        self.calls += 1
        if not self.rate:
            return None
        cin = (getattr(usage, 'input_tokens', 0) or 0) + (getattr(usage, 'cache_creation_input_tokens', 0) or 0) * 1.25 \
            + (getattr(usage, 'cache_read_input_tokens', 0) or 0) * 0.1
        cost = (cin * self.rate[0] + (getattr(usage, 'output_tokens', 0) or 0) * self.rate[1]) / 1e6
        self.spent += cost
        return cost

    def over(self):
        return self.rate is not None and self.spent >= self.max_usd


class ClaudeAgent:
    def __init__(self, index, client=None, model=None, max_usd=None, send_images=None, redact_text=None, max_turns=8):
        self.index = index
        self.model = model or config.CLAUDE_MODEL
        self.client = client
        self.budget = Budget(self.model, config.MAX_USD if max_usd is None else max_usd)
        self.send_images = config.SEND_IMAGES if send_images is None else send_images
        self.redact = config.REDACT if redact_text is None else redact_text
        self.max_turns = max_turns
        self.sources = Sources(index)
        self.trace, self.sent = [], []

    def _client(self):
        if self.client is None:
            import anthropic
            if not config.CLAUDE_KEY:
                raise RuntimeError('No ANTHROPIC_API_KEY is set. Put it in .env, or use local answers.')
            self.client = anthropic.Anthropic(api_key=config.CLAUDE_KEY, max_retries=2, timeout=120)
        return self.client

    def _clean(self, text, tally):
        if not self.redact:
            return text
        text, n = redact(text)
        tally['masked'] += n
        return text

    # tools
    def tool_search(self, args, tally):
        kinds = args.get('kinds') or None
        found = self.index.search(text=args['query'], kinds=kinds, limit=8)
        lines = []
        for r in found['results']:
            for m in r['matches'][:2]:
                sid = self.sources.add(self.index.items[r['id']], m)
                head = f"[{sid}] {r['kind']} '{r['name']}'" + (f", {m['where']}" if m['where'] else '')
                if m['kind'] == 'image':
                    lines.append(f"{head}: a picture that matches the search (use look_at to see it)")
                else:
                    lines.append(f"{head} ({m['label'].lower()}): {self._clean(m['text'].replace('**', ''), tally)}")
        self.trace.append({'step': 'search', 'query': args['query'], 'kinds': kinds, 'hits': len(found['results'])})
        return '\n'.join(lines) or 'No matches.'

    def tool_look(self, args, tally):
        s = self.sources.get(args['source'])
        if not s:
            return 'Unknown source id.'
        if s['piece_kind'] != 'image':
            return f"{args['source']} is text, not a picture: {self._clean(s['text'], tally)}"
        if not self.send_images:
            self.trace.append({'step': 'look', 'source': args['source'], 'blocked': True})
            return 'Pictures are not sent to Claude in this setup. Describe what you can from the other sources.'
        img = picture_of(self.index, s)
        buf = io.BytesIO()
        img.convert('RGB').save(buf, 'JPEG', quality=80)
        tally['images'] += 1
        tally['image_names'].append(s['name'] + (f" ({s['where']})" if s['where'] else ''))
        self.trace.append({'step': 'look', 'source': args['source'], 'name': s['name']})
        return [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': base64.b64encode(buf.getvalue()).decode()}},
                {'type': 'text', 'text': f"{args['source']}: {s['kind']} '{s['name']}'" + (f", {s['where']}" if s['where'] else '')}]

    def tool_read(self, args, tally):
        s = self.sources.get(args['source'])
        if not s:
            return 'Unknown source id.'
        pieces = [p for p in self.index.store.pieces(s['item']) if p['kind'] == 'text']
        i = next((k for k, p in enumerate(pieces) if p['id'] == s['piece']), None)
        if i is None:
            return f"{args['source']} has no text around it."
        out = []
        for p in pieces[max(0, i - 1): i + 2]:
            sid = self.sources.add(self.index.items[s['item']], {'piece': p['id'], 'kind': 'text', 'source': p['source'], 'where': where(p),
                                                                  'start': p['start'], 'page': p['page'], 'text': p['text']})
            out.append(f"[{sid}] {where(p) or 'passage'}: {self._clean(p['text'], tally)}")
        self.trace.append({'step': 'read', 'source': args['source']})
        return '\n\n'.join(out)

    def run(self, question):
        t0 = time.time()
        client = self._client()
        tally = {'masked': 0, 'images': 0, 'image_names': []}
        q = self._clean(question, tally)
        messages = [{'role': 'user', 'content': q}]
        new_chars = len(q)
        final, stopped = '', None
        for turn in range(self.max_turns):
            if self.budget.over():
                stopped = f'Stopped at the spending cap of ${self.budget.max_usd:.2f}.'
                break
            resp = client.beta.messages.create(
                model=self.model, max_tokens=16000, system=SYSTEM, tools=TOOLS, messages=messages,
                output_config={'effort': 'medium'},
                betas=['server-side-fallback-2026-07-01'], extra_body={'fallbacks': 'default'})
            cost = self.budget.add(resp.usage)
            self.sent.append({'turn': turn + 1, 'chars': new_chars, 'images': tally['images'], 'image_names': list(tally['image_names']),
                              'masked': tally['masked'], 'cost_usd': round(cost, 5) if cost is not None else None})
            tally.update(images=0, image_names=[])
            if resp.stop_reason == 'refusal':
                stopped = 'Claude declined to answer this.'
                break
            messages.append({'role': 'assistant', 'content': resp.content})
            if resp.stop_reason == 'pause_turn':
                new_chars = 0
                continue
            uses = [b for b in resp.content if b.type == 'tool_use']
            if not uses:
                final = ''.join(b.text for b in resp.content if b.type == 'text')
                break
            results, new_chars = [], 0
            for u in uses:
                try:
                    fn = {'search_library': self.tool_search, 'look_at': self.tool_look, 'read_around': self.tool_read}[u.name]
                    out = fn(u.input, tally)
                    results.append({'type': 'tool_result', 'tool_use_id': u.id, 'content': out})
                    new_chars += len(out) if isinstance(out, str) else sum(len(b.get('text', '')) for b in out)
                except Exception as e:
                    results.append({'type': 'tool_result', 'tool_use_id': u.id, 'content': f'Error: {e}', 'is_error': True})
            messages.append({'role': 'user', 'content': results})
        else:
            stopped = 'Stopped after the most turns allowed.'
        text = final.strip() or ('No answer. ' + (stopped or ''))
        self.index.store.log('claude', {'question': q[:200], 'model': self.model, 'requests': self.sent,
                                        'cost_usd': round(self.budget.spent, 5)})
        return {'mode': 'claude', 'model': self.model, 'answer': text, 'sources': self.sources.cited(text), 'trace': self.trace,
                'sent': self.sent, 'cost_usd': round(self.budget.spent, 5), 'stopped': stopped, 'seconds': round(time.time() - t0, 2)}


def picture_of(index, source):
    """The image behind a picture source: the photo, the video frame or the rendered page."""
    from PIL import Image
    from .ingest import thumbs_dir
    item = index.items[source['item']]
    if source['source'] == 'photo':
        img = Image.open(item['path'])
        img.thumbnail((1024, 1024))
        return img
    if source['source'] == 'frame':
        return Image.open(thumbs_dir() / f"p{source['piece']}.jpg")
    if source['source'] == 'page-image':
        return Image.open(thumbs_dir() / f"{item['id']}-page{source['page']}.jpg")
    raise ValueError('not a picture')


def answer(index, question, kinds=None, mode=None, **kw):
    mode = mode or config.ANSWER
    if mode == 'claude':
        return ClaudeAgent(index, **kw).run(question)
    return local_answer(index, question, kinds)
