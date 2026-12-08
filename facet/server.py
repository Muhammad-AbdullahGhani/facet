"""The web app: the landing page at /, the app at /app, and a JSON API under /api.

It has no sign-in, so it listens on this computer only unless told otherwise.
"""
import io
import json
import mimetypes
import threading
import time
import webbrowser
from pathlib import Path

from . import config, models
from .ingest import Indexer, kind_of, thumbs_dir
from .search import Index
from .store import Store

WEB = Path(__file__).resolve().parent / 'web'
MAX_UPLOAD = 200 * 1024 * 1024


class App:
    def __init__(self):
        self.store = Store()
        self.indexer = Indexer(self.store)
        self.index = Index(self.store)
        self.indexer.on_change = self.reload
        self.started = time.time()

    def reload(self):
        self.index.load()

    def index_in_background(self, files=None):
        def work():
            self.indexer.run(files=files, log=lambda s: print(s, flush=True))
        t = threading.Thread(target=work, daemon=True)
        t.start()
        return t


def create_app():
    from fastapi import FastAPI, File, Form, HTTPException, UploadFile
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
    from PIL import Image
    from starlette.concurrency import run_in_threadpool

    app = FastAPI(title='Facet', docs_url=None, redoc_url=None)
    state = App()
    app.state.facet = state

    def page(name):
        return HTMLResponse((WEB / name).read_text(encoding='utf-8'), headers={'Cache-Control': 'no-cache'})

    @app.get('/')
    def landing():
        return page('index.html')

    @app.get('/app')
    def application():
        return page('app.html')

    @app.get('/static/{name:path}')
    def static(name: str):
        path = (WEB / name).resolve()
        if WEB not in path.parents or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, headers={'Cache-Control': 'no-cache'})

    @app.get('/api/status')
    def status():
        s = state.store
        counts = s.counts()
        return {'counts': counts, 'space': models.SPACES[state.index.space.name]['label'], 'space_id': state.index.space.name,
                'indexing': {k: v for k, v in state.indexer.state.items() if k != 'started'},
                'answers': config.ANSWER, 'claude_ready': bool(config.CLAUDE_KEY), 'claude_model': config.CLAUDE_MODEL,
                'send_images': config.SEND_IMAGES, 'redact': config.REDACT, 'max_usd': config.MAX_USD,
                'library': [str(p) for p in config.library_dirs()], 'whisper': config.WHISPER, 'version': state.index.version,
                'eval': (config.ROOT / 'eval' / 'results.json').exists()}

    @app.get('/api/items')
    def items(kind: str = None):
        out = []
        for i in state.store.items(kind):
            info = {k: v for k, v in i['info'].items() if k != 'peaks'}
            out.append({'id': i['id'], 'kind': i['kind'], 'name': i['name'], 'size': i['size'], 'status': i['status'],
                        'error': i['error'], 'info': info, 'added': i['added'], 'uploaded': str(config.uploads_dir()) in i['path']})
        return out

    @app.get('/api/item/{item_id}')
    def item(item_id: int):
        i = state.store.item(item_id)
        if not i:
            raise HTTPException(404)
        pieces = state.store.pieces(item_id)
        from .search import where
        return {'id': i['id'], 'kind': i['kind'], 'name': i['name'], 'size': i['size'], 'status': i['status'], 'error': i['error'],
                'info': i['info'], 'pieces': [{**p, 'where': where(p)} for p in pieces]}

    @app.delete('/api/item/{item_id}')
    def delete(item_id: int):
        i = state.store.item(item_id)
        if not i:
            raise HTTPException(404)
        path = Path(i['path'])
        if config.uploads_dir() not in path.parents:
            raise HTTPException(403, 'Only uploaded files can be removed here.')
        path.unlink(missing_ok=True)
        state.store.remove_item(item_id)
        state.reload()
        return {'ok': True}

    @app.get('/api/file/{item_id}')
    def file(item_id: int):
        i = state.store.item(item_id)
        if not i or not Path(i['path']).exists():
            raise HTTPException(404)
        media = mimetypes.guess_type(i['path'])[0] or 'application/octet-stream'
        if i['path'].lower().endswith('.m4a'):
            media = 'audio/mp4'
        return FileResponse(i['path'], media_type=media, filename=i['name'], content_disposition_type='inline')

    @app.get('/api/thumb/{name}')
    def thumb(name: str):
        if not name.replace('-', '').replace('page', '').replace('p', '').isdigit():
            raise HTTPException(404)
        path = thumbs_dir() / f'{name}.jpg'
        if not path.exists():
            raise HTTPException(404)
        return FileResponse(path, media_type='image/jpeg', headers={'Cache-Control': 'max-age=86400'})

    @app.get('/api/peaks/{item_id}')
    def peaks(item_id: int):
        i = state.store.item(item_id)
        return (i or {}).get('info', {}).get('peaks', [])

    def read_image(data):
        img = Image.open(io.BytesIO(data))
        img.load()
        return img.convert('RGB')

    def save_temp(data, suffix):
        tmp = config.home() / 'tmp'
        tmp.mkdir(exist_ok=True)
        path = tmp / f'q{time.time_ns()}{suffix}'
        path.write_bytes(data)
        return path

    @app.post('/api/search')
    async def search(text: str = Form(''), kinds: str = Form(''), method: str = Form('facet'),
                     image: UploadFile = File(None), voice: UploadFile = File(None), item: int = Form(0)):
        img = read_image(await image.read()) if image is not None else None
        if item and img is None:  # "more like this": a picture from the library becomes the query
            i = state.store.item(item)
            if i and i['kind'] == 'image':
                img = Image.open(i['path']).convert('RGB')
            elif i and (thumbs_dir() / f'{item}.jpg').exists():
                img = Image.open(thumbs_dir() / f'{item}.jpg').convert('RGB')
        audio_path = None
        if voice is not None:
            data = await voice.read()
            audio_path = save_temp(data, Path(voice.filename or 'v.webm').suffix or '.webm')
        def work():
            t0 = time.time()
            ks = [k for k in kinds.split(',') if k] or None
            probes, notes = state.index.probes(text, img, str(audio_path) if audio_path else None)
            out = state.index.search(kinds=ks, limit=30, method=method, probes=probes)
            out['notes'] = notes
            out['ms'] = round((time.time() - t0) * 1000)  # including transcribing a voice question
            out['place'] = [state.index.place(p['vec'], p['from'] == 'image') for p in probes]
            return out
        try:
            # models run in a worker thread, so thumbnails and audio keep loading meanwhile
            return JSONResponse(await run_in_threadpool(work))
        finally:
            if audio_path:
                audio_path.unlink(missing_ok=True)

    @app.post('/api/ask')
    async def ask(question: str = Form(...), kinds: str = Form(''), mode: str = Form('')):
        from .answer import answer
        ks = [k for k in kinds.split(',') if k] or None
        mode = mode or config.ANSWER
        if mode == 'claude' and not config.CLAUDE_KEY:
            return JSONResponse({'error': 'Claude answers need an ANTHROPIC_API_KEY in .env. Local answers work without one.'}, 400)
        try:
            return JSONResponse(await run_in_threadpool(answer, state.index, question, ks, mode))
        except Exception as e:
            return JSONResponse({'error': f'{type(e).__name__}: {e}'}, 500)

    @app.post('/api/upload')
    async def upload(files: list[UploadFile] = File(...)):
        saved, skipped = [], []
        for f in files:
            name = Path(f.filename or 'file').name
            if not kind_of(name):
                skipped.append(name)
                continue
            data = await f.read()
            if len(data) > MAX_UPLOAD:
                skipped.append(name)
                continue
            dest = config.uploads_dir() / name
            n = 1
            while dest.exists():
                dest = config.uploads_dir() / f'{Path(name).stem}-{n}{Path(name).suffix}'
                n += 1
            dest.write_bytes(data)
            saved.append(dest)
        if saved:
            state.index_in_background(saved)
        return {'saved': [p.name for p in saved], 'skipped': skipped}

    @app.post('/api/reindex')
    def reindex():
        if state.indexer.state['running']:
            return {'started': False}
        state.index_in_background()
        return {'started': True}

    @app.get('/api/map')
    def space_map():
        m = state.index.space_map()
        return {'points': m['points']}

    @app.get('/api/eval')
    def evaluation():
        path = config.ROOT / 'eval' / 'results.json'
        if not path.exists():
            return JSONResponse({'error': 'No evaluation yet. Run: python -m facet eval --write'}, 404)
        return Response(path.read_text(encoding='utf-8'), media_type='application/json')

    @app.get('/api/eval-image/{name}')
    def eval_image(name: str):
        path = (config.ROOT / 'eval' / 'query-images' / Path(name).name)
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type='image/jpeg')

    @app.get('/api/sent')
    def sent():
        return state.store.events(50)

    @app.get('/api/credits')
    def credits():
        path = config.ROOT / 'samples' / 'manifest.json'
        if not path.exists():
            return {}
        man = json.loads(path.read_text(encoding='utf-8'))
        by_name = {Path(k).name: {'title': v['title'], 'source': v['source'], 'credit': v.get('credit', 'NASA'), 'date': v.get('date', '')}
                   for k, v in man.items() if v['kind'] != 'query-image'}
        return by_name

    return app


def serve(host='127.0.0.1', port=8097, open_browser=False):
    import uvicorn
    app = create_app()
    st = app.state.facet
    if st.indexer.todo():
        print('New or changed files found; indexing them in the background.')
        st.index_in_background()
    url = f'http://{"127.0.0.1" if host in ("0.0.0.0", "::") else host}:{port}'
    print(f'Facet is running at {url}  (the app: {url}/app)')
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url + '/app')).start()
    uvicorn.run(app, host=host, port=port, log_level='warning')
