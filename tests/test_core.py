"""Tests that need no models, no network and no key. A fake embedding space stands in for the real one:
words map to fixed directions, so 'galaxy' text and a 'galaxy' picture point the same way, but pictures are
pushed into their own region, the way real shared spaces behave (the modality gap)."""
import hashlib
import os
import tempfile
import types
import unittest
from pathlib import Path

import numpy as np

TMP = tempfile.mkdtemp(prefix='facet-test-')
os.environ['FACET_HOME'] = TMP
os.environ['FACET_LIBRARY'] = str(Path(TMP) / 'lib')
os.environ['ANTHROPIC_API_KEY'] = ''

from facet import answer, ingest, models, search  # noqa: E402
from facet.store import Store  # noqa: E402

DIM = 384
GAP = np.zeros(DIM, np.float32)
GAP[0] = 3.0  # every picture shares this direction: pictures are closer to pictures than to words
TEXT = np.zeros(DIM, np.float32)
TEXT[1] = 1.0  # and every passage shares this one, so any two sentences look somewhat alike, as in real models


def word_vec(w):
    v = np.frombuffer(hashlib.shake_256(w.encode()).digest(DIM), dtype=np.uint8).astype(np.float32) - 127.5
    v[0] = v[1] = 0
    return v / np.linalg.norm(v)


def embed_words(text):
    words = search.tokens(text)
    v = sum((word_vec(w) for w in words), np.zeros(DIM, np.float32)) if words else np.ones(DIM, np.float32)
    return v / max(np.linalg.norm(v), 1e-9)


class FakeSpace:
    name = 'fake'
    dim = DIM

    def __init__(self, name=None):
        pass

    def documents(self, texts, batch=16):
        if not texts:
            return np.zeros((0, DIM), np.float32)
        v = np.stack([embed_words(t) + TEXT for t in texts])
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    def queries(self, texts):
        return self.documents(texts)

    def images(self, images, batch=8):
        out = []
        for im in images:
            label = im if isinstance(im, str) else getattr(im, 'label', '')
            v = embed_words(label) * 0.35 + GAP
            out.append(v / np.linalg.norm(v))
        return np.stack(out)


def build(store, files):
    """files: [(name, kind, [(piece_kind, source, text_or_label, extra)])]"""
    space = FakeSpace()
    for name, kind, pieces in files:
        iid = store.add_item(Path(TMP) / 'lib' / name, kind, name, 10, 0)
        for pk, src, text, extra in pieces:
            pid = store.add_piece(iid, pk, src, text if pk == 'text' else '', **extra)
            vec = space.documents([text]) if pk == 'text' else space.images([text])
            store.add_vectors('fake', [pid], vec)
        store.finish_item(iid, {'duration': 60} if kind == 'audio' else {})


class SearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._space = models.Space
        models.Space = FakeSpace
        search.models.Space = FakeSpace
        cls.store = Store(Path(TMP) / 'search.db')
        long_doc = [('text', 'page', f'budget table for quarter {i} with revenue and costs', {'page': i}) for i in range(1, 40)]
        long_doc.append(('text', 'page', 'a short note about a galaxy seen in the report', {'page': 40}))
        fillers = ['beach sunset', 'dog park', 'birthday cake', 'mountain lake', 'city street', 'kitchen table', 'office desk', 'forest trail',
                   'snowy road', 'garden flowers', 'river bridge', 'train station', 'market stall', 'football match', 'concert crowd',
                   'library shelves', 'harbour boats', 'desert dunes', 'old castle', 'farm tractor', 'bicycle lane', 'coffee cup',
                   'wedding dress', 'classroom board', 'hospital corridor', 'airport gate', 'museum statue', 'night sky clouds', 'cat sofa', 'rainy window']
        build(cls.store, [(f'IMG_9{i:02d}.jpg', 'image', [('image', 'photo', f, {})]) for i, f in enumerate(fillers)] + [
            ('IMG_1.jpg', 'image', [('image', 'photo', 'spiral galaxy stars', {})]),
            ('IMG_2.jpg', 'image', [('image', 'photo', 'rocket launch pad smoke', {})]),
            ('IMG_3.jpg', 'image', [('image', 'photo', 'astronaut spacewalk station', {}), ('text', 'ocr', 'EXPEDITION 70 CREW PATCH', {})]),
            ('report.pdf', 'doc', long_doc),
            ('Recording 1.m4a', 'audio', [('text', 'speech', 'we talked about the rocket launch and the countdown', {'start': 12.0, 'end': 40.0}),
                                          ('text', 'speech', 'then lunch and the weather', {'start': 40.0, 'end': 70.0})]),
        ])
        cls.index = search.Index(cls.store, 'fake')

    @classmethod
    def tearDownClass(cls):
        models.Space = cls._space
        search.models.Space = cls._space

    def names(self, out):
        return [r['name'] for r in out['results']]

    def test_raw_similarity_buries_pictures(self):
        # the modality gap: by plain cosine the long report's passages beat the matching photo
        out = self.index.search(text='spiral stars', method='raw')
        self.assertGreater(self.names(out).index('IMG_1.jpg'), 1)

    def test_calibrated_search_finds_the_picture(self):
        out = self.index.search(text='spiral stars', method='dense')
        self.assertEqual(self.names(out)[0], 'IMG_1.jpg')
        self.assertEqual(out['results'][0]['matches'][0]['source'], 'photo')

    def test_speech_match_has_time(self):
        out = self.index.search(text='countdown before the launch', kinds=['audio'])
        m = out['results'][0]['matches'][0]
        self.assertEqual((m['start'], m['where']), (12.0, '0:12–0:40'))
        self.assertIn('**countdown**', m['text'])

    def test_kinds_filter(self):
        out = self.index.search(text='rocket launch', kinds=['image'])
        self.assertTrue(all(r['kind'] == 'image' for r in out['results']))
        self.assertEqual(self.names(out)[0], 'IMG_2.jpg')

    def test_image_query_reaches_words(self):
        img = types.SimpleNamespace(label='rocket launch countdown')
        out = self.index.search(probes=[{'from': 'image', 'text': None, 'vec': FakeSpace().images([img])[0], 'weight': 1.0}], kinds=['audio'])
        self.assertEqual(self.names(out)[0], 'Recording 1.m4a')

    def test_text_in_picture_is_searchable(self):
        out = self.index.search(text='expedition crew patch')
        self.assertEqual(self.names(out)[0], 'IMG_3.jpg')
        self.assertEqual(out['results'][0]['matches'][0]['source'], 'ocr')

    def test_filename_method(self):
        out = self.index.search(text='report', method='filename')
        self.assertEqual(self.names(out), ['report.pdf'])

    def test_map_has_every_piece(self):
        m = self.index.space_map()
        self.assertEqual(len(m['points']), len(self.index.ids))
        self.assertTrue(all(len(p['raw']) == 3 and len(p['joined']) == 3 for p in m['points']))


class MathTest(unittest.TestCase):
    def test_best_of(self):
        self.assertEqual(search.best_of(2.0, 1), 2.0)
        # the best of many pieces is worth less than the same score from a single piece
        self.assertLess(search.best_of(3.0, 40), 3.0)
        # but a much higher best still wins
        self.assertGreater(search.best_of(5.0, 40), search.best_of(3.0, 1))
        self.assertTrue(np.isfinite(search.best_of(40.0, 1000)))
        self.assertTrue(np.isfinite(search.best_of(-40.0, 1000)))

    def test_bm25(self):
        b = search.BM25(['the red rover on mars', 'a blue galaxy', 'rover rover rover'])
        s = b.scores('rover')
        self.assertEqual(s[1], 0)
        self.assertGreater(s[2], s[0])

    def test_chunks_keep_sentences(self):
        text = ' '.join(f'Sentence number {i} is here.' for i in range(60))
        cs = ingest.chunks(text, size=40)
        self.assertGreater(len(cs), 3)
        self.assertTrue(all(c.endswith('.') for c in cs))
        self.assertTrue(all(len(c.split()) <= 46 for c in cs))

    def test_clean_joins_broken_lines(self):
        self.assertEqual(ingest.clean('a long para-\ngraph that\ncontinues.'), 'a long paragraph that continues.')

    def test_speech_chunks_keep_times(self):
        segs = [(i * 5.0, i * 5.0 + 5, f'words {i} ' * 5) for i in range(20)]
        out = ingest.speech_chunks(segs, seconds=30)
        self.assertEqual(out[0][0], 0.0)
        self.assertTrue(all(b - a <= 35 for a, b, _ in out))
        self.assertEqual(out[-1][1], 100.0)

    def test_redact(self):
        text, n = answer.redact('Mail jane.doe@example.com or call +1 (415) 555-0100, card 4111 1111 1111 1111.')
        self.assertEqual(n, 3)
        for secret in ('jane.doe', '555-0100', '4111'):
            self.assertNotIn(secret, text)

    def test_snippet_marks_words(self):
        self.assertEqual(search.snippet('The Rover drove.', {'rover'}), 'The **Rover** drove.')


class StoreTest(unittest.TestCase):
    def test_many_threads_read_at_once(self):
        # the web server answers from a thread pool; one shared connection used to fail with "API misuse"
        from concurrent.futures import ThreadPoolExecutor
        store = Store(Path(TMP) / 'threads.db')
        ids = [store.add_item(Path(TMP) / f'f{i}.jpg', 'image', f'f{i}.jpg', 1, 0) for i in range(50)]
        with ThreadPoolExecutor(8) as pool:
            got = list(pool.map(lambda i: store.item(i)['name'], ids * 20))
        self.assertEqual(len(got), 1000)
        store.close()


class Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeClaude:
    """Plays a scripted agent: search, look at a picture, then answer citing what it found."""

    def __init__(self, script):
        self.script, self.calls = list(script), []
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append({**kw, 'messages': list(kw['messages'])})
        step = self.script.pop(0)
        usage = types.SimpleNamespace(input_tokens=1000, output_tokens=200, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        if step[0] == 'tool':
            return types.SimpleNamespace(stop_reason='tool_use', usage=usage, content=[Block(type='tool_use', id=f'tu{len(self.calls)}', name=step[1], input=step[2])])
        return types.SimpleNamespace(stop_reason='end_turn', usage=usage, content=[Block(type='text', text=step[1])])


class AgentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._space = models.Space
        models.Space = FakeSpace
        search.models.Space = FakeSpace
        cls.store = Store(Path(TMP) / 'agent.db')
        build(cls.store, [('Recording 2.m4a', 'audio', [('text', 'speech', 'Call me at jane@example.com about the heat shield test results.', {'start': 3.0, 'end': 9.0})])])
        cls.index = search.Index(cls.store, 'fake')

    @classmethod
    def tearDownClass(cls):
        models.Space = cls._space
        search.models.Space = cls._space

    def test_agent_searches_cites_and_masks(self):
        fake = FakeClaude([('tool', 'search_library', {'query': 'heat shield'}), ('text', 'The heat shield test was discussed [S1].')])
        out = answer.ClaudeAgent(self.index, client=fake, model='claude-opus-5-5').run('What about the heat shield?')
        self.assertEqual(out['answer'], 'The heat shield test was discussed [S1].')
        self.assertEqual([s['name'] for s in out['sources']], ['Recording 2.m4a'])
        tool_result = fake.calls[1]['messages'][-1]['content'][0]['content']
        self.assertIn('[email]', tool_result)
        self.assertNotIn('jane@example.com', tool_result)
        self.assertEqual(len(out['sent']), 2)
        self.assertAlmostEqual(out['cost_usd'], 2 * (1000 * 4 + 200 * 20) / 1e6)
        self.assertEqual(self.store.events(1)[0]['kind'], 'claude')
        # no forced tool choice, and the refusal fallback is requested
        self.assertNotIn('tool_choice', fake.calls[0])
        self.assertEqual(fake.calls[0]['extra_body'], {'fallbacks': 'default'})

    def test_spending_cap_stops_the_agent(self):
        fake = FakeClaude([('tool', 'search_library', {'query': 'x'})] * 5 + [('text', 'done')])
        out = answer.ClaudeAgent(self.index, client=fake, model='claude-opus-5-5', max_usd=0.01).run('loop')
        self.assertIn('spending cap', out['stopped'])
        self.assertLessEqual(len(fake.calls), 2)

    def test_pictures_can_be_withheld(self):
        agent = answer.ClaudeAgent(self.index, client=FakeClaude([]), send_images=False)
        agent.sources.list.append({'id': 'S1', 'piece_kind': 'image', 'name': 'x', 'where': '', 'item': 1, 'piece': 1, 'source': 'photo'})
        tally = {'masked': 0, 'images': 0, 'image_names': []}
        self.assertIn('not sent', agent.tool_look({'source': 'S1'}, tally))
        self.assertEqual(tally['images'], 0)


if __name__ == '__main__':
    unittest.main()
