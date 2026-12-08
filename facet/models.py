"""The local models. Each loads on first use and stays loaded; `unload()` frees them.

Nothing here calls the internet except the one-time model download (from Hugging Face) into data/models.
"""
import threading

import numpy as np

from . import config

# embedding spaces: a text model and an image model whose vectors can be compared with each other
SPACES = {
    'nomic': {
        'label': 'Nomic Embed v1.5 (text + vision, quantized)',
        'text': 'nomic-ai/nomic-embed-text-v1.5-Q', 'image': 'nomic-ai/nomic-embed-vision-v1.5-Q',
        'query_prefix': 'search_query: ', 'doc_prefix': 'search_document: ', 'dim': 768, 'max_words': 1500,
    },
    'clip': {
        'label': 'OpenAI CLIP ViT-B/32',
        'text': 'Qdrant/clip-ViT-B-32-text', 'image': 'Qdrant/clip-ViT-B-32-vision',
        'query_prefix': '', 'doc_prefix': '', 'dim': 512, 'max_words': 45,  # CLIP reads 77 tokens at most
    },
}

_lock = threading.RLock()
_loaded = {}


def _get(key, make):
    with _lock:
        if key not in _loaded:
            _loaded[key] = make()
        return _loaded[key]


def unload(*keys):
    with _lock:
        for key in keys or list(_loaded):
            _loaded.pop(key, None)


def _unit(vectors):
    v = np.asarray(vectors, dtype=np.float32)
    if v.ndim == 1:
        v = v[None]
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


def _threads():
    import os
    return max(1, min(4, (os.cpu_count() or 2) // 2))


class Space:
    """One embedding space: text and images become vectors of the same size that can be compared."""

    def __init__(self, name=None):
        self.name = name or config.SPACE
        self.spec = SPACES[self.name]
        self.dim = self.spec['dim']

    def _text_model(self):
        from fastembed import TextEmbedding
        return _get(('text', self.name), lambda: TextEmbedding(self.spec['text'], cache_dir=str(config.models_dir()), threads=_threads()))

    def _image_model(self):
        from fastembed import ImageEmbedding
        return _get(('image', self.name), lambda: ImageEmbedding(self.spec['image'], cache_dir=str(config.models_dir()), threads=_threads()))

    def _clip_words(self, text):
        words = text.split()
        return ' '.join(words[:self.spec['max_words']])

    def documents(self, texts, batch=16):
        """Vectors for passages being indexed."""
        if not texts:
            return np.zeros((0, self.dim), np.float32)
        texts = [self.spec['doc_prefix'] + self._clip_words(t) for t in texts]
        return _unit(list(self._text_model().embed(texts, batch_size=batch)))

    def queries(self, texts):
        texts = [self.spec['query_prefix'] + self._clip_words(t) for t in texts]
        return _unit(list(self._text_model().embed(texts, batch_size=8)))

    def images(self, images, batch=8):
        """Vectors for PIL images or image paths."""
        if not images:
            return np.zeros((0, self.dim), np.float32)
        return _unit(list(self._image_model().embed(images, batch_size=batch)))


def transcriber(size=None):
    """faster-whisper on the CPU with 8-bit weights; about 150 MB for base.en."""
    size = size or config.WHISPER

    def make():
        from faster_whisper import WhisperModel
        return WhisperModel(size, device='cpu', compute_type='int8', cpu_threads=_threads(), download_root=str(config.models_dir() / 'whisper'))
    return _get(('whisper', size), make)


def transcribe(path_or_array, size=None):
    """Returns [(start, end, text)] for the speech found; silence and music are skipped by voice detection."""
    model = transcriber(size)
    segments, info = model.transcribe(path_or_array, beam_size=1, vad_filter=True, condition_on_previous_text=False,
                                      vad_parameters={'min_silence_duration_ms': 600})
    out = []
    for s in segments:
        text = s.text.strip()
        # Whisper invents words over noise; drop segments it is itself unsure contain speech
        if text and s.no_speech_prob < 0.6 and s.avg_logprob > -1.2:
            out.append((round(s.start, 2), round(s.end, 2), text))
    return out, round(info.duration, 2)


def ocr():
    def make():
        from rapidocr_onnxruntime import RapidOCR
        return RapidOCR()
    return _get(('ocr',), make)


def read_text(image):
    """Text found in a PIL image (or path), as lines in reading order; empty if there is none worth keeping."""
    import numpy as np_
    from PIL import Image
    if not isinstance(image, Image.Image):
        image = Image.open(image)
    image = image.convert('RGB')
    image.thumbnail((1600, 1600))
    result, _ = ocr()(np_.asarray(image))
    if not result:
        return []
    lines = []
    for box, text, score in result:
        text = text.strip()
        if float(score) >= 0.75 and len(text) >= 3 and sum(c.isalpha() for c in text) >= 2:
            top = min(p[1] for p in box)
            left = min(p[0] for p in box)
            lines.append((round(top / 12), left, text))
    lines.sort()
    return [t for _, _, t in lines]
